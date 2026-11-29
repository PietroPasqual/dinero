"""Gerador do Dinero View (terminal gráfico interativo offline estilo TradingView) a partir da CLI."""

from __future__ import annotations

import json
from pathlib import Path

from .brasil import carregar_base_brasil_congelada


def build_dinero_view_html(
    out_path: Path = Path("experiments/dinero_view.html"),
    custom_symbol: str | None = None,
    custom_df=None,
) -> Path:
    """Gera um arquivo HTML autocontido do Dinero View com os dados reais do projeto (ou de um ativo específico)."""
    template_path = Path(__file__).resolve().parent / "templates" / "dinero_view_template.html"
    if not template_path.exists():
        raise FileNotFoundError(f"Template do Dinero View não encontrado em {template_path}.")

    df = carregar_base_brasil_congelada()
    data = {
        "dates": df["data"].tolist(),
        "selic": [round(float(x), 7) for x in df["selic_dia"].tolist()],
        "ptax": [round(float(x), 4) for x in df["ptax_venda"].tolist()],
        "BTCBRL": {
            "o": [round(float(x), 1) for x in df["btc_open"].tolist()],
            "h": [round(float(x), 1) for x in df["btc_high"].tolist()],
            "l": [round(float(x), 1) for x in df["btc_low"].tolist()],
            "c": [round(float(x), 1) for x in df["btc_close"].tolist()],
        },
        "USDTBRL": {
            "o": [round(float(x), 4) for x in df["usdt_open"].tolist()],
            "h": [round(float(x), 4) for x in df["usdt_high"].tolist()],
            "l": [round(float(x), 4) for x in df["usdt_low"].tolist()],
            "c": [round(float(x), 4) for x in df["usdt_close"].tolist()],
        },
    }

    html = template_path.read_text(encoding="utf-8").replace(
        "__EMBEDDED_DATA__", json.dumps(data, separators=(",", ":"))
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path
