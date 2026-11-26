"""Catálogo de estratégias OHLC determinísticas (zero look-ahead)."""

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


@dataclass(frozen=True)
class StrategySpec:
    name: str
    family: str
    description: str
    signal_fn: Callable[..., np.ndarray]
    default_params: dict
    param_grid: list[dict]


STRATEGIES: dict[str, StrategySpec] = {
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
}


def get_strategy(name: str) -> StrategySpec:
    if name not in STRATEGIES:
        raise ValueError(f"Estratégia desconhecida: '{name}'. Disponíveis: {list(STRATEGIES)}")
    return STRATEGIES[name]
