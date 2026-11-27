"""CLI do Quant Lab v3 (backtest, 4-gates, batch, dashboard, registry, perfil Spot BRL e modo iniciante).

Primeira vez? Rode:  python cli.py comecar
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
from pathlib import Path

from quant_lab.dashboard import build_dashboard
from quant_lab.data_loader import fetch_binance_klines, fetch_binance_registry, generate_demo_data
from quant_lab.engine import BacktestConfig, df_to_ohlc, run_backtest_from_positions
from quant_lab.explain import explain_backtest, explain_gates, explain_journal, glossario
from quant_lab.gates import run_four_gates
from quant_lab.journal import load_experiments, log_experiment, min_wf_perms_for_next_test
from quant_lab.strategies import STRATEGIES, get_strategy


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
  2. python cli.py gates --demo --is-perms 100 --wf-perms 50
                                              → os 4 testes completos, ainda com dados de mentira
  3. python cli.py gates --symbol BTCBRL --days 730
                                              → os 4 testes com preços reais do Bitcoin em Reais (vários minutos).
                                                Atenção: cada teste real conta no orçamento do ativo (ver 'resumo').
  4. python cli.py dashboard                  → abre um painel visual em experiments/dashboard.html
  5. python cli.py resumo                     → o que já foi testado e se algo foi aprovado
  6. python cli.py glossario drawdown         → explica qualquer termo (ou só 'glossario' para todos)

Regra de ouro: só considere operar algo que passou nos 4 testes E depois em 2 semanas de
paper trading (dinheiro de mentira). Até hoje, nenhuma estratégia passou.
""")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Quant Lab v3 — Backtest determinístico, 4 Gates OHLC, Spot BRL, Journal e Dashboard"
    )
    parser.add_argument(
        "command",
        choices=["comecar", "list", "registry", "backtest", "gates", "batch", "dashboard", "resumo", "glossario"],
        help="Comando a executar (primeira vez: comecar)",
    )
    parser.add_argument("termo", nargs="?", default="", help="Termo para o comando glossario (ex.: drawdown)")
    parser.add_argument("--detalhes", action="store_true", help="Mostra também o JSON técnico completo")
    parser.add_argument("--strategy", default="donchian_long_only_spot", help="Nome da estratégia")
    parser.add_argument("--symbol", default=None, help="Par na Binance (ex: BTCBRL em spot_brl, BTCUSDT em futures)")
    parser.add_argument("--interval", default="4h", choices=["15m", "1h", "4h", "1d"])
    parser.add_argument("--days", type=int, default=365, help="Dias de histórico")
    parser.add_argument("--capital", type=float, default=1000.0, help="Capital inicial (R$ em spot_brl ou USDT)")
    parser.add_argument("--leverage", type=float, default=1.0, help="Alavancagem (ignorada em spot/spot_brl)")
    parser.add_argument(
        "--funding-8h",
        type=float,
        default=None,
        help="Funding médio a cada 8h (padrão: 0.0 em spot/spot_brl, 0.0001 em futures)",
    )
    parser.add_argument("--is-perms", type=int, default=200, help="Permutações no Gate 2")
    parser.add_argument("--wf-perms", type=int, default=100, help="Permutações no Gate 4")
    parser.add_argument(
        "--market",
        default="spot_brl",
        choices=["spot_brl", "spot", "futures"],
        help="Mercado: spot_brl (padrão Brasil em Real), spot (USDT) ou futures (perpétuos USDT)",
    )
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


def _executar(args: argparse.Namespace) -> None:
    is_spot = args.market in ("spot", "spot_brl")
    api_market = "spot" if is_spot else "futures"
    default_quote = "BRL" if args.market == "spot_brl" else "USDT"
    symbol = (args.symbol or f"BTC{default_quote}").upper()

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
            tag = "SPOT-OK" if spec.spot_compatible else "FUTURES"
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

    if args.demo:
        df = generate_demo_data(n_bars=1600, interval=args.interval, regime_trend=args.demo_trend)
        source_label = "DEMO-TREND" if args.demo_trend else "DEMO-NOISE"
    else:
        df = fetch_binance_klines(symbol=symbol, interval=args.interval, days=args.days, market=api_market)
        source_label = symbol if not is_spot else f"{symbol}-SPOT"

    ohlc = df_to_ohlc(df)
    cfg = BacktestConfig.for_market(
        market=args.market,
        leverage=args.leverage,
        interval=args.interval,
        funding_rate_8h=args.funding_8h,
        initial_capital=args.capital,
    )

    if args.command == "backtest":
        spec = get_strategy(args.strategy)
        pos = spec.signal_fn(ohlc, **spec.default_params)
        metrics = run_backtest_from_positions(ohlc["close"], pos, cfg, high=ohlc["high"], low=ohlc["low"])
        print(f"\n=== {source_label} ({args.interval}, {cfg.currency}) | {spec.name} ===")
        _print_explicacao(explain_backtest(metrics.to_dict(), cfg.initial_capital))
        if args.detalhes:
            print(json.dumps(metrics.to_dict(), indent=2, ensure_ascii=False))
        return

    is_perms, wf_perms = args.is_perms, args.wf_perms
    if not args.demo and (is_perms < MIN_IS_PERMS_REAL or wf_perms < MIN_WF_PERMS_REAL):
        is_perms, wf_perms = max(is_perms, MIN_IS_PERMS_REAL), max(wf_perms, MIN_WF_PERMS_REAL)
        print(f"Dados reais: usando {is_perms}/{wf_perms} permutações (mínimo para o teste ser confiável).")

    if args.command == "batch":
        targets = (
            [s for s in STRATEGIES.values() if s.spot_compatible]
            if is_spot
            else list(STRATEGIES.values())
        )
    else:
        targets = [get_strategy(args.strategy)]

    for spec in targets:
        print(f"\n=== 4 GATES | {source_label} ({args.interval}, {cfg.currency}) | {spec.name} ===")
        spec_wf_perms = wf_perms
        if not args.demo:
            # Recalculado a cada estratégia: no batch, cada teste aperta a régua do próximo.
            spec_wf_perms = max(wf_perms, min_wf_perms_for_next_test(source_label, floor=MIN_WF_PERMS_REAL))
            if spec_wf_perms > wf_perms:
                print(f"Este ativo já tem vários testes: Gate 4 com {spec_wf_perms} permutações "
                      "para a régua continuar alcançável (demora mais).")
        report = run_four_gates(
            ohlc=ohlc,
            strategy=spec,
            config=cfg,
            is_perms=is_perms,
            wf_perms=spec_wf_perms,
        )
        entry = log_experiment(source_label, args.interval, report)
        summary = report.to_dict(compact=True)
        summary["tests_on_this_symbol"] = entry["tests_on_this_symbol"]
        summary["bonferroni_wf_alpha"] = entry["bonferroni_wf_alpha"]
        _print_explicacao(explain_gates(summary, entry["bonferroni_wf_alpha"], entry["tests_on_this_symbol"]))
        if args.detalhes:
            print(json.dumps(summary, indent=2, ensure_ascii=False))

    dash = build_dashboard()
    print(f"\nDashboard HTML gerado em: {dash}")


if __name__ == "__main__":
    main()
