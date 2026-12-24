"""Módulo B3 & ETFs Brasileiros para o Dinero v4-BR.

Integra o universo de ações e ETFs listados na B3 (referência TradingView Brasil),
regras tributárias locais (isenção de R$ 20 mil/mês em ações swing trade vs. 15% em ETFs),
importador de CSV exportado do TradingView, fetcher público Yahoo (.SA) com cache local
e cálculo de Market Breadth (% acima de MM20/MM50/MM200 e razão Alta/Baixa).
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from . import cotahist


@dataclass(frozen=True)
class B3AssetSpec:
    ticker: str
    nome: str
    classe: str       # "acao" | "etf_rv" | "etf_rf" | "etf_cambio" | "etf_ouro"
    setor_ou_indice: str
    isencao_20k: bool
    ir_aliquota_padrao: float  # decimal (ex: 0.15 = 15%)


B3_CATALOG: dict[str, B3AssetSpec] = {
    # Ações líquidas B3 (TradingView /mercados/brasil)
    "BBAS3": B3AssetSpec("BBAS3", "Banco do Brasil S.A.", "acao", "Financeiro", True, 0.15),
    "VALE3": B3AssetSpec("VALE3", "Vale S.A.", "acao", "Materiais Básicos", True, 0.15),
    "PETR3": B3AssetSpec("PETR3", "Petrobras S.A.", "acao", "Energia", True, 0.15),
    "ITUB3": B3AssetSpec("ITUB3", "Itaú Unibanco Holding S.A.", "acao", "Financeiro", True, 0.15),
    "B3SA3": B3AssetSpec("B3SA3", "B3 S.A. - Brasil, Bolsa, Balcão", "acao", "Financeiro", True, 0.15),
    "SBSP3": B3AssetSpec("SBSP3", "Sabesp S.A.", "acao", "Utilidade Pública", True, 0.15),
    "RENT3": B3AssetSpec("RENT3", "Localiza Rent a Car S.A.", "acao", "Consumo / Locação", True, 0.15),
    "BBDC3": B3AssetSpec("BBDC3", "Banco Bradesco S.A.", "acao", "Financeiro", True, 0.15),
    "EMBJ3": B3AssetSpec("EMBJ3", "Embraer S.A.", "acao", "Bens Industriais", True, 0.15),
    "GGBR3": B3AssetSpec("GGBR3", "Gerdau S.A.", "acao", "Siderurgia", True, 0.15),
    "LREN3": B3AssetSpec("LREN3", "Lojas Renner S.A.", "acao", "Varejo", True, 0.15),
    "WEGE3": B3AssetSpec("WEGE3", "WEG S.A.", "acao", "Bens Industriais", True, 0.15),
    # ETFs locais da B3 para alocação sistemática em BRL
    "LFTS11": B3AssetSpec("LFTS11", "Investo Teva Tesouro Selic ETF", "etf_rf", "Selic / Pós-fixado", False, 0.15),
    "LFTB11": B3AssetSpec("LFTB11", "Investo Tesouro 760d ETF", "etf_rf", "Selic / Pós-fixado", False, 0.15),
    "B5P211": B3AssetSpec("B5P211", "It Now IMA-B5 P2 ETF", "etf_rf", "Inflação IPCA+", False, 0.15),
    "IRFM11": B3AssetSpec("IRFM11", "It Now IRF-M P2 ETF", "etf_rf", "Prefixado", False, 0.15),
    "IVVB11": B3AssetSpec("IVVB11", "iShares S&P 500 FIC FI", "etf_rv", "S&P 500 (BRL)", False, 0.15),
    "NASD11": B3AssetSpec("NASD11", "Trend ETF Nasdaq 100", "etf_rv", "Nasdaq 100 (BRL)", False, 0.15),
    "BOVA11": B3AssetSpec("BOVA11", "iShares Ibovespa Fundo de Índice", "etf_rv", "Ibovespa", False, 0.15),
    "BZEQ11": B3AssetSpec("BZEQ11", "BTG MSCI Brazil 25/50", "etf_rv", "Brasil Amplo", False, 0.15),
    "DOLA11": B3AssetSpec("DOLA11", "BB ETF Índice Futuro de Dólar", "etf_cambio", "Câmbio USD/BRL", False, 0.15),
    "GOLD11": B3AssetSpec("GOLD11", "Trend ETF LBMA Ouro", "etf_ouro", "Ouro (BRL)", False, 0.15),
}


def calcular_ir_b3_swing(ticker: str, vendas_mes_brl: float, lucro_liquido_brl: float) -> dict:
    """Calcula IR estimado na B3 para pessoa física (operações comuns / swing trade)."""
    sym = ticker.upper().replace(".SA", "")
    spec = B3_CATALOG.get(sym)
    is_acao = spec.isencao_20k if spec else (sym.endswith(("3", "4", "5", "6")) and not sym.endswith("11"))
    if lucro_liquido_brl <= 0:
        return {"ticker": sym, "isento": True, "aliquota_pct": 0.0, "ir_devido_brl": 0.0, "motivo": "Prejuízo ou lucro zero."}
    if is_acao and vendas_mes_brl <= 20000.0:
        return {
            "ticker": sym,
            "isento": True,
            "aliquota_pct": 0.0,
            "ir_devido_brl": 0.0,
            "motivo": "Ação swing trade com vendas mensais <= R$ 20.000 (isento).",
        }
    aliquota = spec.ir_aliquota_padrao if spec else 0.15
    return {
        "ticker": sym,
        "isento": False,
        "aliquota_pct": round(aliquota * 100.0, 2),
        "ir_devido_brl": round(lucro_liquido_brl * aliquota, 2),
        "motivo": "ETF B3 (sem isenção 20k)" if not is_acao else "Vendas mensais em ações > R$ 20.000.",
    }


def carregar_csv_tradingview(csv_path: str | Path) -> pd.DataFrame:
    """Lê CSV exportado do TradingView ou padrão OHLC (`time/timestamp, open, high, low, close, Volume`)."""
    p = Path(csv_path)
    df = pd.read_csv(p)
    cols = {c.lower().strip(): c for c in df.columns}
    time_col = next((cols[k] for k in ("timestamp", "time", "date", "data") if k in cols), None)
    if time_col is None:
        raise ValueError("CSV sem coluna temporal (timestamp, time, date ou data).")
    for req in ("open", "high", "low", "close"):
        if req not in cols:
            raise ValueError(f"CSV sem coluna obrigatória '{req}'.")

    ts_raw = df[time_col]
    if pd.api.types.is_numeric_dtype(ts_raw):
        ts = pd.to_datetime(ts_raw, unit="s", utc=True)
    else:
        ts = pd.to_datetime(ts_raw, utc=True, errors="coerce")

    vol_col = cols.get("volume")
    out = pd.DataFrame({
        "timestamp": ts,
        "open": pd.to_numeric(df[cols["open"]], errors="coerce"),
        "high": pd.to_numeric(df[cols["high"]], errors="coerce"),
        "low": pd.to_numeric(df[cols["low"]], errors="coerce"),
        "close": pd.to_numeric(df[cols["close"]], errors="coerce"),
        "volume": pd.to_numeric(df[vol_col], errors="coerce").fillna(0.0) if vol_col else 0.0,
    })
    out = out.dropna(subset=["timestamp", "open", "high", "low", "close"]).sort_values("timestamp").reset_index(drop=True)
    return out


MAX_FECHAMENTOS_IGUAIS = 5   # pregões seguidos com o mesmo fechamento = cotação parada na fonte
MAX_SALTO_DIARIO = 0.25      # salto que pede conferência: crash real, desdobramento ou erro da fonte


def recortar_historico_confiavel(df: pd.DataFrame) -> tuple[pd.DataFrame, str | None]:
    """Mantém só o trecho posterior à última cotação parada, sem inventar preços.

    O Yahoo preenche dias sem negócio com um preço fixo (ex.: B5P211 a R$ 71,25 até 07/01/2026),
    o que cria retornos falsos quando a cotação real volta. Salto isolado é mantido e só gera aviso,
    porque apagar uma queda real embelezaria o histórico.
    """
    close = df["close"].astype(float).reset_index(drop=True)
    grupo = (close != close.shift()).cumsum()
    parado = grupo.map(grupo.value_counts()) >= MAX_FECHAMENTOS_IGUAIS
    inicio = int(np.flatnonzero(parado)[-1]) + 1 if parado.any() else 0
    limpo = df.iloc[inicio:].reset_index(drop=True) if inicio else df
    if limpo.empty:
        return limpo, "Cotação parada na fonte até o último pregão."

    def dia(i: int) -> str:
        return pd.Timestamp(limpo["timestamp"].iloc[i]).strftime("%d/%m/%Y")

    avisos = []
    if inicio:
        avisos.append(f"Histórico usado só a partir de {dia(0)}: antes disso a fonte trazia preços parados.")
    variacao = limpo["close"].astype(float).pct_change().to_numpy()
    for i in np.flatnonzero(np.abs(variacao) > MAX_SALTO_DIARIO):
        pct = f"{variacao[i] * 100:+.1f}".replace(".", ",")
        avisos.append(f"Variação de {pct}% em {dia(int(i))}: confira se foi movimento real, desdobramento ou erro da fonte.")
    return limpo, " ".join(avisos) or None


def fetch_b3_klines(
    ticker: str,
    days: int = 730,
    cache_dir: Path = Path("data_cache"),
) -> pd.DataFrame:
    """Baixa histórico diário da B3 via endpoint público do Yahoo Finance (`<TICKER>.SA`) com cache local."""
    clean = ticker.upper().strip()
    if not clean.endswith(".SA") and not clean.startswith("^"):
        yf_symbol = f"{clean}.SA"
    else:
        yf_symbol = clean
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"b3_{clean.replace('^', 'IDX_')}_{days}d.csv"

    now_s = int(pd.Timestamp.now(tz="UTC").timestamp())
    start_s = now_s - int(days) * 86400
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yf_symbol)}"
        f"?period1={start_s}&period2={now_s}&interval=1d&events=history"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        res = payload["chart"]["result"][0]
        ts = res["timestamp"]
        q = res["indicators"]["quote"][0]
        df = pd.DataFrame({
            "timestamp": pd.to_datetime(ts, unit="s", utc=True),
            "open": q["open"],
            "high": q["high"],
            "low": q["low"],
            "close": q["close"],
            "volume": q.get("volume", [0.0] * len(ts)),
        }).dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
        if not df.empty:
            df.to_csv(cache_file, index=False)
            return df
    except Exception:
        if cache_file.exists():
            return carregar_csv_tradingview(cache_file)
        raise
    if cache_file.exists():
        return carregar_csv_tradingview(cache_file)
    raise ValueError(f"Sem dados válidos retornados para '{yf_symbol}'.")


def calcular_market_breadth(series_por_ativo: dict[str, pd.DataFrame]) -> dict:
    """Calcula Market Breadth (amplitude de mercado estilo TradingView Brasil):
    - Advancing vs. Declining no último pregão
    - A/D Ratio
    - % de ativos acima das médias simples de 20, 50 e 200 períodos
    """
    advancing = 0
    declining = 0
    above_20 = 0
    above_50 = 0
    above_200 = 0
    count_20 = 0
    count_50 = 0
    count_200 = 0
    detalhes: list[dict] = []

    for sym, df in series_por_ativo.items():
        if len(df) < 2 or "close" not in df.columns:
            continue
        c = df["close"].to_numpy(dtype=float)
        last = float(c[-1])
        prev = float(c[-2])
        chg_pct = (last / prev - 1.0) * 100.0 if prev > 0 else 0.0
        if chg_pct > 0:
            advancing += 1
        elif chg_pct < 0:
            declining += 1

        acima20 = acima50 = acima200 = None
        if len(c) >= 20:
            count_20 += 1
            acima20 = bool(last > float(np.mean(c[-20:])))
            if acima20:
                above_20 += 1
        if len(c) >= 50:
            count_50 += 1
            acima50 = bool(last > float(np.mean(c[-50:])))
            if acima50:
                above_50 += 1
        if len(c) >= 200:
            count_200 += 1
            acima200 = bool(last > float(np.mean(c[-200:])))
            if acima200:
                above_200 += 1

        detalhes.append({
            "ticker": sym,
            "fechamento": round(last, 4),
            "variacao_dia_pct": round(chg_pct, 2),
            "acima_mm20": acima20,
            "acima_mm50": acima50,
            "acima_mm200": acima200,
        })

    total = advancing + declining
    ad_ratio = round(advancing / declining, 2) if declining > 0 else (float(advancing) if advancing > 0 else 0.0)
    pct_mm20 = round(above_20 / count_20 * 100.0, 1) if count_20 else 0.0
    pct_mm50 = round(above_50 / count_50 * 100.0, 1) if count_50 else 0.0
    pct_mm200 = round(above_200 / count_200 * 100.0, 1) if count_200 else 0.0

    regime = (
        "FORTE ALTA (Breadth > 60%)"
        if pct_mm50 >= 60.0
        else ("NEUTRO / SELETIVO" if pct_mm50 >= 35.0 else "FRACO / DEFENSIVO (Preferir CDI)")
    )

    return {
        "ativos_analisados": len(detalhes),
        "advancing": advancing,
        "declining": declining,
        "advancing_pct": round(advancing / total * 100.0, 1) if total else 0.0,
        "ad_ratio": ad_ratio,
        "pct_acima_mm20": pct_mm20,
        "pct_acima_mm50": pct_mm50,
        "pct_acima_mm200": pct_mm200,
        "regime_breadth": regime,
        "ativos": detalhes,
    }


def baixar_historico_fechado(ticker: str, days: int, agora: pd.Timestamp | None = None) -> pd.DataFrame:
    """Histórico diário só com pregões anteriores ao dia corrente em São Paulo (o de hoje pode estar aberto)."""
    df = fetch_b3_klines(ticker=ticker, days=days)
    hoje = (agora if agora is not None else pd.Timestamp.now(tz="UTC")).tz_convert("America/Sao_Paulo").date()
    dias = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert("America/Sao_Paulo").dt.date
    return df.loc[dias < hoje].reset_index(drop=True)


def listar_catalogo_b3() -> list[dict]:
    return [asdict(v) for v in B3_CATALOG.values()]


B3_CORE_ETFS = ("IVVB11", "B5P211", "GOLD11", "BOVA11")


def sincronizar_etfs_b3(
    tickers: tuple[str, ...] = B3_CORE_ETFS,
    days: int = 730,
    pasta_out: Path | None = None,
) -> dict[str, str]:
    """Baixa dados reais diários dos ETFs da B3 via Yahoo Finance (.SA), confere com a B3 e congela em validacao/b3/."""
    out_dir = pasta_out or (Path(__file__).resolve().parent.parent / "validacao" / "b3")
    out_dir.mkdir(parents=True, exist_ok=True)
    status: dict[str, str] = {}
    series: dict[str, pd.DataFrame] = {}
    for tk in tickers:
        try:
            df = baixar_historico_fechado(tk, days)
            if len(df) >= 30:
                series[tk] = df
            else:
                status[tk] = f"IGNORADO (apenas {len(df)} barras)"
        except Exception as exc:
            status[tk] = f"ERRO ({type(exc).__name__}: {exc})"

    # Dias com defeito no Yahoo são trocados pelo arquivo oficial da B3, que não traz ETF de renda fixa.
    suspeitos = {tk: cotahist.dias_para_conferir(df) for tk, df in series.items() if tk in cotahist.TICKERS}
    oficial = cotahist.guardados()
    novos = sorted({d for dias in suspeitos.values() for d in dias} - set(oficial))
    if novos:
        oficial.update(cotahist.baixar_dias(novos))
    for tk, df in series.items():
        nota = ""
        if tk in suspeitos:
            df, mudou = cotahist.conferir(df, tk, oficial)
            sem_resposta = [d for d in suspeitos[tk] if d not in oficial]
            nota = f", {mudou} dias acertados com o arquivo da B3" + (f", sem resposta da B3 para {', '.join(sem_resposta)}" if sem_resposta else "")
        dest = out_dir / f"{tk}-1d.csv"
        df.to_csv(dest, index=False)
        status[tk] = f"OK ({len(df)} barras{nota} -> {dest.name})"
    return status


def carregar_etfs_b3_salvos(pasta_b3: Path | None = None) -> dict[str, pd.DataFrame]:
    """Carrega os CSVs da B3 já sincronizados em validacao/b3/, só com o trecho de preços confiável.

    Quando houve recorte, a explicação fica em `df.attrs["aviso"]`.
    """
    b3_dir = pasta_b3 or (Path(__file__).resolve().parent.parent / "validacao" / "b3")
    if not b3_dir.exists():
        return {}
    out: dict[str, pd.DataFrame] = {}
    for csv_file in sorted(b3_dir.glob("*-1d.csv")):
        tk = csv_file.stem.replace("-1d", "").upper()
        try:
            df, aviso = recortar_historico_confiavel(carregar_csv_tradingview(csv_file))
            if len(df) >= 30:
                df.attrs["aviso"] = aviso
                out[tk] = df
        except Exception:
            continue
    return out


def validar_carteira_b3_cdi(
    series_b3: dict[str, pd.DataFrame],
    selic_df: pd.DataFrame,
    fee_b3: float = 0.0008,
) -> dict:
    """Valida carteiras multi-classe brasileiras reais (CDI + ETFs B3: IVVB11, B5P211, GOLD11, BOVA11).

    Exige dados reais fornecidos em `series_b3` (zero dados sintéticos/inventados).
    """
    if not series_b3:
        return {"disponivel": False, "mensagem": "Nenhum CSV real da B3 encontrado em validacao/b3/. Rode 'python cli.py b3-sync'."}

    base = selic_df[["data", "selic_dia"]].copy()
    ativos = sorted(series_b3.keys())
    for tk in ativos:
        d = series_b3[tk].copy()
        d["data"] = pd.to_datetime(d["timestamp"], utc=True).dt.strftime("%Y-%m-%d")
        d = d.drop_duplicates("data", keep="last")[["data", "close"]].rename(columns={"close": tk})
        base = base.merge(d, on="data", how="inner")

    base = base.sort_values("data").reset_index(drop=True)
    if len(base) < 60:
        return {"disponivel": False, "mensagem": f"Sobreposição curta demais ({len(base)} pregões) para validar carteiras B3."}

    n = len(base)
    r_cdi = base["selic_dia"].to_numpy(dtype=float)[1:]
    prices = {tk: base[tk].to_numpy(dtype=float) for tk in ativos}
    rets = {tk: prices[tk][1:] / prices[tk][:-1] - 1.0 for tk in ativos}

    def eval_portfolio(nome: str, desc: str, w_cdi: np.ndarray, w_assets: dict[str, np.ndarray]) -> dict:
        eq = np.ones(n, dtype=float)
        cdi_eq = np.ones(n, dtype=float)
        prev_a = {tk: 0.0 for tk in ativos}
        cost_sum = 0.0
        for i in range(1, n):
            r_bar = w_cdi[i - 1] * r_cdi[i - 1]
            c_bar = 0.0
            for tk in ativos:
                wt = float(w_assets[tk][i - 1])
                r_bar += wt * rets[tk][i - 1]
                c_bar += abs(wt - prev_a[tk]) * fee_b3
                prev_a[tk] = wt
            cost_sum += c_bar
            eq[i] = eq[i - 1] * max(1.0 + r_bar - c_bar, 1e-6)
            cdi_eq[i] = cdi_eq[i - 1] * (1.0 + r_cdi[i - 1])
        ret_pct = (eq[-1] - 1.0) * 100.0
        cdi_pct = (cdi_eq[-1] - 1.0) * 100.0
        pk = np.maximum.accumulate(eq)
        dd_pct = float(np.min((eq - pk) / pk)) * 100.0
        return {
            "nome": nome,
            "descricao": desc,
            "retorno_bruto_pct": round(ret_pct, 2),
            "cdi_periodo_pct": round(cdi_pct, 2),
            "excesso_vs_cdi_pp": round(ret_pct - cdi_pct, 2),
            "pct_do_cdi": round((ret_pct / cdi_pct * 100.0) if cdi_pct > 1e-6 else 0.0, 1),
            "max_drawdown_pct": round(dd_pct, 2),
            "custos_pct": round(cost_sum * 100.0, 2),
        }

    # 1. Selic 100%
    p_selic = eval_portfolio("selic_100_b3", "100% Selic/CDI nos mesmos pregões.", np.ones(n), {tk: np.zeros(n) for tk in ativos})

    # 2. Alocação Estrutural B3 (50% CDI + 50% dividido igualmente entre ETFs sincronizados, rebalanceio mensal)
    w_eq = 0.50 / len(ativos)
    p_est = eval_portfolio(
        "estrutural_50_cdi_50_b3",
        f"50% CDI + 50% dividido entre {', '.join(ativos)}.",
        np.full(n, 0.50),
        {tk: np.full(n, w_eq) for tk in ativos},
    )

    # 3. Dual Momentum Multi-Classe B3 (Hurdle CDI 60 pregões): aloca até 50% no ETF vencedor que superar CDI + 1%
    w_cdi_dm = np.ones(n)
    w_dm = {tk: np.zeros(n) for tk in ativos}
    lb = 60
    cur_win = None
    for i in range(n):
        if i >= lb and (i == lb or i % 21 == 0):
            cdi_lb = float(np.prod(1.0 + base["selic_dia"].to_numpy(dtype=float)[i - lb + 1 : i + 1]) - 1.0)
            best_tk, best_r = None, -1e9
            for tk in ativos:
                r_tk = float(prices[tk][i] / prices[tk][i - lb] - 1.0)
                if r_tk > best_r:
                    best_r, best_tk = r_tk, tk
            cur_win = best_tk if (best_tk is not None and best_r > cdi_lb + 0.01) else None
        if cur_win is not None:
            w_cdi_dm[i] = 0.50
            w_dm[cur_win][i] = 0.50
    p_dm = eval_portfolio(
        "dual_momentum_b3_cdi",
        "50% piso CDI + 50% no ETF B3 líder que bater o CDI em 60 pregões.",
        w_cdi_dm,
        w_dm,
    )

    return {
        "disponivel": True,
        "inicio": str(base["data"].iloc[0]),
        "fim": str(base["data"].iloc[-1]),
        "pregoes": n,
        "ativos_b3": ativos,
        "carteiras": [p_selic, p_est, p_dm],
    }
