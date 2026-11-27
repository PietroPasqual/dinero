"""Validação em 4 Gates com Permutação OHLC real, suporte a embargo no Walk-Forward e detector de edge decay."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from .engine import BacktestConfig, fast_profit_factor, run_backtest_from_positions
from .strategies import StrategySpec


# Réguas de aprovação dos 4 Gates (usadas também pelas explicações em quant_lab/explain.py).
G1_MIN_PF = 1.15          # Gate 1: profit factor mínimo dentro da amostra
G1_MIN_PLATEAU = 0.40     # Gate 1: fração mínima de combinações de parâmetros lucrativas
G1_PLATEAU_PF = 1.05      # Gate 1: PF a partir do qual uma combinação conta como lucrativa
G2_ALPHA = 0.01           # Gate 2: p-value máximo da permutação dentro da amostra
G3_MIN_PF = 1.05          # Gate 3: profit factor mínimo fora da amostra
G4_ALPHA = 0.05           # Gate 4: p-value máximo da permutação fora da amostra


def slice_ohlc(ohlc: dict[str, np.ndarray], start: int, end: int | None = None) -> dict[str, np.ndarray]:
    return {k: v[start:end] for k, v in ohlc.items()}


def permute_ohlc_bars(
    ohlc: dict[str, np.ndarray],
    rng: np.random.Generator,
    start_idx: int = 0,
) -> dict[str, np.ndarray]:
    """Permutação OHLC estilo Timothy Masters:
    - Mantém a primeira barra de referência (start_idx) intacta
    - Embaralha separadamente os gaps inter-barra ln(open_t / close_{t-1})
    - Embaralha juntos os movimentos intrabar (ln(H/O), ln(L/O), ln(C/O)) para preservar
      a geometria válida de cada candle (high >= max(open, close) e low <= min(open, close))
    - Preserva o preço inicial, o preço final aproximado e a distribuição marginal dos retornos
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
    for i in range(m):
        oi = new_c[i] * np.exp(shuf_gaps[i])
        new_o[i + 1] = oi
        new_h[i + 1] = oi * np.exp(shuf_h[i])
        new_l[i + 1] = oi * np.exp(shuf_l[i])
        new_c[i + 1] = oi * np.exp(shuf_c[i])

    out["open"][start_idx:] = new_o
    out["high"][start_idx:] = new_h
    out["low"][start_idx:] = new_l
    out["close"][start_idx:] = new_c
    return out


def optimize_on_slice(
    ohlc: dict[str, np.ndarray],
    strategy: StrategySpec,
    config: BacktestConfig,
) -> tuple[dict, float, list[tuple[dict, float]]]:
    """Varre o grid de parâmetros e retorna (melhor_param, melhor_pf, lista_completa)."""
    results: list[tuple[dict, float]] = []
    best_params = strategy.param_grid[0]
    best_score = -1.0
    close = ohlc["close"]

    for params in strategy.param_grid:
        pos = strategy.signal_fn(ohlc, **params)
        score = fast_profit_factor(close, pos, config, ohlc["high"], ohlc["low"])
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
) -> tuple[np.ndarray, float]:
    """Executa walk-forward com embargo opcional entre o fim do treino e o início do teste OOS."""
    n = len(ohlc["close"])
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
        train_slice = slice_ohlc(ohlc, train_end - train_bars, train_end)
        best_params, _, _ = optimize_on_slice(train_slice, strategy, config)

        end_test = min(cursor + test_bars, n)
        context_start = max(0, train_end - train_bars)
        ctx_slice = slice_ohlc(ohlc, context_start, end_test)
        full_pos = strategy.signal_fn(ctx_slice, **best_params)
        oos_positions[cursor:end_test] = full_pos[cursor - context_start :]
        cursor = end_test

    oos_close = ohlc["close"][oos_start:]
    oos_pos = oos_positions[oos_start:]
    pf = fast_profit_factor(oos_close, oos_pos, config, ohlc["high"][oos_start:], ohlc["low"][oos_start:])
    return oos_positions, pf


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
) -> FourGateReport:
    """Executa os 4 Gates em ordem usando permutação OHLC completa."""
    rng = np.random.default_rng(seed)
    n = len(ohlc["close"])
    train_bars = int(n * train_ratio)
    train_ohlc = slice_ohlc(ohlc, 0, train_bars)

    # Gate 1: In-sample + checagem de platô
    best_params, best_pf, sweep = optimize_on_slice(train_ohlc, strategy, config)
    profitable_share = sum(1 for _, s in sweep if s > G1_PLATEAU_PF) / max(len(sweep), 1)
    gate1_passed = best_pf >= G1_MIN_PF and profitable_share >= G1_MIN_PLATEAU

    # Gate 2: In-sample OHLC permutation test
    is_perm_scores: list[float] = []
    beats_is = 0
    for _ in range(is_perms):
        perm_train = permute_ohlc_bars(train_ohlc, rng, start_idx=0)
        _, perm_pf, _ = optimize_on_slice(perm_train, strategy, config)
        is_perm_scores.append(round(perm_pf, 4))
        if perm_pf >= best_pf:
            beats_is += 1
    gate2_p = (beats_is + 1) / (is_perms + 1)
    gate2_passed = gate2_p < G2_ALPHA

    # Gate 3: Walk-Forward (com embargo opcional e checagem de decaimento de edge)
    oos_start = train_bars + embargo_bars
    oos_positions, wf_pf = run_walk_forward(
        ohlc, strategy, config, train_bars, test_bars, embargo_bars=embargo_bars
    )
    wf_metrics, eq_curve, dd_curve = run_backtest_from_positions(
        ohlc["close"][oos_start:], oos_positions[oos_start:], config, return_series=True,
        high=ohlc["high"][oos_start:], low=ohlc["low"][oos_start:],
    )
    first_h, second_h, edge_decay = detect_oos_decay(eq_curve)
    gate3_enough_trades = wf_metrics.closed_trades >= min_oos_trades
    gate3_passed = wf_pf >= G3_MIN_PF and wf_metrics.total_return_pct > 0 and gate3_enough_trades

    # Gate 4: Walk-Forward OHLC Permutation Test
    wf_perm_scores: list[float] = []
    beats_wf = 0
    for _ in range(wf_perms):
        perm_full = permute_ohlc_bars(ohlc, rng, start_idx=train_bars)
        _, perm_wf_pf = run_walk_forward(
            perm_full, strategy, config, train_bars, test_bars, embargo_bars=embargo_bars
        )
        wf_perm_scores.append(round(perm_wf_pf, 4))
        if perm_wf_pf >= wf_pf:
            beats_wf += 1
    gate4_p = (beats_wf + 1) / (wf_perms + 1)
    gate4_passed = gate4_p < G4_ALPHA

    overall = gate1_passed and gate2_passed and gate3_passed and gate4_passed
    if overall:
        verdict = "APROVADA PARA PAPER TRADING (2 semanas antes de capital real)."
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
        verdict = "REJEITADA NO GATE 3 (não sustentou retorno positivo fora da amostra)."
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
        gate2_p_value=round(gate2_p, 4),
        gate2_permutations=is_perms,
        gate2_perm_scores=is_perm_scores,
        gate2_passed=gate2_passed,
        gate3_wf_pf=round(wf_pf, 3),
        gate3_wf_metrics=wf_metrics.to_dict(),
        gate3_equity_curve=[round(float(x), 2) for x in eq_curve],
        gate3_drawdown_curve=[round(float(x), 2) for x in dd_curve],
        gate3_min_trades=min_oos_trades,
        gate3_passed=gate3_passed,
        gate4_wf_p_value=round(gate4_p, 4),
        gate4_permutations=wf_perms,
        gate4_perm_scores=wf_perm_scores,
        gate4_passed=gate4_passed,
        overall_passed=overall,
        verdict=verdict,
        gate3_embargo_bars=embargo_bars,
        gate3_first_half_return_pct=first_h,
        gate3_second_half_return_pct=second_h,
        gate3_edge_decay_warning=edge_decay,
    )
