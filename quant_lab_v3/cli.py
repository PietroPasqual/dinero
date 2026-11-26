"""CLI completa do Quant Lab v2 (backtest, 4-gates, batch, dashboard e registry)."""

from __future__ import annotations

import argparse
import json

from quant_lab.dashboard import build_dashboard
from quant_lab.data_loader import fetch_binance_klines, fetch_binance_registry, generate_demo_data
from quant_lab.engine import BacktestConfig, df_to_ohlc, run_backtest_from_positions
from quant_lab.gates import run_four_gates
from quant_lab.journal import log_experiment
from quant_lab.strategies import STRATEGIES, get_strategy


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Quant Lab v2 — Backtest determinístico, 4 Gates OHLC, Journal e Dashboard"
    )
    parser.add_argument(
        "command",
        choices=["list", "registry", "backtest", "gates", "batch", "dashboard"],
        help="Comando a executar",
    )
    parser.add_argument("--strategy", default="ema_crossover", help="Nome da estratégia")
    parser.add_argument("--symbol", default="BTCUSDT", help="Par na Binance (ex: BTCUSDT, ETHUSDT)")
    parser.add_argument("--interval", default="4h", choices=["15m", "1h", "4h", "1d"])
    parser.add_argument("--days", type=int, default=365, help="Dias de histórico")
    parser.add_argument("--leverage", type=float, default=1.0, help="Alavancagem simulada")
    parser.add_argument("--funding-8h", type=float, default=0.0001, help="Funding médio a cada 8h")
    parser.add_argument("--is-perms", type=int, default=200, help="Permutações no Gate 2")
    parser.add_argument("--wf-perms", type=int, default=100, help="Permutações no Gate 4")
    parser.add_argument("--market", default="futures", choices=["futures", "spot"], help="Mercado dos candles")
    parser.add_argument("--demo", action="store_true", help="Usa série sintética offline")
    parser.add_argument("--demo-trend", action="store_true", help="Injeta tendência sintética no modo --demo")
    args = parser.parse_args()

    if args.command == "list":
        for spec in STRATEGIES.values():
            print(f"- {spec.name} [{spec.family}]: {spec.description} (padrão: {spec.default_params})")
        return

    if args.command == "registry":
        symbols = fetch_binance_registry(market=args.market)
        print(f"{len(symbols)} pares USDT perpétuos ativos salvos em data_cache/. Exemplos: {symbols[:15]}")
        return

    if args.command == "dashboard":
        path = build_dashboard()
        print(f"Dashboard atualizado em: {path}")
        return

    if args.demo:
        df = generate_demo_data(n_bars=1600, interval=args.interval, regime_trend=args.demo_trend)
        source_label = "DEMO-TREND" if args.demo_trend else "DEMO-NOISE"
    else:
        df = fetch_binance_klines(symbol=args.symbol, interval=args.interval, days=args.days, market=args.market)
        source_label = args.symbol.upper() if args.market == "futures" else f"{args.symbol.upper()}-SPOT"

    ohlc = df_to_ohlc(df)
    cfg = BacktestConfig(leverage=args.leverage, funding_rate_8h=args.funding_8h, interval=args.interval)

    if args.command == "backtest":
        spec = get_strategy(args.strategy)
        pos = spec.signal_fn(ohlc, **spec.default_params)
        metrics = run_backtest_from_positions(ohlc["close"], pos, cfg)
        print(f"\n=== {source_label} ({args.interval}) | {spec.name} ===")
        print(json.dumps(metrics.to_dict(), indent=2, ensure_ascii=False))
        return

    targets = list(STRATEGIES.values()) if args.command == "batch" else [get_strategy(args.strategy)]
    for spec in targets:
        print(f"\n=== 4 GATES | {source_label} ({args.interval}) | {spec.name} ===")
        report = run_four_gates(
            ohlc=ohlc,
            strategy=spec,
            config=cfg,
            is_perms=args.is_perms,
            wf_perms=args.wf_perms,
        )
        entry = log_experiment(source_label, args.interval, report)
        summary = report.to_dict(compact=True)
        summary["tests_on_this_symbol"] = entry["tests_on_this_symbol"]
        summary["bonferroni_wf_alpha"] = entry["bonferroni_wf_alpha"]
        print(json.dumps(summary, indent=2, ensure_ascii=False))

    dash = build_dashboard()
    print(f"\nDashboard HTML gerado em: {dash}")


if __name__ == "__main__":
    main()
