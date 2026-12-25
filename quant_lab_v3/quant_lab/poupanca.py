"""TR (Taxa Referencial) do Banco Central, que se soma ao juro da poupança."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from .brasil import fetch_bcb_series_sgs
from .expectativas import tentar
from .inflacao import _seguinte

ARQUIVO = Path(__file__).resolve().parent.parent / "validacao" / "tr.json"
TR_MENSAL = 7811  # TR do primeiro dia de cada mês, em % ao mês


def resumir_tr(por_mes: dict[str, float]) -> dict:
    """Último mês e média de 12. A TR cai nos meses curtos, então um mês sozinho não serve para projetar anos."""
    meses = sorted(por_mes)[-12:]
    if len(meses) < 12 or any(b != _seguinte(a) for a, b in zip(meses, meses[1:])):
        raise ValueError("A TR veio sem os 12 últimos meses.")
    if not all(0 <= por_mes[m] < 1 for m in meses):
        raise ValueError("TR fora do possível (de 0% a 1% ao mês).")
    return {"mes": meses[-1], "valor": por_mes[meses[-1]], "media12": round(sum(por_mes[m] for m in meses) / 12, 4)}


def baixar_tr(hoje: date) -> dict:
    serie = tentar(fetch_bcb_series_sgs, TR_MENSAL, f"01/{hoje.month:02d}/{hoje.year - 1}", hoje.strftime("%d/%m/%Y"))
    return resumir_tr({str(d)[:7]: float(v) for d, v in zip(serie["data"], serie["valor"])})


def mais_nova(salva: dict, publicada: dict | None, baixada: dict | None) -> dict:
    return max((x for x in (baixada, publicada, salva) if x), key=lambda x: x["mes"])
