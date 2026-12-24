"""Mistura parada, CDI oficial no Gate 3, alcance do teste e texto "não provada"."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant_lab import view_export
from quant_lab.data_loader import generate_demo_data
from quant_lab.engine import BacktestConfig, run_backtest_from_positions
from quant_lab.explain import explain_gates
from quant_lab.gates import run_four_gates, vantagem_minima_detectavel
from quant_lab.strategies import StrategySpec
from tests.test_gate3_referencias import _rodar
from tests.test_painel_correcoes import TEMPLATE, _rodar_js


def _rodar_metade_parada(**extra):
    """Regra que fica sempre 50% investida: não escolhe momento nenhum."""
    c = 100 * np.cumprod(np.where(np.arange(500) % 2, 1.02, 0.985))
    ohlc = {"open": c, "high": c, "low": c, "close": c}
    spec = StrategySpec("teste_parada", "teste", "", lambda o, x: np.full(len(o["close"]), 0.5), {"x": 1}, [{"x": 1}])
    return run_four_gates(ohlc, spec, BacktestConfig.for_market("brasil_cdi", interval="1d"), is_perms=3, wf_perms=3,
                          workers=1, **extra)


class TestMisturaNoGate3(unittest.TestCase):
    def test_mistura_tem_a_mesma_exposicao_media_da_regra(self) -> None:
        rep = _rodar(0.01, 0.01, "brasil_cdi")
        self.assertAlmostEqual(rep.gate3_mix_exposure_pct, 50, delta=1)
        self.assertGreater(rep.gate3_wf_metrics["total_return_pct"], rep.gate3_mix_return_pct)
        self.assertTrue(rep.gate3_passed)

    def test_regra_sempre_parada_empata_com_a_mistura_e_nao_passa(self) -> None:
        rep = _rodar_metade_parada(min_oos_trades=0)
        self.assertEqual(rep.gate3_mix_return_pct, rep.gate3_wf_metrics["total_return_pct"])
        self.assertEqual(rep.gate3_mix_max_dd_pct, rep.gate3_wf_metrics["max_drawdown_pct"])
        self.assertFalse(rep.gate3_passed)

    def test_mistura_que_vence_cdi_e_segurar_ainda_reprova_a_regra(self) -> None:
        # Sobe 25% e cai 20% em dias alternados: segurar rende zero, e a metade parada rende mais que os dois.
        c = 100 * np.cumprod(np.where(np.arange(500) % 2, 1.25, 0.8))
        ohlc = {"open": c, "high": c, "low": c, "close": c}
        spec = StrategySpec("teste_parada", "teste", "", lambda o, x: np.full(len(o["close"]), 0.5), {"x": 1}, [{"x": 1}])
        rep = run_four_gates(ohlc, spec, BacktestConfig.for_market("brasil_cdi", interval="1d"), is_perms=3, wf_perms=3,
                             workers=1, min_oos_trades=0)
        m = rep.gate3_wf_metrics
        self.assertGreater(m["total_return_pct"], max(rep.gate3_cdi_return_pct, m["buy_and_hold_return_pct"]))
        self.assertGreaterEqual(rep.gate3_wf_pf, 1.05)
        self.assertFalse(rep.gate3_passed)
        texto = explain_gates(rep.to_dict(compact=True))["gates"][2]["explicacao"]
        self.assertIn("carteira parada", texto)

    def test_sem_caixa_remunerado_a_mistura_usa_retorno_simples(self) -> None:
        rng = np.random.default_rng(7)
        c = 100 * np.cumprod(1 + rng.normal(0.0005, 0.04, 500))
        ohlc = {"open": c, "high": c, "low": c, "close": c}
        spec = StrategySpec("teste_parada", "teste", "", lambda o, x: np.full(len(o["close"]), 0.5), {"x": 1}, [{"x": 1}])
        cfg = BacktestConfig.for_market("spot_brl", interval="1d")
        rep = run_four_gates(ohlc, spec, cfg, is_perms=3, wf_perms=3, workers=1)
        oos = c[300:]
        eq = np.cumprod(1 + 0.5 * (oos[1:] / oos[:-1] - 1)) * (1 - 0.5 * (cfg.fee_rate + cfg.slippage_rate))
        eq = np.concatenate(([1.0], eq))
        self.assertAlmostEqual(rep.gate3_mix_return_pct, (eq[-1] - 1) * 100, delta=0.01)
        self.assertAlmostEqual(rep.gate3_mix_max_dd_pct, (eq / np.maximum.accumulate(eq) - 1).min() * 100, delta=0.01)

    def test_fora_do_real_nao_ha_mistura(self) -> None:
        self.assertIsNone(_rodar(0.01, 0.0001, "spot").gate3_mix_return_pct)


class TestCdiOficial(unittest.TestCase):
    def test_cdi_oficial_maior_sobe_a_regua_e_menor_nunca_baixa(self) -> None:
        padrao = _rodar_metade_parada().gate3_cdi_return_pct
        alto = _rodar_metade_parada(cdi_oficial_per_bar=np.full(500, 0.001)).gate3_cdi_return_pct
        baixo = _rodar_metade_parada(cdi_oficial_per_bar=np.full(500, 0.0001)).gate3_cdi_return_pct
        self.assertAlmostEqual(alto, (1.001**199 - 1) * 100, places=2)
        self.assertGreater(alto, padrao)
        self.assertEqual(baixo, padrao)

    def test_caixa_remunerado_pela_serie_oficial_tambem_respeita_o_piso(self) -> None:
        baixo = np.full(500, 0.0001)
        rep = _rodar_metade_parada(cash_rate_per_bar=baixo, cdi_oficial_per_bar=baixo)
        self.assertEqual(rep.gate3_cdi_return_pct, _rodar_metade_parada().gate3_cdi_return_pct)

    def _cli(self, comando: str, *extra: str, mercado: str = "brasil_cdi", bcb=None) -> dict:
        """Roda cli.py em brasil_cdi com preços e Selic de mentira e devolve o que chega ao motor."""
        import cli
        visto: dict = {}

        def parar(*a, **kw):
            visto.update(kw)
            raise SystemExit("parada do teste")

        df = generate_demo_data(n_bars=300, interval="1d", seed=5)
        datas = pd.to_datetime(df["timestamp"], utc=True).dt.strftime("%Y-%m-%d")
        argv = ["cli.py", comando, "--market", mercado, "--symbol", "BTCBRL", "--strategy", "vol_target_cdi_br",
                "--interval", "1d", *extra]
        motor = "run_four_gates" if comando == "gates" else "run_backtest_from_positions"
        with patch.object(sys, "argv", argv), patch.object(cli, "fetch_binance_klines", return_value=df), \
                patch.object(view_export, "fetch_bcb_series_sgs", side_effect=bcb or (lambda *a: pd.DataFrame({"data": datas, "valor": 0.03}))), \
                patch("builtins.print"), patch.object(cli, motor, side_effect=parar), \
                self.assertRaisesRegex(SystemExit, "parada do teste"):
            cli.main()
        return visto

    def test_nos_gates_a_serie_oficial_so_mexe_na_exigencia_do_gate3(self) -> None:
        kw = self._cli("gates")
        self.assertIsNone(kw["cash_rate_per_bar"])  # Selic baixa no caixa facilitaria os Gates 1, 2 e 4
        self.assertEqual(kw["config"].cash_yield_annual_pct, 14.10)
        self.assertEqual(len(kw["cdi_oficial_per_bar"]), 300)

    def test_no_backtest_simples_o_caixa_rende_a_selic_oficial(self) -> None:
        self.assertAlmostEqual(float(self._cli("backtest")["cash_rate_per_bar"][5]), 0.0003)

    def test_backtest_que_nao_usa_a_selic_funciona_com_o_banco_central_fora_do_ar(self) -> None:
        fora = OSError("HTTP 403")
        self.assertIsNone(self._cli("backtest", mercado="spot_brl", bcb=fora)["cash_rate_per_bar"])
        self.assertIsNone(self._cli("backtest", "--cdi-anual", "10", bcb=fora)["cash_rate_per_bar"])

    def test_pede_dias_antes_para_nao_cair_so_em_fim_de_semana(self) -> None:
        df = pd.DataFrame({"timestamp": ["2026-12-19", "2026-12-20"]})  # sábado e domingo
        bcb = pd.DataFrame({"data": ["2026-12-17", "2026-12-18"], "valor": [0.05, 0.05]})
        with patch.object(view_export, "fetch_bcb_series_sgs", return_value=bcb) as pedido:
            view_export.selic_oficial_das_barras(df)
        self.assertEqual(pedido.call_args.args, (11, "09/12/2026", "20/12/2026"))

    def test_pedido_nunca_passa_do_limite_de_10_anos_do_banco_central(self) -> None:
        bcb = pd.DataFrame({"data": ["2020-01-02"], "valor": [0.05]})
        for dias in (1, 3640, 3645, 3650):
            fim = pd.Timestamp("2026-12-22")
            df = pd.DataFrame({"timestamp": [fim - pd.Timedelta(days=dias), fim]})
            with patch.object(view_export, "fetch_bcb_series_sgs", return_value=bcb) as pedido:
                view_export.selic_oficial_das_barras(df)
            de, ate = (pd.to_datetime(d, format="%d/%m/%Y") for d in pedido.call_args.args[1:])
            self.assertGreaterEqual(de, ate - pd.DateOffset(years=10), dias)
            self.assertLessEqual(de, df["timestamp"][0], dias)

    def test_velas_de_4h_somam_a_selic_uma_vez_por_dia(self) -> None:
        df = pd.DataFrame({"timestamp": pd.date_range("2026-12-01", periods=12, freq="4h", tz="UTC")})
        bcb = pd.DataFrame({"data": ["2026-12-01", "2026-12-02"], "valor": [0.05, 0.06]})
        with patch.object(view_export, "fetch_bcb_series_sgs", return_value=bcb):
            taxas = view_export.selic_oficial_das_barras(df)
        self.assertAlmostEqual(float(np.prod(1 + taxas)), 1.0005 * 1.0006, places=12)
        self.assertEqual(int((taxas > 0).sum()), 2)


class TestAlcanceDoTeste(unittest.TestCase):
    def test_vantagem_minima_cai_com_mais_anos_e_sobe_com_regua_dura(self) -> None:
        self.assertAlmostEqual(vantagem_minima_detectavel(4, 0.00625), 1.67, places=2)
        self.assertAlmostEqual(vantagem_minima_detectavel(20, 0.05), 0.56, places=2)
        self.assertIsNone(vantagem_minima_detectavel(0, 0.05))

    def test_relatorio_e_explicacao_dizem_o_alcance(self) -> None:
        rep = _rodar(0.0031, 0.0031).to_dict(compact=True)
        self.assertAlmostEqual(rep["gate3_anos"], 199 / 365, places=2)
        exp = explain_gates(rep)
        self.assertIn("Não provada", exp["resumo"])
        self.assertTrue(any("0,5 ano" in a for a in exp["atencao"]), exp["atencao"])
        rep.pop("gate3_anos")  # rodada antiga: não inventa o alcance
        self.assertFalse(any("de teste, só" in a for a in explain_gates(rep)["atencao"]))

    def test_painel_mostra_nao_provada(self) -> None:
        r = _rodar_js(["statusGates"], "return [statusGates({interval:'1d',overall:false}), statusGates({interval:'4h',overall:false})];")
        self.assertIn("não provada", r[0]["texto"])
        self.assertIn("não provada", r[1]["texto"])
        self.assertIn("não operar real", r[0]["texto"])
        self.assertNotIn("REPROVADA", TEMPLATE.read_text(encoding="utf-8"))


class TestMisturaNoPainel(unittest.TestCase):
    def test_conta_do_painel_e_igual_a_do_motor(self) -> None:
        rng = np.random.default_rng(3)
        c = 100 * np.cumprod(1 + rng.normal(0.001, 0.02, 200))
        selic = np.full(200, 0.0005)
        m = run_backtest_from_positions(
            c, np.full(200, 0.3), BacktestConfig(currency="BRL", fee_rate=0.001, slippage_rate=0.0005, funding_rate_8h=0.0,
                                                 interval="1d"),
            cash_rate_per_bar=selic)
        r = _rodar_js(["carteiraParada"], f"return carteiraParada({c.tolist()}, {selic.tolist()}, 0.3, 0.0015)")
        self.assertAlmostEqual(r["retPct"], m.total_return_pct, delta=0.02)
        self.assertAlmostEqual(r["maxDd"], m.max_drawdown_pct, delta=0.02)

    def test_atalho_da_busca_respeita_qualquer_janela_aberta(self) -> None:
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("if (document.querySelector('dialog[open]')) return;", html)

    def test_frase_compara_retorno_e_queda(self) -> None:
        r = _rodar_js(["fraseParada", "fmtPct"], """return [
            fraseParada({ retPct: 10, maxDd: -12 }, { retPct: 15, maxDd: -8 }, 30, 5),
            fraseParada({ retPct: 20, maxDd: -5 }, { retPct: 15, maxDd: -8 }, 30, 5),
            fraseParada({ retPct: 20, maxDd: -9 }, { retPct: 15, maxDd: -8 }, 30, 5),
            fraseParada({ retPct: 14, maxDd: 0 }, { retPct: 14, maxDd: 0 }, 0, 14),
            fraseParada({ retPct: 20, maxDd: -5 }, { retPct: 15, maxDd: -8 }, 30, 25),
            fraseParada({ retPct: 1, maxDd: -1 }, { retPct: 1, maxDd: -0.01 }, 0.3, 0)]""")
        self.assertIn("perdeu para a carteira parada nos dois", r[0])
        self.assertIn("venceu a carteira parada nos dois", r[1])
        self.assertIn("rendeu mais, mas caiu mais", r[2])
        self.assertIn("ficou só no caixa", r[3])
        self.assertNotIn("CDI", r[1])
        self.assertIn("rendeu menos que o CDI", r[4])  # vencer a parada não basta
        self.assertIn("menos de 1% investido", r[5])
        self.assertIn("pior queda de 0%", r[5])


if __name__ == "__main__":
    unittest.main()
