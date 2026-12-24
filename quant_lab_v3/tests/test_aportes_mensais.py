"""Aportes mensais no comparador do dinheiro seguro: cada depósito rende e paga imposto pelo seu próprio prazo."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_expectativas import FOCUS
from tests.test_painel_correcoes import TEMPLATE, _rodar_js

FUNCOES = ["aliquotaRendaFixa", "retornoAnual", "compararRendaFixa"]
BASE = "{ valor: 10000, mensal: 500, meses: 24, cdiDia: 0.0005, cdbPct: 100, lciPct: 90, lciNova: true, ipcaTaxa: 7, inflacao: 4 }"


def _comparar(mudancas: str = "{}") -> dict:
    return _rodar_js(FUNCOES, f"return compararRendaFixa({{ ...{BASE}, ...{mudancas} }});")


def _aliquota(meses: int) -> float:
    dias = meses / 12 * 365
    return 0.225 if dias <= 180 else 0.20 if dias <= 360 else 0.175 if dias <= 720 else 0.15


class TestAportesMensais(unittest.TestCase):
    def test_cada_deposito_paga_o_imposto_do_seu_prazo(self) -> None:
        cdb, lci, ipca = _comparar()["opcoes"]
        lotes = [(10000, 24)] + [(500, 24 - k) for k in range(1, 24)]
        ganhos = [(v * (1.0005 ** (21 * m) - 1), m) for v, m in lotes]
        imposto = sum(g * _aliquota(m) for g, m in ganhos)
        self.assertAlmostEqual(cdb["imposto"], imposto, places=6)
        self.assertAlmostEqual(cdb["liquido"], 10000 + 23 * 500 + sum(g for g, _ in ganhos) - imposto, places=6)
        self.assertAlmostEqual(lci["imposto"], 0.05 * sum(v * (1.00045 ** (21 * m) - 1) for v, m in lotes), places=6)
        self.assertAlmostEqual(ipca["imposto"], sum(v * ((1.07 * 1.04) ** (m / 12) - 1) * _aliquota(m) for v, m in lotes), places=6)

    def test_total_guardado_e_sem_mensal_nada_muda(self) -> None:
        self.assertEqual(_comparar()["investido"], 10000 + 23 * 500)
        zero = _comparar("{ mensal: 0 }")
        self.assertEqual(zero, _comparar("{ mensal: undefined }"))
        self.assertEqual(zero["investido"], 10000)
        self.assertAlmostEqual(zero["opcoes"][0]["anualLiq"], ((zero["opcoes"][0]["liquido"] / 10000) ** 0.5 - 1) * 100, places=6)

    def test_lci_antiga_so_isenta_o_primeiro_deposito(self) -> None:
        # Os depósitos seguintes já são títulos emitidos a partir de 2027 e pagam 5%.
        lci = _comparar("{ lciNova: false }")["opcoes"][1]
        self.assertAlmostEqual(lci["imposto"], 0.05 * sum(500 * (1.00045 ** (21 * m) - 1) for m in range(1, 24)), places=6)

    def test_retorno_ao_ano_considera_quando_o_dinheiro_entrou(self) -> None:
        for o in _comparar()["opcoes"]:
            r = (1 + o["anualLiq"] / 100) ** (1 / 12)
            self.assertAlmostEqual(10000 * r**24 + sum(500 * r**m for m in range(1, 24)), o["liquido"], places=3)

    def test_cdb_equivalente_empata_com_aportes(self) -> None:
        r = _comparar()
        igual = _comparar(f"{{ cdbPct: {r['cdbEquivalente']!r} }}")["opcoes"]
        self.assertAlmostEqual(igual[0]["liquido"], igual[1]["liquido"], places=3)

    def test_aporte_invalido_nao_da_resultado(self) -> None:
        self.assertIsNone(_comparar("{ mensal: -1 }"))
        self.assertIsNone(_comparar("{ mensal: NaN }"))

    def test_cenario_de_juros_usa_a_taxa_do_prazo_de_cada_deposito(self) -> None:
        corpo = f"const e = desde => cdiEsperado({{ meses: 24, desde, focus: {json.dumps(FOCUS)}, hoje: '2026-12-31' }}); return [0, 12, 23].map(e);"
        inteiro, segundo_ano, ultimo_mes = (((1 + d) ** 252 - 1) * 100 for d in _rodar_js(["cdiEsperado"], corpo))
        self.assertGreater(inteiro, segundo_ano)
        self.assertAlmostEqual(segundo_ano, 11.775, delta=0.02)
        self.assertAlmostEqual(ultimo_mes, 10.97, delta=0.03)
        r = _rodar_js(["cdiEsperado", *FUNCOES], f"return compararRendaFixa({{ ...{BASE}, cdiDia: k => k ? 0.0004 : 0.0005 }}).opcoes[0];")
        ganhos = [(10000 * (1.0005 ** (21 * 24) - 1), 24)] + [(500 * (1.0004 ** (21 * m) - 1), m) for m in range(1, 24)]
        self.assertAlmostEqual(r["imposto"], sum(g * _aliquota(m) for g, m in ganhos), places=6)

    def test_tela_explica_os_aportes(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn('id="rendaMensal"', html)
        trecho = html[html.index("function notaImposto("):html.index("document.getElementById('rendaBtn')")]
        for frase in ("Você guarda", "cada depósito", "prazo mínimo de 6 meses",
                      "A isenção vale só para o primeiro depósito", "a mesma taxa em todos os depósitos"):
            self.assertIn(frase, trecho)

    def test_textos_de_prazo_curto_e_de_2027(self) -> None:
        def notas(meses: int, mensal: str, nova: str = "false") -> str:
            return _rodar_js(["notaImposto"], f"return notaImposto({{ meses: {meses}, lciNova: {nova} }}, {mensal}, {0.225 if meses < 6 else 0.175}, v => v.toFixed(1).replace('.', ','));")

        for mensal in ("true", "false"):
            self.assertIn("não há LCI ou LCA nova", notas(3, mensal))
            self.assertNotIn("não há LCI ou LCA nova", notas(6, mensal))
        self.assertIn("todos os depósitos pagam 22,5%", notas(3, "true"))
        self.assertIn("os últimos, 22,5%", notas(24, "true"))
        self.assertNotIn("A isenção vale só", notas(24, "true", "true"))
        opcao = "return [opcaoLciAntiga('2026-12-31'), opcaoLciAntiga('2027-01-01')];"
        antes, depois = _rodar_js(["opcaoLciAntiga"], opcao)
        self.assertEqual(antes, "Até 31/12/2026 (sem imposto)")
        self.assertIn("Já tenho", depois)


if __name__ == "__main__":
    unittest.main()
