"""Throwaway demo (not part of the v0 chunks): download a symbol and show what is stored.

Usage: .venv\\Scripts\\python scripts\\demo.py [SYMBOL] [START] [END]
Run it twice to watch ingestion stay idempotent (second run adds 0 rows).
"""

import sqlite3
import sys

sys.path.insert(0, "src")
from engine.data.ingest import ingest

symbol, start, end = (
    sys.argv[1:] + ["RELIANCE.NS", "2024-01-01", "2025-01-01"][len(sys.argv) - 1 :]
)[:3]
DB = "data/market.db"

print(f"Downloading {symbol} {start} -> {end} ...")
added = ingest(symbol, start, end, DB)
print(f"New rows added this run: {added}")

with sqlite3.connect(DB) as conn:
    rows = conn.execute(
        "SELECT date, open, high, low, close, volume FROM bars WHERE symbol=? ORDER BY date",
        (symbol,),
    ).fetchall()

print(f"Rows stored for {symbol}: {len(rows)}  ({rows[0][0]} to {rows[-1][0]})\n")
print(f"{'date':<12}{'open':>9}{'high':>9}{'low':>9}{'close':>9}{'volume':>12}")
for d, o, h, lo, c, v in rows[:5] + rows[-5:]:
    print(f"{d:<12}{o:>9.2f}{h:>9.2f}{lo:>9.2f}{c:>9.2f}{v:>12,}")

closes = [r[4] for r in rows]
lo, hi = min(closes), max(closes)
print(f"\nClose range: {lo:.2f} to {hi:.2f}")
step = max(1, len(closes) // 60)
bars = "▁▂▃▄▅▆▇█"
print("".join(bars[int((c - lo) / (hi - lo or 1) * 7)] for c in closes[::step]))
