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


def estimate_abdi_ranaldo_spread_pct(df: pd.DataFrame, block_bars: int = 180) -> float:
    """Estimador de spread efetivo OHLC de Abdi & Ranaldo (2017) por blocos (sem viés de truncamento par-a-par):
    s_b = sqrt(max(0, mean_{t in bloco b}[4 * (c_t - eta_t) * (c_t - eta_{t+1})])), onde eta_t = (ln H_t + ln L_t)/2.
    """
    if len(df) < 3 or not {"high", "low", "close"}.issubset(df.columns):
        return 0.0
    h = np.maximum(df["high"].to_numpy(dtype=float), 1e-12)
    l = np.maximum(df["low"].to_numpy(dtype=float), 1e-12)
    c = np.maximum(df["close"].to_numpy(dtype=float), 1e-12)
    eta = 0.5 * (np.log(h) + np.log(l))
    lc = np.log(c)
    cov_series = 4.0 * (lc[:-1] - eta[:-1]) * (lc[:-1] - eta[1:])
    if len(cov_series) < block_bars or block_bars < 2:
        return round(float(np.sqrt(max(float(np.mean(cov_series)), 0.0))) * 100.0, 4)
    n_blocks = len(cov_series) // block_bars
    blk_means = np.mean(cov_series[: n_blocks * block_bars].reshape(n_blocks, block_bars), axis=1)
    blk_spreads = np.sqrt(np.maximum(blk_means, 0.0))
    return round(float(np.mean(blk_spreads)) * 100.0, 4)


def audit_market_quality(
    df: pd.DataFrame,
    interval: str = "4h",
    min_p10_quote_vol: float = 25000.0,
    max_spread_pct: float = 0.25,
) -> dict:
    """Combina auditoria temporal (gaps/duplicatas/defasagem) com microestrutura e liquidez real."""
    gaps = inspect_candle_gaps(df, interval=interval)
    n = len(df)
    if n == 0:
        return {
            **gaps,
            "zero_volume_bars": 0,
            "flat_hl_bars": 0,
            "median_quote_vol": 0.0,
            "p10_quote_vol": 0.0,
            "median_trades": 0.0,
            "est_spread_pct": 0.0,
            "recommended_slippage_rate": 0.0005,
            "liquidity_ok": False,
            "warnings": ["DataFrame vazio."],
        }

    vol = df["volume"].to_numpy(dtype=float) if "volume" in df.columns else np.ones(n, dtype=float)
    close = df["close"].to_numpy(dtype=float)
    if "quote_volume" in df.columns:
        qvol = df["quote_volume"].to_numpy(dtype=float)
    else:
        qvol = vol * close

    zero_vol = int(np.sum(vol <= 0.0))
    flat_hl = int(np.sum(df["high"].to_numpy(dtype=float) <= df["low"].to_numpy(dtype=float)))
    med_qvol = float(np.median(qvol))
    p10_qvol = float(np.percentile(qvol, 10))
    med_trades = float(np.median(df["trades"].to_numpy(dtype=float))) if "trades" in df.columns else 0.0
    spread_pct = estimate_abdi_ranaldo_spread_pct(df)
    # Slippage one-way recomendado: pelo menos 0,05% em Spot BRL ou metade do spread efetivo estimado
    rec_slip = round(max(0.0005, (spread_pct / 100.0) * 0.5), 5)

    warnings: list[str] = []
    if gaps["gap_count"] > 0:
        warnings.append(
            f"{gaps['gap_count']} buraco(s) temporal(is) detectado(s) (~{gaps['missing_bars_est']} barras faltantes)."
        )
    if gaps["has_duplicates"]:
        warnings.append("Timestamps duplicados encontrados na série.")
    if zero_vol > 0 or flat_hl > 5:
        warnings.append(f"Livro ralo/travado em {zero_vol} barras sem volume e {flat_hl} barras com High == Low.")
    if p10_qvol < min_p10_quote_vol:
        warnings.append(
            f"Liquidez baixa no P10 ({p10_qvol:,.0f} < piso {min_p10_quote_vol:,.0f} por barra): risco alto de slippage."
        )
    if spread_pct > max_spread_pct:
        warnings.append(
            f"Spread efetivo estimado alto ({spread_pct:.3f}% > {max_spread_pct:.2f}%): use --slippage >= {rec_slip:.4f}."
        )

    liq_ok = (
        gaps["gap_count"] == 0
        and not gaps["has_duplicates"]
        and zero_vol == 0
        and p10_qvol >= min_p10_quote_vol
        and spread_pct <= max_spread_pct
    )
    return {
        **gaps,
        "zero_volume_bars": zero_vol,
        "flat_hl_bars": flat_hl,
        "median_quote_vol": round(med_qvol, 2),
        "p10_quote_vol": round(p10_qvol, 2),
        "median_trades": round(med_trades, 1),
        "est_spread_pct": spread_pct,
        "recommended_slippage_rate": rec_slip,
        "liquidity_ok": bool(liq_ok),
        "warnings": warnings,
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


def _parse_klines_rows(rows: list[list]) -> pd.DataFrame:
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
    df["timestamp"] = pd.to_datetime(df["open_time"].astype("int64"), unit="ms", utc=True)
    for col in ("open", "high", "low", "close", "volume", "quote_volume", "taker_buy_base", "taker_buy_quote"):
        df[col] = df[col].astype(float)
    df["trades"] = df["trades"].astype(int)
    cols = [
        "timestamp",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "quote_volume",
        "trades",
        "taker_buy_base",
        "taker_buy_quote",
    ]
    return df[cols].drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)


def _ensure_microstructure_cols(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    if "quote_volume" not in df.columns:
        df["quote_volume"] = df["volume"].astype(float) * df["close"].astype(float)
    if "trades" not in df.columns:
        df["trades"] = 0
    if "taker_buy_base" not in df.columns:
        df["taker_buy_base"] = df["volume"].astype(float) * 0.5
    if "taker_buy_quote" not in df.columns:
        df["taker_buy_quote"] = df["quote_volume"].astype(float) * 0.5
    return df


def fetch_binance_klines(
    symbol: str = "BTCUSDT",
    interval: str = "4h",
    days: int = 365,
    market: Literal["futures", "spot"] = "futures",
    cache_dir: str | Path | None = "data_cache",
    cache_ttl_hours: float = 6.0,
) -> pd.DataFrame:
    """Baixa candles OHLCV + microestrutura da API pública da Binance com cache incremental validado pelo último candle."""
    if interval not in INTERVAL_TO_MS:
        raise ValueError(f"Intervalo não suportado: {interval}. Use: {list(INTERVAL_TO_MS)}")

    symbol_up = symbol.upper()
    step_ms = INTERVAL_TO_MS[interval]
    end_ms = int(time.time() * 1000)
    target_start_ms = end_ms - days * 24 * 60 * 60 * 1000
    target_start_ts = pd.Timestamp(target_start_ms, unit="ms", tz="UTC")

    cache_file: Path | None = None
    cached_df: pd.DataFrame | None = None
    fetch_start_ms = target_start_ms

    if cache_dir is not None:
        cdir = Path(cache_dir)
        cdir.mkdir(parents=True, exist_ok=True)
        cache_file = cdir / f"{market}_{symbol_up}_{interval}_{days}d.csv"
        if cache_file.exists():
            raw_cached = pd.read_csv(cache_file)
            if not raw_cached.empty and "timestamp" in raw_cached.columns:
                has_micro = "quote_volume" in raw_cached.columns and "trades" in raw_cached.columns
                cached_df = _ensure_microstructure_cols(raw_cached)
                last_close_est_ms = int(cached_df["timestamp"].iloc[-1].value // 10**6) + step_ms
                candle_age_hours = max(0.0, (end_ms - last_close_est_ms) / 3_600_000.0)
                covers_start = int(cached_df["timestamp"].iloc[0].value // 10**6) <= target_start_ms + step_ms * 2
                # Só reutiliza direto se tiver as colunas de microestrutura E o último candle fechado for recente
                if has_micro and covers_start and candle_age_hours <= cache_ttl_hours:
                    return cached_df
                # Se já cobre o início e tem microestrutura, baixa apenas o delta incremental!
                if has_micro and covers_start:
                    fetch_start_ms = max(target_start_ms, last_close_est_ms)
                else:
                    cached_df = None

    base_url = (
        "https://fapi.binance.com/fapi/v1/klines"
        if market == "futures"
        else "https://data-api.binance.vision/api/v3/klines"
    )

    rows: list[list] = []
    cursor = fetch_start_ms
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

    if rows:
        new_df = _parse_klines_rows(rows)
        if cached_df is not None:
            df = (
                pd.concat([cached_df, new_df], ignore_index=True)
                .drop_duplicates("timestamp", keep="last")
                .sort_values("timestamp")
            )
            df = df[df["timestamp"] >= target_start_ts - pd.Timedelta(milliseconds=step_ms)].reset_index(drop=True)
        else:
            df = new_df
    elif cached_df is not None and not cached_df.empty:
        df = cached_df
    else:
        raise RuntimeError(f"Nenhum candle retornado para {symbol_up} ({interval}).")

    if cache_file is not None:
        df.to_csv(cache_file, index=False)

    return df


def generate_demo_data(
    n_bars: int = 1600,
    interval: str = "4h",
    seed: int = 42,
    regime_trend: bool = False,
) -> pd.DataFrame:
    """Gera série OHLCV + microestrutura sintética consistente (high >= max(O,C) e low <= min(O,C))."""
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
    quote_volume = volume * close
    buy_share = rng.uniform(0.42, 0.58, size=n_bars)
    trades = rng.integers(120, 2400, size=n_bars)

    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": open_p,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "quote_volume": quote_volume,
            "trades": trades,
            "taker_buy_base": volume * buy_share,
            "taker_buy_quote": quote_volume * buy_share,
        }
    )
