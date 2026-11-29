"""Previsão Causal de Volatilidade (EWMA RiskMetrics, HAR-RV e adaptador opcional TimesFM 2.5)
e Briefing Matinal da Mesa para o Dinero v4-BR.

Baseado no princípio empírico validado em gestão sistemática:
- Prever direção diária tende a ~50% (cara ou coroa), mas prever volatilidade tem sinal real.
- A volatilidade prevista alimenta o dimensionamento de posição sobre a base CDI/Selic
  (`w_t = clip(target_vol / vol_prevista_anual, 0, max_weight)`), sem nunca enviar ordens.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .brasil import carregar_base_brasil_congelada
from .engine import BacktestConfig, run_backtest_from_positions
from .strategies import _atr
from .view_export import _extract_gates_summary


def compute_daily_rv_from_intraday(df: pd.DataFrame) -> pd.DataFrame:
    """Calcula volatilidade diária realizada a partir de barras intradiárias (ex.: 4h):
    RV_dia = sqrt(soma dos retornos logarítmicos intradiários ao quadrado).
    """
    tmp = df.copy()
    tmp["ts"] = pd.to_datetime(tmp["timestamp"], utc=True)
    tmp = tmp.sort_values("ts").reset_index(drop=True)
    tmp["day"] = tmp["ts"].dt.strftime("%Y-%m-%d")
    c = np.maximum(tmp["close"].to_numpy(dtype=float), 1e-12)
    lr = np.zeros(len(c), dtype=float)
    lr[1:] = np.log(c[1:] / c[:-1])
    tmp["lr2"] = lr ** 2

    grouped = tmp.groupby("day", sort=True).agg(
        bars=("close", "count"),
        close=("close", "last"),
        rv=("lr2", lambda s: float(np.sqrt(np.sum(s)))),
    ).reset_index()
    # Descarta dias incompletos nas pontas (< 4 barras de 4h)
    grouped = grouped[grouped["bars"] >= 4].reset_index(drop=True)
    return grouped


def compute_daily_gk_vol(ohlc: dict[str, np.ndarray]) -> np.ndarray:
    """Estimador diário causal de volatilidade Garman-Klass (usa apenas OHLC da própria barra t)."""
    o = np.maximum(ohlc["open"], 1e-12)
    h = np.maximum(ohlc["high"], 1e-12)
    l = np.maximum(ohlc["low"], 1e-12)
    c = np.maximum(ohlc["close"], 1e-12)
    hl = np.log(h / l)
    co = np.log(c / o)
    var_gk = 0.5 * (hl ** 2) - (2.0 * np.log(2.0) - 1.0) * (co ** 2)
    return np.sqrt(np.maximum(var_gk, 1e-10))


def forecast_naive(rv: np.ndarray) -> np.ndarray:
    """Baseline 1 ('mesma de hoje'): previsão feita em t para t+1 é rv[t]."""
    return np.asarray(rv, dtype=float).copy()


def forecast_sma(rv: np.ndarray, window: int = 7) -> np.ndarray:
    """Baseline 2 ('média de 7 dias'): média móvel causal de rv até t."""
    s = pd.Series(rv, dtype=float)
    return s.rolling(window, min_periods=1).mean().to_numpy(dtype=float)


def forecast_ewma_riskmetrics(rv: np.ndarray, lam: float = 0.94) -> np.ndarray:
    """EWMA RiskMetrics estritamente causal: sigma^2_{t+1|t} = lam * sigma^2_t + (1 - lam) * rv_t^2."""
    arr = np.asarray(rv, dtype=float)
    n = len(arr)
    out = np.zeros(n, dtype=float)
    if n == 0:
        return out
    var = float(arr[0] ** 2)
    out[0] = float(np.sqrt(max(var, 1e-10)))
    for i in range(1, n):
        var = lam * var + (1.0 - lam) * float(arr[i] ** 2)
        out[i] = float(np.sqrt(max(var, 1e-10)))
    return out


def forecast_har_rv(rv: np.ndarray, min_train: int = 60, ridge: float = 1e-1) -> np.ndarray:
    """Log-HAR-RV (Corsi, 2009) estritamente causal com regressão Ridge em log-volatilidade:
    log(RV_{t+1}) = b0 + b_d * log(RV_t) + b_w * mean_5(log RV) + b_m * mean_22(log RV).

    Estimar em log-espaço evita que picos extremos de cripto distorçam os pesos e reduz MAE fora da amostra.
    Para cada dia t >= min_train, ajusta usando APENAS pares com k+1 <= t (zero look-ahead).
    """
    arr = np.maximum(np.asarray(rv, dtype=float), 1e-5)
    n = len(arr)
    out = forecast_ewma_riskmetrics(arr, lam=0.90)
    if n <= min_train + 5:
        return out

    lrv = np.log(arr)
    s = pd.Series(lrv, dtype=float)
    l_w = s.rolling(5, min_periods=1).mean().to_numpy(dtype=float)
    l_m = s.rolling(22, min_periods=1).mean().to_numpy(dtype=float)

    X = np.column_stack([np.ones(n), lrv, l_w, l_m])
    reg = np.diag([0.0, ridge, ridge, ridge])

    XtX = reg.copy()
    Xty = np.zeros(4, dtype=float)

    for t in range(1, n):
        xk = X[t - 1]
        yk = lrv[t]
        XtX += np.outer(xk, xk)
        Xty += xk * yk

        if t >= min_train:
            try:
                beta = np.linalg.solve(XtX, Xty)
                pred_log = float(np.dot(beta, X[t]))
                pred = float(np.exp(np.clip(pred_log, -12.0, 2.0)))
                lo = max(1e-4, float(np.min(arr[: t + 1])) * 0.5)
                hi = float(np.max(arr[: t + 1])) * 1.5
                out[t] = float(np.clip(pred, lo, hi))
            except np.linalg.LinAlgError:
                pass
    return out


def forecast_timesfm_optional(rv: np.ndarray, horizon: int = 1) -> dict:
    """Adaptador opcional para TimesFM 2.5 (uso comercial permitido; nunca usa pesos 3.0).

    Se `timesfm` não estiver instalado no ambiente, retorna fallback limpo usando HAR-RV.
    """
    try:
        import timesfm  # type: ignore

        model = timesfm.TimesFM_2p5_200M_torch.from_pretrained("google/timesfm-2.5-200m-pytorch")
        model.compile(
            timesfm.ForecastConfig(
                max_context=2048,
                max_horizon=max(16, horizon),
                normalize_inputs=True,
                infer_is_positive=True,
            )
        )
        point, quantiles = model.forecast(horizon=horizon, inputs=[np.asarray(rv, dtype=float)])
        return {
            "backend": "timesfm-2.5-200m-pytorch",
            "forecast_vol_daily": float(point[0][0]),
            "quantiles": [float(x) for x in quantiles[0][0]] if quantiles is not None else [],
        }
    except Exception as exc:
        har = forecast_har_rv(rv)
        return {
            "backend": "har_rv_offline_fallback",
            "forecast_vol_daily": float(har[-1]) if len(har) else 0.0,
            "note": f"TimesFM 2.5 não instalado/indisponível ({type(exc).__name__}); usando HAR-RV causal offline.",
        }


@dataclass(frozen=True)
class ForecastBenchmarkRow:
    modelo: str
    mae: float
    rmse: float
    reducao_erro_vs_hoje_pct: float
    reducao_erro_vs_sma7_pct: float
    passou_stage2: bool

    def to_dict(self) -> dict:
        return asdict(self)


def benchmark_vol_forecasters(rv: np.ndarray, warmup: int = 60) -> list[dict]:
    """Estágio 2: mede se EWMA e HAR-RV reduzem o erro fora da amostra frente a 'mesma de hoje' e 'média 7d'."""
    arr = np.asarray(rv, dtype=float)
    if len(arr) <= warmup + 10:
        raise ValueError("Série de volatilidade curta demais para benchmark Stage 2.")

    # Previsão feita no dia t avaliada contra rv[t+1]
    y_true = arr[warmup + 1 :]
    preds = {
        "naive_hoje": forecast_naive(arr)[warmup:-1],
        "sma_7d": forecast_sma(arr, 7)[warmup:-1],
        "ewma_riskmetrics": forecast_ewma_riskmetrics(arr, 0.94)[warmup:-1],
        "har_rv_causal": forecast_har_rv(arr, min_train=warmup)[warmup:-1],
    }

    mae_map = {k: float(np.mean(np.abs(v - y_true))) for k, v in preds.items()}
    rmse_map = {k: float(np.sqrt(np.mean((v - y_true) ** 2))) for k, v in preds.items()}
    base_hoje = max(mae_map["naive_hoje"], 1e-12)
    base_sma7 = max(mae_map["sma_7d"], 1e-12)

    rows: list[dict] = []
    for name in ("naive_hoje", "sma_7d", "ewma_riskmetrics", "har_rv_causal"):
        red_hoje = (1.0 - mae_map[name] / base_hoje) * 100.0
        red_sma7 = (1.0 - mae_map[name] / base_sma7) * 100.0
        rows.append(
            ForecastBenchmarkRow(
                modelo=name,
                mae=round(mae_map[name], 6),
                rmse=round(rmse_map[name], 6),
                reducao_erro_vs_hoje_pct=round(red_hoje, 2),
                reducao_erro_vs_sma7_pct=round(red_sma7, 2),
                passou_stage2=bool(red_hoje > 0.0 and red_sma7 > 0.0),
            ).to_dict()
        )
    return rows


def run_vol_forecast_validation(pasta_validacao: Path | None = None) -> dict:
    """Executa Estágio 2 (acurácia da previsão de vol) e Estágio 3 (vol-sizing sobre CDI vs. tamanho fixo)."""
    pasta = pasta_validacao or (Path(__file__).resolve().parent.parent / "validacao")

    # Stage 2A: BTCBRL 4h -> volatilidade realizada intradiária real
    btc4h = pd.read_csv(pasta / "BTCBRL-4h-20261129.csv")
    rv4h_df = compute_daily_rv_from_intraday(btc4h)
    stage2_btc4h = benchmark_vol_forecasters(rv4h_df["rv"].to_numpy(dtype=float), warmup=60)

    # Stage 2B: BTCBRL 1d -> Garman-Klass sobre a base alinhada com BCB
    df_br = carregar_base_brasil_congelada(pasta)
    ohlc_btc = {
        "open": df_br["btc_open"].to_numpy(dtype=float),
        "high": df_br["btc_high"].to_numpy(dtype=float),
        "low": df_br["btc_low"].to_numpy(dtype=float),
        "close": df_br["btc_close"].to_numpy(dtype=float),
    }
    gk_btc = compute_daily_gk_vol(ohlc_btc)
    stage2_btc1d = benchmark_vol_forecasters(gk_btc, warmup=60)

    # Stage 3: Vol-Forecast Sizing (HAR-RV sobre CDI) vs. Tamanho Fixo (50% acima EMA100 sobre CDI)
    close = ohlc_btc["close"]
    ema100 = pd.Series(close).ewm(span=100, adjust=False).mean().to_numpy()
    har_vol = forecast_har_rv(gk_btc, min_train=60)
    ewma_vol = forecast_ewma_riskmetrics(gk_btc, lam=0.94)
    selic_series = df_br["selic_dia"].to_numpy(dtype=float)

    n = len(close)
    pos_fixed = np.zeros(n, dtype=float)
    pos_har = np.zeros(n, dtype=float)
    pos_ewma = np.zeros(n, dtype=float)
    cur_h = cur_e = 0.0
    for i in range(100, n):
        if close[i] > ema100[i]:
            pos_fixed[i] = 0.50
            w_h = min(0.50, 0.12 / max(har_vol[i] * np.sqrt(365.0), 0.05))
            w_e = min(0.50, 0.12 / max(ewma_vol[i] * np.sqrt(365.0), 0.05))
            if cur_h == 0.0 or abs(w_h - cur_h) >= 0.05:
                cur_h = round(w_h, 4)
            if cur_e == 0.0 or abs(w_e - cur_e) >= 0.05:
                cur_e = round(w_e, 4)
        else:
            pos_fixed[i] = 0.0
            cur_h = cur_e = 0.0
        pos_har[i] = cur_h
        pos_ewma[i] = cur_e

    cfg = BacktestConfig.for_market("brasil_cdi", interval="1d", initial_capital=10000.0)
    m_fixed = run_backtest_from_positions(close, pos_fixed, cfg, high=ohlc_btc["high"], low=ohlc_btc["low"], cash_rate_per_bar=selic_series)
    m_har = run_backtest_from_positions(close, pos_har, cfg, high=ohlc_btc["high"], low=ohlc_btc["low"], cash_rate_per_bar=selic_series)
    m_ewma = run_backtest_from_positions(close, pos_ewma, cfg, high=ohlc_btc["high"], low=ohlc_btc["low"], cash_rate_per_bar=selic_series)

    return {
        "stage2_btc4h_intraday_rv": {
            "dias": int(len(rv4h_df)),
            "inicio": str(rv4h_df["day"].iloc[0]),
            "fim": str(rv4h_df["day"].iloc[-1]),
            "modelos": stage2_btc4h,
        },
        "stage2_btc1d_garman_klass": {
            "dias": int(len(df_br)),
            "inicio": str(df_br["data"].iloc[0]),
            "fim": str(df_br["data"].iloc[-1]),
            "modelos": stage2_btc1d,
        },
        "stage3_sizing_sobre_cdi": {
            "fixo_50_acima_ema100": m_fixed.to_dict(),
            "vol_forecast_har_rv_cdi": m_har.to_dict(),
            "vol_forecast_ewma_cdi": m_ewma.to_dict(),
            "har_superou_fixo_retorno": bool(m_har.total_return_pct > m_fixed.total_return_pct),
            "har_reduziu_drawdown": bool(abs(m_har.max_drawdown_pct) < abs(m_fixed.max_drawdown_pct)),
        },
    }


def build_morning_brief(capital_brl: float = 10000.0, pasta_validacao: Path | None = None) -> dict:
    """Gera o Briefing Matinal da Mesa Brasileira (SIM · sem envio de ordens)."""
    df = carregar_base_brasil_congelada(pasta_validacao)
    last_date = str(df["data"].iloc[-1])
    selic_dia = float(df["selic_dia"].iloc[-1])
    selic_anual = ((1.0 + selic_dia) ** 252 - 1.0) * 100.0
    ptax = float(df["ptax_venda"].iloc[-1])
    gates_map = _extract_gates_summary()

    ativos_resumo: list[dict] = []
    for sym, prefix, strat_ref in (
        ("BTCBRL", "btc", "vol_target_cdi_br"),
        ("USDTBRL", "usdt", "dual_momentum_cdi_br"),
    ):
        ohlc = {
            "open": df[f"{prefix}_open"].to_numpy(dtype=float),
            "high": df[f"{prefix}_high"].to_numpy(dtype=float),
            "low": df[f"{prefix}_low"].to_numpy(dtype=float),
            "close": df[f"{prefix}_close"].to_numpy(dtype=float),
        }
        close = ohlc["close"]
        ema100 = pd.Series(close).ewm(span=100, adjust=False).mean().to_numpy()
        gk = compute_daily_gk_vol(ohlc)
        har = forecast_har_rv(gk, min_train=60)
        vol_prev_anual = float(har[-1] * np.sqrt(365.0) * 100.0)
        vol_hist = har[-252:] * np.sqrt(365.0) * 100.0
        pctil = float(np.mean(vol_hist <= vol_prev_anual) * 100.0)
        regime_vol = "ALTA" if pctil >= 75.0 else ("NORMAL" if pctil >= 25.0 else "BAIXA")

        tendencia = "ALTA (acima EMA100)" if close[-1] > ema100[-1] else "BAIXA (abaixo EMA100)"
        peso_risco = (
            min(0.50, 0.12 / max(vol_prev_anual / 100.0, 0.05))
            if close[-1] > ema100[-1]
            else 0.0
        )
        atr14 = float(_atr(ohlc["high"], ohlc["low"], close, 14)[-1])
        entry = float(close[-1])
        stop = max(entry - 1.5 * atr14, entry * 0.90)
        alvo2r = entry + 3.0 * atr14
        g = gates_map.get(f"{sym}|{strat_ref}", {})
        gate_status = "APROVADA" if g.get("overall") else "REPROVADA (não operar real)"

        ativos_resumo.append({
            "ativo": sym,
            "ultimo_fechamento_brl": round(entry, 4 if sym == "USDTBRL" else 2),
            "tendencia": tendencia,
            "vol_prevista_har_anual_pct": round(vol_prev_anual, 2),
            "percentil_vol_1a": round(pctil, 1),
            "regime_vol": regime_vol,
            "alocacao_sugerida_risco_pct": round(peso_risco * 100.0, 1),
            "alocacao_sugerida_cdi_pct": round((1.0 - peso_risco) * 100.0, 1),
            "capital_risco_brl": round(capital_brl * peso_risco, 2),
            "capital_cdi_brl": round(capital_brl * (1.0 - peso_risco), 2),
            "muralha_stop_brl": round(stop, 4 if sym == "USDTBRL" else 2),
            "muralha_alvo2r_brl": round(alvo2r, 4 if sym == "USDTBRL" else 2),
            "status_4_gates": gate_status,
        })

    return {
        "rotulo": "SIM / BRIEFING MATINAL — SEM ENVIO DE ORDENS",
        "data_referencia": last_date,
        "capital_referencia_brl": capital_brl,
        "selic_anual_equiv_pct": round(selic_anual, 2),
        "ptax_venda_brl": round(ptax, 4),
        "ativos": ativos_resumo,
    }
