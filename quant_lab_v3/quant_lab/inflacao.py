"""Inflação oficial do Brasil: número-índice do IPCA, publicado pelo IBGE (tabela 1737, variável 2266)."""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path

from .expectativas import tentar

ARQUIVO = Path(__file__).resolve().parent.parent / "validacao" / "ipca.json"
_API = "https://servicodados.ibge.gov.br/api/v3/agregados/1737/periodos/all/variaveis/2266?localidades=N1[all]"
DESDE = "2000-07"


def _seguinte(mes: str) -> str:
    ano, m = int(mes[:4]), int(mes[5:])
    return f"{ano + m // 12}-{m % 12 + 1:02d}"


def ler_ibge(resposta: list[dict]) -> dict:
    """Índice por mês desde 2000. Recusa série com mês faltando ou salto impossível (mais de 5% em um mês)."""
    serie = resposta[0]["resultados"][0]["series"][0]["serie"]
    indice = {}
    for mes, valor in sorted(serie.items()):
        chave = f"{mes[:4]}-{mes[4:]}"
        if chave < DESDE:
            continue
        if not re.fullmatch(r"\d+(\.\d+)?", str(valor)):
            raise ValueError(f"IPCA sem número em {chave}.")
        indice[chave] = round(float(valor), 2)
    meses = list(indice)
    if not meses or meses[0] != DESDE:
        raise ValueError("O IBGE não trouxe a série do IPCA desde 2000.")
    for a, b in zip(meses, meses[1:]):
        if b != _seguinte(a) or not 0.95 < indice[b] / indice[a] < 1.05:
            raise ValueError(f"IPCA com buraco ou salto entre {a} e {b}.")
    return {"ate": meses[-1], "indice": indice}


def _baixar() -> list[dict]:
    with urllib.request.urlopen(_API, timeout=30) as resp:
        return json.loads(resp.read())


def baixar_ipca() -> dict:
    return ler_ibge(tentar(_baixar))


def mais_novo(salvo: dict, publicado: dict | None, baixado: dict | None) -> dict:
    """A série que vai mais longe. O IPCA não é revisado: se o passado mudou, a série nova é recusada."""
    atual = salvo
    for nova in (publicado, baixado):
        if nova and nova["ate"] > atual["ate"] and all(nova["indice"].get(m) == v for m, v in atual["indice"].items()):
            atual = nova
    return atual
