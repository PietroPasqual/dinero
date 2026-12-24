"""Questionário "Quanto posso arriscar?": limite pela pior queda registrada, sem indicar compra."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant_lab.view_export import _piores_quedas
from tests.test_painel_correcoes import TEMPLATE, _rodar_js

OK = "{ dividaCara: false, reservaMeses: 6, prazoAnos: 6, perdaMaxPct: 10, quedaPct: -40 }"


class TestLimiteDeRisco(unittest.TestCase):
    def _limite(self, mudancas: str = "{}") -> dict:
        return _rodar_js(["limiteRisco"], f"return limiteRisco({{ ...{OK}, ...{mudancas} }});")

    def test_limite_faz_a_pior_queda_caber_na_perda_aceita(self) -> None:
        self.assertEqual(self._limite(), {"pct": 25, "motivo": None})  # 25% x queda de 40% = perda de 10%

    def test_arredonda_para_baixo_e_nunca_passa_da_metade(self) -> None:
        self.assertEqual(self._limite("{ quedaPct: -74.3 }")["pct"], 13)
        self.assertEqual(self._limite("{ quedaPct: -5 }")["pct"], 50)
        self.assertEqual(self._limite("{ perdaMaxPct: 100, prazoAnos: 3 }")["pct"], 25)

    def test_divida_reserva_e_prazo_curto_zeram(self) -> None:
        for mudanca, motivo in (("{ dividaCara: true }", "divida"), ("{ dividaCara: null }", "divida"), ("{ reservaMeses: 3 }", "reserva"), ("{ prazoAnos: 1 }", "prazo")):
            self.assertEqual(self._limite(mudanca), {"pct": 0, "motivo": motivo})

    def test_prazo_medio_usa_metade(self) -> None:
        self.assertEqual(self._limite("{ prazoAnos: 3 }"), {"pct": 12, "motivo": None})

    def test_resposta_invalida_ou_sem_queda_nao_libera_risco(self) -> None:
        for mudanca in ("{ perdaMaxPct: NaN }", "{ perdaMaxPct: -5 }", "{ perdaMaxPct: 0 }", "{ quedaPct: 0 }", "{ quedaPct: NaN }"):
            self.assertEqual(self._limite(mudanca)["pct"], 0, mudanca)

    def test_texto_nao_indica_compra(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        trecho = html[html.index('<dialog id="perfilDialog"'):]
        trecho = trecho[:trecho.index("</dialog>")].lower()
        self.assertIn("não é recomendação", trecho)
        for palavra in ("compre", "invista", "recomendamos"):
            self.assertNotIn(palavra, trecho)


class TestPioresQuedas(unittest.TestCase):
    def test_quedas_longas_estao_congeladas_com_fonte_e_periodo(self) -> None:
        quedas = _piores_quedas()
        self.assertEqual(set(quedas), {"BTCBRL", "USDTBRL", "BOVA11", "IVVB11", "GOLD11"})
        for ativo, q in quedas.items():
            self.assertTrue(-100 < q["pct"] < 0, ativo)
            self.assertLess(q["pico"], q["vale"], ativo)
            self.assertTrue(q["base"], ativo)

    def test_queda_nova_do_grafico_supera_a_historica(self) -> None:
        def serie(*c: float) -> dict:
            return {"dates": ["2027-01-01", "2027-01-02", "2027-01-03"], "ohlc": {"c": list(c)}}

        hist = {"pct": -29.8, "pico": "2008-10-08", "vale": "2008-10-31", "base": "ouro"}
        emb = {"quedas": {"GOLD11": hist, "BOVA11": hist}, "extraAssets": {
            "GOLD11": serie(100, 95, 90), "BOVA11": serie(100, 110, 44), "B5P211": serie(100, 99, 98)}}
        r = _rodar_js(["piorQueda"], "return ['GOLD11', 'BOVA11', 'B5P211'].map(piorQueda);", emb)
        self.assertEqual(r[0], hist)
        self.assertAlmostEqual(r[1]["pct"], -60.0)
        self.assertEqual((r[1]["pico"], r[1]["vale"]), ("2027-01-02", "2027-01-03"))
        self.assertEqual(r[1]["base"], "gráfico do ativo")
        self.assertIsNone(r[2])  # sem histórico longo não há limite


if __name__ == "__main__":
    unittest.main()
