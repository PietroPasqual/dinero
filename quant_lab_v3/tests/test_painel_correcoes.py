"""Regressões do painel: CDI por pregão, preços B3 suspeitos, auditoria do timeframe certo, projeção e título."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from quant_lab.b3 import carregar_etfs_b3_salvos, recortar_historico_confiavel
from quant_lab.view_export import _extract_gates_summary, _reaproveitar_ativos_anteriores, _selic_por_data

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "quant_lab" / "templates" / "dinero_view_template.html"


def _ohlc(precos: list[float], inicio: str = "2025-01-01") -> pd.DataFrame:
    p = np.asarray(precos, dtype=float)
    return pd.DataFrame({
        "timestamp": pd.bdate_range(inicio, periods=len(p), tz="UTC"),
        "open": p, "high": p * 1.001, "low": p * 0.999, "close": p, "volume": 1000.0,
    })


def _rodar_js(funcoes: list[str], corpo: str, embutido: dict | None = None):
    """Executa no Node as funções reais do template (sem DOM) e devolve o valor de `corpo`."""
    html = TEMPLATE.read_text(encoding="utf-8")
    partes = [f"const EMBEDDED_DATA = {json.dumps(embutido or {})};"]
    for nome in funcoes:
        m = re.search(rf"(?ms)^function {nome}\(.*?^\}}$", html)
        if m is None:
            raise AssertionError(f"Função {nome} não existe no template.")
        partes.append(m.group(0))
    partes.append(f"console.log(JSON.stringify((() => {{ {corpo} }})()));")
    r = subprocess.run(["node", "-e", "\n".join(partes)], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


class TestCdiPorPregao(unittest.TestCase):
    # sexta 03/01, sábado, domingo, segunda 06/01, terça-feira 07/01 (feriado na B3, mas com Selic), quarta 08/01
    base = pd.DataFrame({
        "data": ["2025-01-03", "2025-01-04", "2025-01-05", "2025-01-06", "2025-01-07", "2025-01-08"],
        "selic_dia": [0.0005, 0.0, 0.0, 0.0005, 0.0005, 0.0005],
    })

    def test_acumula_todos_os_dias_entre_dois_pregoes(self) -> None:
        taxas = _selic_por_data(["2025-01-03", "2025-01-06", "2025-01-08"], self.base)
        self.assertAlmostEqual(taxas[1], 0.0005, places=9)
        self.assertAlmostEqual(taxas[2], 1.0005**2 - 1, places=9)

    def test_dias_fora_da_base_usam_a_taxa_oficial_mais_proxima(self) -> None:
        base = self.base.assign(selic_dia=[0.0004, 0.0, 0.0, 0.0005, 0.0005, 0.0006])
        taxas = _selic_por_data(["2024-12-30", "2025-01-01", "2025-01-08", "2025-01-11"], base)
        self.assertAlmostEqual(taxas[1], 1.0004 ** (2 * 252 / 365) - 1, places=9)
        self.assertAlmostEqual(taxas[3], 1.0006 ** (3 * 252 / 365) - 1, places=9)

    def test_acumulado_dos_pregoes_igual_ao_do_calendario(self) -> None:
        datas = pd.date_range("2025-01-01", "2025-12-31").strftime("%Y-%m-%d")
        util = pd.to_datetime(datas).dayofweek < 5
        base = pd.DataFrame({"data": datas, "selic_dia": np.where(util, 0.0005, 0.0)})
        pregoes = [d for d, u in zip(datas, util) if u][::2]
        taxas = _selic_por_data(pregoes, base)
        esperado = np.prod(1 + base.loc[(base["data"] > pregoes[0]) & (base["data"] <= pregoes[-1]), "selic_dia"])
        self.assertAlmostEqual(float(np.prod(1 + np.array(taxas[1:]))), float(esperado), places=9)


class TestHistoricoB3Confiavel(unittest.TestCase):
    bom = [100.0 + 0.1 * i for i in range(80)]

    def test_descarta_preco_congelado_e_salto_seguinte(self) -> None:
        df, aviso = recortar_historico_confiavel(_ohlc([71.25] * 40 + self.bom))
        self.assertEqual(df["close"].tolist(), self.bom)
        self.assertIn("26/02/2025", aviso)

    def test_salto_isolado_e_mantido_com_aviso(self) -> None:
        # Pode ser um crash real: apagar a queda deixaria o histórico bonito demais.
        precos = self.bom[:40] + [p * 0.70 for p in self.bom[40:]]
        df, aviso = recortar_historico_confiavel(_ohlc(precos))
        self.assertEqual(df["close"].tolist(), precos)
        self.assertIn("26/02/2025", aviso)
        self.assertIn("confira", aviso)

    def test_queda_forte_real_nao_e_descartada(self) -> None:
        precos = self.bom[:40] + [p * 0.855 for p in self.bom[40:]]
        df, aviso = recortar_historico_confiavel(_ohlc(precos))
        self.assertEqual(len(df), len(precos))
        self.assertIsNone(aviso)

    def test_leitura_dos_etfs_salvos_aplica_recorte_e_leva_aviso(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _ohlc([71.25] * 40 + self.bom).to_csv(Path(tmp) / "B5P211-1d.csv", index=False)
            _ohlc([71.25] * 80 + self.bom[:10]).to_csv(Path(tmp) / "IRFM11-1d.csv", index=False)
            etfs = carregar_etfs_b3_salvos(Path(tmp))
        self.assertEqual(list(etfs), ["B5P211"])
        self.assertEqual(len(etfs["B5P211"]), len(self.bom))
        self.assertTrue(etfs["B5P211"].attrs["aviso"])

    def test_ativo_publicado_com_cdi_antigo_nao_e_reaproveitado(self) -> None:
        velho = {"dates": ["2025-01-02"], "selic": [0.00036]}
        novo = {"dates": ["2025-01-02"], "selic": [0.0005], "cdiPorData": True}
        atual: dict = {"extraAssets": {}}
        _reaproveitar_ativos_anteriores(atual, {"extraAssets": {"A": velho, "B": novo}}, hoje="2025-01-03")
        self.assertEqual(atual["extraAssets"], {"B": novo})


class TestAuditoriaDoTimeframe(unittest.TestCase):
    @staticmethod
    def _linha(intervalo: str, ret: float) -> str:
        return json.dumps({
            "timestamp_utc": "2026-11-29", "symbol": "BTCBRL-SPOT", "interval": intervalo,
            "report": {"strategy": "x", "gate3_wf_metrics": {"total_return_pct": ret}},
        })

    def _resumo(self, linhas: list[str]) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            j = Path(tmp) / "journal.jsonl"
            j.write_text("\n".join(linhas) + "\n", encoding="utf-8")
            return _extract_gates_summary(journal_path=j, audit_path=Path(tmp) / "nao_existe.json")

    def test_resumo_informa_o_intervalo(self) -> None:
        self.assertEqual(self._resumo([self._linha("4h", 1.0)])["BTCBRL|x"]["interval"], "4h")
        self.assertEqual(_extract_gates_summary()["BTCBRL|vol_target_cdi_br"]["interval"], "1d")

    def test_rodada_4h_mais_nova_nao_substitui_a_diaria(self) -> None:
        g = self._resumo([self._linha("1d", 1.0), self._linha("4h", 2.0)])["BTCBRL|x"]
        self.assertEqual((g["interval"], g["g3_ret"]), ("1d", 1.0))

    def test_rodada_diaria_mais_nova_substitui(self) -> None:
        g = self._resumo([self._linha("4h", 1.0), self._linha("1d", 2.0), self._linha("1d", 3.0)])["BTCBRL|x"]
        self.assertEqual((g["interval"], g["g3_ret"]), ("1d", 3.0))


@unittest.skipUnless(shutil.which("node"), "Node.js ausente")
class TestTemplateJs(unittest.TestCase):
    def test_status_nao_usa_teste_4h_como_se_fosse_diario(self) -> None:
        def status(g):
            return _rodar_js(["statusGates"], f"return statusGates({json.dumps(g)});")

        r4h = status({"interval": "4h", "overall": False})
        self.assertFalse(r4h["mesmoGrafico"])
        self.assertIn("sem teste diário", r4h["texto"])
        self.assertIn("4h", r4h["texto"])
        self.assertIn("não operar real", r4h["texto"])
        aprovado4h = status({"interval": "4h", "overall": True})
        self.assertFalse(aprovado4h["aprovada"])
        self.assertIn("não operar real", aprovado4h["texto"])
        self.assertEqual(status({"interval": "1d", "overall": False})["texto"], "não provada: reprovou nos 4 Gates (não operar real)")
        self.assertTrue(status({"interval": "1d", "overall": True})["aprovada"])
        self.assertEqual(status(None)["texto"], "sem rodada nos 4 Gates")

    def test_titulo_usa_o_ativo_selecionado(self) -> None:
        r = _rodar_js(["tituloAtivo"], "return ['BTCBRL','USDTBRL','GOLD11','CUSTOM'].map(a => tituloAtivo(a));")
        self.assertEqual(r, ["Bitcoin (BTC/BRL)", "Dólar digital (USDT/BRL)", "Ouro em reais (GOLD11)", "Seu arquivo"])

    def test_cdi_do_csv_local_acumula_por_data(self) -> None:
        emb = {"dates": ["2025-01-03", "2025-01-04", "2025-01-05", "2025-01-06"], "selic": [0.0005, 0, 0, 0.0006]}
        r = _rodar_js(["selicPorData"], "return selicPorData(['2025-01-03','2025-01-06','2025-01-09']);", emb)
        self.assertAlmostEqual(r[1], 0.0006, places=9)
        self.assertAlmostEqual(r[2], 1.0006 ** (3 * 252 / 365) - 1, places=9)
        r = _rodar_js(["selicPorData"], "return selicPorData(['1','2']);", emb)
        self.assertAlmostEqual(r[1], 1.0006 ** (252 / 365) - 1, places=9)

    def test_meta_de_cdi_da_regra_respeita_pregoes_por_ano(self) -> None:
        # +7,5% em 120 barras supera a meta em dias corridos (6,4%), mas não em 120 pregões (8,5%)
        r = _rodar_js(["runStrategyWeights", "barrasPorAno"], """
          const c = Array.from({ length: 130 }, (_, i) => 100 * Math.pow(1.075, i / 120)), x = { c, h: c, l: c };
          const fim = b => runStrategyWeights('dual_momentum_cdi_br', x, 0.5, b).at(-1);
          return [fim(365), fim(252), barrasPorAno(['2025-01-01', '2025-01-02', '2025-01-03']),
                  barrasPorAno(['2025-01-03', '2025-01-10', '2025-01-17']), barrasPorAno(['1', '2'])];""")
        self.assertEqual(r[:3], [0.5, 0, 365])
        self.assertAlmostEqual(r[3], 365 / 7)
        self.assertEqual(r[4], 365)

    def test_projecao_usa_selic_de_um_dia_e_nao_a_acumulada_do_ativo(self) -> None:
        # Último pregão após feriado da B3 acumula 2 dias (0,001) na série do ativo; a taxa diária segue 0,0005.
        emb = {"dates": ["a", "b", "c"], "selic": [0.0004, 0.0005, 0]}
        self.assertEqual(_rodar_js(["selicDiariaAtual"], "return selicDiariaAtual();", emb), 0.0005)
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("buildVolRiskCone(ohlc, atr14, selicDiariaAtual(), state.forecastHorizon", html)

    def test_projecao_estavel(self) -> None:
        rng = np.random.default_rng(7)
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, 400)))
        o = np.r_[c[0], c[:-1]]
        dados = {"o": o.tolist(), "c": c.tolist(), "h": (np.maximum(o, c) * 1.01).tolist(), "l": (np.minimum(o, c) * 0.99).tolist()}
        r = _rodar_js(["buildVolRiskCone"], f"""
          const x = {json.dumps(dados)}, atr = x.c.map(v => v * 0.04), s = 0.002;
          const f = (...a) => {{ const v = buildVolRiskCone(x, atr, ...a); return [v.stopProbPct, v.beatCdiProbPct, v.nPaths]; }};
          return {{ padrao: f(s, 30), ref: f(s, 30, 40000) }};""")
        self.assertGreaterEqual(r["padrao"][2], 5000)
        self.assertLess(abs(r["padrao"][0] - r["ref"][0]), 2.0)
        self.assertLess(abs(r["padrao"][1] - r["ref"][1]), 2.0)

    def test_projecao_de_30_dias_usa_pregoes_da_b3(self) -> None:
        c = (100 * np.exp(np.cumsum(np.random.default_rng(3).normal(0, 0.02, 300)))).tolist()
        r = _rodar_js(["buildVolRiskCone"], f"""
          const c = {json.dumps(c)}, x = {{ o: c, h: c.map(v => v * 1.01), l: c.map(v => v * 0.99), c }}, atr = c.map(v => v * 0.03);
          const f = b => {{ const v = buildVolRiskCone(x, atr, 0.0005, 30, 500, b); return [v.p50.length, v.horizon, v.sigmaAnnPct]; }};
          return [f(365), f(250)];""".replace("p50.length", "passos"))
        self.assertEqual([r[0][:2], r[1][:2]], [[30, 30], [21, 30]])
        self.assertAlmostEqual(r[1][2] / r[0][2], (250 / 365) ** 0.5)

    def test_projecao_intradiaria_limita_o_trabalho(self) -> None:
        r = _rodar_js(["buildVolRiskCone"], """
          const c = Array.from({ length: 300 }, (_, i) => 100 + Math.sin(i)), x = { o: c, h: c.map(v => v + 1), l: c.map(v => v - 1), c };
          const v = b => { const r = buildVolRiskCone(x, c.map(() => 2), 0.0005, 60, 5000, b); return [r.nPaths, r.passos]; };
          return [v(365), v(365 * 96)];""")
        self.assertEqual(r[0], [5000, 60])
        self.assertLessEqual(r[1][0] * r[1][1], 500 * 5760)
        self.assertGreaterEqual(r[1][0], 500)

    def test_sharpe_e_sortino_anualizados_pelos_pregoes(self) -> None:
        r = _rodar_js(["indicesRisco"], """
          const x = [0.01, -0.005, 0.004, -0.002];
          return [indicesRisco(x, 365), indicesRisco(x, 250), indicesRisco([0, 0, 0], 250)];""")
        x = np.array([0.01, -0.005, 0.004, -0.002])
        self.assertAlmostEqual(r[1]["sharpe"], x.mean() / x.std(ddof=1) * 250**0.5)
        self.assertAlmostEqual(r[1]["sharpe"] / r[0]["sharpe"], (250 / 365) ** 0.5)
        self.assertAlmostEqual(r[1]["sortino"] / r[0]["sortino"], (250 / 365) ** 0.5)
        self.assertEqual(r[2], {"sharpe": 0, "sortino": 0})

    def test_vol_target_mede_volatilidade_por_pregoes(self) -> None:
        # Mesma série: com 250 barras por ano a vol anual é menor, então o peso para mirar 12% é maior.
        r = _rodar_js(["calcEMA", "calcSMA", "calcRollingStd", "runStrategyWeights"], """
          const c = Array.from({ length: 160 }, (_, i) => 100 * Math.pow(1.004, i) * (i % 2 ? 1.02 : 1));
          return [365, 250].map(b => runStrategyWeights('vol_target_cdi_br', { c, h: c, l: c }, 1, b).at(-1));""")
        self.assertAlmostEqual(r[1] / r[0], (365 / 250) ** 0.5, places=6)


@unittest.skipUnless(shutil.which("node"), "Node.js ausente")
class TestImpostoDeRenda(unittest.TestCase):
    """Regras: Lei 11.033/2004 (arts. 1º e 2º), Lei 13.043/2014 (art. 2º) e isenção de R$ 35 mil/mês em cripto."""

    FUNCS = ["aliquotaRendaFixa", "impostoDoMes", "simularLiquido"]

    def _sim(self, **kw) -> float:
        base = {"fee": 0, "capital": 10000}
        return _rodar_js(self.FUNCS, f"return simularLiquido({json.dumps({**base, **kw})});")

    @staticmethod
    def _datas(n: int, inicio: str = "2024-01-01") -> list[str]:
        return pd.date_range(inicio, periods=n).strftime("%Y-%m-%d").tolist()

    def test_tabela_regressiva(self) -> None:
        r = _rodar_js(["aliquotaRendaFixa"], "return [180, 181, 360, 361, 720, 721].map(aliquotaRendaFixa);")
        self.assertEqual(r, [0.225, 0.2, 0.2, 0.175, 0.175, 0.15])

    def test_cdi_parado_paga_15_por_cento_do_ganho_apos_720_dias(self) -> None:
        n = 731
        liq = self._sim(datas=self._datas(n), selic=[0.0004] * n, precos=[[1.0] * n], pesos=[[0] * n], regra="cripto")
        ganho = 10000 * (1.0004 ** (n - 1) - 1)
        self.assertAlmostEqual(liq, 10000 + ganho * 0.85, places=4)

    def test_cdi_com_menos_de_30_dias_paga_iof_e_ir(self) -> None:
        n = 11  # 10 dias: IOF de 66% do rendimento, IR de 22,5% sobre o restante
        liq = self._sim(datas=self._datas(n), selic=[0.001] * n, precos=[[1.0] * n], pesos=[[0] * n], regra="cripto")
        ganho = 10000 * (1.001**10 - 1)
        self.assertAlmostEqual(liq, 10000 + ganho * 0.34 * 0.775, places=4)

    def _segurar(self, regra: str, capital: float, fim: float) -> float:
        n = 40
        precos = np.linspace(100, fim, n).tolist()
        return self._sim(datas=self._datas(n), selic=[0] * n, precos=[precos], pesos=[[1] * n], regra=regra, capital=capital)

    def test_cripto_isento_ate_35_mil_de_venda_no_mes_e_tributado_acima(self) -> None:
        self.assertAlmostEqual(self._segurar("cripto", 10000, 200), 20000, places=4)
        self.assertAlmostEqual(self._segurar("cripto", 20000, 200), 40000 - 20000 * 0.15, places=4)

    def test_etf_paga_15_por_cento_sem_isencao_e_prejuizo_nao_paga(self) -> None:
        for regra in ("etf_rv", "etf_rf"):
            self.assertAlmostEqual(self._segurar(regra, 10000, 200), 20000 - 1500, places=4)
            self.assertAlmostEqual(self._segurar(regra, 10000, 50), 5000, places=4)

    def test_prejuizo_anterior_so_compensa_em_etf_de_renda_variavel(self) -> None:
        # Perde 50% em janeiro (vende), ganha 50% em março (vende). Peso i vale para o retorno de i para i+1.
        datas = ["2024-01-02", "2024-01-03", "2024-03-01", "2024-03-04", "2024-03-05"]
        kw = dict(datas=datas, selic=[0] * 5, precos=[[100, 50, 50, 75, 75]], pesos=[[1, 0, 1, 0, 0]])
        self.assertAlmostEqual(self._sim(regra="etf_rv", **kw), 7500, places=4)
        self.assertAlmostEqual(self._sim(regra="etf_rf", **kw), 7500 - 2500 * 0.15, places=4)

    def test_sem_ganho_tributavel_o_liquido_reproduz_o_bruto_do_painel(self) -> None:
        rng = np.random.default_rng(1)
        n = 200
        p1, p2 = (np.exp(np.cumsum(rng.normal(0, 0.03, n))) for _ in range(2))
        w1, w2 = rng.uniform(0, 0.5, n), rng.uniform(0, 0.5, n)
        eq, ant = 1000.0, (0.0, 0.0)
        for i in range(1, n):
            w = (w1[i - 1], w2[i - 1])
            giro = abs(w[0] - ant[0]) + abs(w[1] - ant[1])
            eq *= 1 + w[0] * (p1[i] / p1[i - 1] - 1) + w[1] * (p2[i] / p2[i - 1] - 1) - giro * 0.0015
            ant = w
        liq = self._sim(datas=self._datas(n), selic=[0] * n, precos=[p1.tolist(), p2.tolist()],
                        pesos=[w1.tolist(), w2.tolist()], regra="cripto", capital=1000, fee=0.0015)
        self.assertAlmostEqual(liq, eq, places=6)

    def test_datas_de_csv_viram_iso(self) -> None:
        r = _rodar_js(["datasIso"], """return [
          ['2025-01-31T10:00:00Z', ' 2025-02-01'], ['31/01/2025 10:00', '01/02/2025'], ['1738317600', '1738368000'],
          ['1738317600000', '1738368000000'], ['01/31/2025', '02/01/2025'],
        ].map(datasIso);""")
        self.assertEqual(r, [["2025-01-31", "2025-02-01"]] * 5)

    def test_datas_ilegiveis_ou_fora_de_ordem_sao_recusadas(self) -> None:
        r = _rodar_js(["datasIso"], """return [
          ['2025-01-31', 'n/a'], ['2025-01-31', ''], ['2025-02-01', '2025-01-31'], ['2025-02-30', '2025-03-01'], ['31/12/2025', '01/13/2026'],
        ].map(datasIso);""")
        self.assertEqual(r, [None] * 5)

    def test_importacao_ignora_linha_sem_data_e_avisa_quando_nao_le_as_datas(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        imp = html[html.index("// Local CSV Importer"):html.index("reader.readAsArrayBuffer(file)")]
        linhas = ["date,open,high,low,close"] + [f"2026-01-{d:02d},10,31,1,{d}" for d in range(1, 31)]
        linhas.insert(5, ",10,11,9,999")
        r = _rodar_js(["datasIso", "lerCsv"], f"return lerCsv({json.dumps(chr(10).join(linhas))});")
        self.assertEqual((len(r["c"]), max(r["c"]), len(r["datas"])), (30, 30, 30))
        ruins = [x.replace("2026-01-", "dia ") for x in linhas]
        self.assertIsNone(_rodar_js(["datasIso", "lerCsv"], f"return lerCsv({json.dumps(chr(10).join(ruins))});")["datas"])
        self.assertIn("const dates = lidas || c.map((_, i) => String(i + 1));", imp)
        self.assertIn("cada barra foi contada como um dia", imp)

    def test_sem_datas_o_mes_tem_30_barras(self) -> None:
        # Ganha e depois perde o mesmo valor no mesmo mês: o saldo é zero e não há imposto.
        kw = dict(selic=[0] * 5, precos=[[100, 200, 200, 100, 100]], pesos=[[1, 0, 1, 0, 0]], regra="etf_rv")
        self.assertAlmostEqual(self._sim(datas=["1", "2", "3", "4", "5"], **kw), 10000, places=4)

    def test_regra_por_ativo(self) -> None:
        emb = {"extraAssets": {"B5P211": {"classe": "etf_rf"}, "GOLD11": {"classe": "etf_ouro"}}}
        r = _rodar_js(["regraIr"], "return ['BTCBRL','USDTBRL','B5P211','GOLD11','CUSTOM'].map(regraIr);", emb)
        self.assertEqual(r, ["cripto", "cripto", "etf_rf", "etf_rv", "etf_rv"])


if __name__ == "__main__":
    unittest.main()
