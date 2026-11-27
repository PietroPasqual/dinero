"""Livro-razão em BRL para controle operacional (preço médio ponderado e vendas mensais em R$).

Uso educacional/operacional: não substitui orientação contábil ou tributária.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

BRT = timezone(timedelta(hours=-3))  # Brasil não tem horário de verão desde 2019


def _stamp(when: datetime | None) -> tuple[str, str]:
    """(timestamp em UTC, mês no horário de Brasília). Data sem fuso é tratada como Brasília."""
    when = when or datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=BRT)
    return when.astimezone(timezone.utc).isoformat(), when.astimezone(BRT).strftime("%Y-%m")


def _validate(qty: float, price_brl: float, fee_brl: float) -> None:
    if qty <= 0 or price_brl <= 0 or fee_brl < 0:
        raise ValueError("qty e price_brl precisam ser maiores que zero e fee_brl não pode ser negativa.")


@dataclass
class AssetPosition:
    qty: float = 0.0
    avg_cost_brl: float = 0.0


class BrlLedger:
    """Registra compras/vendas em BRL com cálculo de preço médio e alerta de volume mensal de vendas."""

    def __init__(
        self,
        log_path: Path = Path("experiments/brl_ledger.jsonl"),
        monthly_sales_alert_brl: float = 30000.0,
    ) -> None:
        self.log_path = log_path
        self.monthly_sales_alert_brl = monthly_sales_alert_brl

    def _append(self, row: dict) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _load(self) -> list[dict]:
        if not self.log_path.exists():
            return []
        return [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def positions(self) -> dict[str, AssetPosition]:
        pos: dict[str, AssetPosition] = {}
        for row in self._load():
            sym = row["symbol"]
            cur = pos.setdefault(sym, AssetPosition())
            if row["side"] == "BUY":
                total_cost = cur.qty * cur.avg_cost_brl + row["gross_brl"] + row["fee_brl"]
                new_qty = cur.qty + row["qty"]
                cur.qty = new_qty
                cur.avg_cost_brl = total_cost / new_qty if new_qty > 1e-12 else 0.0
            elif row["side"] == "SELL":
                cur.qty = max(0.0, cur.qty - row["qty"])
                if cur.qty <= 1e-12:
                    cur.avg_cost_brl = 0.0
        return pos

    def record_buy(
        self,
        symbol: str,
        qty: float,
        price_brl: float,
        fee_brl: float = 0.0,
        when: datetime | None = None,
    ) -> dict:
        _validate(qty, price_brl, fee_brl)
        ts, month = _stamp(when)
        row = {
            "timestamp_utc": ts,
            "month": month,
            "symbol": symbol.upper(),
            "side": "BUY",
            "qty": round(qty, 8),
            "price_brl": round(price_brl, 4),
            "gross_brl": round(qty * price_brl, 2),
            "fee_brl": round(fee_brl, 2),
        }
        self._append(row)
        return row

    def record_sell(
        self,
        symbol: str,
        qty: float,
        price_brl: float,
        fee_brl: float = 0.0,
        when: datetime | None = None,
    ) -> dict:
        sym = symbol.upper()
        _validate(qty, price_brl, fee_brl)
        cur = self.positions().get(sym, AssetPosition())
        if qty > cur.qty + 1e-8:
            raise ValueError(f"Venda de {qty} {sym} maior que o saldo registrado ({cur.qty}). Registre a compra antes.")
        cost_basis = qty * cur.avg_cost_brl
        gross = qty * price_brl
        realized_pnl = gross - fee_brl - cost_basis
        ts, month = _stamp(when)
        row = {
            "timestamp_utc": ts,
            "month": month,
            "symbol": sym,
            "side": "SELL",
            "qty": round(qty, 8),
            "price_brl": round(price_brl, 4),
            "gross_brl": round(gross, 2),
            "fee_brl": round(fee_brl, 2),
            "avg_cost_brl": round(cur.avg_cost_brl, 4),
            "realized_pnl_brl": round(realized_pnl, 2),
        }
        self._append(row)
        return row

    def monthly_sales_summary(self, year_month: str) -> dict:
        """Soma vendas brutas e lucro/prejuízo realizado em R$ no mês (YYYY-MM)."""
        rows = [r for r in self._load() if r.get("side") == "SELL" and r.get("month") == year_month]
        gross_sales = round(sum(float(r["gross_brl"]) for r in rows), 2)
        realized_pnl = round(sum(float(r.get("realized_pnl_brl", 0.0)) for r in rows), 2)
        return {
            "month": year_month,
            "sell_count": len(rows),
            "gross_sales_brl": gross_sales,
            "realized_pnl_brl": realized_pnl,
            "alert_threshold_brl": self.monthly_sales_alert_brl,
            "near_or_above_alert": gross_sales >= self.monthly_sales_alert_brl,
            "positions": {k: asdict(v) for k, v in self.positions().items() if v.qty > 0},
        }
