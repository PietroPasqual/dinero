"""Catálogo de estratégias OHLC determinísticas (zero look-ahead) — incluindo Long-Only para Spot BRL."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd


def _ema(values: np.ndarray, period: int) -> np.ndarray:
    if len(values) == 0:
        return values.astype(float)
    return pd.Series(values, dtype=float).ewm(span=period, adjust=False).mean().to_numpy()


def _rsi(close: np.ndarray, period: int) -> np.ndarray:
    n = len(close)
    out = np.full(n, 50.0, dtype=float)
    if n <= period:
        return out
    delta = np.diff(close)
    gains = np.where(delta > 0, delta, 0.0)
    losses = np.where(delta < 0, -delta, 0.0)

    tail_g = np.empty(n - period, dtype=float)
    tail_l = np.empty(n - period, dtype=float)
    tail_g[0] = float(np.mean(gains[:period]))
    tail_l[0] = float(np.mean(losses[:period]))
    if n > period + 1:
        tail_g[1:] = gains[period:]
        tail_l[1:] = losses[period:]
    avg_g = pd.Series(tail_g).ewm(alpha=1.0 / period, adjust=False).mean().to_numpy()
    avg_l = pd.Series(tail_l).ewm(alpha=1.0 / period, adjust=False).mean().to_numpy()
    rs = np.where(avg_l > 1e-12, avg_g / np.maximum(avg_l, 1e-12), 100.0)
    out[period:] = 100.0 - (100.0 / (1.0 + rs))
    return out


def _atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int) -> np.ndarray:
    n = len(close)
    if n == 0:
        return np.empty(0, dtype=float)
    tr = np.empty(n, dtype=float)
    tr[0] = high[0] - low[0]
    if n > 1:
        tr[1:] = np.maximum(
            high[1:] - low[1:],
            np.maximum(np.abs(high[1:] - close[:-1]), np.abs(low[1:] - close[:-1])),
        )
    return _ema(tr, period)


def _efficiency_ratio(close: np.ndarray, period: int) -> np.ndarray:
    """Kaufman Efficiency Ratio (0 = lateralização pura, 1 = tendência reta)."""
    n = len(close)
    er = np.zeros(n, dtype=float)
    if period < 2 or period >= n:
        return er
    direction = np.abs(close[period:] - close[:-period])
    cs = np.empty(n, dtype=float)
    cs[0] = 0.0
    cs[1:] = np.cumsum(np.abs(np.diff(close)))
    vol = cs[period:] - cs[:-period]
    er[period:] = np.where(vol > 1e-12, direction / vol, 0.0)
    return er


def _rolling_std(values: np.ndarray, period: int) -> np.ndarray:
    """Desvio-padrão móvel estritamente causal (usa apenas values[i - period + 1 : i + 1])."""
    n = len(values)
    out = np.zeros(n, dtype=float)
    if period < 2 or period > n:
        return out
    windows = np.lib.stride_tricks.sliding_window_view(values, window_shape=period)
    out[period - 1 :] = np.std(windows, axis=1)
    return out


def _prev_rolling_max(values: np.ndarray, lookback: int) -> np.ndarray:
    """Máxima causal das `lookback` barras estritamente anteriores: max(values[i - lookback : i])."""
    n = len(values)
    out = np.full(n, np.inf, dtype=float)
    if lookback < 1 or lookback >= n:
        return out
    windows = np.lib.stride_tricks.sliding_window_view(values[:-1], window_shape=lookback)
    out[lookback:] = np.max(windows, axis=1)
    return out


def _prev_rolling_min(values: np.ndarray, lookback: int) -> np.ndarray:
    """Mínima causal das `lookback` barras estritamente anteriores: min(values[i - lookback : i])."""
    n = len(values)
    out = np.full(n, -np.inf, dtype=float)
    if lookback < 1 or lookback >= n:
        return out
    windows = np.lib.stride_tricks.sliding_window_view(values[:-1], window_shape=lookback)
    out[lookback:] = np.min(windows, axis=1)
    return out


def _latch_long_only(enter_mask: np.ndarray, exit_mask: np.ndarray, warmup: int) -> np.ndarray:
    """Máquina de estados Long-Only (0/+1) vetorizada para sinais de entrada/saída mutuamente exclusivos."""
    n = len(enter_mask)
    pos = np.zeros(n, dtype=float)
    if warmup >= n:
        return pos
    ev = np.zeros(n, dtype=np.int8)
    ev[warmup:] = np.where(exit_mask[warmup:], -1, np.where(enter_mask[warmup:], 1, 0))
    idx = np.where(ev != 0, np.arange(n), 0)
    np.maximum.accumulate(idx, out=idx)
    active = ev[idx]
    pos[warmup:] = np.where(active[warmup:] == 1, 1.0, 0.0)
    return pos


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

    hi_max = _prev_rolling_max(high, lookback)
    lo_min = _prev_rolling_min(low, lookback)
    ev = np.zeros(n, dtype=np.int8)
    ev[lookback:] = np.where(
        close[lookback:] > hi_max[lookback:], 1, np.where(close[lookback:] < lo_min[lookback:], -1, 0)
    )
    idx = np.where(ev != 0, np.arange(n), 0)
    np.maximum.accumulate(idx, out=idx)
    pos[lookback:] = ev[idx[lookback:]].astype(float)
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
    n = len(close)
    pos = np.zeros(n, dtype=float)
    if ema_period >= n:
        return pos
    mid = _ema(close, ema_period)
    atr = _atr(high, low, close, ema_period)
    ev = np.zeros(n, dtype=np.int8)
    upper = mid + atr_mult * atr
    lower = mid - atr_mult * atr
    ev[ema_period:] = np.where(
        close[ema_period:] > upper[ema_period:], 1, np.where(close[ema_period:] < lower[ema_period:], -1, 0)
    )
    idx = np.where(ev != 0, np.arange(n), 0)
    np.maximum.accumulate(idx, out=idx)
    pos[ema_period:] = ev[idx[ema_period:]].astype(float)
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
    hi_max = _prev_rolling_max(high, lookback)
    lo_min = _prev_rolling_min(low, lookback)
    hi_exit = _prev_rolling_max(high, exit_lb)
    lo_exit = _prev_rolling_min(low, exit_lb)
    current = 0.0
    for i in range(warmup, n):
        if current == 0.0:
            if close[i] > macro[i] and close[i] > hi_max[i]:
                current = 1.0
            elif close[i] < macro[i] and close[i] < lo_min[i]:
                current = -1.0
        elif current == 1.0 and close[i] < lo_exit[i]:
            current = 0.0
        elif current == -1.0 and close[i] > hi_exit[i]:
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
    exit_lb = max(lookback // 2, 4)
    warmup = max(lookback, trend_ema)
    if warmup >= n:
        return np.zeros(n, dtype=float)

    macro = _ema(close, trend_ema)
    hi_max = _prev_rolling_max(high, lookback)
    lo_min = _prev_rolling_min(low, exit_lb)
    enter = (close > macro) & (close > hi_max)
    exit_ = close < lo_min
    return _latch_long_only(enter, exit_, warmup)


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
    warmup = max(slow, er_period)
    if fast >= slow or warmup >= n:
        return np.zeros(n, dtype=float)

    ema_fast = _ema(close, fast)
    ema_slow = _ema(close, slow)
    er = _efficiency_ratio(close, er_period)

    enter = (ema_fast > ema_slow) & (er >= er_thresh)
    exit_ = (ema_fast < ema_slow) | (er < er_thresh * 0.5)
    return _latch_long_only(enter, exit_, warmup)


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
    warmup = max(rsi_period, trend_ema)
    if warmup >= n:
        return np.zeros(n, dtype=float)

    rsi = _rsi(close, rsi_period)
    macro = _ema(close, trend_ema)

    enter = (close > macro) & (rsi <= entry_rsi)
    exit_ = (rsi >= exit_rsi) | (close < macro * 0.97)
    return _latch_long_only(enter, exit_, warmup)


def keltner_squeeze_long_only_spot_positions(
    ohlc: dict[str, np.ndarray],
    ema_period: int = 18,
    atr_mult: float = 1.1,
) -> np.ndarray:
    """Spot Long-Only (0 ou +1): compra rompimento Keltner/ATR com EMA inclinada para cima; sai abaixo da EMA."""
    close = ohlc["close"]
    high = ohlc["high"]
    low = ohlc["low"]
    n = len(close)
    warmup = max(ema_period, 2)
    if warmup >= n:
        return np.zeros(n, dtype=float)

    mid = _ema(close, ema_period)
    atr = _atr(high, low, close, ema_period)
    slope_up = np.zeros(n, dtype=bool)
    slope_up[1:] = mid[1:] > mid[:-1]

    enter = (close > mid + atr_mult * atr) & slope_up
    exit_ = close < mid
    return _latch_long_only(enter, exit_, warmup)


def dual_momentum_vol_filter_spot_positions(
    ohlc: dict[str, np.ndarray],
    mom_bars: int = 18,
    fast_ema: int = 20,
    vol_mult: float = 1.25,
) -> np.ndarray:
    """Spot Long-Only (0 ou +1): momentum positivo + close > EMA rápida sem spike extremo de ATR/close."""
    close = ohlc["close"]
    high = ohlc["high"]
    low = ohlc["low"]
    n = len(close)
    vol_window = 60
    warmup = max(mom_bars, fast_ema, vol_window)
    if mom_bars < 1 or warmup >= n:
        return np.zeros(n, dtype=float)

    ema_fast = _ema(close, fast_ema)
    atr = _atr(high, low, close, 14)
    rel_vol = atr / np.maximum(close, 1e-12)
    vol_base = _ema(rel_vol, vol_window)

    mom_up = np.zeros(n, dtype=bool)
    mom_down = np.zeros(n, dtype=bool)
    mom_up[mom_bars:] = close[mom_bars:] > close[:-mom_bars]
    mom_down[mom_bars:] = close[mom_bars:] < close[:-mom_bars]

    enter = mom_up & (close > ema_fast) & (rel_vol <= vol_mult * vol_base)
    exit_ = (close < ema_fast) | mom_down
    return _latch_long_only(enter, exit_, warmup)


def bollinger_mean_rev_uptrend_spot_positions(
    ohlc: dict[str, np.ndarray],
    bb_period: int = 12,
    std_mult: float = 1.5,
    macro_ema: int = 80,
) -> np.ndarray:
    """Spot Long-Only (0 ou +1): compra abaixo da banda inferior sem colapso macro; realiza lucro na EMA central."""
    close = ohlc["close"]
    n = len(close)
    warmup = max(bb_period, macro_ema, 4)
    if bb_period < 2 or warmup >= n:
        return np.zeros(n, dtype=float)

    mid = _ema(close, bb_period)
    std = _rolling_std(close, bb_period)
    macro = _ema(close, macro_ema)

    macro_slope_ok = np.zeros(n, dtype=bool)
    macro_slope_bad = np.zeros(n, dtype=bool)
    macro_slope_ok[3:] = macro[3:] >= macro[:-3] * 0.995
    macro_slope_bad[3:] = macro[3:] < macro[:-3] * 0.990

    enter = macro_slope_ok & (close > macro * 0.95) & (close < mid - std_mult * std)
    exit_ = (close >= mid) | (close < macro * 0.93) | macro_slope_bad
    return _latch_long_only(enter, exit_, warmup)


def orderflow_absorption_uptrend_spot_positions(
    ohlc: dict[str, np.ndarray],
    fast_ema: int = 24,
    macro_ema: int = 120,
    flow_thresh: float = 0.54,
    trail_atr: float = 2.5,
) -> np.ndarray:
    """Spot Long-Only (0 ou +1): compra retomada de tendência com agressão compradora dominante (taker buy ratio)
    ou eficiência direcional limpa, mantendo posição com trailing largo em ATR para minimizar giro e taxas.
    """
    close = ohlc["close"]
    high = ohlc["high"]
    low = ohlc["low"]
    n = len(close)
    warmup = max(fast_ema, macro_ema, 20)
    if fast_ema >= macro_ema or warmup >= n:
        return np.zeros(n, dtype=float)

    ema_f = _ema(close, fast_ema)
    ema_m = _ema(close, macro_ema)
    atr = _atr(high, low, close, 14)

    if "taker_buy_quote" in ohlc and "quote_volume" in ohlc:
        qvol = np.maximum(ohlc["quote_volume"], 1e-12)
        buy_ratio = np.where(ohlc["quote_volume"] > 0, ohlc["taker_buy_quote"] / qvol, 0.5)
        flow_ema = _ema(buy_ratio, 8)
    else:
        # Fallback determinístico quando testado em dicionários OHLC puros (sem colunas de volume)
        candle_span = np.maximum(high - low, 1e-12)
        close_loc = (close - low) / candle_span
        flow_ema = _ema(close_loc, 8)

    macro_up = np.zeros(n, dtype=bool)
    macro_up[3:] = ema_m[3:] >= ema_m[:-3]
    enter = (close > ema_m) & (ema_f > ema_m) & macro_up & (flow_ema >= flow_thresh)

    pos = np.zeros(n, dtype=float)
    current = 0.0
    peak = 0.0
    for i in range(warmup, n):
        if current == 0.0:
            if enter[i]:
                current = 1.0
                peak = close[i]
        else:
            if close[i] > peak:
                peak = close[i]
            if close[i] < peak - trail_atr * atr[i] or close[i] < ema_m[i] * 0.985:
                current = 0.0
                peak = 0.0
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
    "keltner_squeeze_long_only_spot": StrategySpec(
        name="keltner_squeeze_long_only_spot",
        family="spot_brl",
        description="Spot Long-Only (0/+1): rompimento Keltner/ATR com EMA inclinada para cima, saída na EMA.",
        signal_fn=keltner_squeeze_long_only_spot_positions,
        default_params={"ema_period": 18, "atr_mult": 1.1},
        param_grid=[
            {"ema_period": ep, "atr_mult": mult}
            for ep in (12, 18, 26)
            for mult in (0.8, 1.1, 1.4, 1.7)
        ],
        spot_compatible=True,
    ),
    "dual_momentum_vol_filter_spot": StrategySpec(
        name="dual_momentum_vol_filter_spot",
        family="spot_brl",
        description="Spot Long-Only (0/+1): momentum positivo + EMA rápida com filtro de pânico ATR/close.",
        signal_fn=dual_momentum_vol_filter_spot_positions,
        default_params={"mom_bars": 18, "fast_ema": 20, "vol_mult": 1.25},
        param_grid=[
            {"mom_bars": mb, "fast_ema": fe, "vol_mult": vm}
            for mb in (10, 18, 28)
            for fe in (12, 20)
            for vm in (1.25, 1.50)
        ],
        spot_compatible=True,
    ),
    "bollinger_mean_rev_uptrend_spot": StrategySpec(
        name="bollinger_mean_rev_uptrend_spot",
        family="spot_brl",
        description="Spot Long-Only (0/+1): reversão à média abaixo da banda inferior sem colapso da EMA macro.",
        signal_fn=bollinger_mean_rev_uptrend_spot_positions,
        default_params={"bb_period": 12, "std_mult": 1.5, "macro_ema": 80},
        param_grid=[
            {"bb_period": bp, "std_mult": sm, "macro_ema": me}
            for bp in (12, 18)
            for sm in (1.2, 1.5, 1.8)
            for me in (80, 140)
        ],
        spot_compatible=True,
    ),
    "orderflow_absorption_uptrend_spot": StrategySpec(
        name="orderflow_absorption_uptrend_spot",
        family="spot_brl",
        description="Spot Long-Only (0/+1): retomada acima da EMA macro com fluxo comprador (taker buy ratio) e trailing ATR.",
        signal_fn=orderflow_absorption_uptrend_spot_positions,
        default_params={"fast_ema": 24, "macro_ema": 120, "flow_thresh": 0.54, "trail_atr": 2.5},
        param_grid=[
            {"fast_ema": fe, "macro_ema": me, "flow_thresh": ft, "trail_atr": ta}
            for fe, me in ((16, 80), (24, 120))
            for ft in (0.52, 0.55)
            for ta in (2.0, 2.8, 3.5)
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
