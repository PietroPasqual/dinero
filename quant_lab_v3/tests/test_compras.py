"""Meu Aporte com várias compras: soma, preço médio, CDI de cada data, imposto por tipo de ativo e inflação."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

HTML = TEMPLATE.read_text(encoding="utf-8")
CONTA = ["calcularCompras", "caminhoDasCompras", "entradaAporte", "simularLiquido", "aliquotaRendaFixa", "impostoDoMes",
         "nivelIpca", "inflacaoEntre"]
DATAS = ["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04"]


def _calcular(compras: list[dict], precos: dict[str, list[float]], selic: list[float] | None = None, regras: dict | None = None,
              ipca: dict | None = None, datas: dict | None = None) -> dict:
    series = {a: {"dates": (datas or {}).get(a, DATAS), "selic": selic or [0.0] * len(p), "ohlc": {"c": p}} for a, p in precos.items()}
    compras = [{"customPrice": None, "csv": None, **c} for c in compras]
    return _rodar_js(CONTA, f"""const series = {json.dumps(series)}, regras = {json.dumps(regras or {})};
        return calcularCompras({json.dumps(compras)}, {{ serieDe: a => series[a], motivoDe: c => series[c.asset] ? '' : 'sem preços',
            regraDe: a => regras[a] || 'etf_rv', ipca: {json.dumps(ipca)} }});""")


class TestSoma(unittest.TestCase):
    def test_duas_compras_do_mesmo_ativo(self) -> None:
        t = _calcular([{"asset": "A", "date": "2025-01-01", "amount": 1000}, {"asset": "A", "date": "2025-01-03", "amount": 1000}],
                      {"A": [100, 80, 50, 100]})
        self.assertEqual([round(x["vale"], 6) for x in t["linhas"]], [1000, 2000])
        self.assertAlmostEqual(t["total"]["investido"], 2000)
        self.assertAlmostEqual(t["total"]["vale"], 3000)
        self.assertAlmostEqual(t["porAtivo"]["A"]["precoMedio"], 2000 / 30)
        self.assertAlmostEqual(t["total"]["imposto"], 150)  # 15% de 1.000

    def test_cada_compra_e_comparada_com_o_cdi_desde_a_sua_data(self) -> None:
        t = _calcular([{"asset": "A", "date": "2025-01-01", "amount": 100}, {"asset": "A", "date": "2025-01-03", "amount": 100}],
                      {"A": [1, 1, 1, 1]}, selic=[0.5, 0.01, 0.01, 0.01])
        self.assertAlmostEqual(t["total"]["cdi"], 100 * 1.01**3 + 100 * 1.01)

    def test_soma_ativos_com_calendarios_diferentes(self) -> None:
        t = _calcular([{"asset": "A", "date": "2025-01-01", "amount": 100}, {"asset": "B", "date": "2025-01-02", "amount": 100}],
                      {"A": [10, 20, 20, 20], "B": [10, 5]}, datas={"B": ["2025-01-02", "2025-01-04"]})
        self.assertAlmostEqual(t["total"]["vale"], 200 + 50)
        self.assertEqual(set(t["porAtivo"]), {"A", "B"})

    def test_compra_sem_preco_fica_na_lista_mas_fora_da_soma(self) -> None:
        t = _calcular([{"asset": "A", "date": "2025-01-01", "amount": 100}, {"asset": "X", "date": "2025-01-01", "amount": 900},
                       {"asset": "A", "date": "2020-01-01", "amount": 900}], {"A": [1, 1, 1, 2]})
        self.assertEqual([bool(x["motivo"]) for x in t["linhas"]], [False, True, True])
        self.assertAlmostEqual(t["total"]["investido"], 100)
        self.assertIsNone(_calcular([{"asset": "X", "date": "2025-01-01", "amount": 900}], {})["total"])

    def test_preco_pago_vale_no_lugar_do_fechamento(self) -> None:
        t = _calcular([{"asset": "A", "date": "2025-01-01", "amount": 100, "customPrice": 5}], {"A": [10, 10, 10, 10]})
        self.assertAlmostEqual(t["total"]["vale"], 200)


class TestImposto(unittest.TestCase):
    def test_prejuizo_de_um_etf_abate_o_ganho_de_outro(self) -> None:
        compras = [{"asset": a, "date": "2025-01-01", "amount": 1000} for a in ("A", "B")]
        precos = {"A": [1, 1, 1, 2], "B": [1, 1, 1, 0.5]}
        self.assertAlmostEqual(_calcular(compras, precos)["total"]["imposto"], 500 * 0.15)
        # Renda fixa é retida na fonte, em cada ativo: não abate.
        self.assertAlmostEqual(_calcular(compras, precos, regras={"A": "etf_rf"})["total"]["imposto"], 1000 * 0.15)

    def test_limite_de_isencao_soma_todas_as_criptos(self) -> None:
        compras = [{"asset": a, "date": "2025-01-01", "amount": 10000} for a in ("A", "B")]
        precos, regras = {"A": [1, 1, 1, 2], "B": [1, 1, 1, 2]}, {"A": "cripto", "B": "cripto"}
        self.assertAlmostEqual(_calcular(compras[:1], precos, regras=regras)["total"]["imposto"], 0)
        self.assertAlmostEqual(_calcular(compras, precos, regras=regras)["total"]["imposto"], 20000 * 0.15)


class TestCaminho(unittest.TestCase):
    def test_uma_compra_segue_o_preco(self) -> None:
        t = _calcular([{"asset": "A", "date": "2025-01-01", "amount": 100}], {"A": [10, 15, 9, 12]})["total"]
        self.assertAlmostEqual(t["maiorGanho"], 50)
        self.assertAlmostEqual(t["piorQueda"], -40)

    def test_dinheiro_novo_nao_esconde_a_queda(self) -> None:
        t = _calcular([{"asset": "A", "date": "2025-01-01", "amount": 100}, {"asset": "A", "date": "2025-01-02", "amount": 10000}],
                      {"A": [10, 5, 5, 5]})["total"]
        self.assertAlmostEqual(t["piorQueda"], -50)

    def test_sem_variacao_da_zero_exato(self) -> None:
        for preco in (470.5, 117.58, 0.1):
            t = _calcular([{"asset": "A", "date": "2025-01-04", "amount": 1000}], {"A": [1, 1, 1, preco]})["total"]
            self.assertEqual((t["vale"], t["piorQueda"], t["maiorGanho"]), (1000, 0, 0))

    def test_varias_barras_no_mesmo_dia(self) -> None:
        dia = ["2025-01-01", "2025-01-01", "2025-01-01", "2025-01-02"]
        t = _calcular([{"asset": "A", "date": "2025-01-01", "amount": 100}], {"A": [10, 20, 5, 10]}, datas={"A": dia})["total"]
        self.assertAlmostEqual(t["maiorGanho"], 100)
        self.assertAlmostEqual(t["piorQueda"], -75)

    def test_comprar_abaixo_ou_acima_do_fechamento_conta_no_dia(self) -> None:
        t = _calcular([{"asset": "A", "date": "2025-01-01", "amount": 100, "customPrice": 20}], {"A": [10, 10, 10, 10]})["total"]
        self.assertAlmostEqual(t["piorQueda"], -50)
        self.assertAlmostEqual(t["maiorGanho"], 0)


class TestInflacao(unittest.TestCase):
    def test_ganho_real_corrige_cada_compra_pela_sua_data(self) -> None:
        ipca = {"ate": "2025-03", "indice": {"2024-12": 100, "2025-01": 110, "2025-02": 121, "2025-03": 121}}
        datas = {"A": ["2025-01-31", "2025-02-28", "2025-03-31"]}
        t = _calcular([{"asset": "A", "date": "2025-01-31", "amount": 100}, {"asset": "A", "date": "2025-02-28", "amount": 100}],
                      {"A": [1, 1, 1]}, ipca=ipca, datas=datas)["total"]
        self.assertAlmostEqual(t["real"], (200 / 210 - 1) * 100)
        self.assertIsNone(_calcular([{"asset": "A", "date": "2025-01-31", "amount": 100}], {"A": [1, 1, 1]}, datas=datas)["total"]["real"])


class TestGuardado(unittest.TestCase):
    def _ler(self, dados) -> list[dict]:
        return _rodar_js(["compraValida", "comprasSalvas"], f"return comprasSalvas({json.dumps(json.dumps(dados))});")

    def test_le_a_lista_e_descarta_so_a_compra_estragada(self) -> None:
        boa = {"asset": "BOVA11", "date": "2025-06-02", "amount": 1000, "customPrice": None, "csv": None}
        self.assertEqual(self._ler({"compras": [boa, {**boa, "amount": -1}, None, boa]}), [boa, boa])

    def test_aporte_salvo_na_versao_antiga_vira_a_primeira_compra(self) -> None:
        antigo = {"active": True, "date": "2025-06-02", "amount": 10000, "customPrice": 135, "asset": "BOVA11", "csv": None, "idx": 107}
        self.assertEqual(self._ler(antigo), [{"asset": "BOVA11", "date": "2025-06-02", "amount": 10000, "customPrice": 135, "csv": None}])
        self.assertIn("dinero_my_aporte", HTML)

    def test_botao_de_remover_fica_abaixo_do_valor(self) -> None:
        # Uma terceira coluna espremia a descrição da compra no celular.
        cabecalho = re.search(r'(?s)<table id="comprasTabela".*?</thead>', HTML).group(0)
        self.assertEqual(len(re.findall(r"<th[ >]", cabecalho)), 2)

    def test_texto_guardado_nao_vira_html(self) -> None:
        corpo = re.search(r"(?ms)^function renderCompras\(.*?^\}$", HTML).group(0)
        self.assertNotIn("innerHTML", corpo)


if __name__ == "__main__":
    unittest.main()
