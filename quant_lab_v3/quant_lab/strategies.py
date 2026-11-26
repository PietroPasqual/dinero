"""Catálogo de estratégias OHLC determinísticas (zero look-ahead) — incluindo Long-Only para Spot BRL."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np


def _ema(values: np.ndarray, period: int) -> np.ndarray:
    alpha = 2.0 / (period + 1.0)
    out = np.empty_like(values, dtype=float)
    out[0] = values[0]
    for i in range(1, len(values)):
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
    return out


def _rsi(close: np.ndarray, period: int) -> np.ndarray:
    n = len(close)
    out = np.full(n, 50.0, dtype=float)
    if n <= period:
        return out
    delta = np.diff(close)
    gains = np.where(delta > 0, delta, 0.0)
    losses = np.where(delta < 0, -delta, 0.0)

    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))
    rs = avg_gain / avg_loss if avg_loss > 1e-12 else 100.0
    out[period] = 100.0 - (100.0 / (1.0 + rs))

    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        rs = avg_gain / avg_loss if avg_loss > 1e-12 else 100.0
        out[i] = 100.0 - (100.0 / (1.0 + rs))
    return out


def _atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int) -> np.ndarray:
    n = len(close)
    tr = np.empty(n, dtype=float)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    return _ema(tr, period)


def _efficiency_ratio(close: np.ndarray, period: int) -> np.ndarray:
    """Kaufman Efficiency Ratio (0 = lateralização pura, 1 = tendência reta)."""
    n = len(close)
    er = np.zeros(n, dtype=float)
    if period < 2 or period >= n:
        return er
    abs_diff = np.abs(np.diff(close))
    for i in range(period, n):
        direction = abs(close[i] - close[i - period])
        volatility = float(np.sum(abs_diff[i - period : i]))
        er[i] = direction / volatility if volatility > 1e-12 else 0.0
    return er


def ema_crossover_positions(ohlc: dict[str, np.ndarray], fast: int = 20, slow: int = 50) -> np.ndarray:
    """Tendência: Long (+1) se EMA rápida > EMA lenta; Short (-1) caso contrário."""
    close = ohlc["close"]
    if fast >= slow:
        return np.zeros(len(close), dtype=float)
    ema_fast = _ema(close, fast)
    ema_slow = _ema(close, slow)
    pos = np.where(ema_fast > ema_slow, 1.0, -1.0)
    pos[:slow] = 0.0
    return pos


def donchian_breakout_positions(ohlc: dict[str, np.ndarray], lookback: int = 20) -> np.ndarray:
    """Rompimento de canal Donchian usando High/Low reais das N barras anteriores."""
    high = ohlc["high"]
    low = ohlc["low"]
    close = ohlc["close"]
    n = len(close)
    pos = np.zeros(n, dtype=float)
    if lookback < 2 or lookback >= n:
        return pos

    current = 0.0
    for i in range(lookback, n):
        if close[i] > np.max(high[i - lookback : i]):
            current = 1.0
        elif close[i] < np.min(low[i - lookback : i]):
            current = -1.0
        pos[i] = current
    return pos


def rsi_mean_reversion_positions(
    ohlc: dict[str, np.ndarray],
    period: int = 14,
    oversold: float = 30.0,
    overbought: float = 70.0,
) -> np.ndarray:
    """Reversão à média: compra sobrevendido, vende sobrecomprado, zera perto de 50."""
    close = ohlc["close"]
    rsi = _rsi(close, period)
    n = len(close)
    pos = np.zeros(n, dtype=float)
    current = 0.0
    for i in range(period, n):
        if current == 0.0:
            if rsi[i] < oversold:
                current = 1.0
            elif rsi[i] > overbought:
                current = -1.0
        elif current == 1.0 and rsi[i] >= 50.0:
            current = 0.0
        elif current == -1.0 and rsi[i] <= 50.0:
            current = 0.0
        pos[i] = current
    return pos


def volatility_breakout_positions(
    ohlc: dict[str, np.ndarray],
    ema_period: int = 20,
    atr_mult: float = 1.5,
) -> np.ndarray:
    """Canal Keltner/ATR: opera rompimento acima/abaixo de EMA ± k*ATR."""
    close = ohlc["close"]
    high = ohlc["high"]
    low = ohlc["low"]
    mid = _ema(close, ema_period)
    atr = _atr(high, low, close, ema_period)
    n = len(close)
    pos = np.zeros(n, dtype=float)
    current = 0.0
    for i in range(ema_period, n):
        if close[i] > mid[i] + atr_mult * atr[i]:
            current = 1.0
        elif close[i] < mid[i] - atr_mult * atr[i]:
            current = -1.0
        pos[i] = current
    return pos


def donchian_trend_filter_positions(
    ohlc: dict[str, np.ndarray],
    lookback: int = 20,
    trend_ema: int = 120,
) -> np.ndarray:
    """Donchian com filtro macro de tendência + saída neutra (0) em canal rápido."""
    high = ohlc["high"]
    low = ohlc["low"]
    close = ohlc["close"]
    n = len(close)
    pos = np.zeros(n, dtype=float)
    exit_lb = max(lookback // 2, 4)
    warmup = max(lookback, trend_ema)
    if warmup >= n:
        return pos

    macro = _ema(close, trend_ema)
    current = 0.0
    for i in range(warmup, n):
        if current == 0.0:
            if close[i] > macro[i] and close[i] > np.max(high[i - lookback : i]):
                current = 1.0
            elif close[i] < macro[i] and close[i] < np.min(low[i - lookback : i]):
                current = -1.0
        elif current == 1.0 and close[i] < np.min(low[i - exit_lb : i]):
            current = 0.0
        elif current == -1.0 and close[i] > np.max(high[i - exit_lb : i]):
            current = 0.0
        pos[i] = current
    return pos


def donchian_long_only_spot_positions(
    ohlc: dict[str, np.ndarray],
    lookback: int = 20,
    trend_ema: int = 120,
) -> np.ndarray:
    """Spot Long-Only (0 ou +1): compra rompimento acima da EMA macro e fica em caixa BRL na queda."""
    high = ohlc["high"]
    low = ohlc["low"]
    close = ohlc["close"]
    n = len(close)
    pos = np.zeros(n, dtype=float)
    exit_lb = max(lookback // 2, 4)
    warmup = max(lookback, trend_ema)
    if warmup >= n:
        return pos

    macro = _ema(close, trend_ema)
    current = 0.0
    for i in range(warmup, n):
        if current == 0.0:
            if close[i] > macro[i] and close[i] > np.max(high[i - lookback : i]):
                current = 1.0
        elif close[i] < np.min(low[i - exit_lb : i]):
            current = 0.0
        pos[i] = current
    return pos


def ema_regime_long_only_spot_positions(
    ohlc: dict[str, np.ndarray],
    fast: int = 16,
    slow: int = 50,
    er_period: int = 20,
    er_thresh: float = 0.25,
) -> np.ndarray:
    """Spot Long-Only (0 ou +1): compra somente em tendência de alta limpa (EMA rápida > lenta + ER)."""
    close = ohlc["close"]
    n = len(close)
    pos = np.zeros(n, dtype=float)
    warmup = max(slow, er_period)
    if fast >= slow or warmup >= n:
        return pos

    ema_fast = _ema(close, fast)
    ema_slow = _ema(close, slow)
    er = _efficiency_ratio(close, er_period)

    current = 0.0
    for i in range(warmup, n):
        if current == 0.0:
            if ema_fast[i] > ema_slow[i] and er[i] >= er_thresh:
                current = 1.0
        else:
            if ema_fast[i] < ema_slow[i] or er[i] < er_thresh * 0.5:
                current = 0.0
        pos[i] = current
    return pos


def rsi_pullback_uptrend_spot_positions(
    ohlc: dict[str, np.ndarray],
    rsi_period: int = 14,
    entry_rsi: float = 35.0,
    exit_rsi: float = 60.0,
    trend_ema: int = 120,
) -> np.ndarray:
    """Spot Long-Only (0 ou +1): compra pullback de RSI somente quando preço está acima da EMA macro."""
    close = ohlc["close"]
    n = len(close)
    pos = np.zeros(n, dtype=float)
    warmup = max(rsi_period, trend_ema)
    if warmup >= n:
        return pos

    rsi = _rsi(close, rsi_period)
    macro = _ema(close, trend_ema)

    current = 0.0
    for i in range(warmup, n):
        if current == 0.0:
            if close[i] > macro[i] and rsi[i] <= entry_rsi:
                current = 1.0
        else:
            if rsi[i] >= exit_rsi or close[i] < macro[i] * 0.97:
                current = 0.0
        pos[i] = current
    return pos


def ema_er_regime_positions(
    ohlc: dict[str, np.ndarray],
    fast: int = 16,
    slow: int = 50,
    er_period: int = 20,
    er_thresh: float = 0.30,
) -> np.ndarray:
    """EMA crossover filtrado por Efficiency Ratio: só opera em tendência limpa, zera (0) em lateralização."""
    close = ohlc["close"]
    n = len(close)
    pos = np.zeros(n, dtype=float)
    warmup = max(slow, er_period)
    if fast >= slow or warmup >= n:
        return pos

    ema_fast = _ema(close, fast)
    ema_slow = _ema(close, slow)
    er = _efficiency_ratio(close, er_period)

    current = 0.0
    for i in range(warmup, n):
        if er[i] < er_thresh * 0.65:
            current = 0.0
        elif er[i] >= er_thresh:
            current = 1.0 if ema_fast[i] > ema_slow[i] else -1.0
        pos[i] = current
    return pos


@dataclass(frozen=True)
class StrategySpec:
    name: str
    family: str
    description: str
    signal_fn: Callable[..., np.ndarray]
    default_params: dict
    param_grid: list[dict]
    spot_compatible: bool = False


STRATEGIES: dict[str, StrategySpec] = {
    "donchian_long_only_spot": StrategySpec(
        name="donchian_long_only_spot",
        family="spot_brl",
        description="Spot Long-Only (0/+1): rompimento Donchian acima da EMA macro, caixa em BRL na queda.",
        signal_fn=donchian_long_only_spot_positions,
        default_params={"lookback": 20, "trend_ema": 120},
        param_grid=[
            {"lookback": lb, "trend_ema": te}
            for lb in (15, 20, 30, 45)
            for te in (80, 120, 180)
        ],
        spot_compatible=True,
    ),
    "ema_regime_long_only_spot": StrategySpec(
        name="ema_regime_long_only_spot",
        family="spot_brl",
        description="Spot Long-Only (0/+1): EMA alta filtrada por Efficiency Ratio (caixa em BRL no lateral).",
        signal_fn=ema_regime_long_only_spot_positions,
        default_params={"fast": 16, "slow": 50, "er_period": 20, "er_thresh": 0.25},
        param_grid=[
            {"fast": f, "slow": s, "er_period": 20, "er_thresh": thr}
            for f, s in ((12, 40), (16, 50), (20, 65))
            for thr in (0.18, 0.25, 0.32)
        ],
        spot_compatible=True,
    ),
    "rsi_pullback_uptrend_spot": StrategySpec(
        name="rsi_pullback_uptrend_spot",
        family="spot_brl",
        description="Spot Long-Only (0/+1): compra pullback de RSI apenas acima da EMA macro.",
        signal_fn=rsi_pullback_uptrend_spot_positions,
        default_params={"rsi_period": 14, "entry_rsi": 35.0, "exit_rsi": 60.0, "trend_ema": 120},
        param_grid=[
            {"rsi_period": 14, "entry_rsi": er, "exit_rsi": xr, "trend_ema": te}
            for er in (30.0, 35.0, 40.0)
            for xr in (55.0, 65.0)
            for te in (100, 160)
        ],
        spot_compatible=True,
    ),
    "ema_crossover": StrategySpec(
        name="ema_crossover",
        family="trend",
        description="Cruzamento de médias móveis exponenciais (long/short).",
        signal_fn=ema_crossover_positions,
        default_params={"fast": 20, "slow": 50},
        param_grid=[
            {"fast": f, "slow": s}
            for f in (8, 12, 16, 20, 26)
            for s in (30, 40, 50, 65, 80)
            if f < s
        ],
    ),
    "donchian_breakout": StrategySpec(
        name="donchian_breakout",
        family="breakout",
        description="Rompimento de canal Donchian High/Low de N barras (long/short).",
        signal_fn=donchian_breakout_positions,
        default_params={"lookback": 20},
        param_grid=[{"lookback": lb} for lb in (10, 15, 20, 30, 40, 55, 70, 90)],
    ),
    "rsi_mean_reversion": StrategySpec(
        name="rsi_mean_reversion",
        family="mean_reversion",
        description="Reversão à média via RSI (compra sobrevendido, vende sobrecomprado).",
        signal_fn=rsi_mean_reversion_positions,
        default_params={"period": 14, "oversold": 30.0, "overbought": 70.0},
        param_grid=[
            {"period": p, "oversold": os_, "overbought": 100.0 - os_}
            for p in (7, 14, 21)
            for os_ in (20.0, 25.0, 30.0, 35.0)
        ],
    ),
    "volatility_breakout": StrategySpec(
        name="volatility_breakout",
        family="breakout",
        description="Rompimento de volatilidade Keltner/ATR (EMA ± k*ATR).",
        signal_fn=volatility_breakout_positions,
        default_params={"ema_period": 20, "atr_mult": 1.5},
        param_grid=[
            {"ema_period": ep, "atr_mult": mult}
            for ep in (14, 20, 30, 50)
            for mult in (1.0, 1.5, 2.0, 2.5)
        ],
    ),
    "donchian_trend_filter": StrategySpec(
        name="donchian_trend_filter",
        family="breakout_regime",
        description="Donchian High/Low com filtro EMA macro e saída neutra (0) em canal rápido.",
        signal_fn=donchian_trend_filter_positions,
        default_params={"lookback": 20, "trend_ema": 120},
        param_grid=[
            {"lookback": lb, "trend_ema": te}
            for lb in (15, 20, 30, 45)
            for te in (80, 120, 180)
        ],
    ),
    "ema_er_regime": StrategySpec(
        name="ema_er_regime",
        family="trend_regime",
        description="EMA crossover filtrado por Efficiency Ratio (zera em mercado lateral).",
        signal_fn=ema_er_regime_positions,
        default_params={"fast": 16, "slow": 50, "er_period": 20, "er_thresh": 0.30},
        param_grid=[
            {"fast": f, "slow": s, "er_period": 20, "er_thresh": thr}
            for f, s in ((12, 40), (16, 50), (20, 65))
            for thr in (0.20, 0.30, 0.40)
        ],
    ),
}


def get_strategy(name: str) -> StrategySpec:
    if name not in STRATEGIES:
        raise ValueError(f"Estratégia desconhecida: '{name}'. Disponíveis: {list(STRATEGIES)}")
    return STRATEGIES[name]
