"""4 Gates em ETFs da B3: calendário de pregões, Selic real por data, registro e ponte com o painel."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant_lab import b3, view_export
from quant_lab.data_loader import generate_demo_data
from quant_lab.engine import BacktestConfig, df_to_ohlc
from quant_lab.gates import run_four_gates
from quant_lab.journal import log_experiment, min_wf_perms_for_next_test
from quant_lab.strategies import STRATEGIES, get_strategy
from quant_lab.view_export import _extract_gates_summary

COM_CALENDARIO = ("vol_target_cdi_br", "dual_momentum_cdi_br", "cppi_piso_cdi_br")


class TestCalendarioDaB3(unittest.TestCase):
    def test_regras_usam_252_pregoes_so_na_b3(self) -> None:
        for nome in COM_CALENDARIO:
            spec = get_strategy(nome, market="b3_avista")
            self.assertEqual(spec.default_params["bars_per_year"], 252, nome)
            self.assertTrue(all(p["bars_per_year"] == 252 for p in spec.param_grid), nome)
            self.assertIs(get_strategy(nome, market="brasil_cdi"), STRATEGIES[nome])
        self.assertIs(get_strategy("donchian_long_only_spot", market="b3_avista"), STRATEGIES["donchian_long_only_spot"])

    def test_padrao_de_365_nao_muda_cripto(self) -> None:
        ohlc = df_to_ohlc(generate_demo_data(n_bars=600, interval="1d", seed=3))
        for nome in COM_CALENDARIO:
            s = STRATEGIES[nome]
            np.testing.assert_array_equal(s.signal_fn(ohlc, **s.default_params),
                                          s.signal_fn(ohlc, **s.default_params, bars_per_year=365.0))

    def test_vol_target_com_252_mede_vol_menor_e_aloca_mais(self) -> None:
        c = 100 * np.cumprod(np.where(np.arange(200) % 2, 1.022, 0.982))
        ohlc = {"open": c, "high": c, "low": c, "close": c}
        pesos = [get_strategy("vol_target_cdi_br", market=m) for m in ("brasil_cdi", "b3_avista")]
        a, b = (s.signal_fn(ohlc, **{**s.default_params, "max_weight": 1.0})[-1] for s in pesos)
        self.assertAlmostEqual(b / a, (365 / 252) ** 0.5, places=2)

    def test_dual_momentum_exige_o_cdi_dos_pregoes(self) -> None:
        # +7% em 120 pregões: acima da régua de 120 dias corridos (6,4%), abaixo da de 120 pregões (8,5%).
        c = 100 * 1.07 ** (np.arange(300) / 120)
        ohlc = {"open": c, "high": c, "low": c, "close": c}
        final = [s.signal_fn(ohlc, **s.default_params)[-1]
                 for s in (get_strategy("dual_momentum_cdi_br", market=m) for m in ("brasil_cdi", "b3_avista"))]
        self.assertGreater(final[0], 0)
        self.assertEqual(final[1], 0)

    def test_regra_ajustada_roda_em_paralelo_com_o_mesmo_resultado(self) -> None:
        ohlc = df_to_ohlc(generate_demo_data(n_bars=700, interval="1d", seed=5))
        spec = get_strategy("vol_target_cdi_br", market="b3_avista")
        cfg = BacktestConfig.for_market("b3_avista", interval="1d")
        with patch("quant_lab.gates.ProcessPoolExecutor", wraps=__import__("concurrent.futures").futures.ProcessPoolExecutor) as pool:
            par = run_four_gates(ohlc, spec, cfg, is_perms=60, wf_perms=20, workers=2)
            self.assertTrue(pool.called)
        self.assertEqual(par.to_dict(), run_four_gates(ohlc, spec, cfg, is_perms=60, wf_perms=20, workers=1).to_dict())

    def test_regra_que_nao_viaja_entre_processos_roda_em_serie(self) -> None:
        ohlc = df_to_ohlc(generate_demo_data(n_bars=500, interval="1d", seed=5))
        base = STRATEGIES["media_longa_spot"]
        spec = replace(base, signal_fn=lambda o, **p: base.signal_fn(o, **p))
        rep = run_four_gates(ohlc, spec, BacktestConfig.for_market("spot_brl", interval="1d"), is_perms=60, wf_perms=20, workers=2)
        self.assertEqual(rep.gate2_permutations, 60)

    def test_processos_quebrados_caem_para_serie(self) -> None:
        from concurrent.futures.process import BrokenProcessPool
        ohlc = df_to_ohlc(generate_demo_data(n_bars=500, interval="1d", seed=5))
        cfg, spec = BacktestConfig.for_market("spot_brl", interval="1d"), STRATEGIES["media_longa_spot"]
        with patch("quant_lab.gates.ProcessPoolExecutor", side_effect=BrokenProcessPool("fim")):
            rep = run_four_gates(ohlc, spec, cfg, is_perms=60, wf_perms=20, workers=2)
        self.assertEqual(rep.to_dict(), run_four_gates(ohlc, spec, cfg, is_perms=60, wf_perms=20, workers=1).to_dict())


class TestDadosDaB3(unittest.TestCase):
    def test_historico_fechado_descarta_o_pregao_de_hoje(self) -> None:
        hoje = pd.Timestamp("2026-12-24 15:00", tz="UTC")
        ts = pd.date_range("2026-11-02 13:00", "2026-12-24 13:00", freq="D", tz="UTC")
        df = pd.DataFrame({"timestamp": ts, **{k: np.arange(len(ts)) + 10.0 for k in ("open", "high", "low", "close", "volume")}})
        with patch.object(b3, "fetch_b3_klines", return_value=df):
            out = b3.baixar_historico_fechado("BOVA11", 60, agora=hoje)
        self.assertEqual(str(out["timestamp"].iloc[-1])[:10], "2026-12-23")


    def test_cdi_das_barras_e_a_selic_oficial_acumulada(self) -> None:
        df = pd.DataFrame({"timestamp": ["2026-12-21 13:00:00+00:00", "2026-12-23 13:00:00+00:00"]})  # 22/12 sem pregão
        bcb = pd.DataFrame({"data": ["2026-12-21", "2026-12-22", "2026-12-23"], "valor": [0.05, 0.05, 0.04]})
        with patch.object(view_export, "fetch_bcb_series_sgs", return_value=bcb):
            taxas = view_export.selic_oficial_das_barras(df)
        np.testing.assert_allclose(taxas, [0.0005, 1.0005 * 1.0004 - 1])

    def test_banco_central_fora_do_ar_tenta_de_novo_e_explica(self) -> None:
        df = pd.DataFrame({"timestamp": ["2026-12-22 13:00:00+00:00", "2026-12-23 13:00:00+00:00"]})
        bcb = pd.DataFrame({"data": ["2026-12-22", "2026-12-23"], "valor": [0.05, 0.05]})
        with patch.object(view_export.time, "sleep"):
            with patch.object(view_export, "fetch_bcb_series_sgs", side_effect=[TimeoutError(), bcb]):
                self.assertEqual(len(view_export.selic_oficial_das_barras(df)), 2)
            with patch.object(view_export, "fetch_bcb_series_sgs", side_effect=TimeoutError("lento")), \
                    self.assertRaisesRegex(RuntimeError, "Banco Central"):
                view_export.selic_oficial_das_barras(df)


class TestRegistroEPainel(unittest.TestCase):
    def test_rodada_de_etf_guarda_contexto_e_chega_ao_painel(self) -> None:
        ohlc = df_to_ohlc(generate_demo_data(n_bars=500, interval="1d", seed=5))
        rep = run_four_gates(ohlc, STRATEGIES["media_longa_spot"], BacktestConfig.for_market("b3_avista", interval="1d"),
                             is_perms=3, wf_perms=3, workers=1)
        with tempfile.TemporaryDirectory() as tmp:
            j = Path(tmp) / "j.jsonl"
            log_experiment("BOVA11-B3", "1d", rep, j, contexto={"market": "b3_avista", "cdi": "Selic diária BCB"})
            linha = json.loads(j.read_text(encoding="utf-8"))
            painel = _extract_gates_summary(journal_path=j, audit_path=Path(tmp) / "nao_existe")
        self.assertEqual(linha["contexto"], {"market": "b3_avista", "cdi": "Selic diária BCB"})
        self.assertIn("BOVA11|media_longa_spot", painel)

    def _cli_gates(self, tmp: str, *extra: str) -> dict:
        """Roda `cli.py gates` num ETF com preços e Selic de mentira e devolve o que iria para o diário."""
        import cli
        df = generate_demo_data(n_bars=500, interval="1d", seed=5)
        datas = pd.to_datetime(df["timestamp"], utc=True).dt.strftime("%Y-%m-%d")
        gravado: dict = {}

        def diario(symbol, interval, report, **kw):
            gravado.update(kw, linha=log_experiment(symbol, interval, report, Path(tmp) / "j.jsonl", **kw))
            return gravado["linha"]

        argv = ["cli.py", "gates", "--market", "b3_avista", "--symbol", "BOVA11", "--strategy", "media_longa_spot",
                "--is-perms", "1000", "--wf-perms", "150", *extra]
        rapido = lambda **kw: run_four_gates(**{**kw, "is_perms": 3, "wf_perms": 3, "workers": 1})
        with patch.object(sys, "argv", argv), patch.object(cli, "baixar_historico_fechado", return_value=df), \
                patch.object(view_export, "fetch_bcb_series_sgs", return_value=pd.DataFrame({"data": datas, "valor": 0.05})), \
                patch.object(cli, "log_experiment", side_effect=diario), patch("builtins.print"), \
                patch.object(cli, "min_wf_perms_for_next_test", side_effect=lambda sym, **kw: min_wf_perms_for_next_test(
                    sym, Path(tmp) / "j.jsonl", **kw)), \
                patch.object(cli, "run_four_gates", side_effect=lambda **kw: gravado.update(perms=kw["wf_perms"]) or rapido(**kw)):
            cli.main()
        return gravado

    def test_contexto_descreve_a_rodada_como_ela_foi(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c = self._cli_gates(tmp)["linha"]["contexto"]
            self.assertEqual(c, self._cli_gates(tmp)["linha"]["contexto"])
        self.assertIsNone(c["caixa_pct_aa"])  # o caixa rendeu a Selic real, não uma taxa fixa
        self.assertRegex(c["dados_sha256"], r"^[0-9a-f]{64}$")
        self.assertLess(c["de"], c["ate"])

    def test_cdi_fixo_e_recusado_quando_vale_a_selic_real(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(SystemExit, "Selic"):
            self._cli_gates(tmp, "--cdi-anual", "1")

    def test_testes_planejados_fixam_a_regua_e_so_apertam(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            primeira = self._cli_gates(tmp, "--testes-planejados", "8")
            segunda = self._cli_gates(tmp)
            terceira = self._cli_gates(tmp, "--testes-planejados", "2")
        self.assertEqual((primeira["linha"]["bonferroni_wf_alpha"], primeira["perms"]), (0.05 / 8, 320))
        self.assertEqual(primeira["linha"]["tests_on_this_symbol"], 1)
        self.assertEqual(segunda["linha"]["bonferroni_wf_alpha"], 0.025)
        self.assertAlmostEqual(terceira["linha"]["bonferroni_wf_alpha"], 0.05 / 3)

    def test_texto_do_gate4_explica_o_lote_declarado(self) -> None:
        from quant_lab.explain import explain_gates
        ohlc = df_to_ohlc(generate_demo_data(n_bars=500, interval="1d", seed=5))
        rep = run_four_gates(ohlc, STRATEGIES["media_longa_spot"], BacktestConfig.for_market("b3_avista", interval="1d"),
                             is_perms=3, wf_perms=3, workers=1).to_dict()
        texto = explain_gates(rep, 0.05 / 8, 1, planejados=8)["gates"][3]["explicacao"]
        self.assertIn("lote declarado de 8 testes", texto)
        self.assertIn("0,62%", texto.replace("0,63%", "0,62%"))
        self.assertIn("já teve 9 testes", explain_gates(rep, 0.05 / 9, 9, planejados=8)["gates"][3]["explicacao"])

    def test_dados_congelados_reproduzem_a_impressao_do_diario(self) -> None:
        import cli
        raiz = Path(__file__).resolve().parents[1]
        selic = pd.read_csv(raiz / "validacao" / "SELIC-ETFS-20261222.csv", float_precision="round_trip")
        linhas = [json.loads(x) for x in (raiz / "experiments" / "journal.jsonl").read_text(encoding="utf-8").splitlines() if x]
        for ticker in ("BOVA11", "IVVB11", "GOLD11"):
            df = pd.read_csv(raiz / "validacao" / f"{ticker}-1d-20261222.csv", float_precision="round_trip")
            inicio = str(df["timestamp"].iloc[0])[:10]
            with patch.object(view_export, "fetch_bcb_series_sgs", return_value=selic[selic["data"] >= inicio]):
                digital = cli._impressao_digital(df, view_export.selic_oficial_das_barras(df))
            rodadas = [x for x in linhas if x["symbol"] == f"{ticker}-B3" and x["contexto"]["ate"] == "2026-12-22"]
            self.assertEqual(len(rodadas), 8)
            self.assertEqual({x["contexto"]["dados_sha256"] for x in rodadas}, {digital}, ticker)


if __name__ == "__main__":
    unittest.main()
