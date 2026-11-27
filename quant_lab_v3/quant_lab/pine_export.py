"""Exportador de Pine Script v6 (TradingView) para visualizar entrada, stop e alvos no gráfico."""

from __future__ import annotations

from pathlib import Path

from .risk_wall import RiskDecision, TradeProposal


def render_pine_script(proposal: TradeProposal, decision: RiskDecision, strategy_name: str = "dinero") -> str:
    """Gera um indicador Pine Script v6 pronto para colar no TradingView."""
    side_label = "LONG (SPOT BRL)" if proposal.side.lower() == "buy" else "SHORT"
    verdict_color = "color.new(color.green, 15)" if decision.verdict == "GO" else (
        "color.new(color.orange, 15)" if decision.verdict == "GO SMALLER" else "color.new(color.red, 15)"
    )
    t1 = decision.target_1_brl if decision.target_1_brl > 0 else proposal.target_brl

    return f"""//@version=6
indicator("Dinero · {proposal.symbol} ({strategy_name})", overlay=true)

// Níveis validados pela muralha de risco (quant_lab/risk_wall.py)
entryPrice  = input.float({proposal.entry_brl:.4f}, "Entrada (BRL)")
stopPrice   = input.float({proposal.stop_brl:.4f}, "Stop (BRL)")
target1     = input.float({t1:.4f}, "Alvo 1 (1R)")
target2     = input.float({proposal.target_brl:.4f}, "Alvo 2 (Final)")

plot(entryPrice, "Entrada", color=color.new(color.aqua, 0), linewidth=2, style=plot.style_linebr)
plot(stopPrice,  "Stop",    color=color.new(color.red, 0),  linewidth=2, style=plot.style_linebr)
plot(target1,    "Alvo 1",  color=color.new(color.lime, 20), linewidth=1, style=plot.style_linebr)
plot(target2,    "Alvo 2",  color=color.new(color.green, 0), linewidth=2, style=plot.style_linebr)

var table panel = table.new(position.top_right, 2, 6, border_width=1)
if barstate.islast
    table.cell(panel, 0, 0, "Dinero · {proposal.symbol}", text_color=color.white, bgcolor=color.new(color.slate, 10))
    table.cell(panel, 1, 0, "{decision.verdict}", text_color=color.white, bgcolor={verdict_color})
    table.cell(panel, 0, 1, "Lado", text_color=color.silver, bgcolor=color.new(color.black, 20))
    table.cell(panel, 1, 1, "{side_label}", text_color=color.white, bgcolor=color.new(color.black, 20))
    table.cell(panel, 0, 2, "Risco/Retorno", text_color=color.silver, bgcolor=color.new(color.black, 20))
    table.cell(panel, 1, 2, "{decision.reward_risk:.2f}R", text_color=color.white, bgcolor=color.new(color.black, 20))
    table.cell(panel, 0, 3, "Tamanho (BRL)", text_color=color.silver, bgcolor=color.new(color.black, 20))
    table.cell(panel, 1, 3, "R$ {decision.notional_brl:,.2f}", text_color=color.white, bgcolor=color.new(color.black, 20))
    table.cell(panel, 0, 4, "Perda Máx. Stop", text_color=color.silver, bgcolor=color.new(color.black, 20))
    table.cell(panel, 1, 4, "R$ {decision.max_loss_brl:,.2f}", text_color=color.white, bgcolor=color.new(color.black, 20))
    table.cell(panel, 0, 5, "Estresse 2x ATR", text_color=color.silver, bgcolor=color.new(color.black, 20))
    table.cell(panel, 1, 5, "R$ {decision.stress_loss_brl:,.2f}", text_color=color.white, bgcolor=color.new(color.black, 20))
"""


def save_pine_script(
    proposal: TradeProposal,
    decision: RiskDecision,
    output_path: Path,
    strategy_name: str = "dinero",
) -> Path:
    """Salva o script Pine v6 em disco e retorna o caminho."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_pine_script(proposal, decision, strategy_name), encoding="utf-8")
    return output_path
