"""Camada de Paper Trading + Kill Switch (Fase 3) com registro em disco."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

BRT = timezone(timedelta(hours=-3))  # Brasil não tem horário de verão desde 2019


@dataclass
class RiskLimits:
    max_risk_per_trade_pct: float = 1.0
    max_daily_loss_pct: float = 3.0
    max_open_positions: int = 2


@dataclass
class PaperState:
    equity: float = 1000.0
    day_start_equity: float = 1000.0
    kill_switch_triggered: bool = False
    open_positions: dict[str, dict] | None = None
    day: str = ""

    def __post_init__(self) -> None:
        if self.open_positions is None:
            self.open_positions = {}


class PaperTrader:
    """Simulador de execução paper com travas rígidas de risco (kill switch)."""

    def __init__(
        self,
        limits: RiskLimits = RiskLimits(),
        state_path: Path = Path("experiments/paper_state.json"),
        log_path: Path = Path("experiments/paper_log.jsonl"),
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.limits = limits
        self.state_path = state_path
        self.log_path = log_path
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.state = self._load_state()

    def _load_state(self) -> PaperState:
        if self.state_path.exists():
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            return PaperState(**raw)
        return PaperState()

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(asdict(self.state), indent=2), encoding="utf-8")

    def _append_log(self, event: dict) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        event["timestamp_utc"] = datetime.now(timezone.utc).isoformat()
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    def marked_equity(self) -> float:
        """Saldo incluindo o lucro/prejuízo das posições abertas, pelo último preço visto de cada uma."""
        total = self.state.equity
        for p in (self.state.open_positions or {}).values():
            last = p.get("last_price", p["entry_price"])
            total += p["notional"] * p["side"] * (last - p["entry_price"]) / p["entry_price"]
        return total

    def _roll_day(self) -> None:
        """Na virada do dia (horário de Brasília) a trava diária reinicia."""
        today = self.clock().astimezone(BRT).date().isoformat()
        if self.state.day == today:
            return
        if self.state.day:
            self.state.day_start_equity = round(self.marked_equity(), 2)
            self.state.kill_switch_triggered = False
            self._append_log({"event": "NEW_DAY", "day_start_equity": self.state.day_start_equity})
        self.state.day = today
        self._save_state()

    def check_kill_switch(self) -> bool:
        self._roll_day()
        daily_dd_pct = ((self.marked_equity() - self.state.day_start_equity) / self.state.day_start_equity) * 100.0
        if not self.state.kill_switch_triggered and daily_dd_pct <= -abs(self.limits.max_daily_loss_pct):
            self.state.kill_switch_triggered = True
            self._save_state()
            self._append_log({"event": "KILL_SWITCH_TRIGGERED", "daily_dd_pct": round(daily_dd_pct, 2)})
        return self.state.kill_switch_triggered

    def on_signal(self, symbol: str, target_side: float, price: float, fee_rate: float = 0.00045) -> dict:
        """Processa um sinal (-1, 0, +1) respeitando kill switch e limite de posições.

        Com o kill switch acionado, fechar posição continua permitido; só abrir é bloqueado.
        """
        if price <= 0:
            raise ValueError("price precisa ser maior que zero.")
        self._roll_day()  # antes de atualizar o preço: o saldo de abertura usa o último preço do dia anterior
        positions = self.state.open_positions
        assert positions is not None
        current = positions.get(symbol)
        if current:
            current["last_price"] = price
        self.check_kill_switch()

        # Fecha posição existente se o sinal zerou ou inverteu
        realized_pnl = 0.0
        if current and current["side"] != target_side:
            entry = current["entry_price"]
            side = current["side"]
            notional = current["notional"]
            gross_ret = side * ((price - entry) / entry)
            realized_pnl = notional * gross_ret - notional * fee_rate
            self.state.equity = round(self.state.equity + realized_pnl, 2)
            del positions[symbol]
            self._append_log(
                {
                    "event": "CLOSE",
                    "symbol": symbol,
                    "side": side,
                    "exit_price": price,
                    "realized_pnl": round(realized_pnl, 2),
                    "equity": self.state.equity,
                }
            )
            if self.check_kill_switch():
                return {
                    "status": "CLOSED_AND_HALTED",
                    "realized_pnl": round(realized_pnl, 2),
                    "equity": self.state.equity,
                }

        # Abre nova posição se target_side != 0 e não estiver posicionado
        if target_side != 0.0 and symbol not in positions:
            if self.state.kill_switch_triggered:
                self._save_state()
                return {"status": "BLOCKED", "reason": "Kill switch diário acionado."}
            if len(positions) >= self.limits.max_open_positions:
                self._save_state()
                return {"status": "SKIPPED", "reason": "Limite máximo de posições abertas atingido."}
            notional = round(self.state.equity * (self.limits.max_risk_per_trade_pct / 100.0) * 10.0, 2)
            self.state.equity = round(self.state.equity - notional * fee_rate, 2)
            positions[symbol] = {"side": target_side, "entry_price": price, "notional": notional}
            self._append_log(
                {
                    "event": "OPEN",
                    "symbol": symbol,
                    "side": target_side,
                    "entry_price": price,
                    "notional": notional,
                    "equity": self.state.equity,
                }
            )

        self._save_state()
        return {"status": "OK", "equity": self.state.equity, "open_positions": len(positions)}
