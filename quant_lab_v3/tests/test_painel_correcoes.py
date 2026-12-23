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

    def test_dias_fora_da_base_usam_taxa_de_dia_corrido(self) -> None:
        taxas = _selic_por_data(["2025-01-08", "2025-01-11"], self.base)
        self.assertAlmostEqual(taxas[1], 1.141 ** (3 / 365) - 1, places=9)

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
        self.assertEqual(status({"interval": "1d", "overall": False})["texto"], "reprovada nos 4 Gates (não operar real)")
        self.assertTrue(status({"interval": "1d", "overall": True})["aprovada"])
        self.assertEqual(status(None)["texto"], "sem rodada nos 4 Gates")

    def test_titulo_usa_o_ativo_selecionado(self) -> None:
        r = _rodar_js(["tituloAtivo"], "return ['BTCBRL','USDTBRL','GOLD11','CUSTOM'].map(a => tituloAtivo(a));")
        self.assertEqual(r, ["BTC/BRL · 1D", "USDT/BRL · 1D", "GOLD11 · 1D", "CSV Importado"])

    def test_cdi_do_csv_local_acumula_por_data(self) -> None:
        emb = {"dates": ["2025-01-03", "2025-01-04", "2025-01-05", "2025-01-06"], "selic": [0.0005, 0, 0, 0.0006]}
        r = _rodar_js(["selicPorData"], "return selicPorData(['2025-01-03','2025-01-06','2025-01-09']);", emb)
        self.assertAlmostEqual(r[1], 0.0006, places=9)
        self.assertAlmostEqual(r[2], 1.141 ** (3 / 365) - 1, places=9)
        r = _rodar_js(["selicPorData"], "return selicPorData(['1','2']);", emb)
        self.assertAlmostEqual(r[1], 1.141 ** (1 / 365) - 1, places=9)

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
        self.assertIn("buildVolRiskCone(ohlc, atr14, selicDiariaAtual(), state.forecastHorizon)", html)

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


if __name__ == "__main__":
    unittest.main()
