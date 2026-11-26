"""Diário de experimentos (JSONL) com controle anti-p-hacking (múltiplos testes)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .gates import FourGateReport

DEFAULT_JOURNAL = Path("experiments/journal.jsonl")


def log_experiment(
    symbol: str,
    interval: str,
    report: FourGateReport,
    journal_path: Path = DEFAULT_JOURNAL,
) -> dict:
    """Registra um experimento e calcula o limiar ajustado de Bonferroni no mesmo ativo."""
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    prior = load_experiments(journal_path)
    same_asset_count = sum(1 for row in prior if row.get("symbol") == symbol) + 1
    bonferroni_alpha = round(0.05 / same_asset_count, 5)

    entry = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol,
        "interval": interval,
        "tests_on_this_symbol": same_asset_count,
        "bonferroni_wf_alpha": bonferroni_alpha,
        "bonferroni_wf_passed": report.gate4_wf_p_value < bonferroni_alpha,
        "report": report.to_dict(compact=False),
    }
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
