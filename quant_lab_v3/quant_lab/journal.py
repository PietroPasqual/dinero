"""Diário de experimentos (JSONL) com controle anti-p-hacking (múltiplos testes)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

from .gates import G4_ALPHA, FourGateReport

DEFAULT_JOURNAL = Path("experiments/journal.jsonl")


_QUOTE_ASSETS = ("USDT", "USDC", "FDUSD", "BRL")


def asset_key(symbol: str) -> str:
    """Ativo-base para o Bonferroni: BTCUSDT, BTCUSDT-SPOT e BTCBRL-SPOT são o mesmo BTC.

    Testar a mesma ideia em várias cotações do mesmo ativo são chances extras de passar
    por sorte, então todas contam no mesmo orçamento. Séries DEMO ficam separadas.
    """
    sym = symbol.upper()
    if sym.startswith("DEMO"):
        return sym
    sym = sym.removesuffix("-SPOT")
    for quote in _QUOTE_ASSETS:
        if sym.endswith(quote) and len(sym) > len(quote):
            return sym[: -len(quote)]
    return sym


def min_wf_perms_for_next_test(symbol: str, journal_path: Path = DEFAULT_JOURNAL, floor: int = 150,
                              planejados: int = 1) -> int:
    """Permutações mínimas no Gate 4 para o próximo teste do ativo conseguir passar no Bonferroni.

    O menor p-value possível é 1/(n+1) e a régua do k-ésimo teste é 0,05/k. Com n fixo, a partir
    de certo k a aprovação vira matematicamente impossível. n = 40*k deixa o p mínimo em cerca de
    metade da régua. `planejados` fixa a régua de um lote declarado antes (ver `log_experiment`).
    """
    key = asset_key(symbol)
    k = sum(1 for row in load_experiments(journal_path) if asset_key(row.get("symbol", "")) == key) + 1
    return max(floor, 40 * max(k, planejados))


def log_experiment(
    symbol: str,
    interval: str,
    report: FourGateReport,
    journal_path: Path = DEFAULT_JOURNAL,
    contexto: dict | None = None,
    planejados: int = 1,
) -> dict:
    """Registra um experimento e calcula o limiar ajustado de Bonferroni no mesmo ativo.

    `contexto` guarda as condições da rodada (mercado, CDI usado, custos) para conferência posterior.
    `planejados` é o tamanho de um lote declarado antes: todos os testes usam 0,05/planejados desde o primeiro,
    em vez de a ordem decidir quem pega a régua fácil. Só aperta: vale o maior entre ele e os testes já feitos.
    """
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    prior = load_experiments(journal_path)
    key = asset_key(symbol)
    same_asset_count = sum(1 for row in prior if asset_key(row.get("symbol", "")) == key) + 1
    bonferroni_alpha = float(Fraction(str(G4_ALPHA)) / max(same_asset_count, planejados))

    entry = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol,
        "asset_key": key,
        "interval": interval,
        "tests_on_this_symbol": same_asset_count,
        "bonferroni_wf_alpha": bonferroni_alpha,
        "bonferroni_wf_passed": report.gate4_wf_p_value < bonferroni_alpha,
        "report": report.to_dict(compact=False),
    }
    if contexto:
        entry["contexto"] = contexto
    with journal_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def load_experiments(journal_path: Path = DEFAULT_JOURNAL) -> list[dict]:
    if not journal_path.exists():
        return []
    rows: list[dict] = []
    with journal_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows
