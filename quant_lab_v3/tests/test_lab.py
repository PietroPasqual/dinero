"""Testes automatizados v3: zero look-ahead, invariantes OHLC, custos, kill switch, bridge e decision gates."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

from quant_lab.data_loader import generate_demo_data
from quant_lab.decision_gate import (
    AutonomyLevel,
    check_signal,
    guard_action,
    review_trade,
    route_task,
)
from quant_lab.engine import BacktestConfig, df_to_ohlc, run_backtest_from_positions
from quant_lab.freqtrade_bridge import FreqtradeConfig, FreqtradeReadOnlyBridge
from quant_lab.gates import permute_ohlc_bars, run_four_gates
from quant_lab.paper_trader import PaperTrader, RiskLimits
from quant_lab.strategies import STRATEGIES


class TestQuantLabV3(unittest.TestCase):
    def test_zero_lookahead_bias_all_strategies(self) -> None:
        df = generate_demo_data(n_bars=300, seed=7)
        ohlc_a = df_to_ohlc(df)
        ohlc_b = {k: v.copy() for k, v in ohlc_a.items()}
        cutoff = 180
        for k in ohlc_b:
            ohlc_b[k][cutoff + 1 :] *= 3.5

        for spec in STRATEGIES.values():
            pos_a = spec.signal_fn(ohlc_a, **spec.default_params)
            pos_b = spec.signal_fn(ohlc_b, **spec.default_params)
            np.testing.assert_array_equal(
                pos_a[: cutoff + 1],
                pos_b[: cutoff + 1],
                err_msg=f"Look-ahead detectado em {spec.name}!",
            )

    def test_ohlc_permutation_geometry_invariants(self) -> None:
        df = generate_demo_data(n_bars=400, seed=11)
        ohlc = df_to_ohlc(df)
        rng = np.random.default_rng(123)
        perm = permute_ohlc_bars(ohlc, rng, start_idx=50)

        np.testing.assert_array_equal(ohlc["close"][:51], perm["close"][:51])
        self.assertTrue(np.all(perm["high"] >= np.maximum(perm["open"], perm["close"]) - 1e-9))
        self.assertTrue(np.all(perm["low"] <= np.minimum(perm["open"], perm["close"]) + 1e-9))

    def test_funding_and_fees_reduce_return(self) -> None:
        df = generate_demo_data(n_bars=250, seed=3, regime_trend=True)
        ohlc = df_to_ohlc(df)
        pos = np.ones(len(ohlc["close"]), dtype=float)
        m_zero = run_backtest_from_positions(
            ohlc["close"], pos, BacktestConfig(fee_rate=0.0, slippage_rate=0.0, funding_rate_8h=0.0)
        )
        m_cost = run_backtest_from_positions(
            ohlc["close"], pos, BacktestConfig(fee_rate=0.001, slippage_rate=0.0005, funding_rate_8h=0.0005)
        )
        self.assertLess(m_cost.final_capital, m_zero.final_capital)

    def test_paper_trader_kill_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            trader = PaperTrader(
                limits=RiskLimits(max_risk_per_trade_pct=10.0, max_daily_loss_pct=3.0, max_open_positions=2),
                state_path=Path(tmp) / "state.json",
                log_path=Path(tmp) / "log.jsonl",
            )
            trader.on_signal("BTCUSDT", 1.0, 100.0)
            res = trader.on_signal("BTCUSDT", 0.0, 90.0)
            self.assertEqual(res["status"], "CLOSED_AND_HALTED")
            blocked = trader.on_signal("ETHUSDT", 1.0, 50.0)
            self.assertEqual(blocked["status"], "BLOCKED")

    def test_freqtrade_bridge_blocks_remote_and_writes(self) -> None:
        with self.assertRaises(ValueError):
            FreqtradeReadOnlyBridge(FreqtradeConfig("http://198.51.100.10:8080", "u", "p"))

        bridge = FreqtradeReadOnlyBridge(FreqtradeConfig("http://127.0.0.1:8080", "u", "p"))
        with self.assertRaises(PermissionError):
            bridge._get("/api/v1/forceenter")

    def test_decision_gates_and_autonomy_levels(self) -> None:
        # Level 4 (dinheiro / irreversível) é sempre bloqueado
        g4 = guard_action("withdraw_usdt", AutonomyLevel.IRREVERSIBLE)
        self.assertEqual(g4.decision, "deny")

        # Level 3 (trade) exige revisão humana
        g3 = guard_action("open_btc_long", AutonomyLevel.TRADE, dry_run=True)
        self.assertEqual(g3.decision, "human_review")

        # Sem fill real -> nunca marca como fechado
        rev_empty = review_trade(100.0, 97.0, 106.0, [])
        self.assertEqual(rev_empty.decision, "verify_more")

        rev_ok = review_trade(100.0, 97.0, 106.0, [{"entry_price": 100.2, "exit_price": 105.8}])
        self.assertEqual(rev_ok.decision, "closed_as_planned")

        # Sinal com conflito -> verify_more; fora da whitelist -> reject
        sig_conflict = check_signal(
            "SOL/USDT:USDT", "long", ["BTC/USDT:USDT", "SOL/USDT:USDT"], True, ["a", "b"], ["BTC abaixo da abertura"]
        )
        self.assertEqual(sig_conflict.decision, "verify_more")

        sig_out = check_signal("DOGE/USDT:USDT", "long", ["BTC/USDT:USDT"], True, ["a", "b"], [])
        self.assertEqual(sig_out.decision, "reject")

        # Roteamento nunca escolhe trading_bot se bot estiver parado
        rt = route_task("Checar setup", ["scout", "chart", "gates"], [], ["trading_bot", "human_review"], bot_running=False)
        self.assertEqual(rt.decision, "human_review")

    def test_gate3_requires_min_oos_trades(self) -> None:
        # Em ruído puro (demo seed 42) o rsi_mean_reversion fazia PF 1.10 fora da amostra com só 4 trades
        # e passava no Gate 3. Com o mínimo de trades, o Gate 3 precisa barrar.
        ohlc = df_to_ohlc(generate_demo_data(n_bars=1600))
        rep = run_four_gates(ohlc, STRATEGIES["rsi_mean_reversion"], BacktestConfig(), is_perms=5, wf_perms=3)
        self.assertLess(rep.gate3_wf_metrics["closed_trades"], 30)
        self.assertGreaterEqual(rep.gate3_wf_pf, 1.05)  # o PF sozinho ainda "passaria"
        self.assertFalse(rep.gate3_passed)
        self.assertFalse(rep.overall_passed)
        self.assertEqual(rep.gate3_min_trades, 30)


if __name__ == "__main__":
    unittest.main()
