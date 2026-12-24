"""Testes do Ajudante de Investimentos: rebalanceamento sem venda, meta real, DARF/IOF, extrato CSV, backup JSON e higiene UX."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

HTML = TEMPLATE.read_text(encoding="utf-8")


class TestRebalanceamentoAporte(unittest.TestCase):
    def _rebal(self, aporte: float, classes: list[dict]) -> dict:
        payload = json.dumps({"aporte": aporte, "classes": classes})
        return _rodar_js(["calcularRebalanceamentoAporte"], f"return calcularRebalanceamentoAporte({payload});")

    def test_direciona_aporte_apenas_para_quem_esta_abaixo_da_meta(self) -> None:
        r = self._rebal(1000, [
            {"id": "rf", "nome": "RF", "atual": 9000, "metaPct": 60},
            {"id": "br", "nome": "BR", "atual": 0, "metaPct": 20},
            {"id": "us", "nome": "US", "atual": 0, "metaPct": 20},
        ])
        self.assertEqual(r["erro"], "")
        self.assertAlmostEqual(r["totalDepois"], 10000)
        por_id = {x["id"]: x for x in r["linhas"]}
        self.assertAlmostEqual(por_id["rf"]["aportar"], 0.0)
        self.assertAlmostEqual(por_id["br"]["aportar"], 500.0)
        self.assertAlmostEqual(por_id["us"]["aportar"], 500.0)

    def test_carteira_zerada_segue_exatamente_os_pesos_alvo(self) -> None:
        r = self._rebal(2000, [
            {"id": "rf", "nome": "RF", "atual": 0, "metaPct": 50},
            {"id": "br", "nome": "BR", "atual": 0, "metaPct": 30},
            {"id": "btc", "nome": "BTC", "atual": 0, "metaPct": 20},
        ])
        self.assertEqual(r["erro"], "")
        self.assertEqual([round(x["aportar"], 2) for x in r["linhas"]], [1000.0, 600.0, 400.0])
        self.assertEqual([round(x["depoisPct"], 2) for x in r["linhas"]], [50.0, 30.0, 20.0])

    def test_rejeita_metas_que_nao_fecham_em_100(self) -> None:
        r = self._rebal(1000, [
            {"id": "rf", "nome": "RF", "atual": 1000, "metaPct": 70},
            {"id": "br", "nome": "BR", "atual": 0, "metaPct": 20},
        ])
        self.assertIn("100%", r["erro"])


class TestMetaPatrimonial(unittest.TestCase):
    def _meta(self, inicial: float, mensal: float, anos: int, taxa: float) -> dict:
        payload = json.dumps({"inicial": inicial, "mensal": mensal, "anos": anos, "taxaRealAnual": taxa})
        return _rodar_js(["simularMetaPatrimonial"], f"return simularMetaPatrimonial({payload});")

    def test_taxa_zero_retorna_soma_exata_do_bolso(self) -> None:
        r = self._meta(10000, 500, 10, 0)
        self.assertEqual(r["erro"], "")
        self.assertAlmostEqual(r["colocado"], 70000)
        self.assertAlmostEqual(r["saldo"], 70000)
        self.assertAlmostEqual(r["ganhoReal"], 0)

    def test_juros_compostos_e_renda_sustentavel(self) -> None:
        r = self._meta(100000, 0, 10, 5.0)
        self.assertEqual(r["erro"], "")
        esperado = 100000 * (1.05 ** 10)
        self.assertAlmostEqual(r["saldo"], esperado, delta=1.0)
        self.assertAlmostEqual(r["rendaMensal4Pct"], esperado * 0.04 / 12, delta=0.5)
        self.assertAlmostEqual(r["rendaMensal35Pct"], esperado * 0.035 / 12, delta=0.5)

    def test_prazo_invalido_e_recusado(self) -> None:
        self.assertTrue(self._meta(1000, 100, 0, 4)["erro"])
        self.assertTrue(self._meta(1000, 100, 80, 4)["erro"])


class TestSimuladorDarfEIof(unittest.TestCase):
    def _darf(self, **kwargs) -> dict:
        payload = json.dumps(kwargs)
        return _rodar_js(
            ["aliquotaRendaFixa", "aliquotaIofRegressivo", "fmtBRL", "simularVendaDarf"],
            "globalThis.IOF_TABELA = [0, 96, 93, 90, 86, 83, 80, 76, 73, 70, 66, 63, 60, 56, 53, 50, 46, 43, 40, 36, 33, 30, 26, 23, 20, 16, 13, 10, 6, 3];"
            f"return simularVendaDarf({payload});",
        )

    def test_acoes_isentas_ate_20k_e_tributadas_acima_com_compensacao(self) -> None:
        isento = self._darf(tipo="acao", totalVendido=19999, lucro=3000, prejuizoAnterior=500)
        self.assertEqual((isento["ir"], isento["codigoDarf"], isento["prejuizoRestante"]), (0, None, 500))
        trib = self._darf(tipo="acao", totalVendido=25000, lucro=3000, prejuizoAnterior=1000)
        self.assertAlmostEqual(trib["ir"], 300.0)
        self.assertEqual(trib["codigoDarf"], "6015")
        self.assertAlmostEqual(trib["prejuizoRestante"], 0.0)

    def test_etf_nao_tem_isencao_de_20k_e_respeita_minimo_de_10_reais(self) -> None:
        etf = self._darf(tipo="etf_rv", totalVendido=5000, lucro=50, prejuizoAnterior=0)
        self.assertAlmostEqual(etf["ir"], 7.5)
        self.assertEqual(etf["codigoDarf"], "6015")
        self.assertTrue(etf["acumulaMinimo"])

    def test_cripto_isenta_ate_35k_e_usa_darf_1897_acima(self) -> None:
        self.assertEqual(self._darf(tipo="cripto", totalVendido=35000, lucro=4000)["ir"], 0)
        acima = self._darf(tipo="cripto", totalVendido=40000, lucro=4000)
        self.assertAlmostEqual(acima["ir"], 600.0)
        self.assertEqual(acima["codigoDarf"], "1897")

    def test_renda_fixa_aplica_iof_antes_do_ir_no_10o_dia_e_zera_iof_no_30o(self) -> None:
        dia10 = self._darf(tipo="rf", totalVendido=10100, lucro=100, dias=10)
        self.assertAlmostEqual(dia10["iof"], 66.0)
        self.assertAlmostEqual(dia10["ir"], 34.0 * 0.225)
        self.assertAlmostEqual(dia10["liquidoGanho"], 26.35)
        self.assertIsNone(dia10["codigoDarf"])
        dia30 = self._darf(tipo="rf", totalVendido=10100, lucro=100, dias=30)
        self.assertEqual(dia30["iof"], 0)
        self.assertAlmostEqual(dia30["ir"], 22.5)

    def test_campo_de_lucro_aceita_prejuizo_e_os_outros_campos_continuam_recusando(self) -> None:
        r = _rodar_js(
            ["numeroBr", "numeroComSinal", "textoNumero", "erroNumero"],
            """return {
                lucro: erroNumero('-1.500,50', -1e9, 1e9, false, true),
                valor: numeroComSinal('-1.500,50'),
                volta: numeroComSinal(textoNumero(-1500.5)),
                compra: erroNumero('-500', 10, 1e9, false, true),
            };""",
        )
        self.assertEqual((r["lucro"], r["valor"], r["volta"]), ("", -1500.5, -1500.5))
        self.assertTrue(r["compra"])

    def test_dias_da_renda_fixa_nao_viram_prejuizo_ao_trocar_o_tipo(self) -> None:
        r = _rodar_js(
            ["atualizarCampoDarf"],
            """const el = { darfTipo: { value: 'rf' }, darfExtra: { value: '0', dataset: {} },
                darfExtraLabel: { firstChild: { textContent: '' } } };
            globalThis.document = { getElementById: id => el[id] };
            const trocar = (tipo, digitado) => {
                el.darfTipo.value = tipo; atualizarCampoDarf();
                const v = el.darfExtra.value; if (digitado != null) el.darfExtra.value = digitado; return v;
            };
            return [trocar('rf', '10'), trocar('etf_rv', '700'), trocar('acao'), trocar('cripto'), trocar('rf')];""",
        )
        # dias não viram reais; o prejuízo digitado vale entre ações e ETF
        self.assertEqual(r, ["30", "0", "700", "0", "30"])

    def test_tabela_de_iof_do_painel_e_a_oficial(self) -> None:
        # Os outros testes injetam a tabela; este confere a que está de fato no painel.
        m = re.search(r"const IOF_TABELA = (\[[^\]]+\]);", HTML)
        self.assertIsNotNone(m)
        self.assertEqual(json.loads(m.group(1)), [0, 96, 93, 90, 86, 83, 80, 76, 73, 70, 66, 63, 60, 56, 53, 50, 46, 43, 40, 36,
                                                  33, 30, 26, 23, 20, 16, 13, 10, 6, 3])


class TestBackupExtratoECompliance(unittest.TestCase):
    def test_backup_json_faz_ida_e_volta_descartando_invalido(self) -> None:
        boa = {"asset": "IVVB11", "date": "2025-06-02", "amount": 2500, "customPrice": None, "csv": None}
        ruim = {"asset": "IVVB11", "date": "invalida", "amount": -50}
        r = _rodar_js(
            ["compraValida", "comprasSalvas", "serializarBackupCompras"],
            f"const txt = serializarBackupCompras({json.dumps([boa, ruim])}); return comprasSalvas(txt);",
        )
        self.assertEqual(r, [boa])

    def test_extrato_csv_gera_formato_excel_brasil(self) -> None:
        compras = [{"asset": "BOVA11", "date": "2025-06-02", "amount": 1000}]
        calc = {"linhas": [{"motivo": "", "preco": 125.0, "vale": 1200.0}], "porAtivo": {"BOVA11": {"precoMedio": 125.0}}}
        csv = _rodar_js(["serializarExtratoComprasCsv"], f"return serializarExtratoComprasCsv({json.dumps(compras)}, {json.dumps(calc)});")
        self.assertTrue(csv.startswith("\ufeffAtivo;Data;"))
        self.assertIn("BOVA11;2025-06-02;1000,00;125,0000;8,000000;1200,00;125,0000", csv)

    def test_dialogo_plano_nao_recomenda_compra_nem_usa_window_confirm(self) -> None:
        self.assertNotIn("window.confirm(", HTML)
        trecho = HTML[HTML.index('<dialog id="planoDialog"'):]
        trecho = trecho[:trecho.index("</dialog>")].lower()
        self.assertIn("não é recomendação de investimento", trecho)
        for proibida in ("compre", "invista", "recomendamos"):
            self.assertNotIn(proibida, trecho)

    def test_melhorias_ux_mobile_fouc_e_impressao_presentes(self) -> None:
        self.assertIn("viewport-fit=cover, interactive-widget=resizes-content", HTML)
        self.assertIn("@media print", HTML)
        self.assertIn('localStorage.getItem("dinero_tema")==="claro"', HTML)
        self.assertIn('id="planoBtn"', HTML)
        self.assertIn("'planoBtn'", HTML)
        self.assertIn('id="exportComprasCsvBtn"', HTML)
        self.assertIn('id="darfForm"', HTML)




class TestComecandoDoZero(unittest.TestCase):
    def test_reserva_de_emergencia_6_e_12_meses_e_concluida(self) -> None:
        r = _rodar_js(
            ["calcularReservaEmergencia"],
            """return [
                calcularReservaEmergencia({ gastoMensal: 2500, mesesAlvo: 6, atual: 0, aporteMensal: 500, cdiDia: 0.0005 }),
                calcularReservaEmergencia({ gastoMensal: 3000, mesesAlvo: 12, atual: 36000, aporteMensal: 500, cdiDia: 0.0005 }),
            ];""",
        )
        self.assertEqual(r[0]["meta"], 15000)
        self.assertEqual(r[0]["mesesSemJuros"], 30)
        self.assertLess(r[0]["mesesComCdi"], 30)
        self.assertEqual((r[1]["meta"], r[1]["falta"], r[1]["mesesComCdi"], r[1]["progressoPct"]), (36000, 0, 0, 100))

    def test_poupanca_vs_cdi_liquido_respeita_regra_dos_8_5_por_cento(self) -> None:
        # Selic alta (~14% a.a. -> ~0.00052/dia): poupança rende 0,5% a.m. e perde para 100% CDI líquido
        alto = _rodar_js(
            ["aliquotaRendaFixa", "compararPoupancaCdi"],
            "return compararPoupancaCdi({ inicial: 10000, mensal: 0, meses: 24, cdiDia: 0.00052 });",
        )
        self.assertGreater(alto["cdiLiquido"], alto["poupanca"])
        self.assertIn("0,5% ao mês", alto["regraPoupanca"])
        # Selic baixa (~6% a.a. -> ~0.00023/dia): poupança usa regra de 70% da Selic
        baixo = _rodar_js(
            ["aliquotaRendaFixa", "compararPoupancaCdi"],
            "return compararPoupancaCdi({ inicial: 10000, mensal: 0, meses: 24, cdiDia: 0.00023 });",
        )
        self.assertIn("70% da Selic", baixo["regraPoupanca"])

    def test_poupanca_e_cdi_contam_o_mesmo_prazo_para_cada_deposito(self) -> None:
        # Mesmo calendário de compararRendaFixa: 1º depósito rende 2 meses e o 2º rende 1 mês.
        r = _rodar_js(
            ["aliquotaRendaFixa", "compararPoupancaCdi"],
            "return compararPoupancaCdi({ inicial: 1000, mensal: 1000, meses: 2, cdiDia: 0.00052 });",
        )
        self.assertEqual(r["colocado"], 2000)
        self.assertAlmostEqual(r["poupanca"], 1000 * 1.005 ** 2 + 1000 * 1.005, places=6)

    def test_poupanca_soma_a_tr_como_o_banco_central(self) -> None:
        # BCB, 22/12/2026: TR de 0,1688% (SGS 226) e poupança de 0,6696% (SGS 195).
        r = _rodar_js(
            ["aliquotaRendaFixa", "compararPoupancaCdi"],
            """const base = { inicial: 10000, mensal: 0, meses: 1 };
            return [
                compararPoupancaCdi({ ...base, cdiDia: 0.0005, trMes: 0.1688 }),
                compararPoupancaCdi({ ...base, cdiDia: 0.0005, trMes: 0 }),
                compararPoupancaCdi({ ...base, cdiDia: 0.00023, trMes: 0.1 }),
                compararPoupancaCdi({ ...base, cdiDia: 0.00023, trMes: 0 }),
            ];""",
        )
        self.assertAlmostEqual(r[0]["ganhoPoupanca"], 66.96, delta=0.01)
        self.assertAlmostEqual(r[1]["ganhoPoupanca"], 50.0, places=6)
        self.assertEqual(r[0]["cdiLiquido"], r[1]["cdiLiquido"])  # a TR só mexe na poupança
        self.assertAlmostEqual(r[2]["poupanca"], r[3]["poupanca"] * 1.001, places=6)  # vale também com Selic baixa
        self.assertIn('id="poupTr"', HTML)
        self.assertIn("trMes: num('poupTr')", HTML)
        self.assertNotIn("piso sem TR", HTML)

    def test_dialogo_iniciante_presente_acessivel_e_sem_recomendar_compra(self) -> None:
        self.assertIn('id="inicioBtn"', HTML)
        self.assertIn("'inicioBtn'", HTML)
        trecho = HTML[HTML.index('<dialog id="inicioDialog"'):]
        trecho = trecho[:trecho.index("</dialog>")].lower()
        self.assertIn("não é recomendação de investimento", trecho)
        for proibida in ("compre", "invista", "recomendamos"):
            self.assertNotIn(proibida, trecho)


if __name__ == "__main__":
    unittest.main()
