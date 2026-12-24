"""Refaz `b3_oficial.json`: preços oficiais dos ETFs nos dois últimos anos, tirados dos arquivos anuais da B3.

Uso (em quant_lab_v3/): python validacao/medir_b3_oficial.py COTAHIST_A2025.ZIP COTAHIST_A2026.ZIP
Aceita também o .TXT já extraído. Os arquivos vêm de https://bvmf.bmfbovespa.com.br/InstDados/SerHist/.
"""

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant_lab import cotahist


def main(arquivos: list[str]) -> None:
    pregoes: cotahist.Oficial = {}
    for a in arquivos:
        zipado = a.lower().endswith(".zip")
        pregoes.update(cotahist.ler_zip(Path(a)) if zipado else cotahist.ler(Path(a).read_text(encoding="latin-1")))
    fim = pd.Timestamp(max(pregoes))
    uteis = pd.bdate_range(max(fim - pd.Timedelta(days=740), pd.Timestamp(min(pregoes))), fim).strftime("%Y-%m-%d")
    saida = {d: pregoes.get(d, {}) for d in uteis}  # dia útil sem negócio = feriado
    linhas = ",\n".join(f'  "{d}": {json.dumps(v, sort_keys=True)}' for d, v in saida.items())
    cotahist.ARQUIVO.write_text(
        '{\n "fonte": "B3, arquivos anuais COTAHIST",\n "campos": ["abertura", "maxima", "minima", "fechamento", "quantidade"],\n'
        f' "dias": {{\n{linhas}\n }}\n}}\n', encoding="utf-8")
    print(f"{len(saida)} dias, {sum(bool(v) for v in saida.values())} com pregão, até {max(pregoes)}")


if __name__ == "__main__":
    main(sys.argv[1:])
