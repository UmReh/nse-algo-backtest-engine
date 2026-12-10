"""Build the read-only database the public demo ships with.

Downloads daily bars from Yahoo (yfinance) for four NSE stocks, checks that the download is complete,
and writes ONE SQLite file (default api/market.db) that is then made read-only. It runs during the
deployment build, so price data is fetched fresh there and is never stored in git (*.db is ignored).

If Yahoo blocks or throttles the build machine the script exits with an error instead of shipping
an empty or partial database; the fallback is to upload a snapshot to the host's blob storage.

Usage:  PYTHONPATH=src python scripts/build_demo_data.py [--out api/market.db]
"""

import argparse
import contextlib
import os
import sqlite3
import stat
import sys
import traceback
from datetime import date, timedelta
from pathlib import Path

SYMBOLS = ("RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS")
START, END = "2023-01-01", "2025-01-01"  # END is exclusive
MIN_ROWS = 400  # two years of NSE daily bars is about 490
SLACK_DAYS = 15  # the first/last stored bar may be this far from the requested edges (holidays)


def verify(db_path: str | Path, symbols=SYMBOLS, start=START, end=END) -> list[str]:
    """Problems that make the database unfit to ship: a missing symbol, too few rows, a window that
    does not reach the requested dates, or a data-quality error. Empty list = good."""
    from engine.data.quality import check_bars, load_bars

    problems = []
    latest_ok = date.fromisoformat(end) - timedelta(days=SLACK_DAYS)
    earliest_ok = date.fromisoformat(start) + timedelta(days=SLACK_DAYS)
    with contextlib.closing(
        sqlite3.connect(db_path)
    ) as conn:  # close: Windows keeps the file locked
        for symbol in symbols:
            bars = load_bars(conn, symbol)
            if len(bars) < MIN_ROWS:
                problems.append(f"{symbol}: only {len(bars)} rows (need at least {MIN_ROWS})")
                continue
            if date.fromisoformat(str(bars["date"].iloc[0])[:10]) > earliest_ok:
                problems.append(
                    f"{symbol}: data starts {bars['date'].iloc[0]}, after {earliest_ok}"
                )
            if date.fromisoformat(str(bars["date"].iloc[-1])[:10]) < latest_ok:
                problems.append(f"{symbol}: data ends {bars['date'].iloc[-1]}, before {latest_ok}")
            errors = [i for i in check_bars(bars) if i.severity == "error"]
            if errors:
                problems.append(
                    f"{symbol}: {len(errors)} data-quality error(s), first: {errors[0]}"
                )
    return problems


def build(out: Path, symbols=SYMBOLS, start=START, end=END) -> list[str]:
    from engine.data.ingest import ingest

    if out.exists():
        out.chmod(stat.S_IWRITE | stat.S_IREAD)
        out.unlink()
    for symbol in symbols:
        rows = ingest(symbol, start, end, out)
        print(f"  {symbol}: {rows} rows stored")
    problems = verify(out, symbols, start, end)
    if problems:
        return problems
    with contextlib.closing(sqlite3.connect(out)) as conn:
        conn.execute("VACUUM")
    out.chmod(stat.S_IREAD)  # read-only: the demo never writes
    return []


NETWORK_MODULES = {
    "requests",
    "curl_cffi",
    "urllib",
    "urllib3",
    "http",
    "socket",
    "ssl",
    "yfinance",
}


def is_network_error(error: BaseException) -> bool:
    """True for connection/HTTP failures, the only case where "Yahoo may be blocking" is honest."""
    if isinstance(error, (ConnectionError, TimeoutError)):
        return True
    return type(error).__module__.split(".")[0] in NETWORK_MODULES


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="api/market.db")
    out = Path(parser.parse_args().out)
    print(f"Downloading {', '.join(SYMBOLS)} for {START} to {END} (exclusive) into {out}")
    blocked_possible = True  # incomplete data (the checks in verify) can mean Yahoo throttled us
    try:
        problems = build(out)
    except Exception as e:  # noqa: BLE001  (network blocked, throttled, bad response: report, do not crash)
        blocked_possible = is_network_error(e)
        what = f"{type(e).__name__}: {e}"
        if blocked_possible:
            problems = [f"download failed (Yahoo may be blocking this machine): {what}"]
        else:
            traceback.print_exc()
            problems = [f"the build step itself failed: {what}"]
    if problems:
        print("\nThe demo database is NOT usable:", *problems, sep="\n  - ", file=sys.stderr)
        if blocked_possible:
            print("Fallback: upload a snapshot of the database to blob storage.", file=sys.stderr)
        if out.exists():
            out.chmod(stat.S_IWRITE | stat.S_IREAD)
            out.unlink()
        return 1
    print(f"\nOK: {out} ({os.path.getsize(out) / 1024:.0f} KB), read-only")
    return 0


if __name__ == "__main__":
    sys.exit(main())
