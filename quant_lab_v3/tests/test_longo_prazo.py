"""Carteiras simples no longo prazo: contas congeladas, reproduzíveis e sem indicar compra."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ), str(RAIZ / "validacao")]

import medir_longo_prazo as lp
from tests.test_painel_correcoes import TEMPLATE, _rodar_js

ARQUIVO = RAIZ / "validacao" / "longo_prazo.json"


class TestContas(unittest.TestCase):
    def test_so_caixa_e_igual_ao_cdi(self) -> None:
        idx = pd.period_range("2000-08", periods=25, freq="M").astype(str)
        base = pd.DataFrame({"cdi": [1.01**i for i in range(25)], "ibov": [1.0] * 25, "sp": [1.0] * 25, "ouro": [1.0] * 25}, index=idx)
        s = lp.carteira(base, {})
        self.assertAlmostEqual(s.iloc[-1], 1.01**24, places=9)
        self.assertAlmostEqual(lp.anual(s), (1.01**12 - 1) * 100, places=9)

    def test_ajuste_anual_volta_aos_pesos_em_dezembro(self) -> None:
        idx = ["2000-11", "2000-12", "2001-01"]
        base = pd.DataFrame({"cdi": [1.0, 1.0, 1.0], "ibov": [1.0, 2.0, 4.0], "sp": 1.0, "ouro": 1.0}, index=idx)
        s = lp.carteira(base, {"ibov": 0.5}, custo_anual={})
        self.assertAlmostEqual(s.iloc[1], 1.5)
        self.assertAlmostEqual(s.iloc[2], 1.5 * (0.5 + 0.5 * 2))  # sem o ajuste daria 2,5

    def test_custo_anual_reduz_o_retorno(self) -> None:
        idx = pd.period_range("2000-08", periods=13, freq="M").astype(str)
        base = pd.DataFrame({"cdi": 1.0, "ibov": 1.0, "sp": 1.0, "ouro": 1.0}, index=idx)
        self.assertAlmostEqual(lp.anual(lp.carteira(base, {"sp": 1.0}, custo_anual={"sp": 1.0})), -1.0, places=6)


class TestArquivoCongelado(unittest.TestCase):
    dados = json.loads(ARQUIVO.read_text(encoding="utf-8")) if ARQUIVO.exists() else None

    def test_json_sai_exatamente_do_csv_congelado(self) -> None:
        self.assertEqual(lp.resumir(lp.ler_base()), self.dados)

    def test_inclui_a_decada_ruim_e_o_caixa_puro(self) -> None:
        nomes = [c["nome"] for c in self.dados["carteiras"]]
        self.assertEqual(nomes[0], "Só CDI")
        self.assertEqual(self.dados["periodos"][0][:2], ["2000-08", "2010-08"])
        for c in self.dados["carteiras"]:
            self.assertEqual(len(c["periodos"]), len(self.dados["periodos"]))
            self.assertLessEqual(c["queda"], 0)


class TestPainel(unittest.TestCase):
    def test_tabela_traz_todas_as_carteiras(self) -> None:
        dados = json.loads(ARQUIVO.read_text(encoding="utf-8"))
        html = _rodar_js(["tabelaLongoPrazo", "fmtPct"], "return tabelaLongoPrazo(EMBEDDED_DATA.longoPrazo)", {"longoPrazo": dados})
        self.assertEqual(html.count("<tr>"), 2 * (len(dados["carteiras"]) + 1))
        self.assertIn("2000 a 2010", html)

    def test_sem_dados_avisa_em_vez_de_quebrar(self) -> None:
        self.assertIn("Ainda não há", _rodar_js(["tabelaLongoPrazo", "fmtPct"], "return tabelaLongoPrazo(undefined)"))

    def test_texto_nao_indica_compra(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        trecho = re.search(r'(?s)<dialog id="longoDialog".*?</dialog>', html).group(0).lower()
        self.assertIn("não é recomendação", trecho)
        for palavra in ("compre", "invista", "recomendamos"):
            self.assertNotIn(palavra, trecho)


if __name__ == "__main__":
    unittest.main()
