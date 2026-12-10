"""What is stored in the database: one row per symbol with its row count and date range.

The web API uses this to offer the symbols that already have data, so it never writes SQL itself.
"""

import sqlite3
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SymbolInfo:
    symbol: str
    rows: int
    first_date: str  # ISO date of the first stored bar
    last_date: str  # ISO date of the last stored bar


def list_symbols(db_path: str | Path) -> list[SymbolInfo]:
    """Stored symbols in alphabetical order. A missing database or an empty one gives an empty list."""
    if not Path(db_path).exists():
        return []
    with sqlite3.connect(db_path) as conn:
        try:
            rows = conn.execute(
                "SELECT symbol, COUNT(*), MIN(date), MAX(date) FROM bars GROUP BY symbol ORDER BY symbol"
            ).fetchall()
        except sqlite3.OperationalError:  # the file exists but has no bars table yet
            return []
    return [SymbolInfo(*r) for r in rows]


def load_symbol_bars(db_path: str | Path, symbol: str):
    """All stored bars of one symbol as a DataFrame (empty if there are none or no database)."""
    import pandas as pd

    from engine.data.quality import load_bars

    if not Path(db_path).exists():
        return pd.DataFrame()
    with sqlite3.connect(db_path) as conn:
        try:
            return load_bars(conn, symbol)
        except (sqlite3.OperationalError, pd.errors.DatabaseError):
            return pd.DataFrame()
