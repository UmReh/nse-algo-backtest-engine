"""Download daily bars from yfinance into SQLite.

Backtests read only from the database, never the network, so a run is repeatable.
We store Yahoo's `Close` (auto_adjust=False), which is adjusted for splits and bonuses
(e.g. RELIANCE's 1:1 bonus in Oct 2024 is already applied to earlier prices) but NOT for
dividends. So share counts differ from what was really tradeable; returns and signals are fine.
"""

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pandas as pd

PRICES = ["open", "high", "low", "close"]
COLUMNS = [*PRICES, "volume"]


def init_db(conn: sqlite3.Connection) -> None:
    """Create the bars table. The (symbol, date) key is what makes ingest idempotent."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS bars (
            symbol TEXT NOT NULL, date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL, volume INTEGER,
            PRIMARY KEY (symbol, date))"""
    )


def _yfinance():
    """Imported on first use, so a deployment that only reads stored data (the public demo) does not
    need yfinance and its dependencies at all."""
    import yfinance

    return yfinance


def fetch_bars(symbol: str, start: str, end: str) -> pd.DataFrame:
    """Fetch daily bars; return lowercase OHLCV columns indexed by calendar date."""
    raw = _yfinance().Ticker(symbol).history(start=start, end=end, auto_adjust=False)
    df = raw.rename(columns=str.lower)[COLUMNS]
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    # Yahoo delivers prices that are float32 values widened to float64 (1460.10 arrives as
    # 1460.0999755859375). NSE ticks are 0.05 (0.01 for some stocks), so 2 decimals loses nothing real.
    df[PRICES] = df[PRICES].round(2)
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
