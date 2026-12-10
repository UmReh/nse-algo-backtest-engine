"""Download daily bars from yfinance into SQLite.

Backtests read only from the database, never the network, so a run is repeatable.
Prices are stored unadjusted (auto_adjust=False): adjusted prices bake dividends
and splits into history and can distort a simple backtest.
"""

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import yfinance as yf

COLUMNS = ["open", "high", "low", "close", "volume"]


def init_db(conn: sqlite3.Connection) -> None:
    """Create the bars table. The (symbol, date) key is what makes ingest idempotent."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS bars (
            symbol TEXT NOT NULL, date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL, volume INTEGER,
            PRIMARY KEY (symbol, date))"""
    )


def fetch_bars(symbol: str, start: str, end: str) -> pd.DataFrame:
    """Fetch daily bars; return lowercase OHLCV columns indexed by calendar date."""
    raw = yf.Ticker(symbol).history(start=start, end=end, auto_adjust=False)
    df = raw.rename(columns=str.lower)[COLUMNS]
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    return df


def save_bars(conn: sqlite3.Connection, symbol: str, df: pd.DataFrame) -> int:
    """Insert new rows, skip existing ones, drop rows with NaN. Returns rows added."""
    before = conn.total_changes
    rows = [
        # float(): sqlite3 stores numpy integers as raw bytes, which breaks reads later
        (
            symbol,
            d.strftime("%Y-%m-%d"),
            float(r.open),
            float(r.high),
            float(r.low),
            float(r.close),
            int(r.volume),
        )
        for d, r in df.dropna(subset=COLUMNS).iterrows()
    ]
    conn.executemany("INSERT OR IGNORE INTO bars VALUES (?,?,?,?,?,?,?)", rows)
    conn.commit()
    return conn.total_changes - before


def ingest(
    symbol: str,
    start: str,
    end: str,
    db_path: str | Path = "data/market.db",
    fetch: Callable[[str, str, str], pd.DataFrame] = fetch_bars,
) -> int:
    """Download and store one symbol. `fetch` is injectable so tests need no network."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        init_db(conn)
        return save_bars(conn, symbol, fetch(symbol, start, end))
