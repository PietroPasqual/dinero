"""Testes automatizados v3: zero look-ahead, invariantes OHLC, Spot BRL, ledger BRL, kill switch, bridge e decision gates."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import numpy as np

from quant_lab.brl_ledger import BrlLedger
from quant_lab.data_loader import fetch_binance_klines, generate_demo_data
from quant_lab.decision_gate import (
    AutonomyLevel,
    DecisionResult,
    check_signal,
    guard_action,
    review_trade,
    route_task,
)
from quant_lab.engine import BacktestConfig, df_to_ohlc, run_backtest_from_positions
from quant_lab.freqtrade_bridge import FreqtradeConfig, FreqtradeReadOnlyBridge
from quant_lab.gates import permute_ohlc_bars, run_four_gates
from quant_lab.explain import explain_backtest, explain_gates, explain_journal, glossario
from quant_lab.journal import asset_key, log_experiment, min_wf_perms_for_next_test
from quant_lab.paper_trader import PaperTrader, RiskLimits
from quant_lab.strategies import STRATEGIES, get_strategy


class TestQuantLabV3(unittest.TestCase):
    def test_momentum_banda_atrasa_sinal_e_mantem_posicao_dentro_da_banda(self) -> None:
        spec = get_strategy("momentum_banda_spot", market="spot_brl")
        close = np.array([100., 101., 100., 103., 100., 98., 101.])
        # Com dois períodos, o retorno em t=3 abre em t=4. O retorno zero mantém a posição.
        pos = spec.signal_fn({"close": close}, lookback=2)
        np.testing.assert_array_equal(pos, [0, 0, 0, 0, 1, 1, 0])
        limites = np.array([100., 101., 100., 99., 100.])
        np.testing.assert_array_equal(spec.signal_fn({"close": limites}, lookback=1), np.zeros(5))

    def test_media_longa_usa_somente_o_fechamento_anterior(self) -> None:
        spec = get_strategy("media_longa_spot", market="spot_brl")
        close = np.array([2., 4., 4., 1., 1., 5.])
        # Em igualdade com a média, mantém o estado. A queda em t=3 só fecha em t=4.
        pos = spec.signal_fn({"close": close}, lookback=2)
        np.testing.assert_array_equal(pos, [0, 0, 1, 1, 0, 0])
        np.testing.assert_array_equal(spec.signal_fn({"close": close[:2]}, lookback=2), [0, 0])

    def test_zero_lookahead_bias_all_strategies(self) -> None:
        df = generate_demo_data(n_bars=300, seed=7)
        ohlc_a = df_to_ohlc(df)
        ohlc_b = {k: v.copy() for k, v in ohlc_a.items()}
        cutoff = 180
        for k in ohlc_b:
            ohlc_b[k][cutoff + 1 :] *= 3.5

        for spec in STRATEGIES.values():
            pos_a = spec.signal_fn(ohlc_a, **spec.default_params)
            pos_b = spec.signal_fn(ohlc_b, **spec.default_params)
            np.testing.assert_array_equal(
                pos_a[: cutoff + 1],
                pos_b[: cutoff + 1],
                err_msg=f"Look-ahead detectado em {spec.name}!",
            )

    def test_ohlc_permutation_geometry_invariants(self) -> None:
        df = generate_demo_data(n_bars=400, seed=11)
        ohlc = df_to_ohlc(df)
        rng = np.random.default_rng(123)
        perm = permute_ohlc_bars(ohlc, rng, start_idx=50)

        np.testing.assert_array_equal(ohlc["close"][:51], perm["close"][:51])
        self.assertTrue(np.all(perm["high"] >= np.maximum(perm["open"], perm["close"]) - 1e-9))
        self.assertTrue(np.all(perm["low"] <= np.minimum(perm["open"], perm["close"]) + 1e-9))

    def test_funding_and_fees_reduce_return(self) -> None:
        df = generate_demo_data(n_bars=250, seed=3, regime_trend=True)
        ohlc = df_to_ohlc(df)
        pos = np.ones(len(ohlc["close"]), dtype=float)
        m_zero = run_backtest_from_positions(
            ohlc["close"], pos, BacktestConfig(fee_rate=0.0, slippage_rate=0.0, funding_rate_8h=0.0)
        )
        m_cost = run_backtest_from_positions(
            ohlc["close"], pos, BacktestConfig(fee_rate=0.001, slippage_rate=0.0005, funding_rate_8h=0.0005)
        )
        self.assertLess(m_cost.final_capital, m_zero.final_capital)

    def test_spot_brl_market_config_and_buy_and_hold(self) -> None:
        brl_cfg = BacktestConfig.for_market(market="spot_brl", leverage=5.0, interval="4h", initial_capital=500.0)
        self.assertEqual(brl_cfg.currency, "BRL")
        self.assertEqual(brl_cfg.funding_rate_8h, 0.0)
        self.assertEqual(brl_cfg.leverage, 1.0)
        self.assertEqual(brl_cfg.fee_rate, 0.001)
        self.assertEqual(brl_cfg.slippage_rate, 0.0005)
        self.assertEqual(brl_cfg.initial_capital, 500.0)

        close = np.array([100.0, 120.0, 90.0, 150.0])
        pos = np.zeros_like(close)
        m = run_backtest_from_positions(close, pos, brl_cfg)
        self.assertEqual(m.buy_and_hold_return_pct, 50.0)
        self.assertEqual(m.buy_and_hold_max_dd_pct, -25.0)

    def test_all_spot_compatible_strategies_are_strictly_long_only(self) -> None:
        df = generate_demo_data(n_bars=500, seed=19)
        ohlc = df_to_ohlc(df)
        spot_specs = [s for s in STRATEGIES.values() if s.spot_compatible]
        self.assertGreaterEqual(len(spot_specs), 3)
        for spec in spot_specs:
            pos = spec.signal_fn(ohlc, **spec.default_params)
            self.assertTrue(np.all(pos >= 0.0), f"{spec.name} operou vendido sendo spot_compatible!")
            self.assertTrue(np.any(pos == 0.0), f"{spec.name} deve ficar neutra (em caixa BRL) parte do tempo.")

    def test_brl_ledger_avg_cost_and_monthly_alert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ledger = BrlLedger(log_path=Path(tmp) / "brl.jsonl", monthly_sales_alert_brl=1000.0)
            dt = datetime(2026, 11, 20, tzinfo=timezone.utc)
            ledger.record_buy("BTCBRL", qty=0.002, price_brl=500000.0, fee_brl=1.0, when=dt)
            sell = ledger.record_sell("BTCBRL", qty=0.002, price_brl=550000.0, fee_brl=1.1, when=dt)
            self.assertAlmostEqual(sell["realized_pnl_brl"], 97.9, places=1)
            summary = ledger.monthly_sales_summary("2026-11")
            self.assertEqual(summary["gross_sales_brl"], 1100.0)
            self.assertTrue(summary["near_or_above_alert"])

    def test_paper_trader_kill_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            trader = PaperTrader(
                limits=RiskLimits(max_risk_per_trade_pct=10.0, max_daily_loss_pct=3.0, max_open_positions=2),
                state_path=Path(tmp) / "state.json",
                log_path=Path(tmp) / "log.jsonl",
            )
            trader.on_signal("BTCBRL", 1.0, 500000.0)
            res = trader.on_signal("BTCBRL", 0.0, 450000.0)
            self.assertEqual(res["status"], "CLOSED_AND_HALTED")
            blocked = trader.on_signal("ETHBRL", 1.0, 15000.0)
            self.assertEqual(blocked["status"], "BLOCKED")

    def test_freqtrade_bridge_blocks_remote_and_writes(self) -> None:
        with self.assertRaises(ValueError):
            FreqtradeReadOnlyBridge(FreqtradeConfig("http://198.51.100.10:8080", "u", "p"))

        bridge = FreqtradeReadOnlyBridge(FreqtradeConfig("http://127.0.0.1:8080", "u", "p"))
        with self.assertRaises(PermissionError):
            bridge._get("/api/v1/forceenter")

    def test_decision_gates_and_autonomy_levels(self) -> None:
        g4 = guard_action("withdraw_brl", AutonomyLevel.IRREVERSIBLE)
        self.assertEqual(g4.decision, "deny")

        g3 = guard_action("buy_btc_brl", AutonomyLevel.TRADE, dry_run=True)
        self.assertEqual(g3.decision, "human_review")

        rev_empty = review_trade(100.0, 97.0, 106.0, [])
        self.assertEqual(rev_empty.decision, "verify_more")

        rev_ok = review_trade(100.0, 97.0, 106.0, [{"entry_price": 100.2, "exit_price": 105.8}])
        self.assertEqual(rev_ok.decision, "closed_as_planned")

        sig_conflict = check_signal(
            "SOL/BRL", "long", ["BTC/BRL", "SOL/BRL"], True, ["a", "b"], ["BTC abaixo da abertura"]
        )
        self.assertEqual(sig_conflict.decision, "verify_more")

        sig_out = check_signal("DOGE/BRL", "long", ["BTC/BRL"], True, ["a", "b"], [])
        self.assertEqual(sig_out.decision, "reject")

        rt = route_task("Checar setup", ["scout", "chart", "gates"], [], ["trading_bot", "human_review"], bot_running=False)
        self.assertEqual(rt.decision, "human_review")

    def test_gate3_requires_min_oos_trades(self) -> None:
        ohlc = df_to_ohlc(generate_demo_data(n_bars=1600))
        rep = run_four_gates(ohlc, STRATEGIES["rsi_mean_reversion"], BacktestConfig(), is_perms=5, wf_perms=3)
        self.assertLess(rep.gate3_wf_metrics["closed_trades"], 30)
        self.assertGreaterEqual(rep.gate3_wf_pf, 1.05)
        self.assertFalse(rep.gate3_passed)
        self.assertFalse(rep.overall_passed)
        self.assertEqual(rep.gate3_min_trades, 30)

    def test_bonferroni_groups_same_asset_across_quotes(self) -> None:
        self.assertEqual(asset_key("BTCUSDT"), "BTC")
        self.assertEqual(asset_key("BTCUSDT-SPOT"), "BTC")
        self.assertEqual(asset_key("BTCBRL-SPOT"), "BTC")
        self.assertEqual(asset_key("SOLBRL-SPOT"), "SOL")
        self.assertNotEqual(asset_key("DEMO(BTCUSDT)"), "BTC")


class TestRegressoes(unittest.TestCase):
    def test_bonferroni_continua_alcancavel_com_muitos_testes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "j.jsonl"
            for anteriores in (0, 3, 7, 8, 50, 150):
                journal.write_text('{"symbol": "BTCBRL-SPOT"}\n' * anteriores, encoding="utf-8")
                n = min_wf_perms_for_next_test("BTCUSDT", journal)
                self.assertGreaterEqual(n, 150)
                self.assertLess(round(1 / (n + 1), 4), round(0.05 / (anteriores + 1), 5))

    def test_alavancagem_liquida_pelo_pavio_e_spot_nao(self) -> None:
        close = np.array([100.0, 100.0, 100.0, 130.0, 130.0])
        low = np.array([100.0, 100.0, 80.0, 100.0, 130.0])
        pos = np.ones(5)
        alav = run_backtest_from_positions(close, pos, BacktestConfig(leverage=10.0), high=close, low=low)
        self.assertTrue(alav.liquidated)
        self.assertEqual(alav.final_capital, 0.0)
        self.assertIn("LIQUIDADA", explain_backtest(alav.to_dict())["resumo"])
        spot = run_backtest_from_positions(close, pos, BacktestConfig(), high=close, low=low)
        self.assertFalse(spot.liquidated)
        self.assertGreater(spot.final_capital, 1000.0)
        vendido = run_backtest_from_positions(
            np.array([100.0, 112.0, 90.0]), -np.ones(3), BacktestConfig(leverage=10.0)
        )
        self.assertTrue(vendido.liquidated)

    def test_spot_recusa_estrategia_vendida_e_funding(self) -> None:
        for market in ("spot", "spot_brl"):
            with self.assertRaises(ValueError):
                get_strategy("ema_crossover", market=market)
            with self.assertRaises(ValueError):
                BacktestConfig.for_market(market, funding_rate_8h=0.001)
        self.assertIs(get_strategy("ema_crossover", market="futures"), STRATEGIES["ema_crossover"])

    def test_bonferroni_decidido_antes_do_arredondamento(self) -> None:
        from quant_lab import gates

        ohlc = df_to_ohlc(generate_demo_data(n_bars=600))
        # 1/140 fica exatamente no limite do 7º teste. O arredondamento não pode aprová-lo.
        with mock.patch.object(gates, "_worker_wf_batch_inline", return_value=[-1.0] * 139):
            report = run_four_gates(ohlc, STRATEGIES["ema_regime_long_only_spot"],
                                    is_perms=2, wf_perms=139, workers=1)
        self.assertEqual(report.gate4_wf_p_value, 1 / 140)
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / "j.jsonl"
            journal.write_text('{"symbol":"BTCBRL-SPOT"}\n' * 6, encoding="utf-8")
            entry = log_experiment("BTCBRL-SPOT", "4h", report, journal)
        self.assertEqual(entry["bonferroni_wf_alpha"], 1 / 140)
        self.assertFalse(entry["bonferroni_wf_passed"])

    def test_posicao_aberta_no_fim_nao_conta_como_trade_fechado(self) -> None:
        cfg = BacktestConfig.for_market("spot_brl")
        close = np.array([100.0, 105.0, 110.0, 115.0])
        aberto = run_backtest_from_positions(close, np.ones(4), cfg)
        self.assertGreater(aberto.total_return_pct, 0)
        self.assertEqual((aberto.closed_trades, aberto.win_rate_pct), (0, 0.0))
        reaberto = run_backtest_from_positions(close, np.array([1, 0, 1, 1]), cfg)
        self.assertEqual((reaberto.closed_trades, reaberto.win_rate_pct), (1, 100.0))
        liquidado = run_backtest_from_positions(close[::-1], np.ones(4), BacktestConfig(leverage=25))
        self.assertTrue(liquidado.liquidated)
        self.assertEqual(liquidado.closed_trades, 1)

    def test_taxa_de_saida_conta_na_taxa_de_acerto(self) -> None:
        close = np.array([100.0, 100.0, 100.2, 100.2, 100.2])
        m = run_backtest_from_positions(close, np.array([0, 1.0, 0, 0, 0]), BacktestConfig.for_market("spot_brl"))
        self.assertEqual((m.closed_trades, m.win_rate_pct), (1, 0.0))
        inversao = run_backtest_from_positions(
            np.array([100.0, 100.2, 100.2, 100.2]), np.array([1.0, -1.0, 0, 0]), BacktestConfig.for_market("spot_brl")
        )
        self.assertEqual((inversao.closed_trades, inversao.win_rate_pct), (2, 0.0))

    def test_configuracao_invalida_e_serie_curta(self) -> None:
        for kwargs in ({"initial_capital": 0}, {"initial_capital": -1}, {"leverage": 0}, {"leverage": 500}):
            with self.assertRaises(ValueError):
                BacktestConfig(**kwargs)
        run_backtest_from_positions(np.array([100.0, 200.0]), np.ones(2))  # não pode estourar o CAGR

    def test_paper_trader_fecha_apos_kill_switch_e_reinicia_no_dia_seguinte(self) -> None:
        agora = [datetime(2026, 11, 20, 12, tzinfo=timezone.utc)]
        with tempfile.TemporaryDirectory() as tmp:
            t = PaperTrader(state_path=Path(tmp) / "s.json", log_path=Path(tmp) / "l.jsonl", clock=lambda: agora[0])
            t.on_signal("BTC", 1.0, 100.0)
            t.on_signal("ETH", 1.0, 100.0)
            self.assertEqual(t.on_signal("BTC", 0.0, 50.0)["status"], "CLOSED_AND_HALTED")
            self.assertEqual(t.on_signal("SOL", 1.0, 10.0)["status"], "BLOCKED")
            self.assertEqual(t.on_signal("ETH", 0.0, 100.0)["status"], "CLOSED_AND_HALTED")
            self.assertEqual(t.state.open_positions, {})
            agora[0] = datetime(2026, 11, 21, 12, tzinfo=timezone.utc)
            self.assertEqual(t.on_signal("SOL", 1.0, 10.0)["status"], "OK")

    def test_paper_trader_considera_perda_aberta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = PaperTrader(state_path=Path(tmp) / "s.json", log_path=Path(tmp) / "l.jsonl")
            t.on_signal("BTC", 1.0, 100.0)
            t.on_signal("BTC", 1.0, 1.0)
            self.assertTrue(t.state.kill_switch_triggered)
            self.assertEqual(t.on_signal("ETH", 1.0, 10.0)["status"], "BLOCKED")

    def test_ledger_recusa_venda_sem_saldo_e_usa_mes_de_brasilia(self) -> None:
        brt = timezone(timedelta(hours=-3))
        with tempfile.TemporaryDirectory() as tmp:
            ledger = BrlLedger(log_path=Path(tmp) / "brl.jsonl")
            with self.assertRaises(ValueError):
                ledger.record_sell("BTCBRL", 1, 100.0)
            ledger.record_buy("BTCBRL", 1, 100.0)
            with self.assertRaises(ValueError):
                ledger.record_sell("BTCBRL", 2, 100.0)
            with self.assertRaises(ValueError):
                ledger.record_buy("BTCBRL", -1, 100.0)
            noite = datetime(2026, 10, 31, 22, tzinfo=brt).astimezone(timezone.utc)
            self.assertEqual(ledger.record_sell("BTCBRL", 1, 100.0, when=noite)["month"], "2026-10")

    def test_gate_whitelist_vazia_e_backend_remoto_nao_afrouxa(self) -> None:
        self.assertEqual(check_signal("X", "long", [], True, ["a", "b"], []).decision, "reject")
        aceita = DecisionResult("accept", 1.0, "typesafe_jev", "", ("accept", "verify_more", "reject"))
        with mock.patch("quant_lab.decision_gate._try_remote_jev", return_value=aceita):
            self.assertEqual(check_signal("X", "long", ["BTC"], True, ["a", "b"], []).decision, "reject")
            self.assertEqual(check_signal("BTC", "long", ["BTC"], False, ["a", "b"], []).decision, "reject")
            self.assertEqual(check_signal("BTC", "long", ["BTC"], True, ["a"], []).decision, "verify_more")
        rigida = DecisionResult("reject", 1.0, "typesafe_jev", "", ("accept", "verify_more", "reject"))
        with mock.patch("quant_lab.decision_gate._try_remote_jev", return_value=rigida):
            self.assertEqual(check_signal("BTC", "long", ["BTC"], True, ["a", "b"], []).decision, "reject")

    def test_candle_em_formacao_e_descartado(self) -> None:
        agora = int(time.time() * 1000)
        passo = 4 * 60 * 60 * 1000
        linhas = [[agora - passo * 2, 1, 1, 1, 1, 1, agora - passo - 1, 0, 0, 0, 0, 0],
                  [agora - passo, 1, 1, 1, 1, 1, agora + passo, 0, 0, 0, 0, 0]]
        resposta = mock.MagicMock()
        resposta.__enter__.return_value.read.return_value = json.dumps(linhas).encode()
        with mock.patch("urllib.request.urlopen", return_value=resposta):
            df = fetch_binance_klines("BTCBRL", "4h", 2, market="spot", cache_dir=None)
        self.assertEqual(len(df), 1)


def _fake_report(**over) -> dict:
    rep = {
        "strategy": "x", "gate1_passed": True, "gate1_in_sample_pf": 1.4, "gate1_plateau_ratio_pct": 60.0,
        "gate2_passed": True, "gate2_p_value": 0.002, "gate3_passed": True, "gate3_wf_pf": 1.3,
        "gate3_min_trades": 30, "gate4_passed": True, "gate4_wf_p_value": 0.001, "overall_passed": True,
        "gate3_wf_metrics": {"currency": "BRL", "closed_trades": 45, "total_return_pct": 18.0,
                             "buy_and_hold_return_pct": 5.0, "max_drawdown_pct": -9.0},
    }
    rep.update(over)
    return rep


class TestExplicacoesIniciante(unittest.TestCase):
    def test_semaforo_verde_so_quando_passa_em_tudo_inclusive_bonferroni(self) -> None:
        ok = explain_gates(_fake_report(), bonferroni_alpha=0.01, tests_on_symbol=5)
        self.assertEqual(ok["semaforo"], "🟢")
        self.assertIn("paper trading", ok["proximo_passo"])
        self.assertEqual(ok["moeda"], "R$")

        sorte = explain_gates(_fake_report(gate4_wf_p_value=0.03), bonferroni_alpha=0.01, tests_on_symbol=5)
        self.assertEqual(sorte["semaforo"], "🟡")
        self.assertIn("Não opere", sorte["proximo_passo"])

    def test_reprovada_aponta_primeiro_gate_e_avisa_poucos_trades(self) -> None:
        wf = {"currency": "BRL", "closed_trades": 2, "total_return_pct": 8.6, "buy_and_hold_return_pct": -12.0,
              "max_drawdown_pct": -1.4}
        r = explain_gates(_fake_report(gate2_passed=False, gate2_p_value=0.37, gate3_passed=False,
                                       overall_passed=False, gate3_wf_metrics=wf))
        self.assertEqual(r["semaforo"], "🔴")
        self.assertIn("Gate 2", r["resumo"])
        self.assertTrue(any("2 operações" in a for a in r["atencao"]))

    def test_nunca_libera_dinheiro_real(self) -> None:
        self.assertFalse(explain_gates(_fake_report(), 0.05, 1)["pode_operar_dinheiro_real"])
        m = {"currency": "BRL", "total_return_pct": 50.0, "buy_and_hold_return_pct": 10.0, "max_drawdown_pct": -5.0,
             "total_fees_pct": 1.0, "closed_trades": 40, "final_capital": 1500.0}
        bt = explain_backtest(m)
        self.assertFalse(bt["pode_operar_dinheiro_real"])
        self.assertNotEqual(bt["semaforo"], "🟢")  # backtest simples nunca é verde
        self.assertIn("4 Gates", bt["proximo_passo"])

    def test_teste_antigo_sem_regra_de_trades_nao_contradiz(self) -> None:
        legacy = _fake_report(gate3_wf_metrics={"closed_trades": 21, "total_return_pct": 45.9, "max_drawdown_pct": -20.0})
        legacy.pop("gate3_min_trades")
        g3 = explain_gates(legacy)["gates"][2]["explicacao"]
        self.assertIn("antes dessa regra", g3)

    def test_glossario_e_resumo_do_journal(self) -> None:
        self.assertIn("p_value", glossario("p-value"))
        self.assertIn("plato", glossario("platô"))
        self.assertIn("nao_encontrado", glossario("xyz"))
        rows = [{"symbol": "BTCBRL-SPOT", "report": {"overall_passed": False, "strategy": "a"}},
                {"symbol": "DEMO(BTCUSDT)", "report": {"overall_passed": True, "strategy": "b"}}]
        j = explain_journal(rows)
        self.assertEqual(j["semaforo"], "🔴")  # demo aprovado não conta
        self.assertEqual(j["testes_reais"], 1)
        self.assertEqual(j["por_ativo"][0]["proximo_teste_precisa_p_menor_que"], 0.025)


if __name__ == "__main__":
    unittest.main()
