"""Gate 3 em BRL: a estratégia precisa vencer o CDI e o "só segurar" no trecho fora da amostra."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from quant_lab.engine import BacktestConfig, run_backtest_from_positions
from quant_lab.explain import explain_gates
from quant_lab.gates import exigir_mercado_em_reais, run_four_gates
from quant_lab.journal import log_experiment
from quant_lab.strategies import StrategySpec
from quant_lab.view_export import _extract_gates_summary


def _compra_apos_queda(ohlc: dict, **_) -> np.ndarray:
    c = ohlc["close"]
    return np.concatenate(([0.0], (c[1:] < c[:-1]).astype(float)))


SPEC = StrategySpec(
    name="teste_zigzag", family="teste", description="", signal_fn=_compra_apos_queda,
    default_params={}, param_grid=[{}], spot_compatible=True,
)


def _rodar(alta: float, queda: float, market: str = "spot_brl", **cfg):
    """Preço alterna alta e queda fixas; a regra compra só antes das altas (cerca de 100 operações fora da amostra)."""
    r = np.where(np.arange(500) % 2 == 0, 1 + alta, 1 - queda)
    c = 100 * np.cumprod(r)
    o = np.concatenate(([100.0], c[:-1]))
    ohlc = {"open": o, "high": np.maximum(o, c), "low": np.minimum(o, c), "close": c}
    config = BacktestConfig.for_market(market, interval="1d", **cfg)
    return run_four_gates(ohlc, SPEC, config, is_perms=3, wf_perms=3, workers=1)


class TestGate3Referencias(unittest.TestCase):
    def test_vence_cdi_e_segurar_passa(self) -> None:
        rep = _rodar(0.01, 0.01)
        self.assertTrue(rep.gate3_passed)
        self.assertGreater(rep.gate3_wf_metrics["closed_trades"], 30)

    def test_lucro_abaixo_do_cdi_reprova_no_spot_brl(self) -> None:
        rep = _rodar(0.0031, 0.0031)
        ret = rep.gate3_wf_metrics["total_return_pct"]
        self.assertGreater(ret, 0)
        self.assertGreaterEqual(rep.gate3_wf_pf, 1.05)
        self.assertAlmostEqual(rep.gate3_cdi_return_pct, (1.141 ** (199 / 365) - 1) * 100, places=2)
        self.assertGreater(rep.gate3_cdi_return_pct, ret)
        self.assertFalse(rep.gate3_passed)

    def test_perder_para_segurar_reprova(self) -> None:
        for market in ("spot_brl", "brasil_cdi"):
            rep = _rodar(0.01, 0.0001, market)
            m = rep.gate3_wf_metrics
            self.assertGreater(m["total_return_pct"], rep.gate3_cdi_return_pct)
            self.assertLess(m["total_return_pct"], m["buy_and_hold_return_pct"])
            self.assertFalse(rep.gate3_passed, market)

    def test_taxa_cdi_zero_nao_desliga_a_exigencia(self) -> None:
        rep = _rodar(0.0031, 0.0031, cash_yield_annual_pct=0.0)
        self.assertGreater(rep.gate3_cdi_return_pct, 0)
        self.assertFalse(rep.gate3_passed)

    def test_taxa_baixa_nao_baixa_a_regua_e_taxa_alta_sobe(self) -> None:
        padrao = _rodar(0.0031, 0.0031).gate3_cdi_return_pct
        for market in ("spot_brl", "brasil_cdi"):
            rep = _rodar(0.0031, 0.0031, market, cash_yield_annual_pct=0.01)
            self.assertEqual(rep.gate3_cdi_return_pct, padrao, market)
            self.assertFalse(rep.gate3_passed, market)
        self.assertGreater(_rodar(0.01, 0.01, cash_yield_annual_pct=20.0).gate3_cdi_return_pct, padrao)

    def test_par_em_reais_nao_roda_como_mercado_em_dolar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:  # fora do projeto: uma falha aqui nunca escreve no diário real
            for market, comando in (("spot", "gates"), ("spot", "batch"), ("futures", "gates")):
                r = subprocess.run(
                    [sys.executable, str(RAIZ / "cli.py"), comando, "--market", market, "--symbol", "BTCBRL"],
                    cwd=tmp, capture_output=True, text=True, timeout=60,
                )
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("é cotado em reais", r.stdout + r.stderr)
        for market, simbolo in (("spot", "BTCUSDT"), ("futures", "ETHUSDT"), ("spot_brl", "BTCBRL"), ("brasil_cdi", "BTCBRL")):
            exigir_mercado_em_reais(simbolo, market)
        with self.assertRaises(ValueError):
            exigir_mercado_em_reais("solbrl", "spot")

    def test_fora_do_real_a_regra_nao_muda(self) -> None:
        rep = _rodar(0.01, 0.0001, "spot")
        self.assertIsNone(rep.gate3_cdi_return_pct)
        self.assertTrue(rep.gate3_passed)

    def test_explicacao_diz_o_que_faltou(self) -> None:
        cdi = _rodar(0.0031, 0.0031).to_dict(compact=True)
        bh = _rodar(0.01, 0.0001).to_dict(compact=True)
        self.assertIn("Não venceu o CDI", explain_gates(cdi)["gates"][2]["explicacao"])
        self.assertIn("Rendeu menos que só segurar", explain_gates(bh)["gates"][2]["explicacao"])
        # Rodada antiga, sem o campo novo: não inventa uma exigência que não existia.
        cdi.pop("gate3_cdi_return_pct")
        self.assertNotIn("CDI", explain_gates(cdi)["gates"][2]["explicacao"])

    def test_painel_recebe_as_referencias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            j = Path(tmp) / "j.jsonl"
            rep = _rodar(0.01, 0.0001)
            log_experiment("BTCBRL-SPOT", "1d", rep, journal_path=j)
            g = _extract_gates_summary(journal_path=j, audit_path=Path(tmp) / "nao_existe")["BTCBRL|teste_zigzag"]
        self.assertEqual(g["g3_cdi"], rep.gate3_cdi_return_pct)
        self.assertEqual(g["g3_bh"], rep.gate3_wf_metrics["buy_and_hold_return_pct"])


class TestAnoDaB3(unittest.TestCase):
    def test_cdi_e_cagr_da_b3_usam_252_pregoes(self) -> None:
        c = np.linspace(100, 110, 253)  # 252 retornos = um ano de pregões
        for intervalo in ("1d", "4h"):  # os dados da B3 são sempre diários
            m = run_backtest_from_positions(c, np.ones(253), BacktestConfig.for_market("b3_avista", interval=intervalo))
            self.assertAlmostEqual(m.cdi_benchmark_return_pct, 14.10, places=2)
            self.assertAlmostEqual(m.cagr_pct, m.total_return_pct, places=1)

    def test_barras_por_ano_precisa_ser_positivo(self) -> None:
        for valor in (0, -10):
            with self.assertRaises(ValueError):
                BacktestConfig(bars_per_year=valor)

    def test_cripto_continua_com_365(self) -> None:
        m = run_backtest_from_positions(np.ones(366), np.zeros(366), BacktestConfig.for_market("brasil_cdi", interval="1d"))
        self.assertAlmostEqual(m.cdi_benchmark_return_pct, 14.10, places=2)


if __name__ == "__main__":
    unittest.main()
