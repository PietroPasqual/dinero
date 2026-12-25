"""Inflação oficial (IPCA, IBGE) e o ganho que sobra depois dela."""

from __future__ import annotations

import json
import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ), str(RAIZ / "validacao")]

from tests.test_painel_correcoes import TEMPLATE, _rodar_js

HTML = TEMPLATE.read_text(encoding="utf-8")
MESES = ["2024-12"] + [f"{a}-{m:02d}" for a in (2025, 2026) for m in range(1, 13)]
# 1% ao mês, de dezembro de 2024 a novembro de 2026.
IPCA = {"ate": "2026-11", "indice": {m: 100 * 1.01**i for i, m in enumerate(MESES[:-1])}}


def _entre(de: str, ate: str, ipca=IPCA):
    return _rodar_js(["nivelIpca", "inflacaoEntre"], f"return inflacaoEntre({json.dumps(ipca)}, '{de}', '{ate}');")


class TestContaDaInflacao(unittest.TestCase):
    def test_de_fim_a_fim_de_mes_e_a_razao_dos_indices(self) -> None:
        r = _entre("2025-01-31", "2026-01-31")
        self.assertAlmostEqual(r["pct"], (1.01**12 - 1) * 100)
        self.assertFalse(r["estimada"])

    def test_meio_do_mes_conta_so_os_dias_que_passaram(self) -> None:
        self.assertAlmostEqual(_entre("2025-05-31", "2025-06-15")["pct"], (1.01**0.5 - 1) * 100)

    def test_mes_ainda_sem_ipca_usa_a_media_de_12_meses_e_avisa(self) -> None:
        r = _entre("2026-11-30", "2026-12-31")
        self.assertAlmostEqual(r["pct"], 1.0)
        self.assertTrue(r["estimada"])

    def test_sem_indice_confiavel_nao_inventa(self) -> None:
        self.assertIsNone(_entre("2024-11-30", "2025-06-30"))  # antes do começo da série
        self.assertIsNone(_entre("2026-01-31", "2027-04-01"))  # mais de 3 meses sem dado novo
        self.assertIsNone(_entre("1", "300"))
        self.assertIsNone(_entre("2025-01-31", "2026-01-31", None))

    def test_ganho_real_divide_em_vez_de_subtrair(self) -> None:
        r = _rodar_js(["ganhoReal"], "return [ganhoReal(12, 5), ganhoReal(5, 5), ganhoReal(0, 5)];")
        self.assertAlmostEqual(r[0], 6.6667, places=3)
        self.assertAlmostEqual(r[1], 0.0)
        self.assertAlmostEqual(r[2], -4.7619, places=3)

    def test_frase_diz_se_ganhou_ou_perdeu_da_inflacao(self) -> None:
        f = ["fraseInflacao", "ganhoReal"]
        ganhou = _rodar_js(f, "return fraseInflacao({pct: 10, estimada: false}, 21, 32);")
        self.assertEqual(ganhou, "Os preços subiram 10,0% no período (IPCA). Descontada a inflação, a estratégia ganhou 10,0% e o CDI ganhou 20,0%.")
        perdeu = _rodar_js(f, "return fraseInflacao({pct: 10, estimada: false}, -1, 10);")
        self.assertIn("a estratégia perdeu 10,0% e o CDI empatou", perdeu)
        self.assertEqual(_rodar_js(f, "return fraseInflacao(null, 1, 1);"), "")


class TestDadosDoIbge(unittest.TestCase):
    @staticmethod
    def _resposta(serie: dict[str, str]) -> list[dict]:
        return [{"resultados": [{"series": [{"serie": serie}]}]}]

    def test_le_o_numero_indice(self) -> None:
        from quant_lab.inflacao import ler_ibge

        r = ler_ibge(self._resposta({"200006": "1598.41", "200007": "1624.14", "200008": "1645.42"}))
        self.assertEqual(r, {"ate": "2000-08", "indice": {"2000-07": 1624.14, "2000-08": 1645.42}})

    def test_recusa_serie_com_buraco_ou_salto(self) -> None:
        from quant_lab.inflacao import ler_ibge

        for ruim in ({}, {"200007": "100", "200009": "101"}, {"200007": "100", "200008": "..."}, {"200007": "100", "200008": "120"}):
            with self.assertRaises(ValueError):
                ler_ibge(self._resposta(ruim))

    def test_fica_com_a_serie_mais_nova_e_nao_aceita_passado_diferente(self) -> None:
        from quant_lab.inflacao import mais_novo

        salvo = {"ate": "2026-10", "indice": {"2026-09": 100.0, "2026-10": 101.0}}
        novo = {"ate": "2026-11", "indice": {**salvo["indice"], "2026-11": 102.0}}
        self.assertEqual(mais_novo(salvo, None, novo), novo)
        self.assertEqual(mais_novo(salvo, novo, None), novo)
        self.assertEqual(mais_novo(novo, salvo, None), novo)
        mexido = {"ate": "2026-11", "indice": {"2026-09": 100.0, "2026-10": 105.0, "2026-11": 106.0}}
        self.assertEqual(mais_novo(salvo, None, mexido), salvo)

    def test_arquivo_salvo_traz_a_serie_inteira_desde_2000(self) -> None:
        salvo = json.loads((RAIZ / "validacao" / "ipca.json").read_text(encoding="utf-8"))
        meses = sorted(salvo["indice"])
        self.assertEqual(meses[0], "2000-07")
        self.assertEqual(meses[-1], salvo["ate"])
        self.assertEqual(len(meses), (int(salvo["ate"][:4]) - 2000) * 12 + int(salvo["ate"][5:]) - 6)

    def test_atualizacao_diaria_busca_o_ipca(self) -> None:
        cli = (RAIZ / "cli.py").read_text(encoding="utf-8")
        self.assertIn('current["ipca"] = mais_novo(', cli)
        self.assertIn("buscar_ipca(", cli)


class TestFontesDoIpca(unittest.TestCase):
    """O IBGE às vezes responde 403 ao GitHub. A ordem é API do IBGE, SIDRA (também IBGE) e Banco Central."""

    SALVO = {"ate": "2026-11", "indice": {"2026-09": 7695.82, "2026-10": 7706.59, "2026-11": 7734.33}}
    AGREGADOS = [{"resultados": [{"series": [{"serie": {"200007": "1624.14", "200008": "1645.42"}}]}]}]
    SIDRA = [{"D3C": "Mês (Código)", "V": "Valor"}, {"D3C": "200007", "V": "1624.14"}, {"D3C": "200008", "V": "1645.42"}]

    def _com(self, agregados=None, sidra=None, bcb=None):
        """Troca a rede: cada fonte responde o que foi dado, ou 403 quando é None."""
        proibido = HTTPError("https://ibge", 403, "Forbidden", {}, None)

        def abrir(url, **_):
            corpo = sidra if "apisidra" in url else agregados
            if corpo is None:
                raise proibido
            return BytesIO(json.dumps(corpo).encode())

        def serie(*_):
            if bcb is None:
                raise proibido
            return pd.DataFrame({"data": pd.to_datetime([m + "-01" for m in bcb]), "valor": list(bcb.values())})

        for alvo, troca in (("quant_lab.inflacao.urllib.request.urlopen", abrir), ("quant_lab.inflacao.fetch_bcb_series_sgs", serie),
                            ("quant_lab.expectativas.time.sleep", lambda _: None)):
            p = patch(alvo, troca)
            p.start()
            self.addCleanup(p.stop)

    def test_403_na_api_do_ibge_usa_o_sidra_com_os_mesmos_numeros(self) -> None:
        from quant_lab.inflacao import baixar_ipca, ler_ibge

        self._com(sidra=self.SIDRA)
        self.assertEqual(baixar_ipca(), ler_ibge(self.AGREGADOS))

    def test_ibge_fora_do_ar_continua_a_serie_pelo_banco_central(self) -> None:
        from quant_lab.inflacao import buscar_ipca

        self._com(bcb={"2026-11": 0.36, "2026-12": 0.50})
        dados, fonte, falhas = buscar_ipca(self.SALVO)
        self.assertEqual(fonte, "Banco Central")
        self.assertEqual(falhas, ["API do IBGE: HTTPError: HTTP Error 403: Forbidden", "SIDRA: HTTPError: HTTP Error 403: Forbidden"])
        self.assertEqual(dados, {"ate": "2026-12", "indice": {**self.SALVO["indice"], "2026-12": 7773.0}})
        self.assertEqual(self.SALVO["ate"], "2026-11")

    def test_medicao_contra_o_banco_central_nunca_usa_o_proprio_banco_central(self) -> None:
        from quant_lab.inflacao import baixar_ipca

        self._com(bcb={"2026-11": 0.36, "2026-12": 0.50})
        with self.assertRaises(OSError):
            baixar_ipca()

    def test_banco_central_com_buraco_ou_que_discorda_e_recusado(self) -> None:
        from quant_lab.inflacao import continuar_pelo_bcb

        for ruim in ({}, {"2026-12": 0.5}, {"2026-11": 0.36, "2027-01": 0.5}, {"2026-11": 0.90, "2026-12": 0.5},
                     {"2026-11": 0.36, "2026-12": 9.0}, {"2026-11": 0.36, "2026-12": float("nan")}):
            with self.assertRaises(ValueError, msg=str(ruim)):
                continuar_pelo_bcb(self.SALVO, ruim)

    def test_sem_nenhuma_fonte_o_erro_aparece(self) -> None:
        from quant_lab.inflacao import buscar_ipca

        self._com()
        with self.assertRaises(OSError) as erro:
            buscar_ipca(self.SALVO)
        for fonte in ("API do IBGE: ", "SIDRA: ", "Banco Central: "):
            self.assertIn(fonte + "HTTPError: HTTP Error 403: Forbidden", str(erro.exception))

    def test_registro_diz_qual_servico_do_ibge_respondeu_e_por_que_o_outro_falhou(self) -> None:
        from quant_lab.inflacao import buscar_ipca

        self._com(sidra=self.SIDRA)
        self.assertEqual(buscar_ipca(self.SALVO)[1:], ("SIDRA, do IBGE", ["API do IBGE: HTTPError: HTTP Error 403: Forbidden"]))
        self._com(agregados=self.AGREGADOS)
        self.assertEqual(buscar_ipca(self.SALVO)[1:], ("API do IBGE", []))
        self._com(agregados=[], sidra=self.SIDRA)  # resposta sem a série também tem motivo
        self.assertEqual(buscar_ipca(self.SALVO)[2], ["API do IBGE: IndexError: list index out of range"])
        self.assertIn("for falha in falhas:", (RAIZ / "cli.py").read_text(encoding="utf-8"))

    def test_ibge_de_volta_substitui_o_mes_calculado_pelo_banco_central(self) -> None:
        from quant_lab.inflacao import mais_novo

        pelo_bcb = {"ate": "2026-12", "indice": {**self.SALVO["indice"], "2026-12": 7773.0}}
        ibge = {"ate": "2027-01", "indice": {**self.SALVO["indice"], "2026-12": 7773.01, "2027-01": 7800.0}}
        self.assertEqual(mais_novo(self.SALVO, pelo_bcb, ibge), ibge)
        revisado = {"ate": "2027-01", "indice": {**ibge["indice"], "2026-12": 7774.0}}  # 0,01% já é passado diferente
        self.assertEqual(mais_novo(self.SALVO, pelo_bcb, revisado), pelo_bcb)


class TestLongoPrazoReal(unittest.TestCase):
    def test_ganho_anual_descontado_da_inflacao(self) -> None:
        import medir_longo_prazo as lp

        r = lp.resumir(lp.ler_base())
        cdi = r["carteiras"][0]
        self.assertAlmostEqual(cdi["real"], ((1 + cdi["anual"] / 100) / (1 + r["ipca_anual"] / 100) - 1) * 100, delta=0.11)

    def test_tabela_mostra_a_coluna(self) -> None:
        dados = json.loads((RAIZ / "validacao" / "longo_prazo.json").read_text(encoding="utf-8"))
        html = _rodar_js(["tabelaLongoPrazo", "fmtPct"], "return tabelaLongoPrazo(EMBEDDED_DATA.longoPrazo)", {"longoPrazo": dados})
        self.assertIn("Acima da inflação", html)


class TestPainel(unittest.TestCase):
    def test_resposta_e_numeros_usam_o_ipca(self) -> None:
        self.assertIn("fraseInflacao(inflacao, pct.estrategia, pct.cdi)", HTML)
        self.assertIn('id="kpiReal"', HTML)


if __name__ == "__main__":
    unittest.main()
