"""Motor determinístico de backtest com taxas, slippage, funding rate, perfil Spot BRL e benchmark Buy & Hold."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .data_loader import INTERVAL_BARS_PER_YEAR, INTERVAL_HOURS


@dataclass(frozen=True)
class BacktestConfig:
    initial_capital: float = 1000.0
    leverage: float = 1.0
    fee_rate: float = 0.00045          # 0.045% taker padrão em perpétuos
    slippage_rate: float = 0.0002      # 0.02% slippage estimado por mudança de posição
    funding_rate_8h: float = 0.0001    # 0.01% a cada 8h (custo médio de carrego em perpétuos)
    interval: str = "4h"
    currency: str = "USDT"

    def __post_init__(self) -> None:
        if self.initial_capital <= 0:
            raise ValueError("initial_capital precisa ser maior que zero.")
        if not 0 < self.leverage <= 125:
            raise ValueError("leverage precisa estar entre 0 (exclusivo) e 125.")

    @classmethod
    def for_market(
        cls,
        market: str = "futures",
        leverage: float = 1.0,
        interval: str = "4h",
        funding_rate_8h: float | None = None,
        initial_capital: float = 1000.0,
    ) -> "BacktestConfig":
        """Retorna configuração realista por mercado:
        - spot_brl: Binance Brasil Spot em Real (sem alavancagem, sem funding, spread BRL conservador)
        - spot: Spot USDT (sem alavancagem, sem funding)
        - futures: Perpétuos USDT (com funding e alavancagem configurável)
        """
        if market == "spot_brl":
            return cls(
                initial_capital=initial_capital,
                leverage=1.0,
                fee_rate=0.001,        # 0.10% taxa Spot padrão Binance (0.075% com desconto BNB)
                slippage_rate=0.0005,  # 0.05% conservador para spread/liquidez de pares em BRL
                funding_rate_8h=0.0 if funding_rate_8h is None else funding_rate_8h,
                interval=interval,
                currency="BRL",
            )
        if market == "spot":
            return cls(
                initial_capital=initial_capital,
                leverage=1.0,
                fee_rate=0.001,
                slippage_rate=0.0002,
                funding_rate_8h=0.0 if funding_rate_8h is None else funding_rate_8h,
                interval=interval,
                currency="USDT",
            )
        return cls(
            initial_capital=initial_capital,
            leverage=leverage,
            fee_rate=0.00045,
            slippage_rate=0.0002,
            funding_rate_8h=0.0001 if funding_rate_8h is None else funding_rate_8h,
            interval=interval,
            currency="USDT",
        )


@dataclass(frozen=True)
class BacktestMetrics:
    currency: str
    total_return_pct: float
    buy_and_hold_return_pct: float
    cagr_pct: float
    final_capital: float
    max_drawdown_pct: float
    buy_and_hold_max_dd_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    profit_factor: float
    win_rate_pct: float
    exposure_pct: float
    closed_trades: int
    total_fees_pct: float
    total_funding_pct: float
    liquidated: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


MAINTENANCE_MARGIN = 0.005      # margem de manutenção aproximada (0,5% do valor da posição)
_LIQUIDATED_LOG_RETURN = -30.0  # saldo vai a praticamente zero sem gerar -inf nas métricas


def _liquidation_bar(
    close: np.ndarray,
    pos_active: np.ndarray,
    leverage: float,
    high: np.ndarray,
    low: np.ndarray,
) -> int | None:
    """Primeiro retorno em que o preço andou contra a entrada o bastante para liquidar a conta.

    Modelo simplificado (todo o saldo como margem). Só se aplica com alavancagem acima de 1x.
    """
    if leverage <= 1.0:
        return None
    limit = 1.0 / leverage - MAINTENANCE_MARGIN
    side, entry = 0.0, 0.0
    for i, p in enumerate(pos_active):
        if p != side:
            side, entry = float(p), float(close[i])
        if side == 0.0:
            continue
        adverse = (entry - low[i + 1]) / entry if side > 0 else (high[i + 1] - entry) / entry
        if adverse >= limit:
            return i
    return None


def compute_bar_returns(
    close: np.ndarray,
    positions: np.ndarray,
    config: BacktestConfig = BacktestConfig(),
    high: np.ndarray | None = None,
    low: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Calcula (bar_returns, bar_fees, bar_funding) sem look-ahead bias.

    Com alavancagem, passe high/low para a liquidação considerar os pavios; sem eles usa o fechamento.
    """
    if len(close) != len(positions) or len(close) < 2:
        raise ValueError("close e positions devem ter o mesmo tamanho (>= 2).")

    log_ret = np.log(close[1:] / close[:-1])
    pos_active = positions[:-1].astype(float)

    prev_pos = np.empty_like(pos_active)
    prev_pos[0] = 0.0
    prev_pos[1:] = pos_active[:-1]
    turnover = np.abs(pos_active - prev_pos)

    bar_fees = turnover * (config.fee_rate + config.slippage_rate) * config.leverage

    hours_per_bar = INTERVAL_HOURS.get(config.interval, 4.0)
    funding_per_bar = config.funding_rate_8h * (hours_per_bar / 8.0)
    bar_funding = np.abs(pos_active) * config.leverage * funding_per_bar

    bar_returns = pos_active * config.leverage * log_ret - bar_fees - bar_funding

    liq = _liquidation_bar(
        close, pos_active, config.leverage, close if high is None else high, close if low is None else low
    )
    if liq is not None:
        bar_returns[liq] = _LIQUIDATED_LOG_RETURN
        for series in (bar_returns, bar_fees, bar_funding):
            series[liq + 1 :] = 0.0
    return bar_returns, bar_fees, bar_funding


def run_backtest_from_positions(
    close: np.ndarray,
    positions: np.ndarray,
    config: BacktestConfig = BacktestConfig(),
    return_series: bool = False,
    high: np.ndarray | None = None,
    low: np.ndarray | None = None,
) -> BacktestMetrics | tuple[BacktestMetrics, np.ndarray, np.ndarray]:
    """Executa backtest determinístico com benchmark Buy & Hold e opcionalmente retorna curvas."""
    bar_returns, bar_fees, bar_funding = compute_bar_returns(close, positions, config, high, low)

    cum_log = np.cumsum(bar_returns)
    equity = config.initial_capital * np.exp(cum_log)
    equity_curve = np.concatenate(([config.initial_capital], equity))

    running_max = np.maximum.accumulate(equity_curve)
    drawdown_curve = (equity_curve - running_max) / running_max
    max_dd = float(np.min(drawdown_curve)) * 100.0

    # Benchmark Buy & Hold no mesmo período (sem alavancagem)
    bh_return_pct = (float(close[-1]) / float(close[0]) - 1.0) * 100.0
    bh_run_max = np.maximum.accumulate(close)
    bh_max_dd = float(np.min((close - bh_run_max) / bh_run_max)) * 100.0

    final_capital = float(equity[-1])
    total_return_pct = (final_capital / config.initial_capital - 1.0) * 100.0

    bars_per_year = INTERVAL_BARS_PER_YEAR.get(config.interval, 2190)
    years = max(len(bar_returns) / bars_per_year, 1e-6)
    # Em log e com teto: anualizar um período curto com ganho grande estourava o float.
    cagr_pct = (float(np.exp(min(float(cum_log[-1]) / years, 50.0))) - 1.0) * 100.0

    mean = float(np.mean(bar_returns))
    std = float(np.std(bar_returns, ddof=1)) if len(bar_returns) > 1 else 0.0
    sharpe = (mean / std) * np.sqrt(bars_per_year) if std > 1e-12 else 0.0

    downside = bar_returns[bar_returns < 0]
    down_std = float(np.std(downside, ddof=1)) if len(downside) > 1 else 0.0
    sortino = (mean / down_std) * np.sqrt(bars_per_year) if down_std > 1e-12 else 0.0

    calmar = (cagr_pct / abs(max_dd)) if abs(max_dd) > 1e-6 else 0.0

    gross_profit = float(np.sum(bar_returns[bar_returns > 0]))
    gross_loss = float(np.abs(np.sum(bar_returns[bar_returns < 0])))
    if gross_loss > 1e-12:
        profit_factor = gross_profit / gross_loss
    else:
        profit_factor = 99.99 if gross_profit > 0 else 0.0

    pos_active = positions[:-1].astype(float)  # astype copia: não altera o array do chamador
    liq = _liquidation_bar(
        close, pos_active, config.leverage, close if high is None else high, close if low is None else low
    )
    if liq is not None:
        pos_active[liq + 1 :] = 0.0
    exposure_pct = float(np.mean(pos_active != 0.0)) * 100.0

    trade_returns = _extract_trade_returns(pos_active, bar_returns, bar_fees)
    closed_trades = len(trade_returns)
    win_rate = float(np.mean(trade_returns > 0)) * 100.0 if closed_trades > 0 else 0.0

    metrics = BacktestMetrics(
        currency=config.currency,
        total_return_pct=round(total_return_pct, 2),
        buy_and_hold_return_pct=round(bh_return_pct, 2),
        cagr_pct=round(cagr_pct, 2),
        final_capital=round(final_capital, 2),
        max_drawdown_pct=round(max_dd, 2),
        buy_and_hold_max_dd_pct=round(bh_max_dd, 2),
        sharpe_ratio=round(sharpe, 3),
        sortino_ratio=round(sortino, 3),
        calmar_ratio=round(calmar, 3),
        profit_factor=round(min(profit_factor, 99.99), 3),
        win_rate_pct=round(win_rate, 2),
        exposure_pct=round(exposure_pct, 1),
        closed_trades=closed_trades,
        total_fees_pct=round(float(np.sum(bar_fees)) * 100.0, 2),
        total_funding_pct=round(float(np.sum(bar_funding)) * 100.0, 2),
        liquidated=liq is not None,
    )

    if return_series:
        return metrics, equity_curve, drawdown_curve * 100.0
    return metrics


def fast_profit_factor(
    close: np.ndarray,
    positions: np.ndarray,
    config: BacktestConfig = BacktestConfig(),
    high: np.ndarray | None = None,
    low: np.ndarray | None = None,
    log_ret: np.ndarray | None = None,
) -> float:
    """Versão enxuta para loops de otimização e testes de permutação."""
    if log_ret is not None and config.leverage <= 1.0 and config.funding_rate_8h == 0.0:
        pos_active = positions[:-1]
        turnover = np.empty_like(pos_active, dtype=float)
        turnover[0] = abs(float(pos_active[0]))
        turnover[1:] = np.abs(pos_active[1:] - pos_active[:-1])
        cost_rate = config.fee_rate + config.slippage_rate
        bar_returns = pos_active * log_ret - turnover * cost_rate
    else:
        bar_returns, _, _ = compute_bar_returns(close, positions, config, high, low)
    gross_profit = float(np.sum(np.maximum(bar_returns, 0.0)))
    gross_loss = float(-np.sum(np.minimum(bar_returns, 0.0)))
    if gross_loss <= 1e-12:
        return 0.0
    return gross_profit / gross_loss


def df_to_ohlc(df: pd.DataFrame) -> dict[str, np.ndarray]:
    """Converte DataFrame OHLCV (+ microestrutura opcional) em dicionário de arrays NumPy."""
    out: dict[str, np.ndarray] = {
        "open": df["open"].to_numpy(dtype=float),
        "high": df["high"].to_numpy(dtype=float),
        "low": df["low"].to_numpy(dtype=float),
        "close": df["close"].to_numpy(dtype=float),
    }
    for col in ("volume", "quote_volume", "trades", "taker_buy_base", "taker_buy_quote"):
        if col in df.columns:
            out[col] = df[col].to_numpy(dtype=float)
    return out


def _extract_trade_returns(pos_active: np.ndarray, bar_returns: np.ndarray, bar_fees: np.ndarray) -> np.ndarray:
    """Retorno de cada operação, já com as taxas de entrada e de saída."""
    trades: list[float] = []
    acc = 0.0
    in_pos = 0.0
    for p, r, fee in zip(pos_active, bar_returns, bar_fees):
        if p == 0.0:
            if in_pos != 0.0:
                trades.append(acc + r)  # barra zerada: r é só a taxa de saída
                acc = 0.0
                in_pos = 0.0
        elif p == in_pos:
            acc += r
        else:
            exit_fee = 0.0
            if in_pos != 0.0:
                # Inversão: a parte da taxa que fecha a posição antiga pertence a ela.
                exit_fee = fee * min(1.0, abs(in_pos) / abs(p - in_pos))
                trades.append(acc - exit_fee)
            in_pos = p
            acc = r + exit_fee
    if in_pos != 0.0:
        trades.append(acc)
    return np.array(trades, dtype=float)
