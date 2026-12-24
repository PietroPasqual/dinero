"""Juros e inflação esperados pelo mercado (Focus, Banco Central) no comparador do dinheiro seguro."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

FOCUS = {"data": "2026-12-31", "meta": 13.75, "selic": {"2027": 12.75, "2028": 11.0}, "ipca": {"2027": 5.38, "2028": 4.07}}


def _esperado(meses: int, focus=FOCUS, hoje: str = "2026-12-31") -> float | None:
    dia = _rodar_js(["cdiEsperado"], f"return cdiEsperado({{ meses: {meses}, focus: {json.dumps(focus)}, hoje: '{hoje}' }});")
    return None if dia is None else ((1 + dia) ** 252 - 1) * 100


class TestCdiEsperado(unittest.TestCase):
    def test_juros_parados_dao_o_cdi_de_hoje(self) -> None:
        self.assertAlmostEqual(_esperado(36, {**FOCUS, "selic": {"2027": 13.75, "2028": 13.75}}), 13.65, places=6)

    def test_segue_a_previsao_e_depois_repete_o_ultimo_ano(self) -> None:
        self.assertAlmostEqual(_esperado(12), 13.15, delta=0.01)  # de 13,65 a 12,65
        self.assertAlmostEqual(_esperado(24), (13.15 + 11.775) / 2, delta=0.02)
        self.assertAlmostEqual(_esperado(240), 10.9 + (13.15 + 11.775 - 21.8) / 20, delta=0.03)

    def test_sem_previsao_ou_previsao_velha_nao_da_cenario(self) -> None:
        self.assertIsNone(_esperado(12, None))
        self.assertIsNone(_esperado(12, {**FOCUS, "selic": {}}))
        self.assertIsNone(_esperado(12, hoje="2027-04-15"))


class TestDadosDoFocus(unittest.TestCase):
    def test_resposta_do_banco_central_vira_medianas_por_ano(self) -> None:
        from quant_lab.expectativas import resumir

        linhas = [{"Data": d, "DataReferencia": a, "Mediana": m, "baseCalculo": b} for d, a, m, b in (
            ("2026-12-18", "2027", 12.75, 0), ("2026-12-18", "2027", 12.0, 1), ("2026-12-18", "2028", 11.0, 0),
            ("2026-12-17", "2027", 13.0, 0), ("2026-12-18", "2026", 13.75, 0))]
        self.assertEqual(resumir(linhas), ("2026-12-18", {"2027": 12.75, "2028": 11.0}))
        with self.assertRaises(ValueError):
            resumir([])

    def test_fica_com_a_previsao_mais_nova_e_mantem_o_historico_de_erro(self) -> None:
        from quant_lab.expectativas import mais_recente

        salvo = {**FOCUS, "data": "2026-12-18", "erro": {"1": 2.1}}
        novo = {**FOCUS, "data": "2027-01-08", "meta": 13.5}
        self.assertEqual(mais_recente(salvo, None, None), salvo)
        self.assertEqual(mais_recente(salvo, None, novo), {**novo, "erro": {"1": 2.1}})
        self.assertEqual(mais_recente(salvo, novo, None)["data"], "2027-01-08")
        self.assertEqual(mais_recente(salvo, None, {**novo, "data": "2026-01-01"})["data"], "2026-12-18")

    def test_arquivo_salvo_e_painel_tem_a_previsao_e_o_erro_medido(self) -> None:
        salvo = json.loads((RAIZ / "validacao" / "focus.json").read_text(encoding="utf-8"))
        self.assertEqual(set(salvo["erro"]), {"1", "2", "3"})
        self.assertTrue(all(e["n"] >= 20 and e["medio"] > 0 for e in salvo["erro"].values()))
        docs = (RAIZ.parent / "docs" / "index.html").read_text(encoding="utf-8")
        dados = json.loads(re.search(r"(?m)^const EMBEDDED_DATA = (\{[^\n]+\});$", docs).group(1))
        self.assertTrue({"data", "meta", "selic", "ipca", "erro"} <= set(dados["focus"]))
        self.assertGreaterEqual(dados["focus"]["data"], salvo["data"])

    def test_texto_diz_que_a_previsao_erra(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        trecho = html[html.index("function textoJuros("):html.index("function mostrarRenda(")]
        for frase in ("Focus", "costuma errar", "em média"):
            self.assertIn(frase, trecho)


if __name__ == "__main__":
    unittest.main()
