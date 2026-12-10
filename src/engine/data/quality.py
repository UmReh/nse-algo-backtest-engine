"""Data quality checks for stored bars.

Checks only report; they never repair. Silently fixing data hides problems and changes
results, and auto-filling gaps would invent prices. The caller decides what to do.

Shortcut: no NSE holiday calendar. A gap is any jump over `max_gap_days` calendar days,
so a long exchange closure would be flagged too. Upgrade if that becomes noisy.
"""

import sqlite3
from dataclasses import dataclass

import pandas as pd

PRICES = ["open", "high", "low", "close"]


@dataclass(frozen=True)
class Issue:
    """One problem found. 'error' = do not trade on this; 'warning' = look before trusting."""

    kind: str
    severity: str
    date: str
    message: str


def load_bars(conn: sqlite3.Connection, symbol: str) -> pd.DataFrame:
    """Read one symbol's bars, oldest first, with `date` as a datetime column."""
    return pd.read_sql_query(
        "SELECT date, open, high, low, close, volume FROM bars WHERE symbol=? ORDER BY date",
        conn,
        params=(symbol,),
        parse_dates=["date"],
    )


def check_bars(df: pd.DataFrame, max_gap_days: int = 5, max_move: float = 0.20) -> list[Issue]:
    """Return every issue found in a bars DataFrame (columns: date, open..close, volume)."""
    issues: list[Issue] = []

    def add(rows: pd.DataFrame, kind: str, severity: str, message: str) -> None:
        issues.extend(Issue(kind, severity, d.strftime("%Y-%m-%d"), message) for d in rows["date"])

    add(
        df[df.duplicated("date", keep="first")], "duplicate", "error", "date appears more than once"
    )
    add(df[(df[PRICES] <= 0).any(axis=1)], "bad_price", "error", "price is zero or negative")
    add(df[df["volume"] < 0], "bad_volume", "error", "volume is negative")
    add(df[df["high"] < df["low"]], "high_below_low", "error", "high is below low")
    outside = df[["open", "close"]].lt(df["low"], axis=0) | df[["open", "close"]].gt(
        df["high"], axis=0
    )
    add(
        df[outside.any(axis=1) & (df["high"] >= df["low"])],
        "outside_range",
        "error",
        "open or close is outside the high-low range",
    )

    clean = df.drop_duplicates("date").sort_values("date")
    gap = clean["date"].diff().dt.days > max_gap_days
    add(clean[gap], "gap", "warning", f"more than {max_gap_days} calendar days since previous bar")
    move = clean["close"].pct_change().abs() > max_move
    add(clean[move], "big_move", "warning", f"close moved more than {max_move:.0%} in one day")
    return issues
