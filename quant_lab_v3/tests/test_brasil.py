"""Testes unitários do Paradigma Brasileiro (caixa CDI/Selic, 5 novas estratégias BR, carteiras multi-ativo e CLI)."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

import numpy as np

from quant_lab.brasil import (
    BRASIL_PORTFOLIOS,
    aliquota_ir_renda_fixa,
    carregar_base_brasil_congelada,
    validar_estrategias_brasil,
)
from quant_lab.data_loader import generate_demo_data
from quant_lab.engine import BacktestConfig, df_to_ohlc, fast_profit_factor, run_backtest_from_positions
from quant_lab.gates import run_four_gates
from quant_lab.strategies import STRATEGIES, get_strategy

ROOT = Path(__file__).resolve().parent.parent


class TestParadigmaBrasil(unittest.TestCase):
    def test_ir_regressivo_renda_fixa(self) -> None:
        self.assertAlmostEqual(aliquota_ir_renda_fixa(90), 0.225)
        self.assertAlmostEqual(aliquota_ir_renda_fixa(180), 0.225)
        self.assertAlmostEqual(aliquota_ir_renda_fixa(181), 0.200)
        self.assertAlmostEqual(aliquota_ir_renda_fixa(360), 0.200)
        self.assertAlmostEqual(aliquota_ir_renda_fixa(720), 0.175)
        self.assertAlmostEqual(aliquota_ir_renda_fixa(721), 0.150)

    def test_caixa_cdi_remunera_posicao_zerada_e_impede_burlar_pf(self) -> None:
        close = np.linspace(100.0, 120.0, 366)
        pos_zero = np.zeros_like(close)
        cfg = BacktestConfig.for_market("brasil_cdi", interval="1d", cash_yield_annual_pct=14.10)
        m = run_backtest_from_positions(close, pos_zero, cfg)
        self.assertAlmostEqual(m.total_return_pct, 14.10, delta=0.15)
        self.assertAlmostEqual(m.cdi_benchmark_return_pct, 14.10, delta=0.15)
        self.assertAlmostEqual(m.excess_return_vs_cdi_pct, 0.0, delta=0.05)
        self.assertAlmostEqual(m.pct_of_cdi, 100.0, delta=0.5)
        # Ficar 100% em caixa NÃO pode gerar PF positivo em excesso ao CDI
        pf = fast_profit_factor(close, pos_zero, cfg)
        self.assertEqual(pf, 0.0)

    def test_cinco_novas_estrategias_br_registradas_e_spot_ok(self) -> None:
        esperadas = {
            "vol_target_cdi_br",
            "dual_momentum_cdi_br",
            "core_satelite_br",
            "cppi_piso_cdi_br",
            "reversao_cdi_br",
        }
        for name in esperadas:
            spec = get_strategy(name, market="brasil_cdi")
            self.assertTrue(spec.spot_compatible)
            self.assertEqual(spec.paradigm, "brasil_cdi")
            self.assertIn(name, STRATEGIES)

    def test_zero_lookahead_carteiras_multi_ativo_br(self) -> None:
        df = carregar_base_brasil_congelada()
        cutoff = 350
        df_mut = df.copy()
        df_mut.loc[cutoff:, "btc_close"] = df_mut.loc[cutoff:, "btc_close"] * 1.8
        df_mut.loc[cutoff:, "usdt_close"] = df_mut.loc[cutoff:, "usdt_close"] * 0.7

        for nome, _, _, fn in BRASIL_PORTFOLIOS:
            w_orig = fn(df)
            w_mut = fn(df_mut)
            np.testing.assert_allclose(
                w_orig[:cutoff],
                w_mut[:cutoff],
                atol=1e-12,
                err_msg=f"Look-ahead detectado na carteira multi-ativo '{nome}'",
            )
            # Pesos sempre não-negativos e somam 1
            self.assertTrue(np.all(w_orig >= -1e-9))
            np.testing.assert_allclose(np.sum(w_orig, axis=1), 1.0, atol=1e-6)

    def test_validacao_brasil_completa_e_consistencia_ir_selic(self) -> None:
        res = validar_estrategias_brasil()
        self.assertEqual(len(res["carteiras_multi_ativo"]), 6)
        self.assertEqual(len(res["estrategias_individuais"]), 18)  # 9 estratégias x 2 ativos
        selic = res["carteiras_multi_ativo"][0]
        self.assertEqual(selic["nome"], "selic_100_br")
        self.assertAlmostEqual(selic["retorno_liquido_ir_pct"], selic["cdi_liquido_ir_pct"], delta=0.05)
        self.assertEqual(selic["max_drawdown_pct"], 0.0)

    def test_gates_com_hurdle_cdi_funciona_offline(self) -> None:
        df = generate_demo_data(n_bars=500, interval="1d", seed=7)
        ohlc = df_to_ohlc(df)
        cfg = BacktestConfig.for_market("brasil_cdi", interval="1d", cash_yield_annual_pct=12.0)
        spec = get_strategy("vol_target_cdi_br", market="brasil_cdi")
        report = run_four_gates(ohlc, spec, cfg, is_perms=10, wf_perms=5, test_bars=60, min_oos_trades=1, workers=1)
        self.assertIn("cdi_benchmark_return_pct", report.gate3_wf_metrics)
        self.assertGreater(report.gate3_wf_metrics["cdi_benchmark_return_pct"], 0.0)

    def test_cli_brasil_e_backtest_brasil_cdi(self) -> None:
        r1 = subprocess.run(
            [sys.executable, str(ROOT / "cli.py"), "brasil"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("VALIDAÇÃO DO PARADIGMA BRASILEIRO", r1.stdout)
        self.assertIn("selic_100_br", r1.stdout)

        r2 = subprocess.run(
            [
                sys.executable,
                str(ROOT / "cli.py"),
                "backtest",
                "--demo",
                "--market",
                "brasil_cdi",
                "--strategy",
                "vol_target_cdi_br",
                "--interval",
                "1d",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("CDI/Selic", r2.stdout)


    def test_carregar_base_brasil_melhor_prefere_live_e_faz_fallback(self) -> None:
        import shutil
        import tempfile
        from quant_lab.brasil import carregar_base_brasil_melhor

        # Sem validacao/live/ (cenário determinístico, independe do disco local):
        base = Path(__file__).resolve().parents[1] / "validacao"
        with tempfile.TemporaryDirectory() as tmp_frozen:
            for nome in ("BCB-20261127.csv", "BTCBRL-1d-20261129.csv", "USDTBRL-1d-20261129.csv"):
                shutil.copy(base / nome, Path(tmp_frozen) / nome)
            df_c, mode_c = carregar_base_brasil_melhor(prefer_live=True, pasta_validacao=Path(tmp_frozen))
        self.assertEqual(mode_c, "congelada")
        self.assertGreater(len(df_c), 700)

        with tempfile.TemporaryDirectory() as tmp:
            p_val = Path(tmp)
            p_live = p_val / "live"
            p_live.mkdir()
            shutil.copy(ROOT / "validacao" / "BCB-20261127.csv", p_live / "BCB-latest.csv")
            shutil.copy(ROOT / "validacao" / "BTCBRL-1d-20261129.csv", p_live / "BTCBRL-1d-latest.csv")
            shutil.copy(ROOT / "validacao" / "USDTBRL-1d-20261129.csv", p_live / "USDTBRL-1d-latest.csv")
            df_l, mode_l = carregar_base_brasil_melhor(prefer_live=True, pasta_validacao=p_val)
            self.assertEqual(mode_l, "live")
            self.assertEqual(len(df_l), len(df_c))

if __name__ == "__main__":
    unittest.main()
