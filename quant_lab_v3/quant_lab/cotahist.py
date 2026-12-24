"""Confere os ETFs do Yahoo com o arquivo oficial de cotações da B3 (COTAHIST).

O Yahoo às vezes pula um pregão, repete o preço da véspera com volume zero ou traz mínima absurda.
Há também diferenças pequenas, que mudam entradas e saídas das estratégias. Os pregões guardados em
`validacao/b3_oficial.json` usam sempre o preço oficial; dos dias novos, só os com defeito são baixados. ETFs de renda fixa (B5P211) não estão no COTAHIST.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
import zipfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ARQUIVO = Path(__file__).resolve().parent.parent / "validacao" / "b3_oficial.json"
URL_DIA = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_D{}.ZIP"
TICKERS = ("BOVA11", "GOLD11", "IVVB11")
DISTANCIA_ABSURDA = 0.10   # abertura, máxima ou mínima a mais de 10% do fechamento pede conferência
MAX_DIAS_POR_VEZ = 40
COLUNAS = ["open", "high", "low", "close", "volume"]

Oficial = dict[str, dict[str, list[float]]]  # dia -> ticker -> [o, h, l, c, quantidade]; dia vazio = sem pregão


def ler(linhas: str | Iterable[str], tickers: Iterable[str] = TICKERS) -> Oficial:
    """Lê o formato de largura fixa da B3, só o mercado à vista (010)."""
    quero, out = set(tickers), {}
    for x in linhas.splitlines() if isinstance(linhas, str) else linhas:
        tk = x[12:24].strip()
        if x[:2] != "01" or x[24:27] != "010" or tk not in quero:
            continue
        precos = [int(x[a:a + 13]) / 100 for a in (56, 69, 82, 108)]
        out.setdefault(f"{x[2:6]}-{x[6:8]}-{x[8:10]}", {})[tk] = [*precos, int(x[152:170])]
    return out


def ler_zip(arquivo: Path | io.BytesIO, tickers: Iterable[str] = TICKERS) -> Oficial:
    with zipfile.ZipFile(arquivo) as z, z.open(z.namelist()[0]) as f:
        return ler(io.TextIOWrapper(f, encoding="latin-1"), tickers)


def _dias(df: pd.DataFrame) -> pd.Series:
    return pd.to_datetime(df["timestamp"], utc=True).dt.strftime("%Y-%m-%d")


def dias_para_conferir(df: pd.DataFrame) -> list[str]:
    """Dias úteis ausentes, candles parados com volume zero e preços longe demais do fechamento."""
    dias = _dias(df)
    uteis = set(pd.bdate_range(dias.iloc[0], dias.iloc[-1]).strftime("%Y-%m-%d"))
    o, h, l, c = (df[k].astype(float) for k in COLUNAS[:4])
    parado = (df["volume"] == 0) & (o == c) & (h == c) & (l == c)
    absurdo = pd.concat([(p / c - 1).abs() for p in (o, h, l)], axis=1).max(axis=1) > DISTANCIA_ABSURDA
    return sorted((uteis - set(dias)) | set(dias[parado | absurdo]))


def conferir(df: pd.DataFrame, ticker: str, oficial: Oficial) -> tuple[pd.DataFrame, int]:
    """Aplica o preço oficial nos dias que ele cobre. Devolve a série e quantos dias mudaram."""
    dias = _dias(df)
    suspeitos = dias_para_conferir(df)
    bons = df.loc[~dias.isin(suspeitos), "close"].astype(float)
    bons.index = pd.to_datetime(dias[bons.index])
    linhas = {d: linha for d, linha in zip(dias, df.to_dict("records"))}
    mudou = 0
    for dia in sorted((set(suspeitos) | set(dias)) & set(oficial)):
        if not oficial[dia]:  # não houve pregão
            mudou += linhas.pop(dia, None) is not None
            continue
        certo = oficial[dia].get(ticker)
        if not certo or bons.empty:
            continue
        # O Yahoo ajusta o passado depois de um desdobramento; o arquivo da B3, não.
        perto = bons.iloc[abs(bons.index - pd.Timestamp(dia)).argsort()[:5]].median()
        if abs(certo[3] / perto - 1) > 0.25:
            continue
        antes = linhas.get(dia)
        if antes is None or [round(float(antes[k]), 2) for k in COLUNAS[:4]] != [float(v) for v in certo[:4]]:
            mudou += 1
            linhas[dia] = {"timestamp": pd.Timestamp(f"{dia} 13:00", tz="UTC"), **dict(zip(COLUNAS, certo))}
    return pd.DataFrame([linhas[d] for d in sorted(linhas)], columns=["timestamp", *COLUNAS]), mudou


def guardados() -> Oficial:
    return json.loads(ARQUIVO.read_text(encoding="utf-8"))["dias"]


def _baixar_dia(dia: str) -> dict[str, list[float]] | None:
    """Preços do dia; vazio quando não houve pregão; None quando a B3 não respondeu."""
    ano, mes, d = dia.split("-")
    try:
        with urllib.request.urlopen(URL_DIA.format(d + mes + ano), timeout=15) as r:
            return ler_zip(io.BytesIO(r.read())).get(dia)
    except urllib.error.HTTPError as exc:
        return {} if exc.code == 404 else None
    except Exception:
        return None


def baixar_dias(dias: Iterable[str]) -> Oficial:
    """Baixa os arquivos diários. Dia sem resposta fica de fora, e o preço do Yahoo é mantido."""
    dias = list(dias)[-MAX_DIAS_POR_VEZ:]
    with ThreadPoolExecutor(4) as fila:
        return {d: r for d, r in zip(dias, fila.map(_baixar_dia, dias)) if r is not None}
