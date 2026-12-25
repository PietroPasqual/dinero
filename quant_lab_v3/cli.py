"""CLI do Quant Lab v3 (backtest, 4-gates, batch, dashboard, registry, perfil Spot BRL e modo iniciante).

Primeira vez? Rode:  python cli.py comecar
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
import urllib.error
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from quant_lab.b3 import baixar_historico_fechado, calcular_market_breadth, carregar_etfs_b3_salvos, listar_catalogo_b3, recortar_historico_confiavel, sincronizar_etfs_b3, validar_carteira_b3_cdi
from quant_lab.brasil import sincronizar_dados_diarios_br, validar_estrategias_brasil
from quant_lab.expectativas import baixar_focus, mais_recente
from quant_lab.inflacao import buscar_ipca, mais_novo
from quant_lab.poupanca import baixar_tr, mais_nova
from quant_lab.view_export import _reaproveitar_ativos_anteriores, build_dinero_view_html, selic_oficial_das_barras
from quant_lab.vol_forecast import build_morning_brief, run_vol_forecast_validation
from quant_lab.cambio import comparar_periodo_documentado
from quant_lab.dashboard import build_dashboard
from quant_lab.data_loader import audit_market_quality, fetch_binance_klines, fetch_binance_registry, generate_demo_data
from quant_lab.engine import CDI_ANUAL_PADRAO_PCT, BacktestConfig, df_to_ohlc, run_backtest_from_positions
from quant_lab.explain import explain_backtest, explain_gates, explain_journal, glossario
from quant_lab.gates import exigir_mercado_em_reais, run_four_gates
from quant_lab.journal import load_experiments, log_experiment, min_wf_perms_for_next_test
from quant_lab.pine_export import render_pine_script, save_pine_script
from quant_lab.risk_wall import TradeProposal, evaluate_proposal
from quant_lab.strategies import STRATEGIES, _atr, get_strategy


# Mesmos pisos do servidor MCP: em dados reais, poucas permutações deixam o p-value fácil de passar por sorte.
MIN_IS_PERMS_REAL = 1000
MIN_WF_PERMS_REAL = 150


def _print_explicacao(exp: dict) -> None:
    print(f"\n{exp['semaforo']}  {exp['resumo']}")
    for linha in exp.get("explicacao", []):
        print(f"   • {linha}")
    for g in exp.get("gates", []):
        marca = "✅" if g["passou"] else "❌"
        print(f"   {marca} Gate {g['gate']} — {g['pergunta']}\n      {g['explicacao']}")
    for aviso in exp.get("atencao", []):
        print(f"   ⚠️  {aviso}")
    if exp.get("proximo_passo"):
        print(f"   ➡️  {exp['proximo_passo']}")


def _print_data_audit(symbol_label: str, interval: str, currency: str, qa: dict) -> None:
    moeda = "R$" if currency == "BRL" else "US$"
    status = "✅ Liquidez & Série OK" if qa["liquidity_ok"] else "⚠️ Atenção na Qualidade/Liquidez"
    print(
        f"📊 Auditoria de Dados [{symbol_label} · {interval}]: {status} | "
        f"{qa['total_bars']} barras | gaps={qa['gap_count']} | vol P10={moeda} {qa['p10_quote_vol']:,.0f}/barra | "
        f"spread est.={qa['est_spread_pct']:.3f}% | slippage rec.={qa['recommended_slippage_rate']*100:.3f}%"
    )
    for w in qa.get("warnings", []):
        print(f"   ⚠️  {w}")


def _comecar() -> None:
    print("""
Bem-vindo ao Quant Lab. Em uma frase: ele testa regras de compra e venda no passado e
diz, com testes estatísticos, se o resultado é real ou foi sorte. Ele NUNCA envia ordens.

Vamos fazer um teste de mentira, offline, para você ver como funciona.
""")
    df = generate_demo_data(n_bars=1600)
    ohlc = df_to_ohlc(df)
    spec = get_strategy("donchian_long_only_spot")
    cfg = BacktestConfig.for_market(market="spot_brl")
    metrics = run_backtest_from_positions(ohlc["close"], spec.signal_fn(ohlc, **spec.default_params), cfg)
    print(f"Estratégia: {spec.name} — {spec.description}")
    print("Dados: preços inventados (aleatórios), só para demonstração.")
    _print_explicacao(explain_backtest(metrics.to_dict(), cfg.initial_capital))
    print("""
Próximos passos, em ordem (cada um explica o resultado em português):
  1. python cli.py list                       → ver as estratégias disponíveis
  2. python cli.py data-audit --symbol BTCBRL → auditar liquidez em R$, spread e buracos nos candles
  3. python cli.py gates --symbol BTCBRL --days 730
                                              → os 4 testes com preços reais do Bitcoin em Reais
  4. python cli.py plano --symbol BTCBRL --capital 10000
                                              → dimensionamento na Muralha de Risco v2 + Pine Script v6 (TradingView)
  5. python cli.py dashboard                  → abre um painel visual em experiments/dashboard.html
  6. python cli.py resumo                     → o que já foi testado e se algo foi aprovado
  7. python cli.py glossario drawdown         → explica qualquer termo (ou só 'glossario' para todos)
""")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Quant Lab v3 — Backtest determinístico, 4 Gates OHLC, Auditoria Spot BRL, Muralha de Risco v2 e Pine v6"
    )
    parser.add_argument(
        "command",
        choices=[
            "comecar",
            "b3",
            "atualizar-dados",
            "b3-sync",
            "brasil",
            "grafico",
            "tutorial",
            "vol-forecast",
            "briefing",
            "cambio",
            "list",
            "registry",
            "data-audit",
            "plano",
            "backtest",
            "gates",
            "batch",
            "dashboard",
            "resumo",
            "glossario",
        ],
        help="Comando a executar (primeira vez: comecar)",
    )
    parser.add_argument("termo", nargs="?", default="", help="Termo para o comando glossario (ex.: drawdown)")
    parser.add_argument("--detalhes", action="store_true", help="Mostra também o JSON técnico completo")
    parser.add_argument("--custo-cambio-pct", type=float, default=0.0,
                        help="Custo percentual em cada conversão no estudo histórico 'cambio' (ex.: 1 para 1%%)")
    parser.add_argument("--cdi-anual", type=float, default=None,
                        help="Taxa anual do CDI/Selic para remunerar o caixa ocioso (ex.: 14.1). O Gate 3 em BRL sempre exige vencer o CDI")
    parser.add_argument("--sem-isencao-35k", action="store_true",
                        help="Desativa isenção mensal de R$ 35 mil para cripto no estudo 'brasil' (aplica 15%% IR)")
    parser.add_argument("--strategy", default="donchian_long_only_spot", help="Nome da estratégia")
    parser.add_argument("--symbol", default=None, help="Par na Binance (ex: BTCBRL em spot_brl, BTCUSDT em futures)")
    parser.add_argument("--interval", default="4h", choices=["15m", "1h", "4h", "1d"])
    parser.add_argument("--days", type=int, default=365, help="Dias de histórico")
    parser.add_argument("--capital", type=float, default=1000.0, help="Capital inicial / patrimônio (R$ em spot_brl)")
    parser.add_argument("--leverage", type=float, default=1.0, help="Alavancagem (ignorada em spot/spot_brl)")
    parser.add_argument(
        "--funding-8h",
        type=float,
        default=None,
        help="Funding médio a cada 8h (padrão: 0.0 em spot/spot_brl, 0.0001 em futures)",
    )
    parser.add_argument("--is-perms", type=int, default=200, help="Permutações no Gate 2")
    parser.add_argument("--wf-perms", type=int, default=100, help="Permutações no Gate 4")
    parser.add_argument("--testes-planejados", type=int, default=1,
                        help="Tamanho do lote declarado antes de rodar: todos os testes usam a régua 0,05/N desde o primeiro")
    parser.add_argument(
        "--embargo-bars",
        type=int,
        default=6,
        help="Embargo purgado (barras descartadas entre treino e teste no Walk-Forward; padrão: 6)",
    )
    parser.add_argument(
        "--adaptive-slippage",
        action="store_true",
        help="Eleva automaticamente o slippage quando o spread efetivo estimado do par for maior que o padrão",
    )
    parser.add_argument(
        "--market",
        default="spot_brl",
        choices=["brasil_cdi", "b3_avista", "spot_brl", "spot", "futures"],
        help="Mercado: brasil_cdi (paradigma BR com caixa CDI/Selic), spot_brl (caixa 0%%), spot (USDT) ou futures",
    )
    parser.add_argument("--entry-brl", type=float, default=None, help="Preço de entrada em R$ para o comando 'plano'")
    parser.add_argument("--stop-brl", type=float, default=None, help="Preço de stop em R$ para o comando 'plano'")
    parser.add_argument("--target-brl", type=float, default=None, help="Preço de alvo final em R$ para o comando 'plano'")
    parser.add_argument("--exposure-brl", type=float, default=0.0, help="Exposição já aberta em R$ para 'plano'")
    parser.add_argument("--open-positions", type=int, default=0, help="Posições abertas atuais para 'plano'")
    parser.add_argument("--pnl-today-brl", type=float, default=0.0, help="Resultado realizado no dia em R$ para 'plano'")
    parser.add_argument("--pine-out", type=str, default="experiments/latest_plan.pine", help="Arquivo de saída Pine v6")
    parser.add_argument("--out", type=str, default="experiments/dinero_view.html", help="Arquivo HTML de saída para o comando 'grafico'")
    parser.add_argument("--summary-md", type=str, default=None, help=" Caminho opcional para salvar resumo Markdown mobile")
    parser.add_argument("--demo", action="store_true", help="Usa série sintética offline")
    parser.add_argument("--demo-trend", action="store_true", help="Injeta tendência sintética no modo --demo")
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days precisa ser pelo menos 1.")
    if args.capital <= 0:
        parser.error("--capital precisa ser maior que zero.")
    if not 0 < args.leverage <= 125:
        parser.error("--leverage precisa estar entre 0 (exclusivo) e 125.")
    if args.is_perms < 1 or args.wf_perms < 1:
        parser.error("--is-perms e --wf-perms precisam ser pelo menos 1.")
    if args.testes_planejados < 1:
        parser.error("--testes-planejados precisa ser pelo menos 1.")
    if args.cdi_anual is not None and not math.isfinite(args.cdi_anual):
        parser.error("--cdi-anual precisa ser um número.")
    if args.embargo_bars < 0:
        parser.error("--embargo-bars precisa ser >= 0.")

    # Journal, dashboard e cache sempre na pasta do projeto: rodar de outra pasta zeraria o histórico.
    os.chdir(Path(__file__).resolve().parent)

    try:
        _executar(args)
    except urllib.error.HTTPError as exc:
        dica = " Confira o nome do par (--symbol) e o --market." if exc.code == 400 else ""
        sys.exit(f"Erro: a Binance recusou o pedido (HTTP {exc.code}).{dica}")
    except urllib.error.URLError as exc:
        sys.exit(f"Erro: não consegui acessar a Binance ({exc.reason}). Confira a internet.")
    except (ValueError, RuntimeError) as exc:
        sys.exit(f"Erro: {exc}")


def _executar_plano(args: argparse.Namespace, df, symbol: str) -> None:
    ohlc = df_to_ohlc(df)
    last_close = float(ohlc["close"][-1])
    atr_series = _atr(ohlc["high"], ohlc["low"], ohlc["close"], 14)
    atr14 = float(atr_series[-1])

    entry_brl = float(args.entry_brl) if args.entry_brl is not None else round(last_close, 4)
    stop_brl = float(args.stop_brl) if args.stop_brl is not None else round(max(entry_brl - 1.5 * atr14, entry_brl * 0.90), 4)
    target_brl = float(args.target_brl) if args.target_brl is not None else round(entry_brl + 3.0 * atr14, 4)

    proposal = TradeProposal(
        symbol=symbol,
        side="buy",
        entry_brl=entry_brl,
        stop_brl=stop_brl,
        target_brl=target_brl,
        last_close_brl=last_close,
        atr14_brl=atr14,
    )
    decision = evaluate_proposal(
        proposal=proposal,
        equity_brl=args.capital,
        current_exposure_brl=args.exposure_brl,
        open_positions=args.open_positions,
        pnl_today_brl=args.pnl_today_brl,
        kill_switch_dir=Path("."),
    )
    pine_path = save_pine_script(proposal, decision, Path(args.pine_out), strategy_name=args.strategy)
    pine_code = render_pine_script(proposal, decision, strategy_name=args.strategy)

    icon = "🟢" if decision.verdict == "GO" else ("🟡" if decision.verdict == "GO SMALLER" else "🔴")
    print(f"\n=== MURALHA DE RISCO v2 | {symbol} ({args.interval}) ===")
    print(f"{icon}  Veredito: {decision.verdict} (Aprovado={decision.approved})")
    print(f"   • Último fechamento: R$ {last_close:,.4f} | ATR(14): R$ {atr14:,.4f}")
    print(f"   • Entrada: R$ {entry_brl:,.4f} | Stop: R$ {stop_brl:,.4f} | Alvo 1 (1R): R$ {decision.target_1_brl:,.4f} | Alvo 2: R$ {target_brl:,.4f}")
    print(f"   • Tamanho aprovado: R$ {decision.notional_brl:,.2f} ({decision.qty:.8f} unid. · R:R={decision.reward_risk:.2f}x)")
    print(f"   • Risco no Stop: R$ {decision.max_loss_brl:,.2f} | Estresse de Gap (2x ATR): R$ {decision.stress_loss_brl:,.2f}")
    for r in decision.reasons:
        print(f"   • {r}")
    print(f"\n📌 Indicador Pine Script v6 salvo em: {pine_path}")

    if args.summary_md:
        md = [
            f"## Muralha de Risco v2 · `{symbol}` (`{args.interval}`)",
            f"- **Veredito:** {icon} **{decision.verdict}** (`R:R = {decision.reward_risk:.2f}x`)",
            f"- **Último Fechamento / ATR(14):** `R$ {last_close:,.4f}` / `R$ {atr14:,.4f}`",
            f"- **Níveis:** Entrada `R$ {entry_brl:,.4f}` · Stop `R$ {stop_brl:,.4f}` · Alvo 1 `R$ {decision.target_1_brl:,.4f}` · Alvo Final `R$ {target_brl:,.4f}`",
            f"- **Tamanho Aprovado:** `R$ {decision.notional_brl:,.2f}` (`{decision.qty:.8f}` unid.)",
            f"- **Perda Máx. Stop / Estresse 2x ATR:** `R$ {decision.max_loss_brl:,.2f}` / `R$ {decision.stress_loss_brl:,.2f}`",
            "- **Motivos:** " + "; ".join(decision.reasons),
            "",
            "### Pine Script v6 (copie e cole no TradingView)",
            "```pine",
            pine_code.strip(),
            "```",
        ]
        Path(args.summary_md).write_text("\n".join(md) + "\n", encoding="utf-8")


def _impressao_digital(df: pd.DataFrame, selic: np.ndarray | None) -> str:
    """SHA-256 dos preços e da Selic usados: rodadas com a mesma impressão usaram exatamente os mesmos dados."""
    h = hashlib.sha256("|".join(str(t)[:19] for t in df["timestamp"]).encode())
    h.update(df[["open", "high", "low", "close"]].to_numpy(dtype=float).tobytes())
    if selic is not None:
        h.update(selic.tobytes())
    return h.hexdigest()


def _executar(args: argparse.Namespace) -> None:
    is_spot = args.market in ("brasil_cdi", "b3_avista", "spot", "spot_brl")
    api_market = "spot" if is_spot else "futures"
    default_quote = "BRL" if args.market in ("brasil_cdi", "b3_avista", "spot_brl") else "USDT"
    symbol = (args.symbol or f"BTC{default_quote}").upper()
    if args.command in ("gates", "batch", "backtest") and not args.demo:
        exigir_mercado_em_reais(symbol, args.market)

    if args.command == "vol-forecast":
        res = run_vol_forecast_validation()
        print("\n=== ESTÁGIO 2: PREVISÃO DE VOLATILIDADE (BTC/BRL 4H INTRADAY RV) ===")
        for r in res["stage2_btc4h_intraday_rv"]["modelos"]:
            ok = "✅" if r["passou_stage2"] else "·"
            print(
                f"   {ok} {r['modelo']:18s} | MAE={r['mae']:.6f} | vs Hoje: {r['reducao_erro_vs_hoje_pct']:+6.2f}% "
                f"| vs SMA7: {r['reducao_erro_vs_sma7_pct']:+6.2f}%"
            )
        print("\n=== ESTÁGIO 3: VOL-FORECAST SIZING SOBRE CDI vs. TAMANHO FIXO ===")
        s3 = res["stage3_sizing_sobre_cdi"]
        for k in ("fixo_50_acima_ema100", "vol_forecast_har_rv_cdi", "vol_forecast_ewma_cdi"):
            m = s3[k]
            print(
                f"   • {k:24s} | Ret {m['total_return_pct']:+6.2f}% | Exc.CDI {m['excess_return_vs_cdi_pct']:+6.2f}pp "
                f"| DD {m['max_drawdown_pct']:6.2f}% | Taxas {m['total_fees_pct']:.2f}%"
            )
        if args.detalhes:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        return

    if args.command == "briefing":
        b = build_morning_brief(capital_brl=args.capital)
        print(f"\n=== {b['rotulo']} · {b['data_referencia']} ===")
        print(f"Capital ref.: R$ {b['capital_referencia_brl']:,.2f} | Selic anual equiv.: {b['selic_anual_equiv_pct']:.2f}% | PTAX: R$ {b['ptax_venda_brl']:.4f}")
        md_lines = [
            f"## {b['rotulo']} ({b['data_referencia']})",
            f"- **Selic equiv.:** `{b['selic_anual_equiv_pct']:.2f}% a.a.` · **PTAX:** `R$ {b['ptax_venda_brl']:.4f}` · **Capital ref.:** `R$ {b['capital_referencia_brl']:,.2f}`",
            "",
            "| Ativo | Fechamento | Tendência | Vol Prev. (HAR-RV) | Regime | Sugestão Risco / CDI | Stop / Alvo 2R | 4 Gates |",
            "|---|---:|---|---:|---|---|---|---|",
        ]
        for a in b["ativos"]:
            print(
                f"   • {a['ativo']:7s} | R$ {a['ultimo_fechamento_brl']:,.4f} | {a['tendencia']} | "
                f"Vol HAR: {a['vol_prevista_har_anual_pct']:.1f}% ({a['regime_vol']}, P{a['percentil_vol_1a']:.0f}) | "
                f"Risco {a['alocacao_sugerida_risco_pct']:.1f}% / CDI {a['alocacao_sugerida_cdi_pct']:.1f}% | "
                f"4 Gates: {a['status_4_gates']}"
            )
            md_lines.append(
                f"| `{a['ativo']}` | `R$ {a['ultimo_fechamento_brl']:,.4f}` | {a['tendencia']} | "
                f"`{a['vol_prevista_har_anual_pct']:.1f}%` (P{a['percentil_vol_1a']:.0f}) | {a['regime_vol']} | "
                f"`{a['alocacao_sugerida_risco_pct']:.1f}%` / `{a['alocacao_sugerida_cdi_pct']:.1f}%` | "
                f"`{a['muralha_stop_brl']}` / `{a['muralha_alvo2r_brl']}` | {a['status_4_gates']} |"
            )
        if args.summary_md:
            Path(args.summary_md).write_text("\n".join(md_lines) + "\n", encoding="utf-8")
        if args.detalhes:
            print(json.dumps(b, indent=2, ensure_ascii=False))
        return

    if args.command == "tutorial":
        print("""
=== MINI TUTORIAL DO DINERO (v4-BR · PARADIGMA BRASILEIRO) ===

1) Por que o Dinero mudou?
   Em vez de deixar dinheiro parado a 0% esperando um sinal binário (0 ou 1), o Dinero v4-BR
   remunera o caixa ocioso pela Selic/CDI real (--market brasil_cdi ou b3_avista) e exige que
   toda estratégia supere o CDI nos 4 Gates estatísticos.

2) Comandos essenciais (rode nesta ordem):
   • python cli.py brasil
     → Valida as 6 carteiras multi-ativo (CDI + Dólar + BTC) e compara Caixa 0% vs. Caixa Selic.
   • python cli.py b3
     → Lista ações líquidas e ETFs da B3 (LFTS11, B5P211, IVVB11, GOLD11, VALE3, PETR3, BBAS3).
   • python cli.py grafico
     → Gera o terminal visual Dinero View em experiments/dinero_view.html (abra no navegador).
   • python cli.py backtest --demo --market brasil_cdi --strategy vol_target_cdi_br --interval 1d
     → Testa alocação fracionária por alvo de volatilidade sobre a base CDI.
   • python cli.py gates --market brasil_cdi --symbol BTCBRL --strategy core_satelite_br --interval 1d --days 1825
     → Roda os 4 Gates completos com hurdle de CDI.
""")
        return

    if args.command == "grafico":
        out = build_dinero_view_html(Path(args.out))
        print(f"Terminal gráfico Dinero View gerado em: {out}")
        print("Abra o arquivo no navegador e clique em 'Tutorial' no topo para o passo a passo.")
        return

    if args.command == "atualizar-dados":
        print("\n=== ATUALIZANDO DADOS DIÁRIOS (BINANCE SPOT + BCB SELIC/PTAX + ETFs B3) ===")
        st = sincronizar_dados_diarios_br(days=args.days)
        for k, v in st.items():
            print(f"   • {k:16s}: {v}")
        if not st.get("BASE_BR", "").startswith("OK"):
            raise SystemExit("Atualização recusada. A base anterior foi preservada.")
        target = Path(args.out)
        previous = None
        if target.is_file():
            match = re.search(r"(?m)^const EMBEDDED_DATA = (\{[^\n]+\});$", target.read_text(encoding="utf-8"))
            if match:
                previous = json.loads(match.group(1))
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            candidate = build_dinero_view_html(Path(tmp) / "view.html")
            html = candidate.read_text(encoding="utf-8")
            match = re.search(r"(?m)^const EMBEDDED_DATA = (\{[^\n]+\});$", html)
            current = json.loads(match.group(1))
            if previous and current["dates"][-1] < previous["dates"][-1]:
                raise SystemExit("Atualização recusada: dados recebidos anteriores aos dados publicados.")
            from datetime import datetime
            from zoneinfo import ZoneInfo
            today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
            try:
                focus = baixar_focus(today)
                print(f"   • {'FOCUS':16s}: OK ({focus['data']})")
            except Exception as exc:  # sem a pesquisa nova, o painel segue com a última que tem
                focus = None
                print(f"   • {'FOCUS':16s}: mantida a última pesquisa ({exc})")
            current["focus"] = mais_recente(current["focus"], (previous or {}).get("focus"), focus)
            current["ipca"] = mais_novo(current["ipca"], (previous or {}).get("ipca"), None)
            try:
                ipca, fonte, falhas = buscar_ipca(current["ipca"])
                print(f"   • {'IPCA':16s}: OK ({ipca['ate']}, {fonte})")
                for falha in falhas:
                    print(f"     sem resposta útil de {falha}")
            except Exception as exc:  # sem IBGE nem Banco Central, o painel segue com a última série que tem
                ipca = None
                print(f"   • {'IPCA':16s}: mantida a última série ({exc})")
                print(f"::warning::IPCA não atualizado: nem o IBGE nem o Banco Central responderam ({exc}).")  # aparece no resumo do GitHub
            current["ipca"] = mais_novo(current["ipca"], None, ipca)
            try:
                tr = baixar_tr(today)
                print(f"   • {'TR':16s}: OK ({tr['mes']}: {tr['valor']}%, média de 12 meses {tr['media12']}%)")
            except Exception as exc:  # sem o Banco Central, o painel segue com a última TR que tem
                tr = None
                print(f"   • {'TR':16s}: mantida a última ({exc})")
                print(f"::warning::TR da poupança não atualizada ({exc}).")
            current["tr"] = mais_nova(current["tr"], (previous or {}).get("tr"), tr)
            if previous and not Path("experiments/journal.jsonl").exists():
                current["gatesByKey"] = previous.get("gatesByKey", current["gatesByKey"])
            if previous:
                _reaproveitar_ativos_anteriores(current, previous, today.isoformat())
            html = html[:match.start(1)] + json.dumps(current, separators=(",", ":")) + html[match.end(1):]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(html, encoding="utf-8")
        print(f"\nDinero View regenerado em: {target}")
        return

    if args.command == "b3-sync":
        from quant_lab.brasil import carregar_base_brasil_congelada
        print("\n=== SINCRONIZANDO ETFs DA B3 (IVVB11, B5P211, GOLD11, BOVA11) ===")
        st = sincronizar_etfs_b3(days=args.days)
        for tk, msg in st.items():
            print(f"   • {tk}: {msg}")
        etfs = carregar_etfs_b3_salvos()
        if etfs:
            res_b3 = validar_carteira_b3_cdi(etfs, carregar_base_brasil_congelada())
            if res_b3.get("disponivel"):
                print(f"\nValidação Multi-Classe B3 + CDI ({res_b3['inicio']} a {res_b3['fim']} · {res_b3['pregoes']} pregões):")
                for c in res_b3["carteiras"]:
                    print(f"   • {c['nome']:24s} | Bruto {c['retorno_bruto_pct']:+6.2f}% | Exc.CDI {c['excesso_vs_cdi_pp']:+6.2f}pp | DD {c['max_drawdown_pct']:6.2f}%")
        out = build_dinero_view_html(Path(args.out))
        print(f"\nDinero View atualizado com os ativos sincronizados em: {out}")
        return

    if args.command == "b3":
        cat = listar_catalogo_b3()
        print("\n=== CATÁLOGO B3 & ETFs BRASILEIROS (REFERÊNCIA TRADINGVIEW BRASIL) ===")
        for item in cat:
            ir_txt = "Isento <= R$ 20k/mês (swing)" if item["isencao_20k"] else "IR 15% s/ ganho"
            print(f"   • {item['ticker']:7s} | {item['classe']:10s} | {item['nome']:32s} | {item['setor_ou_indice']:18s} | {ir_txt}")
        print("\nPara baixar histórico diário da B3 (ex.: VALE3) e rodar backtest:")
        print("   python cli.py backtest --market b3_avista --symbol VALE3 --strategy vol_target_cdi_br --interval 1d")
        return

    if args.command == "brasil":
        res = validar_estrategias_brasil(isencao_cripto_35k=not args.sem_isencao_35k)
        per = res["periodo"]
        ref = res["referencias_mercado"]
        print(f"\n=== VALIDAÇÃO DO PARADIGMA BRASILEIRO ({per['inicio']} a {per['fim']} · {per['dias_corridos']} dias) ===")
        print(
            f"Referências reais: Selic bruta {ref['selic_bruta_pct']:+.2f}% "
            f"(líq. IR {res['premissas']['aliquota_ir_renda_fixa_pct']:.1f}%: {ref['selic_liquida_ir_pct']:+.2f}%) | "
            f"USDT/BRL {ref['usdt_brl_bh_pct']:+.2f}% | BTC/BRL {ref['btc_brl_bh_pct']:+.2f}%\n"
        )
        print("1) Carteiras Multi-Ativo Brasileiras (CDI + Dólar/USDT + BTC/BRL):")
        for c in res["carteiras_multi_ativo"]:
            print(
                f"   • {c['nome']:28s} | Bruto {c['retorno_bruto_pct']:+6.2f}% | Líq.IR {c['retorno_liquido_ir_pct']:+6.2f}% "
                f"| {c['pct_do_cdi_bruto']:5.1f}% CDI | DD {c['max_drawdown_pct']:6.2f}% "
                f"| Pesos {c['peso_medio_cdi_pct']:.0f}/{c['peso_medio_dolar_pct']:.0f}/{c['peso_medio_btc_pct']:.0f} "
                f"| {c['veredito']}"
            )
        print("\n2) Impacto do Paradigma CDI em Estratégias Individuais (Caixa 0% antigo -> Caixa Selic real):")
        for e in res["estrategias_individuais"]:
            tag = "BR" if e["paradigma"] == "brasil_cdi" else "GLOBAL"
            print(
                f"   • [{tag:6s}] {e['ativo']:7s} · {e['estrategia']:26s} | "
                f"Caixa 0%: {e['retorno_caixa_zero_pct']:+6.2f}% -> CDI: {e['retorno_com_cdi_pct']:+6.2f}% "
                f"(Exc.CDI {e['excesso_vs_cdi_pp']:+6.2f}pp | DD {e['max_drawdown_com_cdi_pct']:6.2f}%)"
            )
        if args.detalhes:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        return

    if args.command == "cambio":
        r = comparar_periodo_documentado(args.custo_cambio_pct)
        print(f"Comparação histórica em BRL · {r['inicio']} a {r['fim']}")
        print(f"Custo em cada conversão: {args.custo_cambio_pct:.2f}%. Resultados antes de impostos.")
        print(f"Dólar sem juros: {r['dolar_em_brl_pct']:+.2f}% em reais.")
        print(f"T-bills de 13 semanas: {r['titulos_em_usd_pct']:+.2f}% em dólar, "
              f"{r['titulos_em_brl_pct']:+.2f}% em reais.")
        print(f"Selic efetiva acumulada (referência bruta): {r['selic_acumulada_pct']:+.2f}%.")
        print(f"PTAX final para os títulos empatarem com a Selic: R$ {r['ptax_para_empatar_selic']:.4f}. "
              f"PTAX observada: R$ {r['ptax_final']:.4f}.")
        if args.detalhes:
            print(json.dumps(r, indent=2, ensure_ascii=False))
        return

    if args.command == "comecar":
        _comecar()
        return

    if args.command == "glossario":
        for termo, texto in glossario(args.termo).items():
            print(f"\n{termo.replace('_', ' ').upper()}\n  {texto}")
        return

    if args.command == "resumo":
        r = explain_journal(load_experiments())
        print(f"\n{r['semaforo']}  {r['resumo']}")
        for a in r["por_ativo"]:
            alvo = f"{a['proximo_teste_precisa_p_menor_que']:.4f}".replace(".", ",")
            print(f"   • {a['ativo']}: {a['testes_feitos']} testes; o próximo precisa de p < {alvo}")
        print(f"   ℹ️  {r['lembrete']}")
        return

    if args.command == "list":
        for spec in STRATEGIES.values():
            tag = "BR-CDI" if spec.paradigm == "brasil_cdi" else ("SPOT-OK" if spec.spot_compatible else "FUTURES")
            print(f"- {spec.name} [{spec.family} | {tag}]: {spec.description} (padrão: {spec.default_params})")
        return

    if args.command == "registry":
        symbols = fetch_binance_registry(market=api_market, quote_asset=default_quote)
        print(f"{len(symbols)} pares {default_quote} ({api_market}) ativos salvos em data_cache/. Exemplos: {symbols[:15]}")
        return

    if args.command == "dashboard":
        path = build_dashboard()
        print(f"Dashboard atualizado em: {path}")
        return

    if args.command in ("gates", "backtest"):
        spec = get_strategy(args.strategy, market=args.market)

    selic_real = None  # rendimento do caixa; sem série real, vale a taxa anual do mercado
    # Exigência do Gate 3 em cripto: só pode subir o piso de CDI_ANUAL_PADRAO_PCT. Não vira caixa nos gates,
    # porque uma Selic abaixo do piso facilitaria os Gates 1, 2 e 4.
    cdi_oficial = None
    if args.demo:
        df = generate_demo_data(n_bars=1600, interval=args.interval, regime_trend=args.demo_trend)
        source_label = "DEMO-TREND" if args.demo_trend else "DEMO-NOISE"
    else:
        if args.market == "b3_avista":
            b3_sym = (args.symbol or "BOVA11").upper()
            args.interval = "1d"  # a fonte da B3 só tem candles diários
            df, aviso_b3 = recortar_historico_confiavel(baixar_historico_fechado(b3_sym, args.days))
            if aviso_b3:
                print(f"⚠️  {aviso_b3}")
            selic_real = selic_oficial_das_barras(df)
            source_label = f"{b3_sym}-B3"
        else:
            df = fetch_binance_klines(symbol=symbol, interval=args.interval, days=args.days, market=api_market)
            source_label = symbol if not is_spot else f"{symbol}-SPOT"
            if args.market in ("brasil_cdi", "spot_brl") and args.command in ("gates", "batch"):
                cdi_oficial = selic_oficial_das_barras(df)
            elif args.market == "brasil_cdi" and args.command == "backtest" and args.cdi_anual is None:
                selic_real = selic_oficial_das_barras(df)

    if args.market == "b3_avista" and selic_real is not None and args.cdi_anual is not None:
        raise ValueError("em b3_avista com dados reais vale a Selic oficial de cada dia; tire --cdi-anual.")
    cfg = BacktestConfig.for_market(
        market=args.market,
        leverage=args.leverage,
        interval=args.interval,
        funding_rate_8h=args.funding_8h,
        initial_capital=args.capital,
        cash_yield_annual_pct=args.cdi_anual,
    )
    qa = audit_market_quality(df, interval=args.interval)

    if args.command == "data-audit":
        _print_data_audit(source_label, args.interval, cfg.currency, qa)
        if args.detalhes:
            print(json.dumps(qa, indent=2, ensure_ascii=False))
        if args.summary_md:
            md = [
                f"## Auditoria de Dados · `{source_label}` (`{args.interval}`)",
                f"- **Status:** {'✅ OK' if qa['liquidity_ok'] else '⚠️ Atenção'}",
                f"- **Barras fechadas:** `{qa['total_bars']}` · **Gaps:** `{qa['gap_count']}` (`~{qa['missing_bars_est']}` barras faltantes)",
                f"- **Volume Mediano / P10 por barra:** `{cfg.currency} {qa['median_quote_vol']:,.0f}` / `{cfg.currency} {qa['p10_quote_vol']:,.0f}`",
                f"- **Negócios medianos/barra:** `{qa['median_trades']:.0f}` · **Barras sem volume:** `{qa['zero_volume_bars']}`",
                f"- **Spread Efetivo Est. (Abdi-Ranaldo):** `{qa['est_spread_pct']:.3f}%` · **Slippage recomendado:** `{qa['recommended_slippage_rate']*100:.3f}%`",
            ]
            for w in qa.get("warnings", []):
                md.append(f"- ⚠️ {w}")
            Path(args.summary_md).write_text("\n".join(md) + "\n", encoding="utf-8")
        return

    if args.command == "plano":
        _print_data_audit(source_label, args.interval, cfg.currency, qa)
        _executar_plano(args, df, symbol)
        return

    _print_data_audit(source_label, args.interval, cfg.currency, qa)
    if args.adaptive_slippage and qa["recommended_slippage_rate"] > cfg.slippage_rate:
        print(
            f"   ⚙️  Slippage adaptativo ativado: elevando de {cfg.slippage_rate*100:.3f}% "
            f"para {qa['recommended_slippage_rate']*100:.3f}% com base no spread real do par."
        )
        cfg = replace(cfg, slippage_rate=qa["recommended_slippage_rate"])

    ohlc = df_to_ohlc(df)

    if args.command == "backtest":
        pos = spec.signal_fn(ohlc, **spec.default_params)
        metrics = run_backtest_from_positions(
            ohlc["close"], pos, cfg, high=ohlc["high"], low=ohlc["low"], cash_rate_per_bar=selic_real
        )
        print(f"\n=== {source_label} ({args.interval}, {cfg.currency}) | {spec.name} ===")
        exp_bt = explain_backtest(metrics.to_dict(), cfg.initial_capital)
        _print_explicacao(exp_bt)
        if args.detalhes:
            print(json.dumps(metrics.to_dict(), indent=2, ensure_ascii=False))
        if args.summary_md:
            m = metrics.to_dict()
            md = [
                f"## Backtest Rápido · `{source_label}` (`{args.interval}`) · `{spec.name}`",
                f"- **Semáforo:** {exp_bt['semaforo']} {exp_bt['resumo']}",
                f"- **Retorno Estratégia vs Buy & Hold:** `{m['total_return_pct']:+.2f}%` vs `{m['buy_and_hold_return_pct']:+.2f}%`",
                f"- **Max Drawdown vs B&H:** `{m['max_drawdown_pct']:.2f}%` vs `{m['buy_and_hold_max_dd_pct']:.2f}%`",
                f"- **Profit Factor:** `{m['profit_factor']:.3f}` · **Trades:** `{m['closed_trades']}` · **Taxas+Slippage:** `{m['total_fees_pct']:.2f}%`",
            ]
            Path(args.summary_md).write_text("\n".join(md) + "\n", encoding="utf-8")
        return

    is_perms, wf_perms = args.is_perms, args.wf_perms
    if not args.demo and (is_perms < MIN_IS_PERMS_REAL or wf_perms < MIN_WF_PERMS_REAL):
        is_perms, wf_perms = max(is_perms, MIN_IS_PERMS_REAL), max(wf_perms, MIN_WF_PERMS_REAL)
        print(f"Dados reais: usando {is_perms}/{wf_perms} permutações (mínimo para o teste ser confiável).")

    if args.command == "batch":
        targets = (
            [get_strategy(s.name, market=args.market) for s in STRATEGIES.values() if s.spot_compatible]
            if is_spot
            else list(STRATEGIES.values())
        )
    else:
        targets = [spec]

    md_rows: list[str] = [
        f"## Dinero Spot BRL — Validação 4 Gates · `{source_label}` (`{args.interval}`)",
        "",
        f"- **Dados:** `{qa['total_bars']}` barras fechadas · Gaps: `{qa['gap_count']}` · Vol P10: `{cfg.currency} {qa['p10_quote_vol']:,.0f}`/barra · Spread est.: `{qa['est_spread_pct']:.3f}%` · Slippage modelado: `{cfg.slippage_rate*100:.3f}%` · Embargo WF: `{args.embargo_bars}` barras",
        "",
        "| Estratégia | Gate 1 (PF / Platô) | Gate 2 (`p`) | Gate 3 OOS (PF · Ret vs B&H vs CDI · Trades) | Gate 4 (`p` vs Bonf.) | Veredito |",
        "|---|---|---|---|---|---|",
    ]

    for spec in targets:
        print(f"\n=== 4 GATES | {source_label} ({args.interval}, {cfg.currency}) | {spec.name} ===")
        spec_wf_perms = wf_perms
        if not args.demo:
            # Recalculado a cada estratégia: no batch, cada teste aperta a régua do próximo.
            spec_wf_perms = max(wf_perms, min_wf_perms_for_next_test(source_label, floor=MIN_WF_PERMS_REAL,
                                                               planejados=args.testes_planejados))
            if spec_wf_perms > wf_perms:
                print(f"Régua mais apertada por haver vários testes: Gate 4 com {spec_wf_perms} permutações "
                      "para a régua continuar alcançável (demora mais).")
        report = run_four_gates(
            ohlc=ohlc,
            strategy=spec,
            config=cfg,
            is_perms=is_perms,
            wf_perms=spec_wf_perms,
            embargo_bars=args.embargo_bars,
            cash_rate_per_bar=selic_real,
            cdi_oficial_per_bar=cdi_oficial,
        )
        entry = log_experiment(source_label, args.interval, report, planejados=args.testes_planejados, contexto={
            "market": args.market,
            "barras": len(ohlc["close"]),
            "de": str(df["timestamp"].iloc[0])[:10],
            "ate": str(df["timestamp"].iloc[-1])[:10],
            "dados_sha256": _impressao_digital(df, selic_real if selic_real is not None else cdi_oficial),
            "cdi": None if cfg.currency != "BRL" else " com ".join(filter(None, [
                "Selic diária BCB (série 11)" if selic_real is not None or cdi_oficial is not None else "",
                f"piso de {CDI_ANUAL_PADRAO_PCT:.2f}% a.a." if selic_real is None or cdi_oficial is not None else "",
            ])),
            "caixa_pct_aa": None if selic_real is not None else cfg.cash_yield_annual_pct,
            "custo_por_troca_pct": round((cfg.fee_rate + cfg.slippage_rate) * 100, 4),
            "embargo": args.embargo_bars,
            "testes_planejados": args.testes_planejados,
        })
        summary = report.to_dict(compact=True)
        summary["tests_on_this_symbol"] = entry["tests_on_this_symbol"]
        summary["bonferroni_wf_alpha"] = entry["bonferroni_wf_alpha"]
        exp_g = explain_gates(summary, entry["bonferroni_wf_alpha"], entry["tests_on_this_symbol"], demo=args.demo,
                              planejados=args.testes_planejados)
        _print_explicacao(exp_g)
        if args.detalhes:
            print(json.dumps(summary, indent=2, ensure_ascii=False))

        wf_m = report.gate3_wf_metrics
        cdi_c = f" vs `{report.gate3_cdi_return_pct:+.1f}%`" if report.gate3_cdi_return_pct is not None else ""
        g1_c = f"{'✅' if report.gate1_passed else '❌'} `{report.gate1_in_sample_pf:.2f}` (`{report.gate1_plateau_ratio_pct:.0f}%`)"
        g2_c = f"{'✅' if report.gate2_passed else '❌'} `{report.gate2_p_value:.4f}`"
        g3_c = (
            f"{'✅' if report.gate3_passed else '❌'} PF `{report.gate3_wf_pf:.2f}` · "
            f"`{wf_m['total_return_pct']:+.1f}%` vs `{wf_m['buy_and_hold_return_pct']:+.1f}%`{cdi_c} · `{wf_m['closed_trades']}` tr"
        )
        g4_c = f"{'✅' if entry['bonferroni_wf_passed'] else '❌'} `{report.gate4_wf_p_value:.4f}` (`<{entry['bonferroni_wf_alpha']:.4f}`)"
        ver_c = "🟢 APROVADA (PAPER)" if (report.overall_passed and entry["bonferroni_wf_passed"]) else "🔴 REJEITADA"
        if args.demo:
            ver_c = "DEMONSTRAÇÃO"
        md_rows.append(f"| `{spec.name}` | {g1_c} | {g2_c} | {g3_c} | {g4_c} | {ver_c} |")

    dash = build_dashboard()
    print(f"\nDashboard HTML gerado em: {dash}")
    if args.summary_md:
        Path(args.summary_md).write_text("\n".join(md_rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
