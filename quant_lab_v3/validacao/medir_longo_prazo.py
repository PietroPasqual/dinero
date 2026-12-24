"""Mede carteiras simples e paradas desde 2000 e grava longo_prazo_mensal.csv e longo_prazo.json.

    python validacao/medir_longo_prazo.py            # baixa os dados e refaz tudo
    python validacao/medir_longo_prazo.py --congelado  # refaz só a conta, do CSV guardado

Tudo em reais, no último fechamento de cada mês: Selic (Banco Central, série 11) como CDI, Ibovespa, S&P 500 com
dividendos e ouro (Yahoo Finance), convertidos pela PTAX. A inflação é o IPCA do IBGE (ipca.json). É estudo do passado: não passa pelos 4 Gates nem aprova nada.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from medir_quedas import fechamentos_yahoo, serie_bcb
from quant_lab.inflacao import ARQUIVO as ARQUIVO_IPCA

PASTA = Path(__file__).resolve().parent
CSV, JSON = PASTA / "longo_prazo_mensal.csv", PASTA / "longo_prazo.json"
DESDE = "2000-08"  # primeiro mês com ouro no Yahoo
# Custo aproximado dos ETFs, em pontos por ano. IVVB11 e GOLD11 renderam cerca de 1 ponto a menos que o índice usado.
CUSTO_ANUAL = {"ibov": 0.1, "sp": 1.0, "ouro": 1.0}
CARTEIRAS = {
    "Só CDI": {},
    "90% CDI, 10% S&P 500": {"sp": 0.1},
    "80% CDI, 20% Ibovespa": {"ibov": 0.2},
    "80% CDI, 20% S&P 500": {"sp": 0.2},
    "70% CDI, 10% Ibovespa, 10% S&P 500, 10% ouro": {"ibov": 0.1, "sp": 0.1, "ouro": 0.1},
    "Só Ibovespa": {"ibov": 1.0},
    "Só S&P 500": {"sp": 1.0},
}


def carteira(base: pd.DataFrame, pesos: dict[str, float], custo_anual: dict[str, float] = CUSTO_ANUAL) -> pd.Series:
    """Valor de R$ 1, com o que falta para 100% no CDI e volta aos pesos todo fim de dezembro."""
    pesos = {"cdi": 1.0 - sum(pesos.values()), **pesos}
    retornos = pd.DataFrame({
        a: base[a] / base[a].shift(1) * (1.0 - custo_anual.get(a, 0.0) / 100.0) ** (1.0 / 12.0) for a in pesos})
    partes, valores = dict(pesos), [1.0]
    for mes, r in retornos.iloc[1:].iterrows():
        partes = {a: v * r[a] for a, v in partes.items()}
        total = sum(partes.values())
        valores.append(total)
        if str(mes).endswith("-12"):
            partes = {a: p * total for a, p in pesos.items()}
    return pd.Series(valores, index=base.index)


def anual(s: pd.Series) -> float:
    return ((s.iloc[-1] / s.iloc[0]) ** (12.0 / (len(s) - 1)) - 1.0) * 100.0


def ler_base() -> pd.DataFrame:
    return pd.read_csv(CSV, index_col="mes", float_precision="round_trip")


def resumir(base: pd.DataFrame) -> dict:
    ultimo = str(base.index[-1])
    periodos = [[DESDE, "2010-08"], ["2010-08", "2020-08"], ["2020-08", ultimo]]
    cdi, linhas = base["cdi"], []
    indice = json.loads(ARQUIVO_IPCA.read_text(encoding="utf-8"))["indice"]
    ipca = pd.Series([indice[m] for m in base.index], index=base.index)
    for nome, pesos in CARTEIRAS.items():
        s = carteira(base, pesos)
        venceu = {k: ((s / s.shift(k)) > (cdi / cdi.shift(k)))[k:].mean() * 100.0 for k in (60, 120)}
        linhas.append({
            "nome": nome,
            "anual": round(anual(s), 1),
            "real": round(anual(s / ipca), 1),
            "queda": round(float((s / s.cummax() - 1.0).min()) * 100.0, 1),
            "venceu5": round(float(venceu[60])) if pesos else None,
            "venceu10": round(float(venceu[120])) if pesos else None,
            "periodos": [round(anual(s.loc[de:ate]), 1) for de, ate in periodos],
        })
    return {"desde": DESDE, "ate": ultimo, "custo_anual": CUSTO_ANUAL, "periodos": periodos,
            "ipca_anual": round(anual(ipca), 1), "carteiras": linhas}


def baixar_base() -> pd.DataFrame:
    hoje = pd.Timestamp.now(tz="America/Sao_Paulo").strftime("%Y-%m-%d")
    ptax = serie_bcb(1, hoje)
    dias = ptax.index
    base = pd.DataFrame({"cdi": (1.0 + serie_bcb(11, hoje) / 100.0).cumprod().reindex(dias).ffill()})
    for coluna, codigo in (("ibov", "^BVSP"), ("sp", "^SP500TR"), ("ouro", "GC=F")):
        s = fechamentos_yahoo(codigo)
        s = s.reindex(s.index.union(dias)).ffill().reindex(dias)
        base[coluna] = s if coluna == "ibov" else s * ptax
    mensal = base.groupby(base.index.str[:7]).last()
    return mensal.loc[(mensal.index >= DESDE) & (mensal.index < hoje[:7])].rename_axis("mes").round(6)


def main() -> None:
    if "--congelado" not in sys.argv:
        baixar_base().to_csv(CSV)
    resumo = resumir(ler_base())
    JSON.write_text(json.dumps(resumo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(JSON.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
