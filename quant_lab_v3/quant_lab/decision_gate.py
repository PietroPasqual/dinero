"""Camada de Decisão Tipada (estilo Jev) + Política de Autonomia em 5 Níveis (0-4).

Funciona 100% offline/gratuito com regras determinísticas por padrão.
Opcionalmente, se TYPESAFE_API_KEY e TYPESAFE_API_URL estiverem configurados,
pode encaminhar escolhas para um endpoint compatível com TypeSafe Jev.
"""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import asdict, dataclass
from enum import IntEnum


class AutonomyLevel(IntEnum):
    READ = 0          # Leitura de preços, saldos, status e histórico
    PREPARE = 1       # Planos de trade, backtests, relatórios e dashboards
    REVERSIBLE = 2    # Pausar novas entradas, adicionar par na blacklist
    TRADE = 3         # Abrir/fechar posição dentro dos limites do bot
    IRREVERSIBLE = 4  # Alterar alavancagem/stop, nova API key, transferir, sacar


@dataclass(frozen=True)
class DecisionResult:
    decision: str
    confidence: float
    backend: str
    reason: str
    allowed_choices: tuple[str, ...]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["allowed_choices"] = list(self.allowed_choices)
        return d


def _try_remote_jev(question: str, state: dict, choices: tuple[str, ...]) -> DecisionResult | None:
    """Hook opcional para TypeSafe Jev (usado apenas se TYPESAFE_API_KEY e TYPESAFE_API_URL existirem)."""
    api_key = os.environ.get("TYPESAFE_API_KEY", "").strip()
    api_url = os.environ.get("TYPESAFE_API_URL", "").strip()
    if not api_key or not api_url:
        return None

    payload = json.dumps(
        {
            "question": question,
            "state": state,
            "choices": list(choices),
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        api_url,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "quant-lab-v3-decision-gate/0.3",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    choice = data.get("choice") or data.get("decision")
    if choice not in choices:
        raise ValueError(f"Escolha fora do menu retornado pelo backend remoto: {choice}")
    return DecisionResult(
        decision=choice,
        confidence=float(data.get("confidence", 0.5)),
        backend="typesafe_jev",
        reason=str(data.get("reason", "Decisão tipada retornada pelo endpoint Jev.")),
        allowed_choices=choices,
    )


def _stricter(local: DecisionResult, question: str, state: dict) -> DecisionResult:
    """Consulta o backend remoto, que só pode manter ou endurecer a decisão local.

    `local.allowed_choices` precisa estar ordenado da escolha mais permissiva para a mais rígida.
    """
    choices = local.allowed_choices
    if local.decision == choices[-1]:
        return local
    remote = _try_remote_jev(question, state, choices)
    if remote and choices.index(remote.decision) >= choices.index(local.decision):
        return remote
    return local


def route_task(
    objective: str,
    completed_work: list[str],
    blockers: list[str],
    available_seats: list[str],
    bot_running: bool = True,
) -> DecisionResult:
    """Escolhe o próximo responsável somente entre os assentos disponíveis no momento."""
    menu = tuple(
        seat for seat in available_seats
        if not (seat == "trading_bot" and not bot_running)
    )
    if not menu:
        menu = ("human_review",)

    # Com bloqueios ativos a regra local decide sozinha.
    remote = None if blockers else _try_remote_jev(
        "Which seat should own the next step?",
        {
            "objective": objective,
            "completed_work": completed_work,
            "blockers": blockers,
            "available_seats": list(menu),
        },
        menu,
    )
    if remote:
        return remote

    if blockers:
        choice = "human_review" if "human_review" in menu else menu[0]
        return DecisionResult(choice, 0.95, "local_rules", "Há bloqueios ativos que exigem revisão.", menu)

    done_lower = " ".join(completed_work).lower()
    if "scout" not in done_lower and "SCOUT" in menu:
        return DecisionResult("SCOUT", 0.90, "local_rules", "Coleta de contexto/mercado ainda não concluída.", menu)
    if "chart" not in done_lower and "CHART" in menu:
        return DecisionResult("CHART", 0.85, "local_rules", "Contexto pronto; falta plano técnico e validação.", menu)
    if "gates" not in done_lower and "RESEARCH" in menu:
        return DecisionResult("RESEARCH", 0.85, "local_rules", "Falta validação estatística nos 4 Gates.", menu)
    if "human_review" in menu:
        return DecisionResult("human_review", 0.80, "local_rules", "Etapas preparatórias prontas; aguarda aprovação humana.", menu)
    return DecisionResult(menu[0], 0.60, "local_rules", "Selecionado primeiro assento elegível.", menu)


def check_signal(
    pair: str,
    direction: str,
    whitelist: list[str],
    passed_four_gates: bool,
    evidence_items: list[str],
    known_conflicts: list[str],
) -> DecisionResult:
    """Avalia um sinal e retorna estritamente: accept, verify_more ou reject."""
    choices = ("accept", "verify_more", "reject")
    state = {
        "pair": pair,
        "direction": direction,
        "in_whitelist": pair in whitelist,
        "passed_four_gates": passed_four_gates,
        "evidence_items": evidence_items,
        "known_conflicts": known_conflicts,
    }
    local = _check_signal_local(pair, whitelist, passed_four_gates, evidence_items, known_conflicts, choices)
    return _stricter(local, "Should this trading signal be accepted?", state)


def _check_signal_local(
    pair: str,
    whitelist: list[str],
    passed_four_gates: bool,
    evidence_items: list[str],
    known_conflicts: list[str],
    choices: tuple[str, ...],
) -> DecisionResult:
    if not whitelist:
        return DecisionResult("reject", 0.99, "local_rules", "Nenhuma whitelist informada: nenhum par está autorizado.", choices)
    if pair not in whitelist:
        return DecisionResult("reject", 0.99, "local_rules", f"Par '{pair}' fora da whitelist autorizada.", choices)
    if not passed_four_gates:
        return DecisionResult("reject", 0.98, "local_rules", "Estratégia não aprovada nos 4 Gates estatísticos.", choices)
    if len(evidence_items) < 2:
        return DecisionResult("verify_more", 0.85, "local_rules", "Evidências insuficientes (< 2 confirmações).", choices)
    if known_conflicts:
        return DecisionResult(
            "verify_more",
            0.80,
            "local_rules",
            f"Conflito(s) identificado(s): {'; '.join(known_conflicts)}.",
            choices,
        )
    return DecisionResult("accept", 0.88, "local_rules", "Par na whitelist, 4 Gates aprovados e sem conflitos.", choices)


def review_trade(
    planned_entry: float,
    planned_stop: float,
    planned_target: float,
    actual_fills: list[dict],
    tolerance_pct: float = 1.0,
) -> DecisionResult:
    """Audita um trade fechado: sem fill real, nunca marca como concluído."""
    choices = ("closed_as_planned", "verify_more", "mismatch")
    state = {
        "planned": {"entry": planned_entry, "stop": planned_stop, "target": planned_target},
        "actual_fills": actual_fills,
        "tolerance_pct": tolerance_pct,
    }
    local = _review_trade_local(planned_entry, planned_stop, planned_target, actual_fills, tolerance_pct, choices)
    return _stricter(local, "Did the trade close as planned based on actual fills?", state)


def _review_trade_local(
    planned_entry: float,
    planned_stop: float,
    planned_target: float,
    actual_fills: list[dict],
    tolerance_pct: float,
    choices: tuple[str, ...],
) -> DecisionResult:
    if not actual_fills:
        return DecisionResult("verify_more", 0.97, "local_rules", "Nenhum fill comprovado recebido do bot (sem fill, sem done).", choices)

    fill = actual_fills[-1]
    actual_entry = fill.get("entry_price")
    actual_exit = fill.get("exit_price")
    if actual_entry is None or actual_exit is None:
        return DecisionResult("verify_more", 0.92, "local_rules", "Fill incompleto: falta preço de entrada ou saída.", choices)

    entry_dev = abs(float(actual_entry) - planned_entry) / max(abs(planned_entry), 1e-9) * 100.0
    if entry_dev > tolerance_pct:
        return DecisionResult(
            "mismatch",
            0.90,
            "local_rules",
            f"Desvio de entrada ({entry_dev:.2f}%) acima da tolerância ({tolerance_pct}%).",
            choices,
        )

    # Verifica se a saída ficou próxima do stop ou do alvo (ou dentro do corredor planejado)
    low_bound = min(planned_stop, planned_target) * (1.0 - tolerance_pct / 100.0)
    high_bound = max(planned_stop, planned_target) * (1.0 + tolerance_pct / 100.0)
    if not (low_bound <= float(actual_exit) <= high_bound):
        return DecisionResult(
            "mismatch",
            0.88,
            "local_rules",
            f"Saída ({actual_exit}) fora da faixa esperada entre stop ({planned_stop}) e alvo ({planned_target}).",
            choices,
        )

    return DecisionResult("closed_as_planned", 0.93, "local_rules", "Fills conferem com o plano dentro da tolerância.", choices)


def guard_action(
    proposed_action: str,
    autonomy_level: int,
    dry_run: bool = True,
    money_at_risk_usd: float = 0.0,
) -> DecisionResult:
    """Aplica a política de autonomia em 5 níveis (0-4). Nível 4 é sempre bloqueado."""
    choices = ("allow", "confirm", "human_review", "deny")

    # Trava dura inegociável: dinheiro / ações irreversíveis nunca passam pela IA
    if autonomy_level >= AutonomyLevel.IRREVERSIBLE:
        return DecisionResult(
            "deny",
            1.0,
            "local_hard_policy",
            f"Nível 4 (irreversível/dinheiro) bloqueado para agentes: '{proposed_action}'.",
            choices,
        )

    if autonomy_level <= AutonomyLevel.PREPARE:
        return DecisionResult("allow", 0.98, "local_hard_policy", "Ação de leitura ou preparação (Nível 0-1).", choices)

    if autonomy_level == AutonomyLevel.REVERSIBLE:
        return DecisionResult(
            "confirm",
            0.90,
            "local_hard_policy",
            f"Ação reversível (Nível 2) requer confirmação registrada: '{proposed_action}'.",
            choices,
        )

    # Nível 3: TRADE
    if not dry_run or money_at_risk_usd > 0:
        return DecisionResult(
            "human_review",
            0.99,
            "local_hard_policy",
            "Execução em conta real ou com capital em risco exige revisão humana explícita.",
            choices,
        )
    return DecisionResult(
        "human_review",
        0.92,
        "local_hard_policy",
        "Nível 3 (trade mesmo em dry_run) exige aprovação humana até completar 2 semanas validadas.",
        choices,
    )
