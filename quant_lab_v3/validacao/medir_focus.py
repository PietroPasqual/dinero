"""Mede quanto a previsão de juros do Focus costuma errar e grava focus.json (rode de quant_lab_v3/).

    python validacao/medir_focus.py

Compara a última mediana de cada ano para a Selic do fim dos anos seguintes com a meta que valeu de fato.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant_lab.expectativas import ARQUIVO, baixar_focus, expectativa, selic_meta

PRIMEIRO_ANO = 2002


def erros(previsto: dict[int, dict[str, float]], real: dict[int, float]) -> dict[str, dict]:
    """Diferença média, em pontos percentuais, por anos de antecedência."""
    saida = {}
    for h in (1, 2, 3):
        d = [abs(p[str(a + h)] - real[a + h]) for a, p in previsto.items() if str(a + h) in p and a + h in real]
        saida[str(h)] = {"medio": round(sum(d) / len(d), 1), "maior": round(max(d), 2), "n": len(d)}
    return saida


if __name__ == "__main__":
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ultimo = hoje.year if hoje.month == 12 and hoje.day > 15 else hoje.year - 1  # depois da última reunião do ano
    with ThreadPoolExecutor(4) as pool:
        previsto = dict(zip(range(PRIMEIRO_ANO, ultimo), pool.map(
            lambda a: expectativa("Selic", f"{a}-12-15", f"{a}-12-31")[1], range(PRIMEIRO_ANO, ultimo))))
        real = dict(zip(range(PRIMEIRO_ANO + 1, ultimo + 1), pool.map(
            lambda a: selic_meta(min(hoje, date(a, 12, 31))), range(PRIMEIRO_ANO + 1, ultimo + 1))))
    dados = {**baixar_focus(hoje), "erro": erros(previsto, real), "erroPeriodo": [PRIMEIRO_ANO, ultimo]}
    ARQUIVO.write_text(json.dumps(dados, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(dados, ensure_ascii=False, indent=1))
