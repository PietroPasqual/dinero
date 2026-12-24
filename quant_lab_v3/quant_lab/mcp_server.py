"""Servidor MCP local (v3) para Claude Opus 5.5 — Pesquisa 4-Gates (Spot BRL/USDT + Futures) + Desk Bridge Read-Only + Decision Gates."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# O Claude Code lança o servidor a partir do diretório onde ele foi aberto. Sem isto,
# experiments/ (journal + dashboard) e data_cache/ seriam criados em lugares diferentes
# a cada sessão, fragmentando o journal e zerando a contagem de Bonferroni.
os.chdir(_PROJECT_ROOT)

try:
    from mcp.server.fastmcp import FastMCP
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        f"Não foi possível importar FastMCP ({exc}). Este servidor usa a API do mcp 1.x: "
        "rode pip install \"mcp>=1.2.0,<2\" no mesmo Python usado pelo 'claude mcp add'."
    ) from exc

import pandas as pd

from quant_lab.brasil import validar_estrategias_brasil
from quant_lab.brl_ledger import BrlLedger
from quant_lab.dashboard import build_dashboard
from quant_lab.data_loader import fetch_binance_klines, fetch_binance_registry, generate_demo_data
from quant_lab.decision_gate import check_signal, guard_action, review_trade, route_task
from quant_lab.engine import CDI_ANUAL_PADRAO_PCT, BacktestConfig, df_to_ohlc, run_backtest_from_positions
from quant_lab.explain import explain_backtest, explain_gates, explain_journal, glossario as _glossario
from quant_lab.freqtrade_bridge import FreqtradeReadOnlyBridge
from quant_lab.gates import exigir_mercado_em_reais, optimize_on_slice, run_four_gates
from quant_lab.journal import load_experiments, log_experiment, min_wf_perms_for_next_test
from quant_lab.strategies import STRATEGIES, get_strategy
from quant_lab.view_export import selic_oficial_das_barras

mcp = FastMCP("quant-lab-v3")

MIN_IS_PERMS_REAL = 1000  # Gate 2 em dados reais nunca roda com menos que isto
MIN_WF_PERMS_REAL = 150   # Gate 4 em dados reais nunca roda com menos que isto


def _load_ohlc(
    symbol: str, interval: str, days: int, demo: bool, market: str = "spot_brl"
) -> tuple[str, dict, pd.DataFrame]:
    """Rótulo, candles para o motor e a tabela original, com as datas."""
    if demo:
        df = generate_demo_data(n_bars=1600, interval=interval)
        return f"DEMO({symbol})", df_to_ohlc(df), df
    if market not in ("brasil_cdi", "spot_brl", "spot", "futures"):
        raise ValueError("market deve ser 'brasil_cdi', 'spot_brl', 'spot' ou 'futures'.")
    exigir_mercado_em_reais(symbol, market)
    api_market = "spot" if market in ("brasil_cdi", "spot", "spot_brl") else "futures"
    df = fetch_binance_klines(symbol=symbol, interval=interval, days=days, market=api_market)  # type: ignore[arg-type]
    label = symbol.upper() if api_market == "futures" else f"{symbol.upper()}-SPOT"
    return label, df_to_ohlc(df), df


# ── Pesquisa Quantitativa (Motor Determinístico + 4 Gates) ────────────────────

@mcp.tool()
def list_strategies(spot_only: bool = False) -> str:
    """Lista todas as estratégias disponíveis (ou apenas as compatíveis com Spot BRL long-only)."""
    payload = [
        {
            "name": spec.name,
            "family": spec.family,
            "spot_compatible": spec.spot_compatible,
            "description": spec.description,
            "default_params": spec.default_params,
            "grid_size": len(spec.param_grid),
        }
        for spec in STRATEGIES.values()
        if not spot_only or spec.spot_compatible
    ]
    return json.dumps(payload, indent=2, ensure_ascii=False)


@mcp.tool()
def list_tradable_tickers(market: str = "spot", quote_asset: str = "BRL") -> str:
    """Atualiza e retorna os tickers negociáveis na Binance (padrão: Spot BRL)."""
    api_market = "spot" if market in ("spot", "spot_brl") else "futures"
    symbols = fetch_binance_registry(market=api_market, quote_asset=quote_asset)  # type: ignore[arg-type]
    return json.dumps({"market": api_market, "quote": quote_asset, "count": len(symbols), "symbols": symbols[:100]}, indent=2)


@mcp.tool()
def run_backtest(
    strategy: str = "donchian_long_only_spot",
    symbol: str = "BTCBRL",
    interval: str = "4h",
    days: int = 365,
    leverage: float = 1.0,
    demo: bool = False,
    market: str = "spot_brl",
    initial_capital: float = 1000.0,
) -> str:
    """Roda um backtest determinístico com taxas, slippage, funding (0 no Spot) e benchmark Buy & Hold."""
    spec = get_strategy(strategy, market=market)
    label, ohlc, df = _load_ohlc(symbol, interval, days, demo, market)
    selic = selic_oficial_das_barras(df) if market == "brasil_cdi" and not demo else None
    pos = spec.signal_fn(ohlc, **spec.default_params)
    cfg = BacktestConfig.for_market(
        market=market, leverage=leverage, interval=interval, initial_capital=initial_capital
    )
    metrics = run_backtest_from_positions(ohlc["close"], pos, cfg, high=ohlc["high"], low=ohlc["low"],
                                          cash_rate_per_bar=selic)
    return json.dumps(
        {
            "explicacao_simples": explain_backtest(metrics.to_dict(), initial_capital=initial_capital),
            "symbol": label,
            "strategy": spec.name,
            "spot_compatible": spec.spot_compatible,
            "params": spec.default_params,
            "bars": int(len(ohlc["close"])),
            "metrics": metrics.to_dict(),
        },
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
def run_parameter_sweep(
    strategy: str = "donchian_long_only_spot",
    symbol: str = "BTCBRL",
    interval: str = "4h",
    days: int = 365,
    leverage: float = 1.0,
    demo: bool = False,
    market: str = "spot_brl",
) -> str:
    """Executa varredura de parâmetros para verificar estabilidade (platô vs pico)."""
    spec = get_strategy(strategy, market=market)
    label, ohlc, _ = _load_ohlc(symbol, interval, days, demo, market)
    cfg = BacktestConfig.for_market(market=market, leverage=leverage, interval=interval)
    best_params, best_pf, all_runs = optimize_on_slice(ohlc, spec, cfg)
    top5 = sorted(all_runs, key=lambda x: x[1], reverse=True)[:5]
    return json.dumps(
        {
            "symbol": label,
            "strategy": spec.name,
            "best_params": best_params,
            "best_profit_factor": round(best_pf, 3),
            "profitable_configs_pct": round(
                sum(1 for _, pf in all_runs if pf > 1.05) / len(all_runs) * 100.0, 1
            ),
            "top5": [{"params": p, "profit_factor": round(s, 3)} for p, s in top5],
        },
        indent=2,
        ensure_ascii=False,
    )


@mcp.tool()
def run_validation_gates(
    strategy: str = "donchian_long_only_spot",
    symbol: str = "BTCBRL",
    interval: str = "4h",
    days: int = 730,
    leverage: float = 1.0,
    is_perms: int = 1000,
    wf_perms: int = 150,
    demo: bool = False,
    market: str = "spot_brl",
    initial_capital: float = 1000.0,
) -> str:
    """Executa os 4 Gates (OHLC), grava no journal anti-p-hacking e atualiza o dashboard HTML."""
    spec = get_strategy(strategy, market=market)
    label, ohlc, df = _load_ohlc(symbol, interval, days, demo, market)
    selic = selic_oficial_das_barras(df) if market in ("brasil_cdi", "spot_brl") and not demo else None
    cfg = BacktestConfig.for_market(
        market=market, leverage=leverage, interval=interval, initial_capital=initial_capital
    )
    if not demo:
        is_perms = max(is_perms, MIN_IS_PERMS_REAL)
        wf_perms = max(wf_perms, min_wf_perms_for_next_test(label, floor=MIN_WF_PERMS_REAL))
    report = run_four_gates(ohlc=ohlc, strategy=spec, config=cfg, is_perms=is_perms, wf_perms=wf_perms,
                            cdi_oficial_per_bar=selic)
    entry = log_experiment(label, interval, report, contexto={
        "market": market,
        "cdi": None if cfg.currency != "BRL" else
        f"{'Selic diária BCB (série 11) com ' if selic is not None else ''}piso de {CDI_ANUAL_PADRAO_PCT:.2f}% a.a.",
        "caixa_pct_aa": cfg.cash_yield_annual_pct,
    })
    dash_path = build_dashboard()
    out = {
        "explicacao_simples": explain_gates(
            report.to_dict(compact=True), entry["bonferroni_wf_alpha"], entry["tests_on_this_symbol"], demo=demo
        )
    }
    out.update(report.to_dict(compact=True))
    out["symbol"] = label
    out["currency"] = cfg.currency
    out["bars"] = int(len(ohlc["close"]))
    out["tests_on_this_symbol"] = entry["tests_on_this_symbol"]
    out["bonferroni_wf_passed"] = entry["bonferroni_wf_passed"]
    out["bonferroni_wf_alpha"] = entry["bonferroni_wf_alpha"]
    out["dashboard_html"] = str(dash_path)
    return json.dumps(out, indent=2, ensure_ascii=False)


@mcp.tool()
def glossario(termo: str = "") -> str:
    """Explica em português simples um termo (ex.: 'drawdown', 'p-value', 'profit factor', 'bonferroni').
    Sem termo, retorna o glossário inteiro. Use sempre que o usuário não entender uma palavra."""
    return json.dumps(_glossario(termo), indent=2, ensure_ascii=False)


@mcp.tool()
def resumo_do_laboratorio() -> str:
    """Resumo simples de tudo que já foi testado: quantos testes, se algo foi aprovado e quão exigente
    está a régua (Bonferroni) para o próximo teste em cada ativo. Não roda nada novo."""
    return json.dumps(explain_journal(load_experiments()), indent=2, ensure_ascii=False)


@mcp.tool()
def brl_monthly_summary(year_month: str) -> str:
    """Consulta o livro-razão BRL: vendas brutas do mês (YYYY-MM), P&L realizado e alerta de limite."""
    return json.dumps(BrlLedger().monthly_sales_summary(year_month), indent=2, ensure_ascii=False)


# ── Desk Bridge Read-Only (Freqtrade em 127.0.0.1) ────────────────────────────

@mcp.tool()
def bot_status() -> str:
    """Lê trades abertos do Freqtrade (somente leitura, nunca envia ordens)."""
    return json.dumps(FreqtradeReadOnlyBridge().bot_status(), indent=2, ensure_ascii=False)


@mcp.tool()
def bot_profit() -> str:
    """Lê resumo de P&L de trades fechados no Freqtrade (somente leitura)."""
    return json.dumps(FreqtradeReadOnlyBridge().bot_profit(), indent=2, ensure_ascii=False)


@mcp.tool()
def bot_balance() -> str:
    """Lê saldo atual por moeda no Freqtrade (somente leitura)."""
    return json.dumps(FreqtradeReadOnlyBridge().bot_balance(), indent=2, ensure_ascii=False)


@mcp.tool()
def bot_whitelist() -> str:
    """Lê a whitelist de pares autorizados no Freqtrade (somente leitura)."""
    return json.dumps(FreqtradeReadOnlyBridge().bot_whitelist(), indent=2, ensure_ascii=False)


# ── Camada de Decisão Tipada (Local ou TypeSafe Jev) ──────────────────────────

@mcp.tool()
def gate_route_task(
    objective: str,
    completed_work: list[str],
    blockers: list[str],
    available_seats: list[str],
    bot_running: bool = True,
) -> str:
    """Escolhe o próximo assento disponível (SCOUT, CHART, RESEARCH, trading_bot, human_review)."""
    res = route_task(objective, completed_work, blockers, available_seats, bot_running)
    return json.dumps(res.to_dict(), indent=2, ensure_ascii=False)


@mcp.tool()
def gate_check_signal(
    pair: str,
    direction: str,
    whitelist: list[str],
    passed_four_gates: bool,
    evidence_items: list[str],
    known_conflicts: list[str],
) -> str:
    """Avalia um sinal retornando estritamente: accept, verify_more ou reject."""
    res = check_signal(pair, direction, whitelist, passed_four_gates, evidence_items, known_conflicts)
    return json.dumps(res.to_dict(), indent=2, ensure_ascii=False)


@mcp.tool()
def gate_review_trade(
    planned_entry: float,
    planned_stop: float,
    planned_target: float,
    actual_fills: list[dict],
    tolerance_pct: float = 1.0,
) -> str:
    """Audita um trade fechado contra os fills reais: closed_as_planned, verify_more ou mismatch."""
    res = review_trade(planned_entry, planned_stop, planned_target, actual_fills, tolerance_pct)
    return json.dumps(res.to_dict(), indent=2, ensure_ascii=False)


@mcp.tool()
def gate_guard_action(
    proposed_action: str,
    autonomy_level: int,
    dry_run: bool = True,
    money_at_risk_usd: float = 0.0,
) -> str:
    """Verifica a política de autonomia (0-4): allow, confirm, human_review ou deny."""
    res = guard_action(proposed_action, autonomy_level, dry_run, money_at_risk_usd)
    return json.dumps(res.to_dict(), indent=2, ensure_ascii=False)


@mcp.tool()
def run_brasil_validation(isencao_cripto_35k: bool = True, custo_risco_pct: float = 0.15) -> str:
    """Executa a validação multi-ideia do Paradigma Brasileiro (CDI/Selic + Dólar + BTC) nos dados congelados."""
    res = validar_estrategias_brasil(custo_risco_pct=custo_risco_pct, isencao_cripto_35k=isencao_cripto_35k)
    return json.dumps(res, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()
