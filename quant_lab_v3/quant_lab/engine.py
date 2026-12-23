"""Motor determinístico de backtest com taxas, slippage, funding rate, perfil Spot BRL, caixa remunerado a CDI/Selic e benchmarks."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .data_loader import INTERVAL_BARS_PER_YEAR, INTERVAL_HOURS


CDI_ANUAL_PADRAO_PCT = 14.10  # Selic/CDI de referência quando nenhuma taxa é informada
PREGOES_POR_ANO_B3 = 252


@dataclass(frozen=True)
class BacktestConfig:
    initial_capital: float = 1000.0
    leverage: float = 1.0
    fee_rate: float = 0.00045          # 0.045% taker padrão em perpétuos
    slippage_rate: float = 0.0002      # 0.02% slippage estimado por mudança de posição
    funding_rate_8h: float = 0.0001    # 0.01% a cada 8h (custo médio de carrego em perpétuos)
    interval: str = "4h"
    currency: str = "USDT"
    cash_yield_annual_pct: float = 0.0  # Rendimento anual do caixa ocioso (ex.: 14.10 para Selic/CDI no Brasil)
    rf_tax_rate: float = 0.0            # Alíquota efetiva de IR sobre o rendimento do caixa RF (ex.: 0.15 = 15%)
    bars_per_year: float | None = None  # None = calendário 24/7 do intervalo; a B3 só tem ~252 pregões

    def __post_init__(self) -> None:
        if self.initial_capital <= 0:
            raise ValueError("initial_capital precisa ser maior que zero.")
        if not 0 < self.leverage <= 125:
            raise ValueError("leverage precisa estar entre 0 (exclusivo) e 125.")
        if self.cash_yield_annual_pct < 0:
            raise ValueError("cash_yield_annual_pct não pode ser negativo.")
        if not 0.0 <= self.rf_tax_rate < 1.0:
            raise ValueError("rf_tax_rate deve estar entre 0 (inclusive) e 1 (exclusivo).")
        if self.bars_per_year is not None and self.bars_per_year <= 0:
            raise ValueError("bars_per_year precisa ser maior que zero.")

    @property
    def barras_por_ano(self) -> float:
        return self.bars_per_year or INTERVAL_BARS_PER_YEAR.get(self.interval, 2190)

    @classmethod
    def for_market(
        cls,
        market: str = "futures",
        leverage: float = 1.0,
        interval: str = "4h",
        funding_rate_8h: float | None = None,
        initial_capital: float = 1000.0,
        cash_yield_annual_pct: float | None = None,
        rf_tax_rate: float = 0.0,
    ) -> "BacktestConfig":
        """Retorna configuração realista por mercado:
        - brasil_cdi: Paradigma brasileiro em BRL (Spot 1x, caixa ocioso remunerado a Selic/CDI, spread BRL)
        - spot_brl: Binance Brasil Spot em Real (sem alavancagem, sem funding, spread BRL conservador)
        - spot: Spot USDT (sem alavancagem, sem funding)
        - futures: Perpétuos USDT (com funding e alavancagem configurável)
        """
        if market in ("brasil_cdi", "b3_avista", "spot_brl", "spot") and funding_rate_8h not in (None, 0.0):
            raise ValueError("Funding deve ser zero no mercado Spot.")
        if market == "brasil_cdi":
            return cls(
                initial_capital=initial_capital,
                leverage=1.0,
                fee_rate=0.001,        # 0.10% taxa Spot padrão Binance Brasil
                slippage_rate=0.0005,  # 0.05% conservador para spread/liquidez em BRL
                funding_rate_8h=0.0,
                interval=interval,
                currency="BRL",
                cash_yield_annual_pct=CDI_ANUAL_PADRAO_PCT if cash_yield_annual_pct is None else cash_yield_annual_pct,
                rf_tax_rate=rf_tax_rate,
            )
        if market == "b3_avista":
            return cls(
                initial_capital=initial_capital,
                leverage=1.0,
                fee_rate=0.0003,       # ~0.03% emolumentos + liquidação B3 (corretagem zero)
                slippage_rate=0.0005,  # 0.05% spread médio em ações/ETFs líquidos da B3
                bars_per_year=PREGOES_POR_ANO_B3,  # os candles da B3 são sempre diários
                funding_rate_8h=0.0,
                interval=interval,
                currency="BRL",
                cash_yield_annual_pct=CDI_ANUAL_PADRAO_PCT if cash_yield_annual_pct is None else cash_yield_annual_pct,
                rf_tax_rate=rf_tax_rate,
            )
        if market == "spot_brl":
            return cls(
                initial_capital=initial_capital,
                leverage=1.0,
                fee_rate=0.001,        # 0.10% taxa Spot padrão Binance (0.075% com desconto BNB)
                slippage_rate=0.0005,  # 0.05% conservador para spread/liquidez de pares em BRL
                funding_rate_8h=0.0,
                interval=interval,
                currency="BRL",
                cash_yield_annual_pct=0.0 if cash_yield_annual_pct is None else cash_yield_annual_pct,
                rf_tax_rate=rf_tax_rate,
            )
        if market == "spot":
            return cls(
                initial_capital=initial_capital,
                leverage=1.0,
                fee_rate=0.001,
                slippage_rate=0.0002,
                funding_rate_8h=0.0,
                interval=interval,
                currency="USDT",
                cash_yield_annual_pct=0.0 if cash_yield_annual_pct is None else cash_yield_annual_pct,
                rf_tax_rate=rf_tax_rate,
            )
        return cls(
            initial_capital=initial_capital,
            leverage=leverage,
            fee_rate=0.00045,
            slippage_rate=0.0002,
            funding_rate_8h=0.0001 if funding_rate_8h is None else funding_rate_8h,
            interval=interval,
            currency="USDT",
            cash_yield_annual_pct=0.0 if cash_yield_annual_pct is None else cash_yield_annual_pct,
            rf_tax_rate=rf_tax_rate,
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
    # Métricas do paradigma brasileiro (CDI / Selic como custo de oportunidade e base de caixa)
    cdi_benchmark_return_pct: float = 0.0
    excess_return_vs_cdi_pct: float = 0.0
    pct_of_cdi: float = 0.0
    sharpe_vs_cdi: float = 0.0
    cash_yield_return_pct: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


MAINTENANCE_MARGIN = 0.005      # margem de manutenção aproximada (0,5% do valor da posição)
_LIQUIDATED_LOG_RETURN = -30.0  # saldo vai a praticamente zero sem gerar -inf nas métricas


def resolve_cash_log_returns(
    n_returns: int,
    config: BacktestConfig,
    cash_rate_per_bar: np.ndarray | None = None,
) -> np.ndarray:
    """Retorna o log-retorno do caixa remunerado (CDI/Selic) em cada barra, líquido de IR de RF se configurado."""
    if cash_rate_per_bar is not None:
        arr = np.asarray(cash_rate_per_bar, dtype=float)
        if len(arr) == n_returns + 1:
            arr = arr[1:]
        if len(arr) != n_returns:
            raise ValueError(f"cash_rate_per_bar deve ter {n_returns} (ou {n_returns + 1}) elementos; recebeu {len(arr)}.")
        net_simple = arr * (1.0 - config.rf_tax_rate)
        return np.log1p(np.maximum(net_simple, -0.999999))
    if config.cash_yield_annual_pct <= 0.0:
        return np.zeros(n_returns, dtype=float)
    bars_per_year = config.barras_por_ano
    annual_net = (config.cash_yield_annual_pct / 100.0) * (1.0 - config.rf_tax_rate)
    per_bar_log = float(np.log1p(annual_net)) / float(bars_per_year)
    return np.full(n_returns, per_bar_log, dtype=float)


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
    cash_rate_per_bar: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Calcula (bar_returns, bar_fees, bar_funding) sem look-ahead bias.

    Quando `config.cash_yield_annual_pct > 0` ou `cash_rate_per_bar` é fornecido, a fração ociosa
    em caixa `(1 - |pos_active|)` (limitada a [0, 1]) rende a taxa CDI/Selic da barra.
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

    cash_log_ret = resolve_cash_log_returns(len(log_ret), config, cash_rate_per_bar)
    if np.any(cash_log_ret != 0.0):
        cash_weight = np.clip(1.0 - np.abs(pos_active), 0.0, 1.0)
        # Combinação em retorno simples para carteiras fracionárias (ativo + caixa CDI) antes de converter para log
        simple_asset = np.expm1(log_ret)
        simple_cash = np.expm1(cash_log_ret)
        gross_simple = pos_active * config.leverage * simple_asset + cash_weight * simple_cash
        bar_returns = np.log1p(np.maximum(gross_simple, -0.999999)) - bar_fees - bar_funding
    else:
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
    cash_rate_per_bar: np.ndarray | None = None,
) -> BacktestMetrics | tuple[BacktestMetrics, np.ndarray, np.ndarray]:
    """Executa backtest determinístico com benchmarks Buy & Hold e CDI/Selic e opcionalmente retorna curvas."""
    bar_returns, bar_fees, bar_funding = compute_bar_returns(
        close, positions, config, high, low, cash_rate_per_bar=cash_rate_per_bar
    )
    cash_log_ret = resolve_cash_log_returns(len(bar_returns), config, cash_rate_per_bar)
    has_cdi = bool(np.any(cash_log_ret != 0.0))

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

    # Benchmark CDI / Selic acumulado no mesmo período
    cdi_total_ret_pct = (float(np.exp(np.sum(cash_log_ret))) - 1.0) * 100.0 if has_cdi else 0.0

    final_capital = float(equity[-1])
    total_return_pct = (final_capital / config.initial_capital - 1.0) * 100.0

    bars_per_year = config.barras_por_ano
    years = max(len(bar_returns) / bars_per_year, 1e-6)
    # Em log e com teto: anualizar um período curto com ganho grande estourava o float.
    cagr_pct = (float(np.exp(min(float(cum_log[-1]) / years, 50.0))) - 1.0) * 100.0

    mean = float(np.mean(bar_returns))
    std = float(np.std(bar_returns, ddof=1)) if len(bar_returns) > 1 else 0.0
    sharpe = (mean / std) * np.sqrt(bars_per_year) if std > 1e-12 else 0.0

    excess_returns = bar_returns - cash_log_ret
    ex_mean = float(np.mean(excess_returns))
    ex_std = float(np.std(excess_returns, ddof=1)) if len(excess_returns) > 1 else 0.0
    sharpe_vs_cdi = (ex_mean / ex_std) * np.sqrt(bars_per_year) if ex_std > 1e-12 else 0.0

    downside = bar_returns[bar_returns < 0]
    down_std = float(np.std(downside, ddof=1)) if len(downside) > 1 else 0.0
    sortino = (mean / down_std) * np.sqrt(bars_per_year) if down_std > 1e-12 else 0.0

    calmar = (cagr_pct / abs(max_dd)) if abs(max_dd) > 1e-6 else 0.0

    # No paradigma com caixa CDI, o Profit Factor mede eficiência em excesso ao CDI se houver retorno de risco
    pf_series = excess_returns if has_cdi else bar_returns
    gross_profit = float(np.sum(pf_series[pf_series > 0]))
    gross_loss = float(np.abs(np.sum(pf_series[pf_series < 0])))
    if gross_loss > 1e-12:
        profit_factor = gross_profit / gross_loss
    else:
        profit_factor = 99.99 if gross_profit > 1e-12 else 0.0

    pos_active = positions[:-1].astype(float)  # astype copia: não altera o array do chamador
    liq = _liquidation_bar(
        close, pos_active, config.leverage, close if high is None else high, close if low is None else low
    )
    if liq is not None:
        pos_active[liq + 1 :] = 0.0
    exposure_pct = float(np.mean(np.abs(pos_active))) * 100.0
    cash_weight = np.clip(1.0 - np.abs(pos_active), 0.0, 1.0)
    cash_yield_return_pct = (float(np.exp(np.sum(cash_weight * cash_log_ret))) - 1.0) * 100.0 if has_cdi else 0.0

    trade_returns = _extract_trade_returns(pos_active, bar_returns, bar_fees, liq)
    closed_trades = len(trade_returns)
    win_rate = float(np.mean(trade_returns > 0)) * 100.0 if closed_trades > 0 else 0.0

    excess_vs_cdi_pct = total_return_pct - cdi_total_ret_pct if has_cdi else 0.0
    pct_of_cdi = (total_return_pct / cdi_total_ret_pct * 100.0) if (has_cdi and abs(cdi_total_ret_pct) > 1e-9) else 0.0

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
        cdi_benchmark_return_pct=round(cdi_total_ret_pct, 2),
        excess_return_vs_cdi_pct=round(excess_vs_cdi_pct, 2),
        pct_of_cdi=round(pct_of_cdi, 1),
        sharpe_vs_cdi=round(sharpe_vs_cdi, 3),
        cash_yield_return_pct=round(cash_yield_return_pct, 2),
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
    cash_rate_per_bar: np.ndarray | None = None,
) -> float:
    """Versão enxuta para loops de otimização e testes de permutação.

    Quando há caixa remunerado (CDI/Selic), avalia o Profit Factor do EXCESSO de retorno
    sobre o CDI, impedindo que ficar 100% parado no caixa burle os Gates.
    """
    has_cash_yield = config.cash_yield_annual_pct > 0.0 or cash_rate_per_bar is not None
    if (
        not has_cash_yield
        and log_ret is not None
        and config.leverage <= 1.0
        and config.funding_rate_8h == 0.0
    ):
        pos_active = positions[:-1]
        turnover = np.empty_like(pos_active, dtype=float)
        turnover[0] = abs(float(pos_active[0]))
        turnover[1:] = np.abs(pos_active[1:] - pos_active[:-1])
        cost_rate = config.fee_rate + config.slippage_rate
        bar_returns = pos_active * log_ret - turnover * cost_rate
        eval_returns = bar_returns
    else:
        bar_returns, _, _ = compute_bar_returns(
            close, positions, config, high, low, cash_rate_per_bar=cash_rate_per_bar
        )
        if has_cash_yield:
            cash_log = resolve_cash_log_returns(len(bar_returns), config, cash_rate_per_bar)
            eval_returns = bar_returns - cash_log
        else:
            eval_returns = bar_returns
    gross_profit = float(np.sum(np.maximum(eval_returns, 0.0)))
    gross_loss = float(-np.sum(np.minimum(eval_returns, 0.0)))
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


def _extract_trade_returns(
    pos_active: np.ndarray, bar_returns: np.ndarray, bar_fees: np.ndarray, liquidation_bar: int | None
) -> np.ndarray:
    """Retorno de cada operação, já com as taxas de entrada e de saída.

    Suporta tanto posições binárias (-1/0/+1) quanto alocação fracionária contínua (0..1):
    ajustes de tamanho no mesmo lado mantêm o mesmo episódio aberto até zerar ou inverter.
    """
    trades: list[float] = []
    acc = 0.0
    in_pos = 0.0
    for i, (p, r, fee) in enumerate(zip(pos_active, bar_returns, bar_fees)):
        if p == 0.0:
            if in_pos != 0.0:
                trades.append(acc + r)  # barra zerada: r é só a taxa de saída (ou caixa)
                acc = 0.0
                in_pos = 0.0
        elif in_pos == 0.0:
            in_pos = p
            acc = r
        elif (p > 0 and in_pos > 0) or (p < 0 and in_pos < 0):
            # Mesmo lado (inclusive rebalanceamento fracionário): continua o mesmo episódio
            in_pos = p
            acc += r
        else:
            # Inversão de lado: a parte da taxa que fecha a posição antiga pertence a ela.
            exit_fee = fee * min(1.0, abs(in_pos) / abs(p - in_pos))
            trades.append(acc - exit_fee)
            in_pos = p
            acc = r + exit_fee
        if i == liquidation_bar:
            trades.append(acc)
            break
    # Uma posição ainda aberta integra o patrimônio, mas não a amostra de trades fechados.
    return np.array(trades, dtype=float)
