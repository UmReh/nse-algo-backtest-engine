"""CLI entry point: download (optional), check, backtest and report.

Examples:
    .venv/Scripts/python scripts/run_backtest.py RELIANCE.NS --start 2024-01-01 --end 2025-01-01
    .venv/Scripts/python scripts/run_backtest.py RELIANCE.NS TCS.NS HDFCBANK.NS INFY.NS

All logic lives in the engine package (`engine.runner.run_config`); this file only parses the
command line and prints. Failures print one clear line to stderr and return exit code 1.
"""

import argparse
import logging
import re
import sys
from collections.abc import Sequence

from engine.logging_setup import setup_logging
from engine.runner import RunConfig, RunError, RunOutput, run_config
from engine.summary import summarize
from engine.trade_log import write_trade_log


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Backtest a moving-average crossover on NSE daily data, one or several symbols."
    )
    p.add_argument(
        "symbols", nargs="+", metavar="SYMBOL", help="e.g. RELIANCE.NS (several allowed)"
    )
    p.add_argument("--start", default="2024-01-01")
    p.add_argument("--end", default="2025-01-01", help="exclusive")
    p.add_argument("--short", type=int, default=10, help="short MA window")
    p.add_argument("--long", type=int, default=30, help="long MA window")
    p.add_argument("--cash", type=float, default=100_000.0)
    p.add_argument("--sizing", choices=["fixed", "risk"], default="risk",
                   help="fixed: 10%% of equity per entry; risk: 2%% of equity at risk, stop = 2 x ATR(14)")  # fmt: skip
    p.add_argument("--risk-pct", type=float, default=2.0,
                   help="percent of equity risked per trade with --sizing risk (default 2)")  # fmt: skip
    p.add_argument("--no-stops", action="store_true",
                   help="ignore the planned stop-loss (risk sizing only), to compare with and without")  # fmt: skip
    p.add_argument("--daily-loss-limit", type=float, default=3.0,
                   help="percent: block new buys on a day that loses more than this from its starting equity; 0 = off")  # fmt: skip
    p.add_argument("--max-position", type=float, default=0.20,
                   help="risk manager cap: max value of ONE symbol's position as a fraction of equity")  # fmt: skip
    p.add_argument("--max-positions", type=int, default=3,
                   help="max number of open positions at once (several symbols); 0 = off")  # fmt: skip
    p.add_argument("--max-invested", type=float, default=60.0,
                   help="percent: max total value of all positions (plus cash reserved for pending buys) as a share of equity; 0 = off")  # fmt: skip
    p.add_argument("--slippage", choices=["flat", "vol"], default="flat",
                   help="flat: 0.05%% of the price; vol: max(0.05%%, k x ATR/close), so it grows when the stock is volatile")  # fmt: skip
    p.add_argument("--slippage-k", type=float, default=0.05,
                   help="k of the volatility model (default 0.05): slippage = k x ATR/close, never below 0.05%%")  # fmt: skip
    p.add_argument("--db", default="data/market.db")
    p.add_argument("--log-file", default="data/run.log")
    p.add_argument("--trade-log", default=None, metavar="PATH",
                   help="trade log CSV (default: data/trades_<SYMBOL>_<start>_<end>.csv, or trades_portfolio_... for several symbols)")  # fmt: skip
    p.add_argument("--offline", action="store_true", help="skip the download; use stored data only")
    return p.parse_args(argv)


def default_trade_log_path(symbols: str | Sequence[str], start: str, end: str) -> str:
    """One file per symbol set and date range, so runs do not overwrite each other."""

    def safe(s: str) -> str:
        return re.sub(r"[^A-Za-z0-9._-]", "_", s)  # e.g. ^NSEI is not a safe file name

    names = [symbols] if isinstance(symbols, str) else list(symbols)
    if len(names) == 1:
        return f"data/trades_{safe(names[0])}_{start}_{end}.csv"
    shown = names if len(names) <= 4 else [*names[:3], f"{len(names) - 3}more"]
    return f"data/trades_portfolio_{'+'.join(safe(s) for s in shown)}_{start}_{end}.csv"


def fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


def stops_text(args: argparse.Namespace) -> str:
    if args.sizing == "fixed":
        return "none (fixed sizing has no stops)"
    if args.no_stops:
        return "off (--no-stops)"
    return "on (exit at the stop, or at the open if the bar gapped below it)"


def sizing_text(args: argparse.Namespace) -> str:
    how = (f"{args.risk_pct:g}% of equity at risk per trade, stop = 2 x ATR(14)" if args.sizing == "risk"
           else "10% of equity per entry")  # fmt: skip
    return f"{args.sizing} ({how}), position cap {args.max_position:.0%} of equity"


def slippage_line(args: argparse.Namespace, out: RunOutput) -> str:
    model = ("flat 0.05% of the price" if args.slippage == "flat"
             else f"volatility model: max(0.05%, {args.slippage_k:g} x ATR/close)")  # fmt: skip
    return f"Slippage paid  {out.result.slippage_paid:>14,.2f}   ({model}; already inside the fill prices)"


def daily_limit_line(args: argparse.Namespace, out: RunOutput) -> str:
    if args.daily_loss_limit == 0:
        return "Daily loss limit            off"
    days = out.result.daily_limit_days
    shown = ", ".join(str(d) for d in days[:5]) + (" ..." if len(days) > 5 else "")
    return (f"Daily loss limit {args.daily_loss_limit:g}%: triggered on {len(days)} day(s)"
            f"{' (' + shown + ')' if days else ''}, blocked {out.result.daily_limit_blocked} buy order(s)")  # fmt: skip


def report_single(args: argparse.Namespace, out: RunOutput) -> None:
    result, trades = out.result, out.trades
    m, pf = result.metrics, result.portfolio
    symbol = out.config.symbols[0]
    bars = out.bars[symbol]
    first, last = bars["close"].iloc[0], bars["close"].iloc[-1]
    print(f"\nBacktest: {symbol}  MA {args.short}/{args.long}  {len(bars)} bars "
          f"({bars['date'].iloc[0]:%Y-%m-%d} to {bars['date'].iloc[-1]:%Y-%m-%d})")  # fmt: skip
    print(f"Start cash {args.cash:,.2f}")
    print(f"Sizing: {sizing_text(args)}")
    print(f"Stops: {stops_text(args)}\n")
    print(f"Final equity   {m.final_equity:>14,.2f}")
    print(f"Total return   {m.total_return:>14.2%}")
    print(f"Max drawdown   {m.max_drawdown:>14.2%}")
    print(f"Sharpe         {m.sharpe:>14.2f}   (annualised, risk-free = 0)")
    print(f"Closed trades  {m.num_trades:>14}   win rate {m.win_rate:.0%}")
    exits = sum(f.side.value == "SELL" for f in result.fills)
    print(f"Stop exits     {len(result.stop_fills):>14}   of {exits} exits")
    print(slippage_line(args, out))
    print(daily_limit_line(args, out))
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
        for sym, qty in pf.positions.items():
            value = qty * last
            print(f"\nOpen position: {qty} {sym} @ last close {last:.2f} = {value:,.2f} "
                  f"({value / m.final_equity:.1%} of final equity)")  # fmt: skip
            cost, stop = pf.avg_cost(sym), pf.stop_price(sym)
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


def report_portfolio(args: argparse.Namespace, out: RunOutput) -> None:
    s = summarize(out)
    m, result = s.metrics, out.result
    dates = result.portfolio.equity_curve
    names = ", ".join(result.symbols)
    print(f"\nPortfolio backtest: {len(result.symbols)} symbols ({names})  MA {args.short}/{args.long}  "
          f"{s.dates} dates ({dates[0][0]:%Y-%m-%d} to {dates[-1][0]:%Y-%m-%d})")  # fmt: skip
    print(f"Start cash {args.cash:,.2f}  (one shared cash balance)")
    print(f"Sizing: {sizing_text(args)}")
    print(f"Stops: {stops_text(args)}")
    cap = "off" if args.max_positions == 0 else str(args.max_positions)
    inv = "off" if args.max_invested == 0 else f"{args.max_invested:g}%"
    print(f"Portfolio limits: max open positions {cap}, total invested cap {inv}, "
          f"kill switch at {out.config.kill_switch:.0%} drawdown")  # fmt: skip
    print("\nPer symbol (net P&L is realised and after costs):")
    print(
        f"{'symbol':<14}{'trades':>7}{'win rate':>10}{'net P&L':>12}{'exposure':>10}{'stops':>7}{'buy&hold':>10}{'open':>7}"
    )
    for r in s.symbols:
        print(f"{r.symbol:<14}{r.trades:>7}{r.win_rate:>10.0%}{r.net_pnl:>12,.2f}{r.exposure:>10.0%}"
              f"{r.stop_exits:>7}{r.buy_and_hold:>10.2%}{r.open_shares or '-':>7}")  # fmt: skip
    print(
        f"{'(sum)':<14}{sum(r.trades for r in s.symbols):>7}{'':>10}{sum(r.net_pnl for r in s.symbols):>12,.2f}"
    )
    print("\nPortfolio totals:")
    print(f"Final equity   {m.final_equity:>14,.2f}")
    print(f"Total return   {m.total_return:>14.2%}")
    print(f"Max drawdown   {m.max_drawdown:>14.2%}")
    print(f"Sharpe         {m.sharpe:>14.2f}   (annualised, risk-free = 0)")
    print(
        f"Closed trades  {m.num_trades:>14}   win rate {m.win_rate:.0%}   stop exits {s.stop_exits}"
    )
    print(slippage_line(args, out))
    print(f"Exposure       {m.pct_bars_invested:>14.0%}   of dates with any position; on average "
          f"{m.avg_equity_invested:.1%} of equity")  # fmt: skip
    print(f"Buy and hold   {s.equal_weight_buy_and_hold:>14.2%}   (equal-weight average of the symbols; "
          "100% invested, so not like-for-like)")  # fmt: skip
    print("\nRisk events:")
    print(f"  {daily_limit_line(args, out)}")
    print(f"  Max open positions: blocked {s.position_cap_blocked} buy order(s)")
    print(f"  Total invested cap: limited {s.invested_cap_limited} buy order(s)")
    print(f"  Entries cancelled (opened at/below planned stop): {s.cancelled_entries}")
    print(f"  Kill switch: {'ON (' + s.kill_reason + ')' if s.killed else 'not triggered'}")
    open_rows = [r for r in s.symbols if r.open_shares]
    if open_rows:
        print("\nOpen positions at the end (valued at the last close, included in final equity):")
        for r in open_rows:
            print(f"  {r.symbol}: {r.open_shares} shares, unrealised P&L {r.unrealised_pnl:+,.2f}")
    print(
        f"\nTrade log written to {args.trade_log} ({len(out.trades)} trade(s) across all symbols)"
    )
    print(f"Log written to {args.log_file}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not 0 < args.short < args.long:
        return fail("need 0 < --short < --long")
    if not 0 <= args.daily_loss_limit < 100:
        return fail("need 0 <= --daily-loss-limit < 100 (percent; 0 turns it off)")
    if args.slippage_k < 0:
        return fail("need --slippage-k >= 0")
    if not 0 < args.risk_pct <= 100:
        return fail("need 0 < --risk-pct <= 100")
    if not 0 < args.max_position <= 1:
        return fail("need 0 < --max-position <= 1")
    if args.max_positions < 0:
        return fail("need --max-positions >= 0 (0 turns it off)")
    if not 0 <= args.max_invested <= 100:
        return fail("need 0 <= --max-invested <= 100 (percent; 0 turns it off)")
    config = RunConfig(
        symbols=tuple(args.symbols),
        start=args.start,
        end=args.end,
        short=args.short,
        long=args.long,
        cash=args.cash,
        sizing=args.sizing,
        risk_per_trade=args.risk_pct / 100,
        slippage=args.slippage,
        slippage_k=args.slippage_k,
        use_stops=not args.no_stops,
        max_position=args.max_position,
        daily_loss_limit=args.daily_loss_limit / 100 or None,  # 0 means off
        max_positions=args.max_positions or None,
        max_invested=args.max_invested / 100 or None,
        db=args.db,
        offline=args.offline,
    )
    setup_logging(args.log_file)
    for h in logging.getLogger("engine").handlers:  # keep the console to the report only
        if not isinstance(h, logging.FileHandler):
            h.setLevel(logging.WARNING)
    try:
        out = run_config(config)
    except RunError as e:
        return fail(str(e))

    many = len(out.config.symbols) > 1
    for symbol, added in out.downloaded.items():
        print(f"Download: {added} new rows stored for {symbol}")
    for symbol, issues in out.warnings.items():  # data-quality warnings, per symbol
        tag = f" [{symbol}]" if many else ""
        for w in issues[:5]:
            print(f"warning{tag}: {w.date} {w.kind}: {w.message}")
        if len(issues) > 5:
            print(f"warning{tag}: ... and {len(issues) - 5} more")

    args.trade_log = args.trade_log or default_trade_log_path(
        out.config.symbols, args.start, args.end
    )
    write_trade_log(out.trades, args.trade_log)
    (report_portfolio if many else report_single)(args, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
