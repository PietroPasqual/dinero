"""Erros achados na auditoria do site: aporte sem o ativo, período por pregões, números em formato inglês, busca."""

from __future__ import annotations

import json
import re
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

HTML = TEMPLATE.read_text(encoding="utf-8")


def _salvo(**mudancas):
    dados = {"active": True, "date": "2025-06-02", "amount": 10000, "customPrice": 135, "asset": "BOVA11", **mudancas}
    return _rodar_js(["compraValida", "comprasSalvas"], f"return comprasSalvas({json.dumps(json.dumps(dados))})[0] || null;")


def _funcao(nome: str) -> str:
    return re.search(rf"(?ms)^function {nome}\(.*?^\}}$", HTML).group(0)


class TestAporteGuardaOAtivo(unittest.TestCase):
    def test_volta_com_o_mesmo_ativo_valor_e_preco(self) -> None:
        a = _salvo()
        self.assertEqual((a["asset"], a["date"], a["amount"], a["customPrice"]), ("BOVA11", "2025-06-02", 10000, 135))

    def test_dado_estragado_e_ignorado(self) -> None:
        for m in ({"date": 20250602}, {"date": True}, {"date": "02/06/2025"}, {"amount": -50}, {"amount": 1e300},
                  {"amount": None}, {"customPrice": -3}, {"customPrice": "abc"}, {"active": False}):
            self.assertIsNone(_salvo(**m), m)
        self.assertIsNone(_rodar_js(["compraValida", "comprasSalvas"], "return ['{', 'null', '[]', '3', null].flatMap(t => comprasSalvas(t))[0] || null;"))

    def test_nao_calcula_com_o_preco_de_outro_ativo(self) -> None:
        def motivo(compra: dict, csv: str | None = None) -> str:
            return _rodar_js(["compraSemSerie"], f"return compraSemSerie({json.dumps(compra)}, {json.dumps(csv)});", {"extraAssets": {"BOVA11": {}}})

        # Cada compra usa a série do próprio ativo, qualquer que seja o ativo aberto no topo.
        self.assertIn("serieDe(c.asset)", _funcao("calcularCompras"))
        self.assertIn("serieDe: serieDoAtivo", _funcao("computeAporteMetrics"))
        for ativo in ("BOVA11", "BTCBRL", "USDTBRL"):
            self.assertEqual(motivo({"asset": ativo}), "")
        self.assertIn("XPTO3", motivo({"asset": "XPTO3"}))
        self.assertIn("não tem preços", motivo({"asset": "constructor"}))
        self.assertIn("sem o ativo", motivo({"asset": None}))
        self.assertEqual(motivo({"asset": "CUSTOM", "csv": "vale.csv"}, "vale.csv"), "")
        self.assertIn("vale.csv", motivo({"asset": "CUSTOM", "csv": "vale.csv"}, "itub.csv"))
        self.assertIn("vale.csv", motivo({"asset": "CUSTOM", "csv": "vale.csv"}))

    def test_texto_diz_qual_preco_foi_usado(self) -> None:
        corpo = _funcao("computeAporteMetrics") + _funcao("renderCompras")
        for frase in ("fechamento de", "preço informado", "não inclui a taxa"):
            self.assertIn(frase, corpo)
        self.assertNotIn("O gráfico foi focado", corpo)
        self.assertNotIn("aporteTime", HTML)

    def test_salvo_adulterado_nao_quebra_a_pagina(self) -> None:
        self.assertIsNone(_salvo(asset="CUSTOM", csv=None))
        self.assertIn("!compraSemSerie(ultima, null)", HTML[HTML.index("window.addEventListener('load'"):])

    def test_sem_data_nao_troca_o_aporte_salvo(self) -> None:
        trecho = HTML[HTML.index("getElementById('applyAporteBtn').addEventListener"):HTML.index("state.compras.push(nova)")]
        self.assertIn("if (!campoData.reportValidity()", trecho)
        self.assertRegex(HTML, r'<input id="aporteDate"[^>]* required')


class TestPeriodoENumeros(unittest.TestCase):
    def test_periodo_conta_dias_corridos(self) -> None:
        dias = [date(2026, 12, 23) - timedelta(days=i) for i in range(729)][::-1]
        uteis = [d for d in dias if d.weekday() < 5]
        for n in (30, 90, 180, 365):
            i, j = _rodar_js(["inicioPeriodo"], f"return [inicioPeriodo({json.dumps([str(d) for d in uteis])}, {n}), inicioPeriodo({json.dumps([str(d) for d in dias])}, {n})];")
            self.assertEqual(uteis[i], min(d for d in uteis if d > date(2026, 12, 23) - timedelta(days=n)))
            self.assertEqual(j, 729 - n)
        self.assertEqual(_rodar_js(["inicioPeriodo"], "return [inicioPeriodo(['1','2','3','4'], 3), inicioPeriodo(['2026-01-01','2026-01-02'], 30)];"), [1, 0])

    def test_precos_no_formato_brasileiro(self) -> None:
        r = _rodar_js(["precoTela"], "return [[118.859, 2], [164.69, 2], [5.6568, 4], [267667.4, 0]].map(([v, d]) => precoTela(v, d));")
        self.assertEqual(r, ["118,86", "164,69", "5,6568", "267.667"])
        self.assertIn("precoTela(", _funcao("updateHud"))
        self.assertIn("precoTela(", _funcao("renderMainPane"))
        self.assertIn("toFixed(4).replace('.', ',')", _funcao("updateHud"))

    def test_datas_no_formato_brasileiro(self) -> None:
        r = _rodar_js(["dataBr"], "return ['2026-12-23', '2026-12-23 10:00', '17'].map(dataBr);")
        self.assertEqual(r, ["23/12/2026", "23/12/2026 10:00", "17"])
        self.assertIn("dataBr(", _funcao("updateHud"))
        self.assertIn("dataBr(", _funcao("renderAll"))
        self.assertNotIn("fillText(dates[idx]", HTML)
        self.assertIn("quandoCaiu(m.maxDd, m.maxDdDate)", HTML)

    def test_carteiras_acompanham_o_capital(self) -> None:
        trecho = HTML[HTML.index("getElementById('capSlider').addEventListener"):HTML.index("getElementById('feeSlider').addEventListener")]
        self.assertIn("renderBrazilianPortfolios();", trecho)


class TestBuscaECatalogo(unittest.TestCase):
    def test_catalogo_nao_pede_csv_do_que_ja_esta_no_painel(self) -> None:
        corpo = _funcao("renderB3Catalog")
        self.assertIn("extraAssets", corpo)
        self.assertIn("Ver no gráfico", corpo)

    def test_busca_abre_o_ativo_avisa_quando_nao_acha_e_aceita_enter(self) -> None:
        corpo = _funcao("buildCmdEntries")
        for palavra in ("aporte", "CSV", "tutorial", "imposto"):
            self.assertIn(palavra, corpo)
        self.assertIn("selectAssetQuick(b.ticker)", corpo)
        self.assertIn("Nada encontrado", _funcao("renderCmdList"))
        self.assertNotIn("slice(0, 12)", _funcao("renderCmdList"))
        self.assertIn("e.key === 'Enter'", HTML[HTML.index("getElementById('cmdInput').addEventListener('keydown'"):][:200])

    def test_controles_tem_nome_para_leitor_de_tela(self) -> None:
        for i in ("capSlider", "feeSlider", "maxWSlider"):
            self.assertRegex(HTML, rf'<input id="{i}"[^>]*aria-label="')


if __name__ == "__main__":
    unittest.main()
