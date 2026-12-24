"""Mede a maior queda em reais desde o Plano Real e grava quedas_historicas.json (rode de quant_lab_v3/).

    python validacao/medir_quedas.py

Os ETFs e o par BTC/BRL são novos demais para mostrar as grandes crises. Por isso cada um usa o índice que
acompanha, convertido para reais pela PTAX. Fechamentos diários do Yahoo Finance e do Banco Central (série 1).
"""

from __future__ import annotations

import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quant_lab.brasil import fetch_bcb_series_sgs

INICIO = "1994-07-01"
BASES = {  # ativo: (código no Yahoo, precisa converter para reais, descrição)
    "BOVA11": ("^BVSP", False, "Ibovespa"),
    "IVVB11": ("^GSPC", True, "S&P 500 em reais"),
    "GOLD11": ("GC=F", True, "ouro em reais"),
    "BTCBRL": ("BTC-USD", True, "bitcoin em reais"),
}


def fechamentos_yahoo(codigo: str) -> pd.Series:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(codigo)}"
           f"?period1=770000000&period2={int(time.time())}&interval=1d")
    pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(pedido, timeout=30) as resp:
        r = json.loads(resp.read())["chart"]["result"][0]
    datas = pd.to_datetime(r["timestamp"], unit="s").strftime("%Y-%m-%d")
    serie = pd.Series(r["indicators"]["quote"][0]["close"], index=datas, dtype=float).dropna()
    return serie[~serie.index.duplicated(keep="last")]


def maior_queda(serie: pd.Series, base: str) -> dict:
    queda = serie / serie.cummax() - 1.0
    vale = queda.idxmin()
    return {
        "pct": round(float(queda.min()) * 100.0, 1),
        "pico": serie[:vale].idxmax(),
        "vale": vale,
        "base": base,
        "dados": [serie.index[0], serie.index[-1]],
    }


def serie_bcb(codigo: int, hoje: str) -> pd.Series:
    """Série do Banco Central desde o Plano Real, sem o dia de hoje, que ainda pode mudar."""
    blocos = []
    for ano in range(1994, int(hoje[:4]) + 1, 8):  # o Banco Central limita o período de cada pedido
        de, ate = max(f"{ano}-01-01", INICIO), min(f"{ano + 7}-12-31", hoje)
        periodo = [pd.Timestamp(d).strftime("%d/%m/%Y") for d in (de, ate)]
        for tentativa in range(5):
            try:
                blocos.append(fetch_bcb_series_sgs(codigo, *periodo))
                break
            except OSError:  # o Banco Central às vezes recusa um pedido isolado
                if tentativa == 4:
                    raise
                time.sleep(3)
    serie = pd.concat(blocos).drop_duplicates("data").set_index("data")["valor"].sort_index()
    return serie[serie.index < hoje]


def main() -> None:
    hoje = pd.Timestamp.now(tz="America/Sao_Paulo").strftime("%Y-%m-%d")
    ptax = serie_bcb(1, hoje)
    saida = {"USDTBRL": maior_queda(ptax, "dólar PTAX")}
    for ativo, (codigo, converter, base) in BASES.items():
        serie = fechamentos_yahoo(codigo)
        serie = serie[(serie.index >= INICIO) & (serie.index < hoje)]
        if converter:
            serie = (serie * ptax.reindex(serie.index.union(ptax.index)).ffill().reindex(serie.index)).dropna()
        saida[ativo] = maior_queda(serie, base)
    destino = Path(__file__).with_name("quedas_historicas.json")
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(destino.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
