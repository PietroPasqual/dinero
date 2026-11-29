"""Testes unitários da camada de previsão causal de volatilidade (HAR-RV, EWMA, Stage 2/3) e Briefing Matinal."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

import numpy as np

from quant_lab.vol_forecast import (
    build_morning_brief,
    forecast_ewma_riskmetrics,
    forecast_har_rv,
    forecast_timesfm_optional,
    run_vol_forecast_validation,
)

ROOT = Path(__file__).resolve().parent.parent


class TestVolForecastEBriefing(unittest.TestCase):
    def test_zero_lookahead_ewma_e_har_rv(self) -> None:
        rng = np.random.default_rng(123)
        rv = np.abs(rng.normal(0.025, 0.01, size=240)) + 0.005
        cutoff = 150
        rv_mut = rv.copy()
        rv_mut[cutoff:] = rv_mut[cutoff:] * 3.5

        np.testing.assert_allclose(
            forecast_ewma_riskmetrics(rv)[:cutoff],
            forecast_ewma_riskmetrics(rv_mut)[:cutoff],
            atol=1e-12,
        )
        np.testing.assert_allclose(
            forecast_har_rv(rv, min_train=60)[:cutoff],
            forecast_har_rv(rv_mut, min_train=60)[:cutoff],
            atol=1e-12,
        )

    def test_stage2_e_stage3_validacao_real(self) -> None:
        res = run_vol_forecast_validation()
        modelos = {m["modelo"]: m for m in res["stage2_btc4h_intraday_rv"]["modelos"]}
        self.assertGreater(modelos["har_rv_causal"]["reducao_erro_vs_hoje_pct"], 10.0)
        self.assertGreater(modelos["ewma_riskmetrics"]["reducao_erro_vs_hoje_pct"], 5.0)

        s3 = res["stage3_sizing_sobre_cdi"]
        self.assertTrue(s3["har_superou_fixo_retorno"])
        self.assertTrue(s3["har_reduziu_drawdown"])
        self.assertGreater(
            s3["vol_forecast_ewma_cdi"]["total_return_pct"],
            s3["fixo_50_acima_ema100"]["total_return_pct"],
        )

    def test_timesfm_optional_fallback_limpo(self) -> None:
        rv = np.full(100, 0.02)
        out = forecast_timesfm_optional(rv, horizon=1)
        self.assertIn("backend", out)
        self.assertGreater(out["forecast_vol_daily"], 0.0)

    def test_briefing_matinal_e_cli(self) -> None:
        b = build_morning_brief(capital_brl=10000.0)
        self.assertIn("SEM ENVIO DE ORDENS", b["rotulo"])
        self.assertEqual(len(b["ativos"]), 2)

        for cmd in ("vol-forecast", "briefing"):
            r = subprocess.run([sys.executable, str(ROOT / "cli.py"), cmd], capture_output=True, text=True, check=True)
            self.assertEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
