import unittest

import pandas as pd

from quant_lab.cambio import comparar_cambio


class TestCambio(unittest.TestCase):
    def setUp(self):
        self.bcb = pd.DataFrame(
            {"ptax_venda": [5.0, 5.1, 4.5], "selic_pct_dia": [1.0, 1.0, 9.0]},
            index=["2024-01-02", "2024-01-03", "2024-01-04"],
        )
        self.bills = pd.DataFrame({"issue_date": ["2024-01-02", "2024-01-03"],
                                   "maturity_date": ["2024-01-03", "2024-01-04"],
                                   "price_per100": [99., 98.]})

    def test_cambio_juros_conversoes_e_datas(self):
        r = comparar_cambio(self.bcb, self.bills, 1.0)
        juros = (100 / 99) * (100 / 98)
        self.assertAlmostEqual(r["selic_acumulada_pct"], 2.01)
        self.assertAlmostEqual(r["titulos_em_brl_pct"], (0.9 * juros * .99**2 - 1) * 100)
        self.assertAlmostEqual(r["dolar_em_brl_pct"], (0.9 * .99**2 - 1) * 100)
        self.assertAlmostEqual(r["ptax_para_empatar_selic"] / 5 * juros * .99**2, 1.0201)

    def test_rolagem_com_lacuna(self):
        self.bills.loc[1, "issue_date"] = "2024-01-01"
        with self.assertRaises(ValueError):
            comparar_cambio(self.bcb, self.bills)
