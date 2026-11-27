"""Muralha de Risco determinística v2 (ZERO IA) — SOMENTE HUMANOS editam este arquivo.

Integra proteções inspiradas em boas práticas quantitativas para Spot BRL:
- Arquivo físico KILL bloqueia qualquer nova entrada imediatamente
- Modo Spot BRL por padrão (bloqueia short a descoberto)
- Stop mínimo em ATR(14) para não entrar dentro do ruído normal
- Trava anti-FOMO ("don't chase"): bloqueia entrada longe demais do último fechamento
- Estresse de gap além do stop (2x ATR): reduz tamanho se perda extrema > 3% do capital
- Cool-off automático de 24h após 3 prejuízos consecutivos
- Teto de posição (20% do capital), risco máximo por trade (0,5%), R:R mínimo (1,5x) e perda diária (2%)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class TradeProposal:
    symbol: str
    side: str                  # "buy" (Spot BRL) ou "sell" (bloqueado se spot_only=True)
    entry_brl: float
    stop_brl: float
    target_brl: float
    last_close_brl: float | None = None
    atr14_brl: float | None = None
    target_1_brl: float | None = None   # opcional (padrão 1R se omitido)


@dataclass(frozen=True)
class RiskWallLimits:
    risk_per_trade: float = 0.005       # perda máxima de 0,5% do capital no stop
    max_position_pct: float = 0.20      # teto de 20% do capital em um único ativo
    max_exposure: float = 1.0           # exposição total <= 1x patrimônio (sem alavancagem)
    max_daily_loss: float = 0.02        # perda diária de 2% trava novas entradas até amanhã
    max_positions: int = 3              # máximo de posições simultâneas
    min_reward_risk: float = 1.5        # alvo deve ser >= 1,5x a distância do stop
    min_stop_atr: float = 0.5           # stop precisa estar a pelo menos 0,5 * ATR14
    max_entry_gap_pct: float = 0.03     # entrada no máximo 3% longe do último fechamento
    max_entry_atr: float = 1.0          # entrada no máximo 1,0 * ATR14 além do último fechamento
    stress_gap_atr: float = 2.0         # cenário extremo: preço pula 2 * ATR14 além do stop
    max_stress_loss_pct: float = 0.03   # perda no cenário extremo <= 3% do capital
    cooloff_losses: int = 3             # 3 perdas seguidas acionam pausa
    cooloff_hours: float = 24.0         # duração da pausa automática (horas)
    spot_only: bool = True              # padrão Brasil: bloqueia short
    kill_switch_file: str = "KILL"      # se existir esse arquivo, bloqueia tudo


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    verdict: str               # "GO", "GO SMALLER" ou "NO-GO"
    qty: float
    notional_brl: float
    max_loss_brl: float
    stress_loss_brl: float
    reward_risk: float
    size_factor: float
    target_1_brl: float
    reasons: tuple[str, ...]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["reasons"] = list(self.reasons)
        return d


def evaluate_proposal(
    proposal: TradeProposal,
    equity_brl: float,
    current_exposure_brl: float,
    open_positions: int,
    pnl_today_brl: float,
    limits: RiskWallLimits = RiskWallLimits(),
    consecutive_losses: int = 0,
    hours_since_last_loss: float | None = None,
    kill_switch_dir: Path | None = None,
) -> RiskDecision:
    """Avalia uma proposta de trade: aprova (GO / GO SMALLER) com tamanho exato ou rejeita (NO-GO)."""
    def reject(msg: str, rr: float = 0.0) -> RiskDecision:
        return RiskDecision(False, "NO-GO", 0.0, 0.0, 0.0, 0.0, round(rr, 2), 0.0, 0.0, (msg,))

    # 1. Kill switch físico por arquivo
    ks_path = (kill_switch_dir / limits.kill_switch_file) if kill_switch_dir else Path(limits.kill_switch_file)
    if ks_path.exists():
        return reject(f"NO-GO: arquivo kill switch '{ks_path.name}' presente — novas entradas bloqueadas.")

    if equity_brl <= 0:
        return reject("NO-GO: patrimônio inválido (<= 0).")

    # 2. Limite de perda diária
    if pnl_today_brl <= -limits.max_daily_loss * equity_brl:
        return reject("NO-GO: limite de perda diária atingido.")

    # 3. Cool-off automático após sequência de perdas
    if consecutive_losses >= limits.cooloff_losses:
        if hours_since_last_loss is None or hours_since_last_loss < limits.cooloff_hours:
            return reject(
                f"NO-GO: cool-off ativo ({consecutive_losses} perdas seguidas; aguarde {limits.cooloff_hours:.0f}h)."
            )

    # 4. Limite de posições simultâneas
    if open_positions >= limits.max_positions:
        return reject("NO-GO: número máximo de posições abertas atingido.")

    # 5. Direção e modo Spot BRL
    side = proposal.side.lower().strip()
    if limits.spot_only and side != "buy":
        return reject("NO-GO: modo Spot BRL bloqueia operações vendidas (short).")

    long_ok = side == "buy" and 0 < proposal.stop_brl < proposal.entry_brl < proposal.target_brl
    short_ok = side == "sell" and 0 < proposal.target_brl < proposal.entry_brl < proposal.stop_brl
    if not (long_ok or short_ok):
        return reject("NO-GO: entrada, stop ou alvo inconsistentes com a direção.")

    risk_per_unit = abs(proposal.entry_brl - proposal.stop_brl)
    reward_per_unit = abs(proposal.target_brl - proposal.entry_brl)
    rr = reward_per_unit / risk_per_unit
    if rr < limits.min_reward_risk:
        return reject(
            f"NO-GO: relação risco/retorno ({rr:.2f}x) abaixo do mínimo ({limits.min_reward_risk:.2f}x).",
            rr=rr,
        )

    # 6. Validações baseadas em ATR14 e último fechamento (se fornecidos)
    if proposal.atr14_brl is not None:
        if proposal.atr14_brl <= 0:
            return reject("NO-GO: ATR14 inválido (<= 0).", rr=rr)
        stop_atr = risk_per_unit / proposal.atr14_brl
        if stop_atr < limits.min_stop_atr:
            return reject(
                f"NO-GO: stop muito curto ({stop_atr:.2f} ATR < mínimo {limits.min_stop_atr:.2f} ATR — dentro do ruído).",
                rr=rr,
            )

    if proposal.last_close_brl is not None and proposal.last_close_brl > 0:
        gap_pct = abs(proposal.entry_brl - proposal.last_close_brl) / proposal.last_close_brl
        if gap_pct > limits.max_entry_gap_pct:
            return reject(
                f"NO-GO: entrada distante {gap_pct*100:.2f}% do último fechamento (máx {limits.max_entry_gap_pct*100:.1f}%).",
                rr=rr,
            )
        if proposal.atr14_brl is not None and proposal.atr14_brl > 0:
            chase = (
                (proposal.entry_brl - proposal.last_close_brl)
                if side == "buy"
                else (proposal.last_close_brl - proposal.entry_brl)
            )
            if chase > limits.max_entry_atr * proposal.atr14_brl:
                return reject(
                    f"NO-GO: anti-FOMO acionado (entrada {chase/proposal.atr14_brl:.2f} ATR além do fechamento; máx {limits.max_entry_atr:.1f} ATR).",
                    rr=rr,
                )

    # 7. Dimensionamento determinístico + teto por exposição, teto por ativo e estresse de gap
    room_brl = limits.max_exposure * equity_brl - current_exposure_brl
    if room_brl <= 0:
        return reject("NO-GO: sem margem de exposição disponível.", rr=rr)

    reasons: list[str] = []
    verdict = "GO"

    max_loss_budget = limits.risk_per_trade * equity_brl
    qty_base = max_loss_budget / risk_per_unit
    qty = qty_base

    # Teto por ativo (max_position_pct)
    max_single_notional = limits.max_position_pct * equity_brl
    if qty * proposal.entry_brl > max_single_notional:
        qty = max_single_notional / proposal.entry_brl
        verdict = "GO SMALLER"
        reasons.append(f"Tamanho reduzido para respeitar teto de {limits.max_position_pct*100:.0f}% por ativo.")

    # Teto por exposição total livre
    if qty * proposal.entry_brl > room_brl:
        qty = room_brl / proposal.entry_brl
        verdict = "GO SMALLER"
        reasons.append("Tamanho reduzido para caber na margem de exposição restante.")

    # Estresse de gap além do stop (2x ATR)
    stress_risk_per_unit = risk_per_unit + (
        limits.stress_gap_atr * proposal.atr14_brl if proposal.atr14_brl else 0.0
    )
    max_stress_budget = limits.max_stress_loss_pct * equity_brl
    if qty * stress_risk_per_unit > max_stress_budget:
        qty = max_stress_budget / stress_risk_per_unit
        verdict = "GO SMALLER"
        reasons.append(
            f"Tamanho reduzido pelo teste de estresse de gap ({limits.stress_gap_atr:.1f} ATR além do stop <= {limits.max_stress_loss_pct*100:.1f}%)."
        )

    size_factor = qty / qty_base if qty_base > 0 else 0.0
    notional = qty * proposal.entry_brl
    actual_max_loss = qty * risk_per_unit
    stress_loss = qty * stress_risk_per_unit

    t1 = proposal.target_1_brl
    if t1 is None:
        t1 = (proposal.entry_brl + risk_per_unit) if side == "buy" else (proposal.entry_brl - risk_per_unit)

    if not reasons:
        reasons.append("Todas as travas de risco aprovadas.")

    return RiskDecision(
        approved=True,
        verdict=verdict,
        qty=round(qty, 8),
        notional_brl=round(notional, 2),
        max_loss_brl=round(actual_max_loss, 2),
        stress_loss_brl=round(stress_loss, 2),
        reward_risk=round(rr, 2),
        size_factor=round(size_factor, 4),
        target_1_brl=round(t1, 4),
        reasons=tuple(reasons),
    )
