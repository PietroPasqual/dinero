"""Comparação histórica em BRL de câmbio, T-bills até o vencimento e Selic efetiva."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


def comparar_cambio(bcb: pd.DataFrame, titulos: pd.DataFrame, custo_cambio_pct: float = 0.0) -> dict:
    """Aplica o custo informado sobre o patrimônio a cada conversão de moeda."""
    if not 0 <= custo_cambio_pct < 100:
        raise ValueError("O custo por conversão deve ser de 0% a menos de 100%.")
    titulos = titulos.sort_values("issue_date")
    if titulos.empty or not bcb.index.is_unique:
        raise ValueError("Confira as emissões e as datas da série do BCB.")
    inicio = titulos.iloc[0]["issue_date"]
    fim = titulos.iloc[-1]["maturity_date"]
    if not (titulos["issue_date"] < titulos["maturity_date"]).all() or not np.array_equal(
        titulos["maturity_date"].to_numpy()[:-1], titulos["issue_date"].to_numpy()[1:]
    ):
        raise ValueError("Os vencimentos devem coincidir com as emissões seguintes.")
    if inicio not in bcb.index or fim not in bcb.index:
        raise ValueError("Falta a PTAX em uma das pontas do período.")
    precos = titulos["price_per100"].to_numpy(dtype=float)
    dias = bcb.loc[(bcb.index >= inicio) & (bcb.index < fim), "selic_pct_dia"].to_numpy(dtype=float)
    ptax = bcb.loc[[inicio, fim], "ptax_venda"].to_numpy(dtype=float)
    if (not np.isfinite(precos).all() or np.any(precos <= 0) or not np.isfinite(ptax).all()
            or np.any(ptax <= 0) or not np.isfinite(dias).all() or np.any(dias <= -100)):
        raise ValueError("Confira as taxas, os preços e as cotações do período.")

    cambio = ptax[1] / ptax[0]
    juros_usd = np.prod(100.0 / precos)
    selic = np.prod(1.0 + dias / 100.0)
    conversoes = (1.0 - custo_cambio_pct / 100.0) ** 2
    return {
        "inicio": inicio, "fim": fim, "custo_por_conversao_pct": custo_cambio_pct,
        "ptax_inicial": float(ptax[0]), "ptax_final": float(ptax[1]),
        "dolar_em_brl_pct": 100 * (cambio * conversoes - 1),
        "titulos_em_usd_pct": 100 * (juros_usd - 1),
        "titulos_em_brl_pct": 100 * (cambio * juros_usd * conversoes - 1),
        "selic_acumulada_pct": 100 * (selic - 1),
        "ptax_para_empatar_selic": float(ptax[0] * selic / (juros_usd * conversoes)),
    }


def comparar_periodo_documentado(custo_cambio_pct: float) -> dict:
    pasta = Path(__file__).resolve().parent.parent / "validacao"
    bcb = pd.read_csv(pasta / "BCB-20261127.csv", index_col="data")
    titulos = pd.read_csv(pasta / "Treasury-13w-20261127.csv")
    return comparar_cambio(bcb, titulos, custo_cambio_pct)
