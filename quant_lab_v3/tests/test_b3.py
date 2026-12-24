"""Testes unitários do módulo B3/ETFs, Market Breadth, exportação do Dinero View e comandos CLI."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from quant_lab.b3 import (
    B3_CATALOG,
    calcular_ir_b3_swing,
    calcular_market_breadth,
    carregar_csv_tradingview,
)
from quant_lab.engine import BacktestConfig
from quant_lab.view_export import build_dinero_view_html

ROOT = Path(__file__).resolve().parent.parent


class TestB3EView(unittest.TestCase):
    def test_catalogo_b3_e_regras_ir(self) -> None:
        self.assertIn("VALE3", B3_CATALOG)
        self.assertIn("LFTS11", B3_CATALOG)
        self.assertIn("IVVB11", B3_CATALOG)

        r_isento = calcular_ir_b3_swing("VALE3", vendas_mes_brl=15000.0, lucro_liquido_brl=2000.0)
        self.assertTrue(r_isento["isento"])
        self.assertEqual(r_isento["ir_devido_brl"], 0.0)

        r_trib = calcular_ir_b3_swing("VALE3", vendas_mes_brl=25000.0, lucro_liquido_brl=2000.0)
        self.assertFalse(r_trib["isento"])
        self.assertAlmostEqual(r_trib["ir_devido_brl"], 300.0)

        r_etf = calcular_ir_b3_swing("IVVB11", vendas_mes_brl=5000.0, lucro_liquido_brl=1000.0)
        self.assertFalse(r_etf["isento"])
        self.assertAlmostEqual(r_etf["ir_devido_brl"], 150.0)

    def test_market_breadth_e_csv_tradingview(self) -> None:
        n = 210
        dates = pd.date_range("2025-01-01", periods=n, freq="D", tz="UTC")
        up_close = np.linspace(10.0, 20.0, n)
        dn_close = np.linspace(20.0, 10.0, n)
        df_up = pd.DataFrame({"timestamp": dates, "open": up_close, "high": up_close * 1.01, "low": up_close * 0.99, "close": up_close})
        df_dn = pd.DataFrame({"timestamp": dates, "open": dn_close, "high": dn_close * 1.01, "low": dn_close * 0.99, "close": dn_close})

        mb = calcular_market_breadth({"VALE3": df_up, "PETR3": df_dn})
        self.assertEqual(mb["ativos_analisados"], 2)
        self.assertEqual(mb["advancing"], 1)
        self.assertEqual(mb["declining"], 1)
        self.assertAlmostEqual(mb["pct_acima_mm200"], 50.0)

        with tempfile.TemporaryDirectory() as tmp:
            csv_p = Path(tmp) / "tv.csv"
            df_up.rename(columns={"timestamp": "time"}).to_csv(csv_p, index=False)
            loaded = carregar_csv_tradingview(csv_p)
            self.assertEqual(len(loaded), n)

    def test_b3_avista_config_e_view_export(self) -> None:
        cfg = BacktestConfig.for_market("b3_avista", interval="1d")
        self.assertEqual(cfg.currency, "BRL")
        self.assertAlmostEqual(cfg.fee_rate, 0.0003)
        self.assertGreater(cfg.cash_yield_annual_pct, 0.0)

        with tempfile.TemporaryDirectory() as tmp:
            out = build_dinero_view_html(Path(tmp) / "view.html")
            self.assertTrue(out.exists())
            txt = out.read_text(encoding="utf-8")
            self.assertIn("Dinero View", txt)
            self.assertIn('id="tutorialBtn"', txt)

    def test_cli_tutorial_b3_e_grafico(self) -> None:
        for cmd in ("tutorial", "b3", "grafico"):
            r = subprocess.run([sys.executable, str(ROOT / "cli.py"), cmd], capture_output=True, text=True, check=True)
            self.assertEqual(r.returncode, 0)


    def test_validar_carteira_b3_cdi_multi_classe(self) -> None:
        from quant_lab.b3 import validar_carteira_b3_cdi
        from quant_lab.brasil import carregar_base_brasil_congelada

        selic_df = carregar_base_brasil_congelada()
        dates = pd.to_datetime(selic_df["data"], utc=True)
        n = len(dates)
        s1 = pd.DataFrame({"timestamp": dates, "open": np.linspace(300, 390, n), "high": np.linspace(302, 393, n), "low": np.linspace(298, 387, n), "close": np.linspace(300, 390, n)})
        s2 = pd.DataFrame({"timestamp": dates, "open": np.linspace(90, 112, n), "high": np.linspace(91, 113, n), "low": np.linspace(89, 111, n), "close": np.linspace(90, 112, n)})
        res = validar_carteira_b3_cdi({"IVVB11": s1, "B5P211": s2}, selic_df)
        self.assertTrue(res["disponivel"])
        self.assertEqual(len(res["carteiras"]), 3)
        self.assertEqual(res["carteiras"][0]["nome"], "selic_100_b3")

if __name__ == "__main__":
    unittest.main()
