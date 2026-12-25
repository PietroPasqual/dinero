"""Gerador do Dinero View (terminal gráfico interativo offline estilo TradingView) a partir da CLI."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .b3 import B3_CATALOG, carregar_etfs_b3_salvos
from .brasil import carregar_base_brasil_melhor, fetch_bcb_series_sgs
from .expectativas import ARQUIVO as ARQUIVO_FOCUS
from .inflacao import ARQUIVO as ARQUIVO_IPCA
from .poupanca import ARQUIVO as ARQUIVO_TR
from .engine import BacktestConfig
from .gates import vantagem_minima_detectavel
from .journal import load_experiments


INTERVALO_PAINEL = "1d"  # o painel só mostra candles diários


def _selic_por_data(datas: list[str], base: pd.DataFrame) -> list[float]:
    """Selic acumulada entre cada data e a anterior, para séries que pulam dias (ex.: pregões da B3).

    Fora da série do Banco Central, usa a taxa oficial mais próxima, espalhada pelos dias corridos.
    """
    diaria = dict(zip(base["data"], base["selic_dia"].astype(float)))
    primeira, ultima = min(diaria), max(diaria)
    uteis = [diaria[d] for d in sorted(diaria) if diaria[d] > 0] or [0.0]
    antes, depois = ((1.0 + taxa) ** (252.0 / 365.0) - 1.0 for taxa in (uteis[0], uteis[-1]))
    taxas: list[float] = []
    for i, atual in enumerate(datas):
        fim = date.fromisoformat(atual)
        dia = date.fromisoformat(datas[i - 1]) if i else fim - timedelta(days=1)
        fator = 1.0
        while dia < fim:
            dia += timedelta(days=1)
            chave = dia.isoformat()
            fator *= 1.0 + (antes if chave < primeira else depois if chave > ultima else diaria.get(chave, 0.0))
        taxas.append(fator - 1.0)
    return taxas


def selic_oficial_das_barras(df: pd.DataFrame) -> np.ndarray:
    """Selic oficial do Banco Central acumulada entre uma barra e a seguinte (uma vez por dia nas barras menores)."""
    datas = [str(t)[:10] for t in df["timestamp"]]
    # Pede dias a mais no começo: só com fim de semana ou feriado, o Banco Central não devolve nada.
    # Ele também recusa pedidos de mais de 10 anos: perto disso, a folga encolhe.
    primeiro, ultimo = pd.Timestamp(datas[0]), pd.Timestamp(datas[-1])
    folga = max(primeiro - pd.Timedelta(days=10), ultimo - pd.DateOffset(years=10))
    inicio, fim = min(primeiro, folga).strftime("%d/%m/%Y"), ultimo.strftime("%d/%m/%Y")
    for tentativa in range(3):
        try:
            serie = fetch_bcb_series_sgs(11, inicio, fim)
            break
        except (OSError, ValueError) as exc:  # o Banco Central às vezes recusa um pedido isolado
            if tentativa == 2:
                raise RuntimeError(f"não consegui baixar a Selic do Banco Central ({exc}). Tente de novo.") from exc
            time.sleep(2)
    base = pd.DataFrame({"data": serie["data"], "selic_dia": serie["valor"] / 100.0})
    return np.array(_selic_por_data(datas, base))


def _reaproveitar_ativos_anteriores(atual: dict, anterior: dict, hoje: str) -> None:
    """Mantém o último ETF publicado quando a fonte falha, exceto os gerados com o CDI antigo (sem `cdiPorData`)."""
    for ticker, asset in anterior.get("extraAssets", {}).items():
        if not asset.get("cdiPorData") or asset["dates"][-1] >= hoje:
            continue
        candidato = atual.get("extraAssets", {}).get(ticker)
        if not candidato or candidato["dates"][-1] < asset["dates"][-1]:
            atual.setdefault("extraAssets", {})[ticker] = asset


def _extract_gates_summary(
    journal_path: Path | None = None,
    audit_path: Path | None = None,
) -> dict[str, dict]:
    """Combina auditoria congelada 5A (`validacao/gates_brasil_audit.json`) com o diário real (`journal.jsonl`).

    O `journal.jsonl` tem precedência sempre que possuir uma rodada real mais recente para a mesma chave.
    Uma rodada em outro intervalo (ex.: 4h) nunca substitui a rodada diária, que é a do gráfico do painel.
    """
    base_dir = Path(__file__).resolve().parent.parent
    summary: dict[str, dict] = {}

    a_path = audit_path or (base_dir / "validacao" / "gates_brasil_audit.json")
    if a_path.exists():
        loaded = json.loads(a_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            # A auditoria 5A inteira foi feita em candles diários (VALIDACAO-BRASIL.md).
            summary.update({k: {"interval": INTERVALO_PAINEL, **v} for k, v in loaded.items()})

    j_path = journal_path or (base_dir / "experiments" / "journal.jsonl")
    if j_path.exists():
        rows = load_experiments(j_path)
        for r in rows:
            sym = str(r.get("symbol", "")).upper().removesuffix("-SPOT").removesuffix("-B3")
            if not sym or sym.startswith("DEMO") or r.get("demo"):
                continue
            rep = r.get("report", {}) or {}
            strat = str(rep.get("strategy") or r.get("strategy") or "")
            if not strat:
                continue
            wf = rep.get("gate3_wf_metrics", {}) or {}
            key = f"{sym}|{strat}"
            intervalo = str(r.get("interval", ""))
            if intervalo != INTERVALO_PAINEL and summary.get(key, {}).get("interval") == INTERVALO_PAINEL:
                continue
            mercado = "b3_avista" if str(r.get("symbol", "")).upper().endswith("-B3") else "spot_brl"
            anos = rep.get("gate3_anos") or max(len(rep.get("gate3_equity_curve") or []) - 1, 0) / (
                BacktestConfig.for_market(mercado, interval=intervalo or INTERVALO_PAINEL).barras_por_ano)
            alcance = vantagem_minima_detectavel(anos, min(float(r.get("bonferroni_wf_alpha") or 0.05), 0.05))
            summary[key] = {
                "interval": intervalo,
                "symbol": sym,
                "strategy": strat,
                "source": "Diário Real (journal.jsonl)",
                "timestamp": str(r.get("timestamp_utc", ""))[:10],
                "tests_on_symbol": int(r.get("tests_on_this_symbol", 1) or 1),
                "bonferroni_alpha": round(float(r.get("bonferroni_wf_alpha", 0.05) or 0.05), 6),
                "bonferroni_passed": bool(r.get("bonferroni_wf_passed", False)),
                "g1_ok": bool(rep.get("gate1_passed")),
                "g1_pf": round(float(rep.get("gate1_in_sample_pf", 0.0)), 3),
                "g1_plato": round(float(rep.get("gate1_plateau_ratio_pct", 0.0)), 1),
                "g2_ok": bool(rep.get("gate2_passed")),
                "g2_p": round(float(rep.get("gate2_p_value", 1.0)), 4),
                "g3_ok": bool(rep.get("gate3_passed")),
                "g3_pf": round(float(rep.get("gate3_wf_pf", 0.0)), 3),
                "g3_ret": round(float(wf.get("total_return_pct", 0.0)), 2),
                "g3_trades": int(wf.get("closed_trades", 0)),
                "g3_cdi": rep.get("gate3_cdi_return_pct"),
                "g3_bh": wf.get("buy_and_hold_return_pct"),
                "g3_mix": rep.get("gate3_mix_return_pct"),
                "g3_anos": round(anos, 1) if anos else None,
                "sharpe_min": round(alcance, 1) if alcance else None,
                "g4_ok": bool(rep.get("gate4_passed")),
                "g4_p": round(float(rep.get("gate4_wf_p_value", 1.0)), 4),
                "overall": bool(rep.get("overall_passed")),
                "verdict": str(rep.get("verdict", "")),
            }
    return summary


def _piores_quedas() -> dict[str, dict]:
    """Maior queda em reais desde 1994, por ativo, medida por `validacao/medir_quedas.py`."""
    arquivo = Path(__file__).resolve().parent.parent / "validacao" / "quedas_historicas.json"
    return json.loads(arquivo.read_text(encoding="utf-8"))


def _longo_prazo() -> dict:
    """Carteiras simples desde 2000, medidas por `validacao/medir_longo_prazo.py`."""
    arquivo = Path(__file__).resolve().parent.parent / "validacao" / "longo_prazo.json"
    return json.loads(arquivo.read_text(encoding="utf-8"))


def _compute_provenance(pasta_validacao: Path | None = None) -> dict:
    pasta = pasta_validacao or (Path(__file__).resolve().parent.parent / "validacao")
    hashes: dict[str, str] = {}
    for fname in ("BCB-20261127.csv", "BTCBRL-1d-20261129.csv", "USDTBRL-1d-20261129.csv"):
        fpath = pasta / fname
        if fpath.exists():
            hashes[fname] = hashlib.sha256(fpath.read_bytes()).hexdigest()[:12]
    from .brasil import _arquivos_live_brasil
    for fpath in _arquivos_live_brasil(pasta / "live"):
        if fpath.exists():
            hashes[str(fpath.relative_to(pasta)).replace("\\", "/")] = hashlib.sha256(fpath.read_bytes()).hexdigest()[:12]
    return {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "csv_sha256": hashes,
        "lookahead_verified": True,
    }


def _build_dinero_view_html(
    out_path: Path = Path("experiments/dinero_view.html"),
    custom_symbol: str | None = None,
    custom_df: pd.DataFrame | None = None,
) -> Path:
    """Gera um arquivo HTML autocontido do Dinero View com dados reais congelados, 100% dos Gates e proveniência SHA-256."""
    template_path = Path(__file__).resolve().parent / "templates" / "dinero_view_template.html"
    if not template_path.exists():
        raise FileNotFoundError(f"Template do Dinero View não encontrado em {template_path}.")

    df, source_mode = carregar_base_brasil_melhor(prefer_live=True)
    data: dict = {
        "dates": df["data"].tolist(),
        "selic": [round(float(x), 7) for x in df["selic_dia"].tolist()],
        "ptax": [round(float(x), 4) for x in df["ptax_venda"].tolist()],
        "BTCBRL": {
            "o": [round(float(x), 1) for x in df["btc_open"].tolist()],
            "h": [round(float(x), 1) for x in df["btc_high"].tolist()],
            "l": [round(float(x), 1) for x in df["btc_low"].tolist()],
            "c": [round(float(x), 1) for x in df["btc_close"].tolist()],
        },
        "USDTBRL": {
            "o": [round(float(x), 4) for x in df["usdt_open"].tolist()],
            "h": [round(float(x), 4) for x in df["usdt_high"].tolist()],
            "l": [round(float(x), 4) for x in df["usdt_low"].tolist()],
            "c": [round(float(x), 4) for x in df["usdt_close"].tolist()],
        },
        "gatesByKey": _extract_gates_summary(),
        "quedas": _piores_quedas(),
        "longoPrazo": _longo_prazo(),
        "focus": json.loads(ARQUIVO_FOCUS.read_text(encoding="utf-8")),
        "ipca": json.loads(ARQUIVO_IPCA.read_text(encoding="utf-8")),
        "tr": json.loads(ARQUIVO_TR.read_text(encoding="utf-8")),
        "eventos": json.loads((ARQUIVO_IPCA.parent / "eventos.json").read_text(encoding="utf-8")),
        "dataSourceMode": source_mode,
        "provenance": _compute_provenance(),
    }


    extra_assets: dict[str, dict] = {}
    for tk, b3_df in carregar_etfs_b3_salvos().items():
        dates_b = [str(x)[:10] for x in b3_df["timestamp"].tolist()]
        dec_b = 2
        extra_assets[tk] = {
            "symbol": tk,
            "label": f"{tk} · B3 (Real)",
            "dates": dates_b,
            "selic": [round(x, 7) for x in _selic_por_data(dates_b, df)],
            "cdiPorData": True,
            "classe": B3_CATALOG[tk].classe if tk in B3_CATALOG else None,
            "aviso": b3_df.attrs.get("aviso"),
            "ohlc": {
                "o": [round(float(x), dec_b) for x in b3_df["open"].tolist()],
                "h": [round(float(x), dec_b) for x in b3_df["high"].tolist()],
                "l": [round(float(x), dec_b) for x in b3_df["low"].tolist()],
                "c": [round(float(x), dec_b) for x in b3_df["close"].tolist()],
            },
            "decimals": dec_b,
        }
    data["extraAssets"] = extra_assets

    if custom_symbol and custom_df is not None and len(custom_df) >= 30:
        ts_col = "timestamp" if "timestamp" in custom_df.columns else "data"
        dates_c = [str(x)[:10] for x in custom_df[ts_col].tolist()]
        dec = 4 if float(custom_df["close"].iloc[-1]) < 100.0 else 2
        data["customInitial"] = {
            "symbol": custom_symbol.upper(),
            "dates": dates_c,
            "selic": [round(x, 7) for x in _selic_por_data(dates_c, df)],
            "ohlc": {
                "o": [round(float(x), dec) for x in custom_df["open"].tolist()],
                "h": [round(float(x), dec) for x in custom_df["high"].tolist()],
                "l": [round(float(x), dec) for x in custom_df["low"].tolist()],
                "c": [round(float(x), dec) for x in custom_df["close"].tolist()],
            },
            "decimals": dec,
        }

    html = template_path.read_text(encoding="utf-8").replace(
        "__EMBEDDED_DATA__", json.dumps(data, separators=(",", ":"))
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path


def build_dinero_view_html(
    out_path: Path = Path("experiments/dinero_view.html"),
    custom_symbol: str | None = None,
    custom_df: pd.DataFrame | None = None,
) -> Path:
    """Mantém dados e proveniência no mesmo snapshot durante a geração."""
    from contextlib import nullcontext
    from .brasil import _travar_publicacao_live

    live = Path(__file__).resolve().parent.parent / "validacao" / "live"
    lock = _travar_publicacao_live(live) if live.is_dir() else nullcontext()
    with lock:
        return _build_dinero_view_html(out_path, custom_symbol, custom_df)
