"""Datas marcadas no gráfico: cada uma com fonte, e a variação sai sempre dos preços do painel."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

RAIZ = Path(__file__).resolve().parents[1]
HTML = TEMPLATE.read_text(encoding="utf-8")
EVENTOS = json.loads((RAIZ / "validacao" / "eventos.json").read_text(encoding="utf-8"))
ATIVOS = {"BTCBRL", "USDTBRL", "BOVA11", "IVVB11", "GOLD11", "B5P211"}


class TestArquivo(unittest.TestCase):
    def test_todo_evento_tem_data_texto_e_fonte(self) -> None:
        self.assertEqual([e["data"] for e in EVENTOS], sorted(e["data"] for e in EVENTOS))
        for e in EVENTOS:
            self.assertRegex(e["data"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertRegex(e["url"], r"^https://")
            self.assertTrue(e["titulo"] and e["texto"] and e["fonte"], e)
            self.assertTrue(e["ativos"] and set(e["ativos"]) <= ATIVOS, e)

    def test_numero_de_preco_nao_e_escrito_a_mao(self) -> None:
        for e in EVENTOS:
            self.assertNotIn("%", e["titulo"] + e["texto"])


class TestNoGrafico(unittest.TestCase):
    datas = ["2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07"]
    precos = [100, 110, 99, 99]

    def _doAtivo(self, eventos: list[dict], ativo: str = "BOVA11") -> list[dict]:
        return _rodar_js(["eventosDoAtivo"], f"return eventosDoAtivo({json.dumps(eventos)}, '{ativo}', {self.datas}, {self.precos});")

    def test_variacao_e_contra_o_fechamento_anterior(self) -> None:
        r = self._doAtivo([{"data": "2026-10-05", "ativos": ["BOVA11"]}])
        self.assertEqual([(x["i"], x["n"]) for x in r], [(1, 1)])
        self.assertAlmostEqual(r[0]["varia"], 10.0)

    def test_evento_de_dois_dias_soma_os_dois(self) -> None:
        r = self._doAtivo([{"data": "2026-10-05", "ate": "2026-10-06", "ativos": ["BOVA11"]}])
        self.assertAlmostEqual(r[0]["varia"], -1.0)

    def test_so_entra_no_ativo_certo_e_em_dia_com_preco(self) -> None:
        ev = [{"data": "2026-10-02", "ativos": ["BOVA11"]},  # primeiro dia: não há dia anterior
              {"data": "2026-10-04", "ativos": ["BOVA11"]}, {"data": "2026-10-05", "ativos": ["GOLD11"]},
              {"data": "2026-10-07", "ate": "2026-10-08", "ativos": ["BOVA11"]}]
        self.assertEqual(self._doAtivo(ev), [])
        self.assertEqual(_rodar_js(["eventosDoAtivo"], "return eventosDoAtivo(undefined, 'BOVA11', ['2026-10-05'], [1]);"), [])

    def test_painel_mostra_a_lista_e_nao_afirma_causa(self) -> None:
        self.assertIn('data-ov="eventos"', HTML)
        self.assertIn('id="eventosLista"', HTML)
        self.assertIn("não prova que um causou o outro", HTML)
        self.assertTrue(re.search(r'rel="noopener', HTML))


if __name__ == "__main__":
    unittest.main()
