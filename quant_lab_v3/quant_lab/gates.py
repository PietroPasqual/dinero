"""Validação em 4 Gates com Permutação OHLC real, suporte a embargo no Walk-Forward, detector de edge decay e hurdle CDI."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import asdict, dataclass, replace
from statistics import NormalDist
import os
import pickle

import numpy as np

from .engine import (
    CDI_ANUAL_PADRAO_PCT,
    BacktestConfig,
    fast_profit_factor,
    resolve_cash_log_returns,
    run_backtest_from_positions,
)
from .strategies import StrategySpec


# Réguas de aprovação dos 4 Gates (usadas também pelas explicações em quant_lab/explain.py).
G1_MIN_PF = 1.15          # Gate 1: profit factor mínimo dentro da amostra
G1_MIN_PLATEAU = 0.40     # Gate 1: fração mínima de combinações de parâmetros lucrativas
G1_PLATEAU_PF = 1.05      # Gate 1: PF a partir do qual uma combinação conta como lucrativa
G2_ALPHA = 0.01           # Gate 2: p-value máximo da permutação dentro da amostra
G3_MIN_PF = 1.05          # Gate 3: profit factor mínimo fora da amostra
G4_ALPHA = 0.05           # Gate 4: p-value máximo da permutação fora da amostra


def exigir_mercado_em_reais(symbol: str, market: str) -> None:
    """Par cotado em BRL testado como mercado em dólar escaparia da exigência de vencer o CDI no Gate 3."""
    if symbol.upper().endswith("BRL") and market in ("spot", "futures"):
        raise ValueError(f"{symbol.upper()} é cotado em reais: use --market spot_brl ou brasil_cdi.")


def slice_ohlc(ohlc: dict[str, np.ndarray], start: int, end: int | None = None) -> dict[str, np.ndarray]:
    return {k: v[start:end] for k, v in ohlc.items()}


def _slice_cash(cash_rate_per_bar: np.ndarray | None, start: int, end: int | None = None) -> np.ndarray | None:
    if cash_rate_per_bar is None:
        return None
    return cash_rate_per_bar[start:end]


def permute_ohlc_bars(
    ohlc: dict[str, np.ndarray],
    rng: np.random.Generator,
    start_idx: int = 0,
) -> dict[str, np.ndarray]:
    """Permutação OHLC estilo Timothy Masters (vetorizada em log-espaço):
    - Mantém a primeira barra de referência (start_idx) intacta
    - Embaralha separadamente os gaps inter-barra ln(open_t / close_{t-1})
    - Embaralha juntos os movimentos intrabar (ln(H/O), ln(L/O), ln(C/O)) e variáveis intrabar
      de volume/fluxo na mesma permutação `bar_perm` para destruir qualquer estrutura serial
      preservando a geometria e as razões intrabar válidas de cada candle.
    """
    out = {k: v.copy() for k, v in ohlc.items()}
    n = len(ohlc["close"])
    if n - start_idx < 3:
        return out

    o = ohlc["open"][start_idx:]
    h = ohlc["high"][start_idx:]
    l = ohlc["low"][start_idx:]
    c = ohlc["close"][start_idx:]

    gaps = np.log(o[1:] / c[:-1])
    rel_h = np.log(h[1:] / o[1:])
    rel_l = np.log(l[1:] / o[1:])
    rel_c = np.log(c[1:] / o[1:])

    m = len(gaps)
    gap_perm = rng.permutation(m)
    bar_perm = rng.permutation(m)

    shuf_gaps = gaps[gap_perm]
    shuf_h = rel_h[bar_perm]
    shuf_l = rel_l[bar_perm]
    shuf_c = rel_c[bar_perm]

    new_o = np.empty_like(o)
    new_h = np.empty_like(h)
    new_l = np.empty_like(l)
    new_c = np.empty_like(c)

    new_o[0], new_h[0], new_l[0], new_c[0] = o[0], h[0], l[0], c[0]
    cum_log = np.cumsum(shuf_gaps + shuf_c)
    new_c[1:] = c[0] * np.exp(cum_log)
    new_o[1:] = new_c[:-1] * np.exp(shuf_gaps)
    new_h[1:] = new_o[1:] * np.exp(shuf_h)
    new_l[1:] = new_o[1:] * np.exp(shuf_l)

    out["open"][start_idx:] = new_o
    out["high"][start_idx:] = new_h
    out["low"][start_idx:] = new_l
    out["close"][start_idx:] = new_c

    for aux_col in ("volume", "quote_volume", "trades", "taker_buy_base", "taker_buy_quote"):
        if aux_col in out:
            arr = out[aux_col][start_idx:]
            shuf_aux = np.empty_like(arr)
            shuf_aux[0] = arr[0]
            shuf_aux[1:] = arr[1:][bar_perm]
            out[aux_col][start_idx:] = shuf_aux

    return out


def optimize_on_slice(
    ohlc: dict[str, np.ndarray],
    strategy: StrategySpec,
    config: BacktestConfig,
    cash_rate_per_bar: np.ndarray | None = None,
) -> tuple[dict, float, list[tuple[dict, float]]]:
    """Varre o grid de parâmetros e retorna (melhor_param, melhor_pf, lista_completa)."""
    results: list[tuple[dict, float]] = []
    best_params = strategy.param_grid[0]
    best_score = -1.0
    close = ohlc["close"]
    log_ret = np.log(close[1:] / close[:-1]) if len(close) >= 2 else None
    high = ohlc["high"]
    low = ohlc["low"]

    for params in strategy.param_grid:
        pos = strategy.signal_fn(ohlc, **params)
        score = fast_profit_factor(
            close, pos, config, high, low, log_ret=log_ret, cash_rate_per_bar=cash_rate_per_bar
        )
        results.append((params, score))
        if score > best_score:
            best_score = score
            best_params = params

    return best_params, best_score, results


def detect_oos_decay(equity_curve: np.ndarray, decay_ratio: float = 0.5) -> tuple[float, float, bool]:
    """Compara o retorno da 1a metade com a 2a metade do OOS para sinalizar decaimento de edge."""
    if len(equity_curve) < 4:
        return 0.0, 0.0, False
    mid = len(equity_curve) // 2
    eq_start = float(equity_curve[0])
    eq_mid = float(equity_curve[mid])
    eq_end = float(equity_curve[-1])
    first_half = ((eq_mid / eq_start) - 1.0) * 100.0 if eq_start > 0 else 0.0
    second_half = ((eq_end / eq_mid) - 1.0) * 100.0 if eq_mid > 0 else 0.0
    # Decaimento: 2a metade perdeu dinheiro ou rendeu menos de 50% da 1a metade positiva
    decayed = second_half <= 0.0 or (first_half > 0.0 and second_half < first_half * decay_ratio)
    return round(first_half, 2), round(second_half, 2), bool(decayed)


def run_walk_forward(
    ohlc: dict[str, np.ndarray],
    strategy: StrategySpec,
    config: BacktestConfig,
    train_bars: int,
    test_bars: int,
    embargo_bars: int = 0,
    *,
    first_train_params: dict | None = None,
    cash_rate_per_bar: np.ndarray | None = None,
) -> tuple[np.ndarray, float]:
    """Executa walk-forward com embargo opcional entre o fim do treino e o início do teste OOS."""
    n = len(ohlc["close"])
    if train_bars < 2 or test_bars < 1:
        raise ValueError("O treino precisa de pelo menos 2 barras e o teste de pelo menos 1.")
    if embargo_bars < 0:
        raise ValueError("embargo_bars deve ser >= 0.")
    if train_bars + embargo_bars + test_bars > n:
        raise ValueError(
            f"Série curta demais ({n} barras) para train_bars={train_bars} + embargo={embargo_bars} + test_bars={test_bars}."
        )

    oos_positions = np.zeros(n, dtype=float)
    oos_start = train_bars + embargo_bars
    cursor = oos_start
    while cursor < n:
        train_end = cursor - embargo_bars
        # A primeira janela é o mesmo treino do Gate 1 em todas as permutações do Gate 4.
        if cursor == oos_start and first_train_params is not None:
            best_params = first_train_params
        else:
            train_slice = slice_ohlc(ohlc, train_end - train_bars, train_end)
            cash_slice = _slice_cash(cash_rate_per_bar, train_end - train_bars, train_end)
            best_params, _, _ = optimize_on_slice(train_slice, strategy, config, cash_rate_per_bar=cash_slice)

        end_test = min(cursor + test_bars, n)
        context_start = max(0, train_end - train_bars)
        ctx_slice = slice_ohlc(ohlc, context_start, end_test)
        full_pos = strategy.signal_fn(ctx_slice, **best_params)
        oos_positions[cursor:end_test] = full_pos[cursor - context_start :]
        cursor = end_test

    oos_close = ohlc["close"][oos_start:]
    oos_pos = oos_positions[oos_start:]
    oos_lr = np.log(oos_close[1:] / oos_close[:-1]) if len(oos_close) >= 2 else None
    oos_cash = _slice_cash(cash_rate_per_bar, oos_start, None)
    pf = fast_profit_factor(
        oos_close,
        oos_pos,
        config,
        ohlc["high"][oos_start:],
        ohlc["low"][oos_start:],
        log_ret=oos_lr,
        cash_rate_per_bar=oos_cash,
    )
    return oos_positions, pf


def _worker_is_batch_inline(
    train_ohlc: dict[str, np.ndarray],
    spec: StrategySpec,
    config: BacktestConfig,
    child_seeds: list,
    cash_rate_per_bar: np.ndarray | None = None,
) -> list[float]:
    scores: list[float] = []
    for cs in child_seeds:
        local_rng = np.random.default_rng(cs)
        perm_train = permute_ohlc_bars(train_ohlc, local_rng, start_idx=0)
        _, perm_pf, _ = optimize_on_slice(perm_train, spec, config, cash_rate_per_bar=cash_rate_per_bar)
        scores.append(float(perm_pf))
    return scores


def _worker_wf_batch_inline(
    ohlc: dict[str, np.ndarray],
    spec: StrategySpec,
    config: BacktestConfig,
    train_bars: int,
    test_bars: int,
    embargo_bars: int,
    first_train_params: dict,
    child_seeds: list,
    cash_rate_per_bar: np.ndarray | None = None,
) -> list[float]:
    scores: list[float] = []
    for cs in child_seeds:
        local_rng = np.random.default_rng(cs)
        perm_full = permute_ohlc_bars(ohlc, local_rng, start_idx=train_bars)
        _, perm_wf_pf = run_walk_forward(
            perm_full,
            spec,
            config,
            train_bars,
            test_bars,
            embargo_bars,
            first_train_params=first_train_params,
            cash_rate_per_bar=cash_rate_per_bar,
        )
        scores.append(float(perm_wf_pf))
    return scores


def _worker_is_batch(args: tuple) -> list[float]:
    train_ohlc, spec, config, child_seeds, cash_rate = args
    return _worker_is_batch_inline(train_ohlc, spec, config, child_seeds, cash_rate)


def _worker_wf_batch(args: tuple) -> list[float]:
    ohlc, spec, config, train_bars, test_bars, embargo_bars, first_params, child_seeds, cash_rate = args
    return _worker_wf_batch_inline(
        ohlc, spec, config, train_bars, test_bars, embargo_bars, first_params, child_seeds, cash_rate
    )


def _mistura_parada(
    close: np.ndarray, peso: float, config: BacktestConfig, cash_rate_per_bar: np.ndarray | None
) -> tuple[float, float]:
    """Retorno e pior queda (%) de manter `peso` no ativo e o resto no caixa, sem alavancagem.

    Conta própria porque, sem caixa remunerado, o motor aproxima posições fracionadas pelo log e rende a menos.
    """
    caixa = np.expm1(resolve_cash_log_returns(len(close) - 1, config, cash_rate_per_bar))
    log_ret = np.log1p(peso * (close[1:] / close[:-1] - 1.0) + (1.0 - peso) * caixa)
    log_ret[0] -= peso * (config.fee_rate + config.slippage_rate)
    curva = np.exp(np.concatenate(([0.0], np.cumsum(log_ret))))
    queda = float(np.min(curva / np.maximum.accumulate(curva) - 1.0))
    return round((float(curva[-1]) - 1.0) * 100.0, 2), round(queda * 100.0, 2)


def vantagem_minima_detectavel(anos: float, alfa: float, chance: float = 0.80) -> float | None:
    """Menor Sharpe anual acima do CDI que um teste de `anos` acharia com 80% de chance.

    Aproximação para retornos independentes e normais. Serve para dizer o alcance do teste, não aprova nada.
    """
    if not anos > 0 or not 0 < alfa < 1:
        return None
    normal = NormalDist()
    return (normal.inv_cdf(1 - alfa) + normal.inv_cdf(chance)) / anos**0.5


@dataclass
class FourGateReport:
    strategy: str
    family: str
    best_params: dict
    gate1_in_sample_pf: float
    gate1_plateau_ratio_pct: float
    gate1_sweep: list[dict]
    gate1_passed: bool
    gate2_p_value: float
    gate2_permutations: int
    gate2_perm_scores: list[float]
    gate2_passed: bool
    gate3_wf_pf: float
    gate3_wf_metrics: dict
    gate3_equity_curve: list[float]
    gate3_drawdown_curve: list[float]
    gate3_min_trades: int
    gate3_passed: bool
    gate4_wf_p_value: float
    gate4_permutations: int
    gate4_perm_scores: list[float]
    gate4_passed: bool
    overall_passed: bool
    verdict: str
    gate3_embargo_bars: int = 0
    gate3_first_half_return_pct: float = 0.0
    gate3_second_half_return_pct: float = 0.0
    gate3_edge_decay_warning: bool = False
    gate3_cdi_return_pct: float | None = None  # CDI exigido no trecho OOS (só em BRL)
    # Mistura parada: a exposição média da regra, mantida o tempo todo no mesmo trecho (só em BRL)
    gate3_mix_exposure_pct: float | None = None
    gate3_mix_return_pct: float | None = None
    gate3_mix_max_dd_pct: float | None = None
    gate3_anos: float | None = None  # duração do trecho fora da amostra

    def to_dict(self, compact: bool = False) -> dict:
        d = asdict(self)
        if compact:
            d.pop("gate2_perm_scores", None)
            d.pop("gate4_perm_scores", None)
            d.pop("gate3_equity_curve", None)
            d.pop("gate3_drawdown_curve", None)
            d.pop("gate1_sweep", None)
        return d


def run_four_gates(
    ohlc: dict[str, np.ndarray],
    strategy: StrategySpec,
    config: BacktestConfig = BacktestConfig(),
    is_perms: int = 200,
    wf_perms: int = 100,
    train_ratio: float = 0.6,
    test_bars: int = 180,
    seed: int = 42,
    min_oos_trades: int = 30,
    embargo_bars: int = 0,
    workers: int | None = None,
    cash_rate_per_bar: np.ndarray | None = None,
    cdi_oficial_per_bar: np.ndarray | None = None,
) -> FourGateReport:
    """Executa os 4 Gates em ordem usando permutação OHLC completa (com paralelismo determinístico opcional).

    Em BRL, o Gate 3 exige vencer o CDI e o Buy & Hold no mesmo trecho fora da amostra, mesmo quando o
    caixa da simulação não é remunerado (spot_brl). Quando há caixa remunerado
    (config.cash_yield_annual_pct > 0 ou cash_rate_per_bar), o Profit Factor também é em excesso ao CDI.
    Exige ainda vencer a mistura parada: a exposição média da regra, mantida o tempo todo. Ela usa uma média só
    conhecida no fim e não paga reajustes. `cdi_oficial_per_bar` só pode subir a régua de CDI_ANUAL_PADRAO_PCT.
    """
    n = len(ohlc["close"])
    train_bars = int(n * train_ratio)
    train_ohlc = slice_ohlc(ohlc, 0, train_bars)
    train_cash = _slice_cash(cash_rate_per_bar, 0, train_bars)
    has_cdi_hurdle = config.cash_yield_annual_pct > 0.0 or cash_rate_per_bar is not None

    # Gate 1: In-sample + checagem de platô
    best_params, best_pf, sweep = optimize_on_slice(train_ohlc, strategy, config, cash_rate_per_bar=train_cash)
    profitable_share = sum(1 for _, s in sweep if s > G1_PLATEAU_PF) / max(len(sweep), 1)
    gate1_passed = best_pf >= G1_MIN_PF and profitable_share >= G1_MIN_PLATEAU

    n_workers = workers if workers is not None else (os.cpu_count() or 1)
    can_parallel = n_workers > 1 and (is_perms + wf_perms) >= 80
    try:
        pickle.dumps(strategy)
    except Exception:  # regra definida na hora (ex.: lambda) não viaja entre processos: roda em série
        can_parallel = False

    ss_root = np.random.SeedSequence(seed)
    is_seeds = ss_root.spawn(is_perms)
    wf_seeds = ss_root.spawn(wf_perms)

    if can_parallel:
        try:
            with ProcessPoolExecutor(max_workers=n_workers) as pool:
                is_chunks = [list(c) for c in np.array_split(np.array(is_seeds, dtype=object), n_workers) if len(c) > 0]
                is_batches = list(
                    pool.map(_worker_is_batch, [(train_ohlc, strategy, config, ch, train_cash) for ch in is_chunks])
                )
                raw_is_scores = [s for batch in is_batches for s in batch]

                wf_chunks = [list(c) for c in np.array_split(np.array(wf_seeds, dtype=object), n_workers) if len(c) > 0]
                wf_batches = list(
                    pool.map(
                        _worker_wf_batch,
                        [
                            (ohlc, strategy, config, train_bars, test_bars, embargo_bars, best_params, ch, cash_rate_per_bar)
                            for ch in wf_chunks
                        ],
                    )
                )
                raw_wf_scores = [s for batch in wf_batches for s in batch]
        except BrokenProcessPool:  # ex.: regra criada num notebook, que o processo novo não consegue importar
            can_parallel = False
    if not can_parallel:
        raw_is_scores = _worker_is_batch_inline(train_ohlc, strategy, config, is_seeds, train_cash)
        raw_wf_scores = _worker_wf_batch_inline(
            ohlc, strategy, config, train_bars, test_bars, embargo_bars, best_params, wf_seeds, cash_rate_per_bar
        )

    beats_is = sum(1 for s in raw_is_scores if s >= best_pf)
    is_perm_scores = [round(s, 4) for s in raw_is_scores]
    gate2_p = (beats_is + 1) / (is_perms + 1)
    gate2_passed = gate2_p < G2_ALPHA

    # Gate 3: Walk-Forward (com embargo opcional e checagem de decaimento de edge)
    oos_start = train_bars + embargo_bars
    oos_positions, wf_pf = run_walk_forward(
        ohlc,
        strategy,
        config,
        train_bars,
        test_bars,
        embargo_bars,
        first_train_params=best_params,
        cash_rate_per_bar=cash_rate_per_bar,
    )
    oos_cash = _slice_cash(cash_rate_per_bar, oos_start, None)
    wf_metrics, eq_curve, dd_curve = run_backtest_from_positions(
        ohlc["close"][oos_start:],
        oos_positions[oos_start:],
        config,
        return_series=True,
        high=ohlc["high"][oos_start:],
        low=ohlc["low"][oos_start:],
        cash_rate_per_bar=oos_cash,
    )
    first_h, second_h, edge_decay = detect_oos_decay(eq_curve)
    gate3_enough_trades = wf_metrics.closed_trades >= min_oos_trades
    hurdle_ok = (wf_metrics.excess_return_vs_cdi_pct > 0) if has_cdi_hurdle else (wf_metrics.total_return_pct > 0)
    cdi_oos_pct = None
    vence_cdi = vence_bh = vence_mix = True
    mix_pct = mix_ret = mix_dd = None
    if config.currency == "BRL":
        cdi_oos_pct = wf_metrics.cdi_benchmark_return_pct
        if cash_rate_per_bar is None or cdi_oficial_per_bar is not None:  # nenhuma taxa baixa a régua de referência
            taxa = max(config.cash_yield_annual_pct, CDI_ANUAL_PADRAO_PCT)
            cfg_cdi = replace(config, cash_yield_annual_pct=taxa)
            cdi_log = resolve_cash_log_returns(n - oos_start - 1, cfg_cdi)
            cdi_oos_pct = round((float(np.exp(np.sum(cdi_log))) - 1.0) * 100.0, 2)
            if cdi_oficial_per_bar is not None:
                oficial = np.prod(1.0 + _slice_cash(cdi_oficial_per_bar, oos_start, None)[1:]) - 1.0
                cdi_oos_pct = max(cdi_oos_pct, round(float(oficial) * 100.0, 2))
        vence_cdi = wf_metrics.total_return_pct > cdi_oos_pct
        vence_bh = wf_metrics.total_return_pct > wf_metrics.buy_and_hold_return_pct
        peso = float(np.mean(oos_positions[oos_start:-1]))
        mix_pct = round(peso * 100.0, 1)
        mix_ret, mix_dd = _mistura_parada(ohlc["close"][oos_start:], peso, config, oos_cash)
        vence_mix = wf_metrics.total_return_pct > mix_ret
    gate3_passed = wf_pf >= G3_MIN_PF and hurdle_ok and vence_cdi and vence_bh and vence_mix and gate3_enough_trades

    beats_wf = sum(1 for s in raw_wf_scores if s >= wf_pf)
    wf_perm_scores = [round(s, 4) for s in raw_wf_scores]
    gate4_p = (beats_wf + 1) / (wf_perms + 1)
    gate4_passed = gate4_p < G4_ALPHA

    overall = gate1_passed and gate2_passed and gate3_passed and gate4_passed
    if overall:
        verdict = "PASSOU NOS 4 GATES. Consulte a correção de Bonferroni no diário."
    elif not gate1_passed:
        verdict = "REJEITADA NO GATE 1 (desempenho in-sample fraco ou sem platô estável)."
    elif not gate2_passed:
        verdict = "REJEITADA NO GATE 2 (desempenho indistinguível de ruído aleatório)."
    elif not gate3_passed and not gate3_enough_trades:
        verdict = (
            f"REJEITADA NO GATE 3 (só {wf_metrics.closed_trades} trades fora da amostra; "
            f"mínimo {min_oos_trades} para o resultado ser estatisticamente legível)."
        )
    elif not gate3_passed:
        if not hurdle_ok and not has_cdi_hurdle:
            verdict = "REJEITADA NO GATE 3 (não sustentou retorno positivo fora da amostra)."
        elif not hurdle_ok or not vence_cdi:
            verdict = "REJEITADA NO GATE 3 (não superou o CDI/Selic fora da amostra após custos)."
        elif not vence_bh:
            verdict = "REJEITADA NO GATE 3 (rendeu menos que só segurar o ativo fora da amostra)."
        elif not vence_mix:
            verdict = "REJEITADA NO GATE 3 (não rendeu mais que uma carteira parada com a mesma exposição média)."
        else:
            verdict = "REJEITADA NO GATE 3 (ganhos pequenos demais perto das perdas fora da amostra)."
    else:
        verdict = "REJEITADA NO GATE 4 (walk-forward não superou permutações aleatórias)."

    return FourGateReport(
        strategy=strategy.name,
        family=strategy.family,
        best_params=best_params,
        gate1_in_sample_pf=round(best_pf, 3),
        gate1_plateau_ratio_pct=round(profitable_share * 100.0, 1),
        gate1_sweep=[{"params": p, "pf": round(s, 4)} for p, s in sweep],
        gate1_passed=gate1_passed,
        gate2_p_value=gate2_p,
        gate2_permutations=is_perms,
        gate2_perm_scores=is_perm_scores,
        gate2_passed=gate2_passed,
        gate3_wf_pf=round(wf_pf, 3),
        gate3_wf_metrics=wf_metrics.to_dict(),
        gate3_equity_curve=[round(float(x), 2) for x in eq_curve],
        gate3_drawdown_curve=[round(float(x), 2) for x in dd_curve],
        gate3_min_trades=min_oos_trades,
        gate3_passed=gate3_passed,
        gate4_wf_p_value=gate4_p,
        gate4_permutations=wf_perms,
        gate4_perm_scores=wf_perm_scores,
        gate4_passed=gate4_passed,
        overall_passed=overall,
        verdict=verdict,
        gate3_embargo_bars=embargo_bars,
        gate3_first_half_return_pct=first_h,
        gate3_second_half_return_pct=second_h,
        gate3_edge_decay_warning=edge_decay,
        gate3_cdi_return_pct=cdi_oos_pct,
        gate3_mix_exposure_pct=mix_pct,
        gate3_mix_return_pct=mix_ret,
        gate3_mix_max_dd_pct=mix_dd,
        gate3_anos=round((n - oos_start - 1) / config.barras_por_ano, 3),
    )
