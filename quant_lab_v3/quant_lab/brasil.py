"""Motor do Paradigma Brasileiro (Dinero v4-BR): alocação multi-ideia, caixa remunerado a CDI/Selic,
tributação local (IR regressivo + isenção mensal cripto) e validação empírica multi-ativo em BRL.

Abandona a premissa estrangeira de caixa a 0% e timing binário (0/1) em ativo único, modelando como
gestão sistemática e alocação patrimonial funcionam no Brasil:
- Base de custo de oportunidade em Selic/CDI (série diária oficial do BCB)
- Carteiras combinadas (CDI/Selic + Câmbio/Dólar + Risco/BTC)
- Alocação fracionária, alvo de volatilidade, paridade de risco, rebalanceamento por bandas, CPPI e Dual Momentum com hurdle CDI
- Tributação realista brasileira e análise de sensibilidade de regimes (Selic e Câmbio)
"""

from __future__ import annotations

from contextlib import contextmanager
from os import name as os_name
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .engine import BacktestConfig, df_to_ohlc, run_backtest_from_positions
from .strategies import STRATEGIES, get_strategy


def aliquota_ir_renda_fixa(dias_corridos: int) -> float:
    """Tabela regressiva oficial de IR para Renda Fixa no Brasil (Tesouro Selic, CDB, RDB)."""
    if dias_corridos <= 180:
        return 0.225
    if dias_corridos <= 360:
        return 0.200
    if dias_corridos <= 720:
        return 0.175
    return 0.150


@dataclass(frozen=True)
class BrasilPortfolioResult:
    nome: str
    ideia: str
    descricao: str
    retorno_bruto_pct: float
    retorno_liquido_ir_pct: float
    cdi_bruto_pct: float
    cdi_liquido_ir_pct: float
    excesso_vs_cdi_bruto_pp: float
    excesso_vs_cdi_liquido_pp: float
    pct_do_cdi_bruto: float
    pct_do_cdi_liquido: float
    cagr_bruto_pct: float
    max_drawdown_pct: float
    vol_anual_pct: float
    sharpe_vs_cdi: float
    calmar: float
    peso_medio_cdi_pct: float
    peso_medio_dolar_pct: float
    peso_medio_btc_pct: float
    turnover_total_pct: float
    custos_totais_pct: float
    rebalanceamentos: int
    veredito: str

    def to_dict(self) -> dict:
        return asdict(self)


def carregar_base_brasil_congelada(pasta_validacao: Path | None = None) -> pd.DataFrame:
    """Carrega e alinha exatamente a janela de sobreposição real entre BCB (Selic/PTAX), USDT/BRL e BTC/BRL.

    Retorna DataFrame indexado por data (YYYY-MM-DD) com colunas:
    - `btc_close`, `btc_open`, `btc_high`, `btc_low`
    - `usdt_close`, `usdt_open`, `usdt_high`, `usdt_low`
    - `ptax_venda` (forward-filled apenas em fins de semana/feriados)
    - `selic_dia` (taxa simples decimal do dia útil; 0.0 em fins de semana/feriados, como na B3/Tesouro)
    """
    pasta = pasta_validacao or (Path(__file__).resolve().parent.parent / "validacao")
    bcb = pd.read_csv(pasta / "BCB-20261127.csv")
    btc = pd.read_csv(pasta / "BTCBRL-1d-20261129.csv")
    usdt = pd.read_csv(pasta / "USDTBRL-1d-20261129.csv")

    btc["data"] = btc["timestamp"].str.slice(0, 10)
    usdt["data"] = usdt["timestamp"].str.slice(0, 10)

    inicio = str(bcb["data"].iloc[0])
    fim = str(bcb["data"].iloc[-1])

    df = (
        btc[["data", "open", "high", "low", "close"]]
        .rename(columns={"open": "btc_open", "high": "btc_high", "low": "btc_low", "close": "btc_close"})
        .merge(
            usdt[["data", "open", "high", "low", "close"]].rename(
                columns={"open": "usdt_open", "high": "usdt_high", "low": "usdt_low", "close": "usdt_close"}
            ),
            on="data",
            how="inner",
        )
        .merge(bcb[["data", "ptax_venda", "selic_pct_dia"]], on="data", how="left")
    )
    df = df[(df["data"] >= inicio) & (df["data"] <= fim)].sort_values("data").reset_index(drop=True)
    df["ptax_venda"] = df["ptax_venda"].ffill().bfill()
    df["selic_dia"] = df["selic_pct_dia"].fillna(0.0).astype(float) / 100.0
    return df


def _simular_carteira_tripla(
    df: pd.DataFrame,
    nome: str,
    ideia: str,
    descricao: str,
    weights_fn,
    fee_slippage_risco: float = 0.0015,
    fee_dolar: float = 0.0015,
    isencao_cripto_35k: bool = True,
    ir_ganho_capital_pct: float = 15.0,
) -> BrasilPortfolioResult:
    """Simula determinísticamente uma carteira brasileira de 3 classes (CDI, Dólar/USDT, BTC/BRL) sem look-ahead.

    `weights_fn(df)` retorna array (N, 3) com pesos-alvo [w_cdi, w_usd, w_btc] definidos no fechamento
    do dia `t` e aplicados ao retorno do dia `t -> t+1`.
    """
    n = len(df)
    if n < 30:
        raise ValueError("Série curta demais para simulação multi-ativo brasileira.")

    target_w = np.asarray(weights_fn(df), dtype=float)
    if target_w.shape != (n, 3):
        raise ValueError(f"weights_fn deve retornar shape ({n}, 3); retornou {target_w.shape}.")

    # Normaliza e valida long-only sem alavancagem (soma = 1)
    target_w = np.clip(target_w, 0.0, 1.0)
    row_sums = np.sum(target_w, axis=1, keepdims=True)
    target_w = np.where(row_sums > 1e-12, target_w / np.maximum(row_sums, 1e-12), np.array([1.0, 0.0, 0.0]))

    r_cdi = df["selic_dia"].to_numpy(dtype=float)[1:]
    btc = df["btc_close"].to_numpy(dtype=float)
    usdt = df["usdt_close"].to_numpy(dtype=float)
    r_btc = btc[1:] / btc[:-1] - 1.0
    r_usd = usdt[1:] / usdt[:-1] - 1.0

    # Pesos ativos no intervalo t -> t+1 são os definidos no fechamento t (zero look-ahead)
    w_act = target_w[:-1]
    prev_w = np.vstack([np.array([[1.0, 0.0, 0.0]]), w_act[:-1]])

    delta_usd = np.abs(w_act[:, 1] - prev_w[:, 1])
    delta_btc = np.abs(w_act[:, 2] - prev_w[:, 2])
    turnover_bar = 0.5 * np.sum(np.abs(w_act - prev_w), axis=1)
    rebal_count = int(np.sum(turnover_bar > 1e-4))
    bar_costs = delta_usd * fee_dolar + delta_btc * fee_slippage_risco

    gross_ret_bar = w_act[:, 0] * r_cdi + w_act[:, 1] * r_usd + w_act[:, 2] * r_btc
    net_bar = gross_ret_bar - bar_costs

    eq = np.empty(n, dtype=float)
    eq[0] = 1.0
    eq[1:] = np.cumprod(np.maximum(1.0 + net_bar, 1e-6))

    cdi_eq = np.empty(n, dtype=float)
    cdi_eq[0] = 1.0
    cdi_eq[1:] = np.cumprod(1.0 + r_cdi)

    ret_bruto = (float(eq[-1]) - 1.0) * 100.0
    cdi_bruto = (float(cdi_eq[-1]) - 1.0) * 100.0

    # Tributação brasileira estimada ao final do horizonte (IR regressivo na RF + ganho de capital nos ativos)
    dias_corridos = int((pd.to_datetime(df["data"].iloc[-1]) - pd.to_datetime(df["data"].iloc[0])).days)
    aliq_rf = aliquota_ir_renda_fixa(dias_corridos)
    cdi_liq = cdi_bruto * (1.0 - aliq_rf)

    # Decompõe ganho composto entre parcela RF (tabela regressiva) e parcela risco (isenção 35k ou alíquota GC)
    rf_comp = (float(np.prod(1.0 + w_act[:, 0] * r_cdi)) - 1.0) * 100.0
    risco_comp = ret_bruto - rf_comp
    imposto_rf_pp = max(0.0, rf_comp) * aliq_rf
    aliq_risco = 0.0 if isencao_cripto_35k else (ir_ganho_capital_pct / 100.0)
    imposto_risco_pp = max(0.0, risco_comp) * aliq_risco
    ret_liquido = max(-99.9, ret_bruto - imposto_rf_pp - imposto_risco_pp)

    run_max = np.maximum.accumulate(eq)
    max_dd = float(np.min((eq - run_max) / run_max)) * 100.0

    years = max(dias_corridos / 365.25, 1e-6)
    cagr = ((float(eq[-1]) ** (1.0 / years)) - 1.0) * 100.0
    vol_anual = float(np.std(net_bar, ddof=1) * np.sqrt(365.0) * 100.0) if len(net_bar) > 1 else 0.0

    excess_bar = net_bar - r_cdi
    ex_std = float(np.std(excess_bar, ddof=1)) if len(excess_bar) > 1 else 0.0
    sharpe_cdi = float(np.mean(excess_bar) / ex_std * np.sqrt(365.0)) if ex_std > 1e-12 else 0.0
    calmar = cagr / abs(max_dd) if abs(max_dd) > 1e-6 else 0.0

    exc_bruto = ret_bruto - cdi_bruto
    exc_liq = ret_liquido - cdi_liq
    pct_cdi_b = (ret_bruto / cdi_bruto * 100.0) if abs(cdi_bruto) > 1e-9 else 0.0
    pct_cdi_l = (ret_liquido / cdi_liq * 100.0) if abs(cdi_liq) > 1e-9 else 0.0

    if nome == "selic_100_br":
        veredito = "REFERÊNCIA BASE BR (piso de liquidez diária sem risco de mercado)."
    elif exc_liq > 0.5 and abs(max_dd) <= 10.0:
        veredito = "DESTAQUE BR: superou o CDI líquido com drawdown controlado."
    elif exc_liq > 0.0:
        veredito = "BATEU O CDI LÍQUIDO (avalie se o drawdown compensa o excesso)."
    elif ret_liquido > 0.0 and abs(max_dd) <= 8.0 and pct_cdi_l >= 80.0:
        veredito = "DEFENSIVA / DIVERSIFICADORA: entregou >80% do CDI com proteção cambial/risco e baixa queda."
    elif ret_liquido > 0.0:
        veredito = "POSITIVA EM BRL, MAS ABAIXO DO CDI (custo de oportunidade alto na Selic atual)."
    else:
        veredito = "REPROVADA NO PARADIGMA BR (perdeu capital nominal e perdeu muito para o CDI)."

    return BrasilPortfolioResult(
        nome=nome,
        ideia=ideia,
        descricao=descricao,
        retorno_bruto_pct=round(ret_bruto, 2),
        retorno_liquido_ir_pct=round(ret_liquido, 2),
        cdi_bruto_pct=round(cdi_bruto, 2),
        cdi_liquido_ir_pct=round(cdi_liq, 2),
        excesso_vs_cdi_bruto_pp=round(exc_bruto, 2),
        excesso_vs_cdi_liquido_pp=round(exc_liq, 2),
        pct_do_cdi_bruto=round(pct_cdi_b, 1),
        pct_do_cdi_liquido=round(pct_cdi_l, 1),
        cagr_bruto_pct=round(cagr, 2),
        max_drawdown_pct=round(max_dd, 2),
        vol_anual_pct=round(vol_anual, 2),
        sharpe_vs_cdi=round(sharpe_cdi, 3),
        calmar=round(calmar, 3),
        peso_medio_cdi_pct=round(float(np.mean(w_act[:, 0])) * 100.0, 1),
        peso_medio_dolar_pct=round(float(np.mean(w_act[:, 1])) * 100.0, 1),
        peso_medio_btc_pct=round(float(np.mean(w_act[:, 2])) * 100.0, 1),
        turnover_total_pct=round(float(np.sum(turnover_bar)) * 100.0, 1),
        custos_totais_pct=round(float(np.sum(bar_costs)) * 100.0, 2),
        rebalanceamentos=rebal_count,
        veredito=veredito,
    )


# ── 6 Arquétipos de Carteira Brasileira (Multi-Ativo: CDI + Dólar + BTC) ──────


def _weights_selic_100(df: pd.DataFrame) -> np.ndarray:
    w = np.zeros((len(df), 3), dtype=float)
    w[:, 0] = 1.0
    return w


def _weights_carteira_permanente_bandas(
    df: pd.DataFrame, target: tuple[float, float, float] = (0.70, 0.20, 0.10), band: float = 0.05
) -> np.ndarray:
    """Alocação Estrutural BR (70% CDI / 20% Dólar / 10% BTC) com rebalanceamento apenas por banda (±5 p.p.)."""
    n = len(df)
    w = np.zeros((n, 3), dtype=float)
    btc = df["btc_close"].to_numpy(dtype=float)
    usd = df["usdt_close"].to_numpy(dtype=float)
    selic = df["selic_dia"].to_numpy(dtype=float)

    cur = np.array(target, dtype=float)
    w[0] = cur
    for i in range(1, n):
        r = np.array([selic[i], usd[i] / usd[i - 1] - 1.0, btc[i] / btc[i - 1] - 1.0])
        grown = cur * (1.0 + r)
        drifted = grown / max(float(np.sum(grown)), 1e-12)
        if np.max(np.abs(drifted - np.array(target))) >= band:
            cur = np.array(target, dtype=float)
        else:
            cur = drifted
        w[i] = cur
    return w


def _weights_paridade_risco_br(df: pd.DataFrame, min_cdi: float = 0.65, rebal_days: int = 30) -> np.ndarray:
    """Paridade de Risco Inversa à Volatilidade BR: reserva piso mínimo em CDI e divide o orçamento
    de risco entre Dólar e BTC inversamente à volatilidade realizada de 30 dias (rebalanceio mensal).
    """
    n = len(df)
    w = np.zeros((n, 3), dtype=float)
    btc = df["btc_close"].to_numpy(dtype=float)
    usd = df["usdt_close"].to_numpy(dtype=float)
    r_btc = np.zeros(n)
    r_usd = np.zeros(n)
    r_btc[1:] = np.log(btc[1:] / btc[:-1])
    r_usd[1:] = np.log(usd[1:] / usd[:-1])

    cur = np.array([1.0, 0.0, 0.0])
    risk_budget = 1.0 - min_cdi
    for i in range(n):
        if i >= 30 and (i == 30 or i % rebal_days == 0):
            vol_u = max(float(np.std(r_usd[i - 30 : i], ddof=1)), 1e-4)
            vol_b = max(float(np.std(r_btc[i - 30 : i], ddof=1)), 1e-4)
            inv_u = 1.0 / vol_u
            inv_b = 1.0 / vol_b
            tot = inv_u + inv_b
            cur = np.array([min_cdi, risk_budget * (inv_u / tot), risk_budget * (inv_b / tot)])
        w[i] = cur
    return w


def _weights_dual_momentum_macro_br(
    df: pd.DataFrame, lookback: int = 90, risk_sleeve: float = 0.35, hurdle: float = 0.01, rebal_days: int = 21
) -> np.ndarray:
    """Rotação Macro Dual Momentum com Hurdle CDI: compara Dólar e BTC contra o CDI acumulado nos últimos
    `lookback` dias; só desloca `risk_sleeve` para o ativo vencedor se ele superar o CDI + hurdle.
    """
    n = len(df)
    w = np.zeros((n, 3), dtype=float)
    btc = df["btc_close"].to_numpy(dtype=float)
    usd = df["usdt_close"].to_numpy(dtype=float)
    selic = df["selic_dia"].to_numpy(dtype=float)

    cur = np.array([1.0, 0.0, 0.0])
    for i in range(n):
        if i >= lookback and (i == lookback or i % rebal_days == 0):
            cdi_lb = float(np.prod(1.0 + selic[i - lookback + 1 : i + 1]) - 1.0)
            usd_lb = float(usd[i] / usd[i - lookback] - 1.0)
            btc_lb = float(btc[i] / btc[i - lookback] - 1.0)
            best_ret = max(usd_lb, btc_lb)
            if best_ret > cdi_lb + hurdle:
                if btc_lb >= usd_lb:
                    cur = np.array([1.0 - risk_sleeve, 0.0, risk_sleeve])
                else:
                    cur = np.array([1.0 - risk_sleeve, risk_sleeve, 0.0])
            else:
                cur = np.array([1.0, 0.0, 0.0])
        w[i] = cur
    return w


def _weights_core_cdi_hedge_voltarget_br(df: pd.DataFrame) -> np.ndarray:
    """Core CDI (base) + Hedge Cambial Dinâmico (até 15% USDT acima da SMA 60) + Satélite BTC Vol-Target (até 15%)."""
    n = len(df)
    w = np.zeros((n, 3), dtype=float)
    btc = df["btc_close"].to_numpy(dtype=float)
    usd = df["usdt_close"].to_numpy(dtype=float)

    sma_usd = pd.Series(usd).rolling(60).mean().to_numpy()
    sma_btc = pd.Series(btc).rolling(90).mean().to_numpy()
    r_btc = np.zeros(n)
    r_btc[1:] = np.log(btc[1:] / btc[:-1])

    cur = np.array([1.0, 0.0, 0.0])
    for i in range(n):
        if i >= 90:
            w_usd = 0.15 if usd[i] > sma_usd[i] else 0.05  # mantém 5% piso cambial, sobe p/ 15% em alta do dólar
            vol_b = float(np.std(r_btc[i - 20 : i], ddof=1) * np.sqrt(365.0))
            if btc[i] > sma_btc[i] and vol_b > 1e-4:
                w_btc = min(0.15, 0.08 / max(vol_b, 0.10))
            else:
                w_btc = 0.0
            desired = np.array([1.0 - w_usd - w_btc, w_usd, w_btc])
            # Deadband de 3 p.p. para cortar giro
            if np.max(np.abs(desired - cur)) >= 0.03:
                cur = desired
        w[i] = cur
    return w


def _weights_cppi_multi_br(df: pd.DataFrame, floor_pct: float = 0.95, mult: float = 2.0) -> np.ndarray:
    """CPPI Multi-Ativo sobre Piso Selic (95%): protege 95% do pico patrimonial na Selic e aloca o
    colchão excedente (multiplicado por 2x, limitado a 35%) dividido entre Dólar e BTC quando em tendência.
    """
    n = len(df)
    w = np.zeros((n, 3), dtype=float)
    btc = df["btc_close"].to_numpy(dtype=float)
    usd = df["usdt_close"].to_numpy(dtype=float)
    selic = df["selic_dia"].to_numpy(dtype=float)
    sma_btc = pd.Series(btc).rolling(60).mean().to_numpy()
    sma_usd = pd.Series(usd).rolling(60).mean().to_numpy()

    eq = 1.0
    peak = 1.0
    cur = np.array([1.0, 0.0, 0.0])
    for i in range(n):
        if i > 0:
            r = np.array([selic[i], usd[i] / usd[i - 1] - 1.0, btc[i] / btc[i - 1] - 1.0])
            eq *= max(1.0 + float(np.dot(cur, r)), 1e-6)
            peak = max(peak, eq)
        if i >= 60:
            cushion = max(0.0, (eq - peak * floor_pct) / max(eq, 1e-12))
            risk_total = min(0.35, mult * cushion)
            usd_on = usd[i] > sma_usd[i]
            btc_on = btc[i] > sma_btc[i]
            if usd_on and btc_on:
                desired = np.array([1.0 - risk_total, risk_total * 0.60, risk_total * 0.40])
            elif usd_on:
                desired = np.array([1.0 - risk_total, risk_total, 0.0])
            elif btc_on:
                desired = np.array([1.0 - risk_total, 0.0, risk_total])
            else:
                desired = np.array([1.0, 0.0, 0.0])
            if np.max(np.abs(desired - cur)) >= 0.03:
                cur = desired
        w[i] = cur
    return w


BRASIL_PORTFOLIOS = [
    (
        "selic_100_br",
        "Referência Renda Fixa BR",
        "100% Tesouro Selic / CDI diário (custo de oportunidade real do investidor brasileiro).",
        _weights_selic_100,
    ),
    (
        "carteira_permanente_br",
        "Alocação Estrutural por Bandas",
        "70% CDI / 20% Dólar (USDT) / 10% BTC com rebalanceamento somente quando o desvio supera ±5 p.p.",
        _weights_carteira_permanente_bandas,
    ),
    (
        "paridade_risco_br",
        "Paridade de Risco (Inverse-Vol BR)",
        "Piso de 65% em CDI + 35% dividido entre Dólar e BTC inversamente à volatilidade realizada (rebalanceio mensal).",
        _weights_paridade_risco_br,
    ),
    (
        "dual_momentum_macro_br",
        "Rotação Macro Dual Momentum (Hurdle CDI)",
        "Compara Dólar e BTC contra o CDI acumulado em 90d; só sai do CDI (até 35%) se o vencedor bater o CDI + 1%.",
        _weights_dual_momentum_macro_br,
    ),
    (
        "core_cdi_hedge_voltarget_br",
        "Core CDI + Hedge Cambial + Vol-Target",
        "Núcleo em CDI + 5% a 15% de hedge cambial dinâmico em Dólar + até 15% de satélite BTC por alvo de volatilidade.",
        _weights_core_cdi_hedge_voltarget_br,
    ),
    (
        "cppi_multi_br",
        "CPPI Multi-Ativo (Piso 95% Selic)",
        "Seguro de portfólio sobre piso de 95% do pico na Selic; só aloca o colchão excedente em ativos em tendência.",
        _weights_cppi_multi_br,
    ),
]


def validar_estrategias_brasil(
    pasta_validacao: Path | None = None,
    custo_risco_pct: float = 0.15,
    isencao_cripto_35k: bool = True,
) -> dict:
    """Executa a validação completa do Paradigma Brasileiro nos dados reais congelados (2024-12-05 a 2026-11-27).

    Compara lado a lado:
    1. As 6 carteiras multi-ativo brasileiras (CDI + Dólar + BTC)
    2. As 5 novas estratégias individuais brasileiras com caixa remunerado a Selic/CDI em BTC/BRL e USDT/BRL
    3. As 4 famílias clássicas estrangeiras (com caixa a 0% vs. com caixa Selic) para provar o impacto da mudança
    4. Teste de sensibilidade de regime (Selic em 9% a.a. vs. Selic real ~14,2% a.a.)
    """
    df = carregar_base_brasil_congelada(pasta_validacao)
    fee_rate = custo_risco_pct / 100.0
    inicio = str(df["data"].iloc[0])
    fim = str(df["data"].iloc[-1])
    dias = int((pd.to_datetime(fim) - pd.to_datetime(inicio)).days)
    aliq_rf = aliquota_ir_renda_fixa(dias)

    # 1. Carteiras multi-ativo brasileiras
    carteiras = [
        _simular_carteira_tripla(
            df,
            nome=nome,
            ideia=ideia,
            descricao=desc,
            weights_fn=fn,
            fee_slippage_risco=fee_rate,
            fee_dolar=fee_rate,
            isencao_cripto_35k=isencao_cripto_35k,
        ).to_dict()
        for nome, ideia, desc, fn in BRASIL_PORTFOLIOS
    ]

    # 2. Estratégias individuais sobre BTC/BRL e USDT/BRL (Paradigma BR vs. Paradigma Antigo)
    selic_series = df["selic_dia"].to_numpy(dtype=float)
    ohlc_btc = {
        "open": df["btc_open"].to_numpy(dtype=float),
        "high": df["btc_high"].to_numpy(dtype=float),
        "low": df["btc_low"].to_numpy(dtype=float),
        "close": df["btc_close"].to_numpy(dtype=float),
    }
    ohlc_usdt = {
        "open": df["usdt_open"].to_numpy(dtype=float),
        "high": df["usdt_high"].to_numpy(dtype=float),
        "low": df["usdt_low"].to_numpy(dtype=float),
        "close": df["usdt_close"].to_numpy(dtype=float),
    }

    estrategias_br = [
        "vol_target_cdi_br",
        "dual_momentum_cdi_br",
        "core_satelite_br",
        "cppi_piso_cdi_br",
        "reversao_cdi_br",
    ]
    estrategias_antigas = [
        "momentum_banda_spot",
        "media_longa_spot",
        "donchian_long_only_spot",
        "rsi_pullback_uptrend_spot",
    ]

    cfg_antigo = BacktestConfig.for_market("spot_brl", interval="1d", initial_capital=10000.0)
    cfg_br = BacktestConfig.for_market("brasil_cdi", interval="1d", initial_capital=10000.0)

    individuais: list[dict] = []
    for ativo_label, ohlc in (("BTCBRL", ohlc_btc), ("USDTBRL", ohlc_usdt)):
        for sname in estrategias_br + estrategias_antigas:
            spec = get_strategy(sname, market="brasil_cdi")
            pos = spec.signal_fn(ohlc, **spec.default_params)
            m_antigo = run_backtest_from_positions(ohlc["close"], pos, cfg_antigo, high=ohlc["high"], low=ohlc["low"])
            m_br = run_backtest_from_positions(
                ohlc["close"],
                pos,
                cfg_br,
                high=ohlc["high"],
                low=ohlc["low"],
                cash_rate_per_bar=selic_series,
            )
            individuais.append(
                {
                    "ativo": ativo_label,
                    "estrategia": sname,
                    "familia": spec.family,
                    "paradigma": spec.paradigm,
                    "retorno_caixa_zero_pct": m_antigo.total_return_pct,
                    "retorno_com_cdi_pct": m_br.total_return_pct,
                    "cdi_periodo_pct": m_br.cdi_benchmark_return_pct,
                    "excesso_vs_cdi_pp": m_br.excess_return_vs_cdi_pct,
                    "pct_do_cdi": m_br.pct_of_cdi,
                    "buy_and_hold_pct": m_br.buy_and_hold_return_pct,
                    "max_drawdown_com_cdi_pct": m_br.max_drawdown_pct,
                    "sharpe_vs_cdi": m_br.sharpe_vs_cdi,
                    "exposicao_media_risco_pct": m_br.exposure_pct,
                    "trades_fechados": m_br.closed_trades,
                    "taxas_pct": m_br.total_fees_pct,
                }
            )

    # 3. Sensibilidade de regime: e se a Selic fosse 9% a.a. em vez de ~14,2% a.a.?
    df_selic_9 = df.copy()
    fator_escala = 9.0 / 14.21
    df_selic_9["selic_dia"] = df_selic_9["selic_dia"] * fator_escala
    sensibilidade_selic_9 = [
        _simular_carteira_tripla(
            df_selic_9,
            nome=nome,
            ideia=ideia,
            descricao=desc,
            weights_fn=fn,
            fee_slippage_risco=fee_rate,
            fee_dolar=fee_rate,
            isencao_cripto_35k=isencao_cripto_35k,
        ).to_dict()
        for nome, ideia, desc, fn in BRASIL_PORTFOLIOS
    ]

    return {
        "periodo": {"inicio": inicio, "fim": fim, "dias_corridos": dias, "barras": len(df)},
        "premissas": {
            "custo_por_operacao_pct": custo_risco_pct,
            "aliquota_ir_renda_fixa_pct": round(aliq_rf * 100.0, 1),
            "isencao_cripto_35k_nacional": isencao_cripto_35k,
            "fonte_selic_ptax": "validacao/BCB-20261127.csv (Séries 1 e 11 do BCB)",
            "fonte_spot_brl": "validacao/BTCBRL-1d-20261129.csv e validacao/USDTBRL-1d-20261129.csv",
        },
        "referencias_mercado": {
            "selic_bruta_pct": carteiras[0]["cdi_bruto_pct"],
            "selic_liquida_ir_pct": carteiras[0]["cdi_liquido_ir_pct"],
            "usdt_brl_bh_pct": round((float(df["usdt_close"].iloc[-1]) / float(df["usdt_close"].iloc[0]) - 1.0) * 100.0, 2),
            "btc_brl_bh_pct": round((float(df["btc_close"].iloc[-1]) / float(df["btc_close"].iloc[0]) - 1.0) * 100.0, 2),
        },
        "carteiras_multi_ativo": carteiras,
        "estrategias_individuais": individuais,
        "sensibilidade_selic_9aa": sensibilidade_selic_9,
    }


def fetch_bcb_series_sgs(codigo_serie: int, data_inicial_ddmmyyyy: str, data_final_ddmmyyyy: str) -> pd.DataFrame:
    """Baixa série diária oficial do Banco Central (SGS JSON público, sem chave)."""
    import json
    import urllib.request

    url = (
        f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{int(codigo_serie)}/dados"
        f"?formato=json&dataInicial={data_inicial_ddmmyyyy}&dataFinal={data_final_ddmmyyyy}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        rows = json.loads(resp.read().decode("utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"Série BCB {codigo_serie} retornou vazia.")
    out = pd.DataFrame(rows)
    out["data"] = pd.to_datetime(out["data"], format="%d/%m/%Y").dt.strftime("%Y-%m-%d")
    out["valor"] = pd.to_numeric(out["valor"], errors="coerce")
    return out.dropna(subset=["data", "valor"]).drop_duplicates("data", keep="last").sort_values("data").reset_index(drop=True)


@contextmanager
def _travar_publicacao_live(live_dir: Path):
    with (live_dir / ".publicacao.lock").open("a+b") as lock:
        if os_name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield



def sincronizar_dados_diarios_br(days: int = 730, pasta_live: Path | None = None) -> dict[str, str]:
    """Recebe e valida o conjunto antes de substituir a base diária."""
    from datetime import datetime, timedelta, timezone
    from tempfile import TemporaryDirectory
    from .b3 import sincronizar_etfs_b3
    from .data_loader import fetch_binance_klines

    live_dir = pasta_live or (Path(__file__).resolve().parent.parent / "validacao" / "live")
    live_dir.mkdir(parents=True, exist_ok=True)
    status: dict[str, str] = {}
    try:
        now = datetime.now(timezone.utc)
        yesterday = pd.Timestamp(now).normalize() - pd.Timedelta(days=1)
        frames = {}
        for symbol in ("BTCBRL", "USDTBRL"):
            data = fetch_binance_klines(symbol=symbol, interval="1d", days=days, market="spot", cache_dir=None)
            stamps = pd.to_datetime(data["timestamp"], utc=True)
            prices = data[["open", "high", "low", "close"]].apply(pd.to_numeric)
            if (len(data) < max(60, days - 10) or stamps.iloc[-1] != yesterday
                    or not stamps.is_monotonic_increasing or stamps.duplicated().any()
                    or not np.isfinite(prices).all().all() or (prices <= 0).any().any()
                    or (prices["low"] > prices[["open", "close"]].min(axis=1)).any()
                    or (prices["high"] < prices[["open", "close"]].max(axis=1)).any()
                    or not stamps.diff().iloc[1:].eq(pd.Timedelta(days=1)).all()):
                raise ValueError(f"{symbol}: candles incompletos ou inválidos.")
            frames[symbol] = data
            status[symbol] = f"OK ({len(data)} candles até {stamps.iloc[-1]:%d/%m/%Y})"

        initial = now - timedelta(days=int(days) + 15)
        ptax = fetch_bcb_series_sgs(1, initial.strftime("%d/%m/%Y"), now.strftime("%d/%m/%Y")).rename(columns={"valor": "ptax_venda"})
        selic = fetch_bcb_series_sgs(11, initial.strftime("%d/%m/%Y"), now.strftime("%d/%m/%Y")).rename(columns={"valor": "selic_pct_dia"})
        for label, series in (("PTAX", ptax), ("Selic", selic)):
            dates = pd.to_datetime(series["data"])
            if (len(series) < days * 0.55 or dates.duplicated().any()
                    or not dates.is_monotonic_increasing
                    or dates.diff().iloc[1:].max() > pd.Timedelta(days=7)
                    or not np.isfinite(series.iloc[:, 1]).all()):
                raise ValueError(f"BCB: série {label} incompleta ou inválida.")
        last_common = min(ptax["data"].iloc[-1], selic["data"].iloc[-1])
        if pd.Timestamp(last_common) < pd.Timestamp(now.date()) - pd.Timedelta(days=7):
            raise ValueError(f"BCB sem publicação recente (última data comum: {last_common}).")
        bcb = ptax.merge(selic, on="data", how="outer", validate="one_to_one").sort_values("data")
        bcb = bcb.loc[bcb["data"] <= last_common].copy()
        bcb["ptax_venda"] = bcb["ptax_venda"].ffill()
        bcb["selic_pct_dia"] = bcb["selic_pct_dia"].fillna(0.0)
        bcb = bcb.dropna(subset=["ptax_venda"])
        if bcb.empty or (bcb["ptax_venda"] <= 0).any() or not np.isfinite(bcb[["ptax_venda", "selic_pct_dia"]]).all().all():
            raise ValueError("BCB: taxas inválidas.")
        status["BCB_SELIC_PTAX"] = f"OK (até {last_common})"

        with TemporaryDirectory(dir=live_dir) as tmp:
            stage = Path(tmp)
            paths = [stage / "BCB-latest.csv", stage / "BTCBRL-1d-latest.csv", stage / "USDTBRL-1d-latest.csv"]
            bcb.to_csv(paths[0], index=False)
            frames["BTCBRL"].to_csv(paths[1], index=False)
            frames["USDTBRL"].to_csv(paths[2], index=False)
            aligned = _alinhar_base_brasil(*paths)
            dates = pd.to_datetime(aligned["data"])
            if len(aligned) < max(60, days - 10) or not dates.diff().iloc[1:].eq(pd.Timedelta(days=1)).all():
                raise ValueError("Janela comum incompleta ou com datas ausentes.")
            # O diretório permanece imutável após a publicação do ponteiro.
            import shutil
            from uuid import uuid4
            snapshot = live_dir / ("base-" + uuid4().hex)
            snapshot.mkdir()
            for path in paths:
                shutil.copyfile(path, snapshot / path.name)
            pointer = stage / "CURRENT"
            pointer.write_text(snapshot.name + "\n", encoding="ascii")
            with _travar_publicacao_live(live_dir):
                old = _arquivos_live_brasil(live_dir)
                if all(path.exists() for path in old):
                    previous = _alinhar_base_brasil(*old)
                    if not previous.empty and aligned["data"].iloc[-1] < previous["data"].iloc[-1]:
                        raise ValueError("A base recebida termina antes da base anterior.")
                pointer.replace(live_dir / "CURRENT")
        status["BASE_BR"] = f"OK ({len(aligned)} barras até {aligned['data'].iloc[-1]})"
    except Exception as exc:
        status["BASE_BR"] = f"ERRO ({type(exc).__name__}: {exc})"

    for symbol, message in sincronizar_etfs_b3(days=days).items():
        status[f"B3_{symbol}"] = message
    return status


def _arquivos_live_brasil(live_dir: Path) -> tuple[Path, Path, Path]:
    pointer = live_dir / "CURRENT"
    if pointer.exists():
        name = pointer.read_text(encoding="ascii").strip()
        if not name.startswith("base-") or len(name) != 37 or any(c not in "0123456789abcdef" for c in name[5:]):
            raise ValueError("Identificador da base ativa inválido.")
        live_dir = live_dir / name
    return tuple(live_dir / name for name in ("BCB-latest.csv", "BTCBRL-1d-latest.csv", "USDTBRL-1d-latest.csv"))


def _alinhar_base_brasil(bcb_path: Path, btc_path: Path, usdt_path: Path) -> pd.DataFrame:
    bcb = pd.read_csv(bcb_path)
    btc = pd.read_csv(btc_path)
    usdt = pd.read_csv(usdt_path)

    btc["data"] = btc["timestamp"].astype(str).str.slice(0, 10)
    usdt["data"] = usdt["timestamp"].astype(str).str.slice(0, 10)

    inicio = str(bcb["data"].iloc[0])
    fim = str(bcb["data"].iloc[-1])

    df = (
        btc[["data", "open", "high", "low", "close"]]
        .rename(columns={"open": "btc_open", "high": "btc_high", "low": "btc_low", "close": "btc_close"})
        .merge(
            usdt[["data", "open", "high", "low", "close"]].rename(
                columns={"open": "usdt_open", "high": "usdt_high", "low": "usdt_low", "close": "usdt_close"}
            ),
            on="data",
            how="inner",
        )
        .merge(bcb[["data", "ptax_venda", "selic_pct_dia"]], on="data", how="left")
    )
    df = df[(df["data"] >= inicio) & (df["data"] <= fim)].sort_values("data").reset_index(drop=True)
    df["ptax_venda"] = df["ptax_venda"].ffill().bfill()
    df["selic_dia"] = df["selic_pct_dia"].fillna(0.0).astype(float) / 100.0
    return df


def carregar_base_brasil_melhor(
    prefer_live: bool = True,
    pasta_validacao: Path | None = None,
) -> tuple[pd.DataFrame, str]:
    """Carrega validacao/live/ quando disponível (dados diários atualizados); senão usa a base congelada."""
    pasta = pasta_validacao or (Path(__file__).resolve().parent.parent / "validacao")
    live = pasta / "live"
    live_files = _arquivos_live_brasil(live)
    if prefer_live and all(p.exists() for p in live_files):
        try:
            df_live = _alinhar_base_brasil(*live_files)
            if len(df_live) >= 60:
                return df_live, "live"
        except Exception:
            pass
    return carregar_base_brasil_congelada(pasta), "congelada"
