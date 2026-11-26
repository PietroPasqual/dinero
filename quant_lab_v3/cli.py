"""CLI completa do Quant Lab v3 (backtest, 4-gates, batch, dashboard, registry e perfil Spot BRL)."""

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
        description="Quant Lab v3 — Backtest determinístico, 4 Gates OHLC, Spot BRL, Journal e Dashboard"
    )
    parser.add_argument(
        "command",
        choices=["list", "registry", "backtest", "gates", "batch", "dashboard"],
        help="Comando a executar",
    )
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

    is_spot = args.market in ("spot", "spot_brl")
    api_market = "spot" if is_spot else "futures"
    default_quote = "BRL" if args.market == "spot_brl" else "USDT"
    symbol = (args.symbol or f"BTC{default_quote}").upper()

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
        metrics = run_backtest_from_positions(ohlc["close"], pos, cfg)
        print(f"\n=== {source_label} ({args.interval}, {cfg.currency}) | {spec.name} ===")
        print(json.dumps(metrics.to_dict(), indent=2, ensure_ascii=False))
        return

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
