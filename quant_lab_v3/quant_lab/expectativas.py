"""Expectativas do mercado (pesquisa Focus do Banco Central): Selic e inflação esperadas para os próximos anos."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from .brasil import fetch_bcb_series_sgs

ARQUIVO = Path(__file__).resolve().parent.parent / "validacao" / "focus.json"
_API = "https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/ExpectativasMercadoAnuais?"
SELIC_META = 432


def tentar(funcao, *args):
    """O Banco Central às vezes recusa um pedido isolado."""
    for tentativa in range(3):
        try:
            return funcao(*args)
        except (OSError, ValueError):
            if tentativa == 2:
                raise
            time.sleep(2)


def _baixar(indicador: str, de: str, ate: str) -> list[dict]:
    consulta = urllib.parse.urlencode({
        "$filter": f"Indicador eq '{indicador}' and Data ge '{de}' and Data le '{ate}'",
        "$select": "Data,DataReferencia,Mediana,baseCalculo", "$format": "json", "$top": "1000",
    }, quote_via=urllib.parse.quote)
    with urllib.request.urlopen(_API + consulta, timeout=20) as resp:
        return json.loads(resp.read())["value"]


def resumir(linhas: list[dict]) -> tuple[str, dict[str, float]]:
    """Medianas do último dia da pesquisa, do ano dela em diante. Recusa a que não traz os próximos anos."""
    linhas = [x for x in linhas if x.get("baseCalculo") in (0, None)]
    if not linhas:
        raise ValueError("O Focus não trouxe expectativas para o período.")
    dia = max(x["Data"] for x in linhas)
    anos = {x["DataReferencia"]: float(x["Mediana"]) for x in linhas if x["Data"] == dia and x["DataReferencia"] >= dia[:4]}
    if not anos or max(anos) == dia[:4]:
        raise ValueError("O Focus veio sem os próximos anos.")
    return dia, dict(sorted(anos.items()))


def expectativa(indicador: str, de: str, ate: str) -> tuple[str, dict[str, float]]:
    return resumir(tentar(_baixar, indicador, de, ate))


def selic_meta(ate: date) -> float:
    br = "%d/%m/%Y"
    return float(tentar(fetch_bcb_series_sgs, SELIC_META, (ate - timedelta(days=10)).strftime(br), ate.strftime(br))["valor"].iloc[-1])


def baixar_focus(hoje: date) -> dict:
    de, ate = (hoje - timedelta(days=30)).isoformat(), hoje.isoformat()
    dia, selic = expectativa("Selic", de, ate)
    return {"data": dia, "meta": selic_meta(hoje), "selic": selic, "ipca": expectativa("IPCA", de, ate)[1]}


def mais_recente(salvo: dict, publicado: dict | None, baixado: dict | None) -> dict:
    """A pesquisa mais nova (no empate, a que acabou de ser baixada), com o histórico de erro medido em `salvo`."""
    nova = max((x for x in (baixado, publicado, salvo) if x), key=lambda x: x["data"])
    return {**salvo, **{k: nova[k] for k in ("data", "meta", "selic", "ipca")}}
