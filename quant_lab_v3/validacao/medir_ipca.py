"""Baixa o IPCA do IBGE, confere mês a mês com o Banco Central (série 433) e grava ipca.json (rode de quant_lab_v3/).

    python validacao/medir_ipca.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant_lab.brasil import fetch_bcb_series_sgs
from quant_lab.expectativas import tentar
from quant_lab.inflacao import ARQUIVO, DESDE, baixar_ipca

TOLERANCIA = 0.01  # o Banco Central publica a variação com duas casas


def maior_diferenca(indice: dict[str, float], bcb: dict[str, float]) -> float:
    meses = list(indice)
    return max(abs(round((indice[b] / indice[a] - 1.0) * 100.0, 2) - bcb[b]) for a, b in zip(meses, meses[1:]))


if __name__ == "__main__":
    dados = baixar_ipca()
    fim = f"28/{dados['ate'][5:]}/{dados['ate'][:4]}"
    serie = tentar(fetch_bcb_series_sgs, 433, f"01/{DESDE[5:]}/{DESDE[:4]}", fim)
    diferenca = maior_diferenca(dados["indice"], {str(d)[:7]: float(v) for d, v in zip(serie["data"], serie["valor"])})
    if diferenca > TOLERANCIA + 1e-9:
        raise SystemExit(f"IBGE e Banco Central discordam em {diferenca:.2f} ponto. Nada foi gravado.")
    ARQUIVO.write_text(json.dumps(dados, indent=0) + "\n", encoding="utf-8")
    print(f"IPCA de {DESDE} a {dados['ate']}: {len(dados['indice'])} meses. Maior diferença para o Banco Central: {diferenca:.2f} ponto.")
