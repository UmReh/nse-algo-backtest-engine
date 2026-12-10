"""One-off, idempotent clean-up: round stored open/high/low/close to 2 decimals.

Older ingests kept Yahoo's float32-widened values (1460.10 stored as 1460.0999755859375).
New ingests already round (see fetch_bars); this fixes rows stored before that change.
Safe to run any number of times: the second run changes 0 rows.

Usage: .venv/Scripts/python scripts/normalise_prices.py [--db data/market.db]
"""

import argparse
import sqlite3
import sys
from pathlib import Path

PRICES = ["open", "high", "low", "close"]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Round stored prices to 2 decimals.")
    p.add_argument("--db", default="data/market.db")
    args = p.parse_args(argv)
    if not Path(args.db).exists():
        print(f"error: no database at {args.db}", file=sys.stderr)
        return 1
    differs = " OR ".join(f"{c} != ROUND({c}, 2)" for c in PRICES)  # only touch rows that need it
    sets = ", ".join(f"{c} = ROUND({c}, 2)" for c in PRICES)
    with sqlite3.connect(args.db) as conn:
        changed = conn.execute(f"UPDATE bars SET {sets} WHERE {differs}").rowcount
    print(f"rows changed: {changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
