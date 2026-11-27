"""Testes unitários do Mega Upgrade: risk_wall v2, gaps de candles, embargo/decay nos Gates e Pine Script v6."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from quant_lab.data_loader import generate_demo_data, inspect_candle_gaps
from quant_lab.engine import BacktestConfig, df_to_ohlc
from quant_lab.gates import detect_oos_decay, run_four_gates
from quant_lab.pine_export import render_pine_script, save_pine_script
from quant_lab.risk_wall import RiskWallLimits, TradeProposal, evaluate_proposal
from quant_lab.strategies import STRATEGIES


class TestMegaUpgrade(unittest.TestCase):
    def test_risk_wall_approves_and_sizes_clean_spot_brl(self) -> None:
        p = TradeProposal(
            "BTCBRL", "buy", entry_brl=500000.0, stop_brl=490000.0, target_brl=520000.0,
            last_close_brl=499000.0, atr14_brl=8000.0,
        )
        res = evaluate_proposal(p, equity_brl=10000.0, current_exposure_brl=0.0, open_positions=0, pnl_today_brl=0.0)
        self.assertTrue(res.approved)
        self.assertEqual(res.verdict, "GO SMALLER")  # teto de 20% por ativo corta R$2.500 -> R$2.000
        self.assertAlmostEqual(res.notional_brl, 2000.0, places=2)
        self.assertEqual(res.reward_risk, 2.0)

    def test_risk_wall_kill_file_blocks_everything(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "KILL").write_text("stop", encoding="utf-8")
            p = TradeProposal("BTCBRL", "buy", 500000.0, 490000.0, 520000.0)
            res = evaluate_proposal(p, 10000.0, 0.0, 0, 0.0, kill_switch_dir=Path(tmp))
            self.assertFalse(res.approved)
            self.assertEqual(res.verdict, "NO-GO")
            self.assertIn("KILL", res.reasons[0])

    def test_risk_wall_rejects_stop_inside_atr_noise(self) -> None:
        p = TradeProposal(
            "BTCBRL", "buy", entry_brl=500000.0, stop_brl=499000.0, target_brl=505000.0,
            last_close_brl=500000.0, atr14_brl=10000.0,  # stop = 0.1 ATR < 0.5 ATR
        )
        res = evaluate_proposal(p, 10000.0, 0.0, 0, 0.0)
        self.assertFalse(res.approved)
        self.assertIn("ruído", res.reasons[0])

    def test_risk_wall_anti_fomo_dont_chase(self) -> None:
        p = TradeProposal(
            "ETHBRL", "buy", entry_brl=10500.0, stop_brl=10000.0, target_brl=11500.0,
            last_close_brl=10000.0, atr14_brl=300.0,  # +5% e > 1 ATR acima do fechamento
        )
        res = evaluate_proposal(p, 10000.0, 0.0, 0, 0.0)
        self.assertFalse(res.approved)
        self.assertEqual(res.verdict, "NO-GO")

    def test_risk_wall_cooloff_after_3_losses(self) -> None:
        p = TradeProposal("BTCBRL", "buy", 500000.0, 490000.0, 520000.0)
        res = evaluate_proposal(p, 10000.0, 0.0, 0, 0.0, consecutive_losses=3, hours_since_last_loss=4.0)
        self.assertFalse(res.approved)
        self.assertIn("cool-off", res.reasons[0])

        res_after = evaluate_proposal(p, 10000.0, 0.0, 0, 0.0, consecutive_losses=3, hours_since_last_loss=25.0)
        self.assertTrue(res_after.approved)

    def test_risk_wall_gap_stress_cuts_size(self) -> None:
        # Stop de 1000 com ATR de 1500 -> estresse 2x ATR = 4000 de risco por unidade.
        p = TradeProposal(
            "SOLBRL", "buy", entry_brl=1000.0, stop_brl=990.0, target_brl=1030.0,
            last_close_brl=1000.0, atr14_brl=20.0,  # stop=10 (0.5 ATR), estresse=50 por unidade
        )
        limits = RiskWallLimits(risk_per_trade=0.02, max_position_pct=1.0, max_stress_loss_pct=0.03)
        res = evaluate_proposal(p, 10000.0, 0.0, 0, 0.0, limits=limits)
        self.assertTrue(res.approved)
        self.assertEqual(res.verdict, "GO SMALLER")
        self.assertLessEqual(res.stress_loss_brl, 300.01)

    def test_risk_wall_blocks_short_in_spot_brl(self) -> None:
        p = TradeProposal("BTCBRL", "sell", 500000.0, 510000.0, 480000.0)
        res = evaluate_proposal(p, 10000.0, 0.0, 0, 0.0)
        self.assertFalse(res.approved)
        self.assertIn("Spot BRL", res.reasons[0])

    def test_inspect_candle_gaps_detects_missing_bars(self) -> None:
        df = generate_demo_data(n_bars=50, interval="4h")
        # Remove 3 barras no meio para simular um buraco silencioso
        df_holed = pd.concat([df.iloc[:20], df.iloc[23:]], ignore_index=True)
        info = inspect_candle_gaps(df_holed, interval="4h")
        self.assertEqual(info["gap_count"], 1)
        self.assertEqual(info["missing_bars_est"], 3)
        self.assertFalse(info["has_duplicates"])

    def test_purged_walk_forward_embargo_and_edge_decay(self) -> None:
        ohlc = df_to_ohlc(generate_demo_data(n_bars=1200, regime_trend=True))
        rep = run_four_gates(
            ohlc,
            STRATEGIES["donchian_long_only_spot"],
            BacktestConfig.for_market("spot_brl"),
            is_perms=5,
            wf_perms=3,
            embargo_bars=12,
        )
        self.assertEqual(rep.gate3_embargo_bars, 12)

        # Curva que sobe na 1a metade e devolve na 2a metade -> deve acusar edge decay
        eq_decay = np.array([1000.0, 1100.0, 1200.0, 1180.0, 1150.0, 1120.0])
        h1, h2, decayed = detect_oos_decay(eq_decay)
        self.assertGreater(h1, 0.0)
        self.assertLess(h2, 0.0)
        self.assertTrue(decayed)

    def test_pine_script_export_contains_levels_and_verdict(self) -> None:
        p = TradeProposal("BTCBRL", "buy", 500000.0, 490000.0, 520000.0, 499000.0, 8000.0)
        dec = evaluate_proposal(p, 10000.0, 0.0, 0, 0.0)
        code = render_pine_script(p, dec, strategy_name="ema_regime_long_only_spot")
        self.assertIn("//@version=6", code)
        self.assertIn("BTCBRL", code)
        self.assertIn(dec.verdict, code)
        with tempfile.TemporaryDirectory() as tmp:
            out = save_pine_script(p, dec, Path(tmp) / "btc.pine")
            self.assertTrue(out.exists())

    def test_market_quality_audit_and_abdi_ranaldo_spread(self) -> None:
        from quant_lab.data_loader import audit_market_quality, estimate_abdi_ranaldo_spread_pct

        df = generate_demo_data(n_bars=300, interval="4h")
        spread = estimate_abdi_ranaldo_spread_pct(df)
        self.assertGreaterEqual(spread, 0.0)
        qa_clean = audit_market_quality(df, interval="4h", min_p10_quote_vol=1000.0)
        self.assertTrue(qa_clean["liquidity_ok"])

        # Simula par ilíquido com barras sem volume e livro travado
        df_illiquid = df.copy()
        df_illiquid.loc[10:25, "volume"] = 0.0
        df_illiquid.loc[10:25, "quote_volume"] = 0.0
        qa_bad = audit_market_quality(df_illiquid, interval="4h", min_p10_quote_vol=50000.0)
        self.assertFalse(qa_bad["liquidity_ok"])
        self.assertGreaterEqual(qa_bad["zero_volume_bars"], 16)
        self.assertGreater(len(qa_bad["warnings"]), 0)

    def test_parallel_and_single_worker_gates_are_bit_identical(self) -> None:
        ohlc = df_to_ohlc(generate_demo_data(n_bars=800, regime_trend=True))
        cfg = BacktestConfig.for_market("spot_brl")
        spec = STRATEGIES["orderflow_absorption_uptrend_spot"]
        rep_seq = run_four_gates(ohlc, spec, cfg, is_perms=50, wf_perms=35, seed=123, workers=1)
        rep_par = run_four_gates(ohlc, spec, cfg, is_perms=50, wf_perms=35, seed=123, workers=2)
        self.assertEqual(rep_seq.gate1_in_sample_pf, rep_par.gate1_in_sample_pf)
        self.assertEqual(rep_seq.gate2_p_value, rep_par.gate2_p_value)
        self.assertEqual(rep_seq.gate2_perm_scores, rep_par.gate2_perm_scores)
        self.assertEqual(rep_seq.gate3_wf_pf, rep_par.gate3_wf_pf)
        self.assertEqual(rep_seq.gate4_wf_p_value, rep_par.gate4_wf_p_value)
        self.assertEqual(rep_seq.gate4_perm_scores, rep_par.gate4_perm_scores)

    def test_cli_data_audit_and_plano_offline(self) -> None:
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            pine_file = Path(tmp) / "plan.pine"
            md_file = Path(tmp) / "summary.md"
            cmd = [
                sys.executable,
                "cli.py",
                "plano",
                "--demo",
                "--symbol",
                "BTCBRL",
                "--capital",
                "10000",
                "--pine-out",
                str(pine_file),
                "--summary-md",
                str(md_file),
            ]
            proc = subprocess.run(cmd, cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True, check=True)
            self.assertIn("MURALHA DE RISCO v2", proc.stdout)
            self.assertTrue(pine_file.exists())
            self.assertTrue(md_file.exists())
            self.assertIn("//@version=6", md_file.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
