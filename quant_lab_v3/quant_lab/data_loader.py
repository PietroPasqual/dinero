"""Carregamento de candles com cache local, auditoria de gaps, registro de ativos da Binance e gerador offline."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd

INTERVAL_TO_MS = {
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
    "1d": 24 * 60 * 60 * 1000,
}

INTERVAL_BARS_PER_YEAR = {
    "15m": 4 * 24 * 365,
    "1h": 24 * 365,
    "4h": 6 * 365,
    "1d": 365,
}

INTERVAL_HOURS = {
    "15m": 0.25,
    "1h": 1.0,
    "4h": 4.0,
    "1d": 24.0,
}


def inspect_candle_gaps(df: pd.DataFrame, interval: str = "4h") -> dict:
    """Audita integridade temporal dos candles: gaps silenciosos, duplicatas e idade do último candle."""
    if df.empty or "timestamp" not in df.columns:
        return {"total_bars": 0, "gap_count": 0, "missing_bars_est": 0, "has_duplicates": False, "stale_hours": None}

    ts = pd.to_datetime(df["timestamp"], utc=True)
    has_duplicates = bool(ts.duplicated().any())
    ts_sorted = ts.sort_values()
    expected = pd.Timedelta(milliseconds=INTERVAL_TO_MS.get(interval, INTERVAL_TO_MS["4h"]))
    diffs = ts_sorted.diff().dropna()
    gap_mask = diffs > expected
    gap_count = int(gap_mask.sum())
    missing_bars = int(sum(max(int(round(d / expected)) - 1, 0) for d in diffs[gap_mask])) if gap_count else 0
    now_utc = pd.Timestamp.now(tz="UTC")
    stale_hours = round(max((now_utc - ts_sorted.iloc[-1]).total_seconds() / 3600.0, 0.0), 2)

    return {
        "total_bars": int(len(df)),
        "gap_count": gap_count,
        "missing_bars_est": missing_bars,
        "has_duplicates": has_duplicates,
        "stale_hours": stale_hours,
    }


def fetch_binance_registry(
    market: Literal["futures", "spot"] = "futures",
    quote_asset: str = "USDT",
    cache_dir: str | Path = "data_cache",
) -> list[str]:
    """Busca e salva em cache a lista de tickers negociáveis na Binance (sem API key)."""
    url = (
        "https://fapi.binance.com/fapi/v1/exchangeInfo"
        if market == "futures"
        else "https://data-api.binance.vision/api/v3/exchangeInfo"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "quant-lab-v2/0.2"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    symbols = sorted(
        s["symbol"]
        for s in data.get("symbols", [])
        if s.get("status") == "TRADING" and s.get("quoteAsset") == quote_asset.upper()
    )
    cache_path = Path(cache_dir)
    cache_path.mkdir(parents=True, exist_ok=True)
    registry_file = cache_path / f"registry_{market}_{quote_asset.lower()}.json"
    registry_file.write_text(
        json.dumps({"updated_at": time.time(), "market": market, "symbols": symbols}, indent=2),
        encoding="utf-8",
    )
    return symbols


def fetch_binance_klines(
    symbol: str = "BTCUSDT",
    interval: str = "4h",
    days: int = 365,
    market: Literal["futures", "spot"] = "futures",
    cache_dir: str | Path | None = "data_cache",
    cache_ttl_hours: float = 6.0,
) -> pd.DataFrame:
    """Baixa candles OHLCV da API pública da Binance com cache local opcional."""
    if interval not in INTERVAL_TO_MS:
        raise ValueError(f"Intervalo não suportado: {interval}. Use: {list(INTERVAL_TO_MS)}")

    symbol_up = symbol.upper()
    cache_file: Path | None = None
    if cache_dir is not None:
        cdir = Path(cache_dir)
        cdir.mkdir(parents=True, exist_ok=True)
        cache_file = cdir / f"{market}_{symbol_up}_{interval}_{days}d.csv"
        if cache_file.exists():
            age_hours = (time.time() - cache_file.stat().st_mtime) / 3600.0
            if age_hours <= cache_ttl_hours:
                df = pd.read_csv(cache_file)
                df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
                return df

    base_url = (
        "https://fapi.binance.com/fapi/v1/klines"
        if market == "futures"
        else "https://data-api.binance.vision/api/v3/klines"
    )
    step_ms = INTERVAL_TO_MS[interval]
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - days * 24 * 60 * 60 * 1000

    rows: list[list] = []
    cursor = start_ms
    while cursor < end_ms:
        params = urllib.parse.urlencode(
            {
                "symbol": symbol_up,
                "interval": interval,
                "startTime": cursor,
                "endTime": end_ms,
                "limit": 1000,
            }
        )
        req = urllib.request.Request(
            f"{base_url}?{params}",
            headers={"User-Agent": "quant-lab-v2/0.2"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            batch = json.loads(resp.read().decode("utf-8"))

        if not batch:
            break
        rows.extend(batch)
        last_open = int(batch[-1][0])
        if last_open <= cursor:
            break
        cursor = last_open + step_ms
        if len(batch) < 1000:
            break

    # Índice 6 = close_time. Descarta o candle ainda em formação, cujo preço continua mudando.
    rows = [r for r in rows if int(r[6]) < end_ms]

    if not rows:
        raise RuntimeError(f"Nenhum candle retornado para {symbol_up} ({interval}).")

    df = pd.DataFrame(
        rows,
        columns=[
            "open_time",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "close_time",
            "quote_volume",
            "trades",
            "taker_buy_base",
            "taker_buy_quote",
            "ignore",
        ],
    )
    df["timestamp"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = df[col].astype(float)
    df = df[["timestamp", "open", "high", "low", "close", "volume"]].drop_duplicates("timestamp").reset_index(drop=True)

    if cache_file is not None:
        df.to_csv(cache_file, index=False)

    return df


def generate_demo_data(
    n_bars: int = 1600,
    interval: str = "4h",
    seed: int = 42,
    regime_trend: bool = False,
) -> pd.DataFrame:
    """Gera série OHLCV sintética consistente (high >= max(O,C) e low <= min(O,C))."""
    rng = np.random.default_rng(seed)
    step_ms = INTERVAL_TO_MS.get(interval, INTERVAL_TO_MS["4h"])
    start_ts = pd.Timestamp("2025-01-01", tz="UTC")
    timestamps = [start_ts + pd.Timedelta(milliseconds=step_ms * i) for i in range(n_bars)]

    sigma = 0.015
    eps = rng.normal(0.0, sigma, size=n_bars)
    if regime_trend:
        drift = np.empty(n_bars)
        direction = 1.0
        for i in range(n_bars):
            if i > 0 and i % 120 == 0:
                direction *= -1.0
            drift[i] = direction * 0.0045
        returns = drift + eps
    else:
        returns = eps

    close = 50000.0 * np.exp(np.cumsum(returns))
    gaps = rng.normal(0.0, 0.0015, size=n_bars)
    open_p = np.empty(n_bars)
    open_p[0] = 50000.0
    open_p[1:] = close[:-1] * np.exp(gaps[1:])

    intrabar_up = np.abs(rng.normal(0.0, 0.006, size=n_bars))
    intrabar_dn = np.abs(rng.normal(0.0, 0.006, size=n_bars))
    high = np.maximum(open_p, close) * np.exp(intrabar_up)
    low = np.minimum(open_p, close) * np.exp(-intrabar_dn)
    volume = rng.uniform(500, 5000, size=n_bars)

    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": open_p,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )
