"""Comparador do dinheiro seguro: CDB, LCI/LCA (antes e depois da Lei 15.588/2026) e Tesouro IPCA+, já com imposto."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

FUNCOES = ["aliquotaRendaFixa", "retornoAnual", "compararRendaFixa"]
BASE = "{ valor: 10000, meses: 12, cdiDia: 0.0005, cdbPct: 100, lciPct: 90, lciNova: true, ipcaTaxa: NaN, inflacao: NaN }"


def _comparar(mudancas: str = "{}") -> dict:
    return _rodar_js(FUNCOES, f"return compararRendaFixa({{ ...{BASE}, ...{mudancas} }});")


class TestComparador(unittest.TestCase):
    def test_cdb_paga_a_tabela_regressiva(self) -> None:
        for meses, aliquota in ((3, 0.225), (6, 0.20), (12, 0.175), (24, 0.15)):  # 6 meses = 182,5 dias
            cdb = _comparar(f"{{ meses: {meses} }}")["opcoes"][0]
            ganho = 10000 * (1.0005 ** (21 * meses) - 1)
            self.assertAlmostEqual(cdb["imposto"], ganho * aliquota, places=6)
            self.assertAlmostEqual(cdb["liquido"], 10000 + ganho * (1 - aliquota), places=6)

    def test_lci_nova_paga_5_e_a_antiga_e_isenta(self) -> None:
        ganho = 10000 * (1.00045**252 - 1)
        self.assertAlmostEqual(_comparar()["opcoes"][1]["imposto"], ganho * 0.05, places=6)
        self.assertEqual(_comparar("{ lciNova: false }")["opcoes"][1]["imposto"], 0)

    def test_cdb_equivalente_empata_com_a_lci(self) -> None:
        r = _comparar()
        igual = _comparar(f"{{ cdbPct: {r['cdbEquivalente']!r} }}")["opcoes"]
        self.assertAlmostEqual(igual[0]["liquido"], igual[1]["liquido"], places=4)
        self.assertGreater(r["cdbEquivalente"], 90)

    def test_ipca_so_aparece_com_taxa_e_inflacao(self) -> None:
        self.assertEqual(len(_comparar()["opcoes"]), 2)
        self.assertEqual(len(_comparar("{ ipcaTaxa: 7 }")["opcoes"]), 2)
        ipca = _comparar("{ ipcaTaxa: 7, inflacao: 4, meses: 24 }")["opcoes"][2]
        ganho = 10000 * ((1.07 * 1.04) ** 2 - 1)
        # Custódia da B3: 0,20% ao ano sobre o saldo, somada mês a mês.
        custodia = sum(10000 * (1.07 * 1.04) ** ((m + 0.5) / 12) * 0.002 / 12 for m in range(24))
        self.assertAlmostEqual(ipca["custodia"], custodia, places=1)
        self.assertAlmostEqual(ipca["imposto"], ganho * 0.15, places=6)
        self.assertAlmostEqual(ipca["liquido"], 10000 + ganho * 0.85 - ipca["custodia"], places=6)
        parado = _comparar("{ ipcaTaxa: 0, inflacao: 0 }")["opcoes"][2]
        self.assertAlmostEqual(parado["liquido"], 9980, places=6)

    def test_entrada_invalida_nao_da_resultado(self) -> None:
        for m in ("{ valor: 0 }", "{ valor: NaN }", "{ meses: 0 }", "{ cdbPct: NaN }", "{ lciPct: -1 }", "{ cdiDia: 0 }"):
            self.assertIsNone(_comparar(m), m)

    def test_botao_dos_formularios_e_legivel_no_tema_claro(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn('<button class="btn active" type="submit">Comparar</button>', html)
        self.assertIn("body.light-theme .btn.active,", html)

    def test_avisos_de_prazo_fgc_e_renovacao(self) -> None:
        trecho = re.search(r'(?s)<dialog id="rendaDialog".*?</dialog>', TEMPLATE.read_text(encoding="utf-8")).group(0)
        for frase in ("prazo mínimo", "conglomerado", "R$ 1 milhão", "renovação automática", 'max="1000000000"'):
            self.assertIn(frase, trecho)

    def test_texto_cita_a_regra_e_nao_indica_compra(self) -> None:
        trecho = re.search(r'(?s)<dialog id="rendaDialog".*?</dialog>', TEMPLATE.read_text(encoding="utf-8")).group(0).lower()
        for frase in ("não é recomendação", "31/12/2026", "fgc", "antes do vencimento"):
            self.assertIn(frase, trecho)
        for palavra in ("compre", "invista", "recomendamos"):
            self.assertNotIn(palavra, trecho)


if __name__ == "__main__":
    unittest.main()
