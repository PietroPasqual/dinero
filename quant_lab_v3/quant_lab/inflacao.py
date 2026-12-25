"""Inflação oficial do Brasil: número-índice do IPCA, publicado pelo IBGE (tabela 1737, variável 2266)."""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import date
from pathlib import Path

from .brasil import fetch_bcb_series_sgs
from .expectativas import tentar

ARQUIVO = Path(__file__).resolve().parent.parent / "validacao" / "ipca.json"
_API = "https://servicodados.ibge.gov.br/api/v3/agregados/1737/periodos/all/variaveis/2266?localidades=N1[all]"
_SIDRA = "https://apisidra.ibge.gov.br/values/t/1737/n1/all/v/2266/p/all?formato=json"  # mesma tabela, outro endereço do IBGE
VARIACAO_BCB = 433  # variação mensal do IPCA, com duas casas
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
    if next(iter(indice), None) != DESDE:
        raise ValueError("O IBGE não trouxe a série do IPCA desde 2000.")
    return _conferir(indice)


def _conferir(indice: dict[str, float]) -> dict:
    meses = list(indice)
    for a, b in zip(meses, meses[1:]):
        if b != _seguinte(a) or not 0.95 < indice[b] / indice[a] < 1.05:
            raise ValueError(f"IPCA com buraco ou salto entre {a} e {b}.")
    return {"ate": meses[-1], "indice": indice}


def _baixar(url: str) -> list[dict]:
    with urllib.request.urlopen(url, timeout=30) as resp:
        return json.loads(resp.read())


def ler_sidra(linhas: list[dict]) -> dict:
    """A primeira linha do SIDRA é o cabeçalho; as outras trazem o mês em D3C e o índice em V."""
    return ler_ibge([{"resultados": [{"series": [{"serie": {x["D3C"]: x["V"] for x in linhas[1:]}}]}]}])


def _motivo(fonte: str, exc: Exception) -> str:
    return " ".join(f"{fonte}: {type(exc).__name__}: {exc}".split())  # uma linha só: o aviso do GitHub não aceita quebra


def _do_ibge() -> tuple[dict, str, list[str]]:
    """A série, o serviço que respondeu e por que o anterior falhou. A API às vezes responde 403 ao GitHub."""
    falhas = []
    for fonte, url, ler in (("API do IBGE", _API, ler_ibge), ("SIDRA, do IBGE", _SIDRA, ler_sidra)):
        try:
            return ler(tentar(_baixar, url)), fonte, falhas
        except Exception as exc:
            falhas.append(_motivo(fonte.split(",")[0], exc))
    raise OSError(" | ".join(falhas))


def baixar_ipca() -> dict:
    """Só do IBGE: `medir_ipca.py` confere esta série com o Banco Central."""
    return _do_ibge()[0]


def continuar_pelo_bcb(atual: dict, variacoes: dict[str, float]) -> dict:
    """Aplica a variação mensal do Banco Central depois do último mês do IBGE. O último mês serve de conferência."""
    indice, ate = dict(atual["indice"]), atual["ate"]
    anterior = list(indice)[-2]
    if ate not in variacoes or abs((indice[ate] / indice[anterior] - 1) * 100 - variacoes[ate]) > 0.011:
        raise ValueError(f"O Banco Central não confirma o IPCA de {ate}.")
    ultimo = ate
    for mes in sorted(m for m in variacoes if m > ate):
        indice[mes] = round(indice[ultimo] * (1 + variacoes[mes] / 100), 2)
        ultimo = mes
    return _conferir(indice)


def buscar_ipca(atual: dict) -> tuple[dict, str, list[str]]:
    """A série, de onde veio e por que as fontes anteriores falharam.

    Sem o IBGE, continua a série `atual` pela variação do Banco Central. Sem nenhuma, o erro traz todos os motivos.
    """
    try:
        return _do_ibge()
    except OSError as ibge:
        falhas = str(ibge).split(" | ")
    try:
        serie = tentar(fetch_bcb_series_sgs, VARIACAO_BCB, f"01/{atual['ate'][5:]}/{atual['ate'][:4]}", date.today().strftime("%d/%m/%Y"))
        variacoes = {str(d)[:7]: float(v) for d, v in zip(serie["data"], serie["valor"])}
        return continuar_pelo_bcb(atual, variacoes), "Banco Central", falhas
    except Exception as exc:
        raise OSError(" | ".join([*falhas, _motivo("Banco Central", exc)])) from exc


def mais_novo(salvo: dict, publicado: dict | None, baixado: dict | None) -> dict:
    """A série que vai mais longe. O IPCA não é revisado: se o passado mudou, a série nova é recusada.

    A folga de 0,001% é o arredondamento dos meses que vieram do Banco Central.
    """
    atual = salvo
    for nova in (publicado, baixado):
        if nova and nova["ate"] > atual["ate"] and all(abs(nova["indice"].get(m, 0) - v) <= v * 1e-5 for m, v in atual["indice"].items()):
            atual = nova
    return atual
