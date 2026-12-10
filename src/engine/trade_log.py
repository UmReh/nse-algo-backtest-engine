"""Trade log: one row per trade (entry to exit), written as CSV after a run.

Built after the run from the fills the engine already records, so the event loop is untouched.
Prices and money are rounded to 2 decimals only when written; calculations keep full precision.
Net P&L here is, by construction, the same number the portfolio books for the trade (tested).
"""

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from engine.events import FillEvent, Side

if TYPE_CHECKING:  # engine imports this module (entry_risk_pct), so import it only for typing
    from engine.engine import BacktestResult

COLUMNS = ["symbol", "entry_date", "entry_price", "quantity", "stop_price", "exit_date", "exit_price",
           "exit_reason", "holding_days", "gross_pnl", "commissions", "net_pnl", "unrealised_pnl",
           "return_pct", "planned_risk_pct", "actual_risk_pct", "r_multiple"]  # fmt: skip


def entry_risk_pct(price: float, stop: float, quantity: int, equity: float) -> float:
    """Real risk of an entry in % of equity. Used by the engine's log and by this file, so they agree."""
    return (price - stop) * quantity / equity * 100


@dataclass(frozen=True)
class Trade:
    """Blank (None) means "not applicable": an open trade has no exit yet, fixed sizing has no stop."""

    symbol: str
    entry_date: date
    entry_price: float
    quantity: int
    stop_price: float | None
    exit_date: date | None
    exit_price: float | None
    exit_reason: str  # "stop", "signal" (the strategy's exit) or "open" (still held at the end)
    holding_days: (
        int  # trading BARS between the entry bar and the exit bar (or the last bar if open)
    )
    gross_pnl: float | None  # (exit - entry) x quantity; slippage is already inside the prices
    commissions: float | None  # entry + exit
    net_pnl: float | None  # gross - commissions: the realised P&L the portfolio books
    unrealised_pnl: float | None  # open trades only: (last close - entry) x qty - entry commission
    return_pct: float | None  # net P&L as % of the entry cost (entry value + entry commission)
    planned_risk_pct: float | None  # the 2% the sizing aimed for
    actual_risk_pct: float | None  # (entry - stop) x quantity / equity before the entry
    r_multiple: (
        float | None
    )  # net P&L / the rupees the stop put at risk: -1 = lost exactly the plan


def build_trades(
    result: "BacktestResult", last_prices: dict[str, float], initial_cash: float
) -> list[Trade]:
    """Pair each buy with its sell, per symbol. Raises if the fills do not pair up cleanly."""
    pf = result.portfolio
    bar_dates = [d for d, _ in pf.equity_curve]
    stop_exits = {id(f) for f in result.stop_fills}
    open_entries: dict[str, FillEvent] = {}
    trades: list[Trade] = []

    def risk_fields(entry: FillEvent, net: float | None) -> tuple:
        if entry.stop_price is None:  # fixed sizing: no stop, so no planned risk
            return None, None, None
        before = [e for d, e in pf.equity_curve if d < entry.date]
        equity = before[-1] if before else initial_cash
        at_risk = (entry.price - entry.stop_price) * entry.quantity
        r = None if net is None else net / at_risk
        return (pf.risk_per_trade * 100,
                entry_risk_pct(entry.price, entry.stop_price, entry.quantity, equity), r)  # fmt: skip

    for fill in result.fills:
        if fill.side is Side.BUY:
            if fill.symbol in open_entries:
                raise ValueError(f"second buy for {fill.symbol} while a position is open")
            open_entries[fill.symbol] = fill
            continue
        entry = open_entries.pop(fill.symbol, None)
        if entry is None or entry.quantity != fill.quantity:
            raise ValueError(f"sell of {fill.quantity} {fill.symbol} does not match an open buy")
        gross = (fill.price - entry.price) * entry.quantity
        costs = entry.commission + fill.commission
        planned, actual, r = risk_fields(entry, gross - costs)
        trades.append(Trade(
            entry.symbol, entry.date, entry.price, entry.quantity, entry.stop_price, fill.date,
            fill.price, "stop" if id(fill) in stop_exits else "signal",
            bar_dates.index(fill.date) - bar_dates.index(entry.date), gross, costs, gross - costs, None,
            (gross - costs) / (entry.price * entry.quantity + entry.commission) * 100,
            planned, actual, r,
        ))  # fmt: skip

    for symbol, entry in open_entries.items():  # still held at the end, valued at the last close
        planned, actual, _ = risk_fields(entry, None)
        unrealised = (last_prices[symbol] - entry.price) * entry.quantity - entry.commission
        trades.append(Trade(
            symbol, entry.date, entry.price, entry.quantity, entry.stop_price, None, None, "open",
            len(bar_dates) - 1 - bar_dates.index(entry.date), None, None, None, unrealised, None,
            planned, actual, None,
        ))  # fmt: skip
    return sorted(trades, key=lambda t: (t.entry_date, t.symbol))


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{round(value, 2) + 0.0:.2f}"  # + 0.0 turns -0.00 into 0.00
    return str(value)


def write_trade_log(trades: list[Trade], path: str | Path) -> None:
    """Write the CSV (header always present). "\\n" line endings give identical bytes on every OS."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(COLUMNS)
        for t in trades:
            out.writerow([_cell(getattr(t, c)) for c in COLUMNS])
