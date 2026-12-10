"""CLI entry point: download (optional), check, backtest and report.

Example:
    .venv/Scripts/python scripts/run_backtest.py RELIANCE.NS --start 2024-01-01 --end 2025-01-01

All logic lives in the engine package; this file only connects it. Failures print one clear
line to stderr and return exit code 1 (no tracebacks).
"""

import argparse
import logging
import re
import sqlite3
import sys
from pathlib import Path

from engine.data.ingest import ingest
from engine.data.quality import check_bars, load_bars
from engine.engine import BacktestResult, run_backtest
from engine.logging_setup import setup_logging
from engine.risk.manager import RiskManager
from engine.strategy.ma_crossover import MACrossover
from engine.trade_log import Trade, build_trades, write_trade_log


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Backtest a moving-average crossover on NSE daily data."
    )
    p.add_argument("symbol", help="e.g. RELIANCE.NS")
    p.add_argument("--start", default="2024-01-01")
    p.add_argument("--end", default="2025-01-01", help="exclusive")
    p.add_argument("--short", type=int, default=10, help="short MA window")
    p.add_argument("--long", type=int, default=30, help="long MA window")
    p.add_argument("--cash", type=float, default=100_000.0)
    p.add_argument("--sizing", choices=["fixed", "risk"], default="risk",
                   help="fixed: 10%% of equity per entry; risk: 2%% of equity at risk, stop = 2 x ATR(14)")  # fmt: skip
    p.add_argument("--no-stops", action="store_true",
                   help="ignore the planned stop-loss (risk sizing only), to compare with and without")  # fmt: skip
    p.add_argument("--daily-loss-limit", type=float, default=3.0,
                   help="percent: block new buys on a day that loses more than this from its starting equity; 0 = off")  # fmt: skip
    p.add_argument("--max-position", type=float, default=0.20,
                   help="risk manager cap: max position value as a fraction of equity")  # fmt: skip
    p.add_argument("--db", default="data/market.db")
    p.add_argument("--log-file", default="data/run.log")
    p.add_argument("--trade-log", default=None, metavar="PATH",
                   help="trade log CSV (default: data/trades_<SYMBOL>_<start>_<end>.csv)")  # fmt: skip
    p.add_argument("--offline", action="store_true", help="skip the download; use stored data only")
    return p.parse_args(argv)


def default_trade_log_path(symbol: str, start: str, end: str) -> str:
    """One file per symbol and date range, so runs do not overwrite each other."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", symbol)  # e.g. ^NSEI is not a safe file name
    return f"data/trades_{safe}_{start}_{end}.csv"


def fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


def report(args: argparse.Namespace, result: BacktestResult, bars, trades: list[Trade]) -> None:
    m, pf = result.metrics, result.portfolio
    first, last = bars["close"].iloc[0], bars["close"].iloc[-1]
    print(f"\nBacktest: {args.symbol}  MA {args.short}/{args.long}  {len(bars)} bars "
          f"({bars['date'].iloc[0]:%Y-%m-%d} to {bars['date'].iloc[-1]:%Y-%m-%d})")  # fmt: skip
    how = ("2% of equity at risk per trade, stop = 2 x ATR(14)" if args.sizing == "risk"
           else "10% of equity per entry")  # fmt: skip
    print(f"Start cash {args.cash:,.2f}")
    print(f"Sizing: {args.sizing} ({how}), position cap {args.max_position:.0%} of equity")
    if args.sizing == "fixed":
        stops = "none (fixed sizing has no stops)"
    elif args.no_stops:
        stops = "off (--no-stops)"
    else:
        stops = "on (exit at the stop, or at the open if the bar gapped below it)"
    print(f"Stops: {stops}\n")
    print(f"Final equity   {m.final_equity:>14,.2f}")
    print(f"Total return   {m.total_return:>14.2%}")
    print(f"Max drawdown   {m.max_drawdown:>14.2%}")
    print(f"Sharpe         {m.sharpe:>14.2f}   (annualised, risk-free = 0)")
    print(f"Closed trades  {m.num_trades:>14}   win rate {m.win_rate:.0%}")
    exits = sum(f.side.value == "SELL" for f in result.fills)
    print(f"Stop exits     {len(result.stop_fills):>14}   of {exits} exits")
    if args.daily_loss_limit == 0:
        print("Daily loss limit            off")
    else:
        days = result.daily_limit_days
        shown = ", ".join(str(d) for d in days[:5]) + (" ..." if len(days) > 5 else "")
        print(f"Daily loss limit {args.daily_loss_limit:g}%: triggered on {len(days)} day(s)"
              f"{' (' + shown + ')' if days else ''}, blocked {result.daily_limit_blocked} buy order(s)")  # fmt: skip
    if result.cancelled_entries:
        print(
            f"Entries cancelled {result.cancelled_entries:>11}   (opened at/below the planned stop: no fill, no cost)"
        )
    print(f"Buy and hold   {last / first - 1:>14.2%}   (context: same bars, no strategy)")
    print(f"Exposure       {m.pct_bars_invested:>14.0%}   of bars invested; on average "
          f"{m.avg_equity_invested:.1%} of equity")  # fmt: skip
    print("               (buy-and-hold is 100% invested, so it is not a like-for-like comparison)")
    print("\nClosed-trade P&L (after costs):", [round(t, 2) for t in pf.closed_trades])
    print(f"\n{'date':<12}{'side':<6}{'qty':>5}{'price':>12}{'commission':>12}")
    for f in result.fills:
        tag = "  (stop)" if any(f is x for x in result.stop_fills) else ""
        print(
            f"{f.date!s:<12}{f.side.value:<6}{f.quantity:>5}{f.price:>12.2f}{f.commission:>12.2f}{tag}"
        )
    if pf.positions:
        for symbol, qty in pf.positions.items():
            value = qty * last
            print(f"\nOpen position: {qty} {symbol} @ last close {last:.2f} = {value:,.2f} "
                  f"({value / m.final_equity:.1%} of final equity)")  # fmt: skip
            cost, stop = pf.avg_cost(symbol), pf.stop_price(symbol)
            unrealised = qty * (last - cost)
            stop_text = "none" if stop is None else f"{stop:.2f}"
            print(f"  average cost {cost:.2f} (incl. buy commission), stop {stop_text}, "
                  f"unrealised P&L {unrealised:+,.2f} (before the exit costs still to pay)")  # fmt: skip
        print("  (included in final equity, but not counted in closed trades or win rate)")
    else:
        print("\nOpen position: none")
    print(
        f"\nTrade log written to {args.trade_log} ({len(trades)} trade(s); see the README column guide)"
    )
    print(f"Log written to {args.log_file}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        strategy = MACrossover(args.short, args.long)
    except ValueError:
        return fail("need 0 < --short < --long")
    if not 0 <= args.daily_loss_limit < 100:
        return fail("need 0 <= --daily-loss-limit < 100 (percent; 0 turns it off)")
    try:
        risk = RiskManager(
            max_position_pct=args.max_position,
            daily_loss_limit=args.daily_loss_limit / 100 or None,  # 0 means off
        )
    except ValueError:
        return fail("need 0 < --max-position <= 1")
    if not args.offline:
        try:
            added = ingest(args.symbol, args.start, args.end, args.db)
        except Exception as e:  # noqa: BLE001  (CLI boundary: any download error becomes one line)
            return fail(f"download failed: {e}")
        print(f"Download: {added} new rows stored for {args.symbol}")
    if not Path(args.db).exists():
        return fail(f"no database at {args.db} (run without --offline to download)")
    try:
        with sqlite3.connect(args.db) as conn:
            bars = load_bars(conn, args.symbol)
    except sqlite3.Error as e:
        return fail(f"cannot read {args.db}: {e}")
    bars = bars[(bars["date"] >= args.start) & (bars["date"] < args.end)].reset_index(drop=True)
    if bars.empty:
        return fail(f"no data for {args.symbol} between {args.start} and {args.end}")

    warnings = [i for i in check_bars(bars) if i.severity == "warning"]
    for w in warnings[:5]:
        print(f"warning: {w.date} {w.kind}: {w.message}")
    if len(warnings) > 5:
        print(f"warning: ... and {len(warnings) - 5} more")

    setup_logging(args.log_file)
    for h in logging.getLogger("engine").handlers:  # keep the console to the report only
        if not isinstance(h, logging.FileHandler):
            h.setLevel(logging.WARNING)
    try:
        result = run_backtest(
            args.symbol,
            bars,
            strategy,
            args.cash,
            risk=risk,
            sizing=args.sizing,
            use_stops=not args.no_stops,
        )
        trades = build_trades(result, {args.symbol: float(bars["close"].iloc[-1])}, args.cash)
    except ValueError as e:
        return fail(str(e))  # e.g. "bad data for X: high_below_low on 2024-01-25"
    args.trade_log = args.trade_log or default_trade_log_path(args.symbol, args.start, args.end)
    write_trade_log(trades, args.trade_log)
    report(args, result, bars, trades)
    return 0


if __name__ == "__main__":
    sys.exit(main())
