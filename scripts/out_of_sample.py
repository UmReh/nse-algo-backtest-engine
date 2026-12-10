"""Out-of-sample check: choose the MA windows on one period, test them untouched on a later one.

Example:
    .venv/Scripts/python scripts/out_of_sample.py RELIANCE.NS
    .venv/Scripts/python scripts/out_of_sample.py RELIANCE.NS TCS.NS HDFCBANK.NS INFY.NS \
        --train-start 2023-01-01 --train-end 2024-01-01 --test-start 2024-01-01 --test-end 2025-01-01

The grid (short x long) is run on the TRAINING period only; the best pair by Sharpe is then run on the
test period. A pair picked from many tries is usually too optimistic, so the gap between the two is
the point of this script. All logic lives in engine.out_of_sample; this file parses and prints.
"""

import argparse
import logging
import sys

from engine.logging_setup import setup_logging
from engine.metrics import Metrics
from engine.out_of_sample import OOSConfig, OOSResult, Window, run_out_of_sample
from engine.runner import RunConfig, RunError


def int_list(text: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in text.replace(",", " ").split())
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"'{text}' is not a list of whole numbers") from e


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Choose MA windows in-sample, test them out-of-sample.")
    p.add_argument("symbols", nargs="+", metavar="SYMBOL")
    p.add_argument("--train-start", default="2023-01-01")
    p.add_argument("--train-end", default="2024-01-01", help="exclusive")
    p.add_argument("--test-start", default="2024-01-01")
    p.add_argument("--test-end", default="2025-01-01", help="exclusive")
    p.add_argument(
        "--shorts", type=int_list, default=(5, 10, 20), help="short windows, e.g. 5,10,20"
    )
    p.add_argument(
        "--longs", type=int_list, default=(30, 50, 100), help="long windows, e.g. 30,50,100"
    )
    p.add_argument("--cash", type=float, default=100_000.0)
    p.add_argument("--sizing", choices=["fixed", "risk"], default="risk")
    p.add_argument("--no-stops", action="store_true")
    p.add_argument("--risk-pct", type=float, default=2.0)
    p.add_argument("--max-position", type=float, default=0.20)
    p.add_argument("--max-positions", type=int, default=3, help="0 = off")
    p.add_argument("--max-invested", type=float, default=60.0, help="percent; 0 = off")
    p.add_argument("--daily-loss-limit", type=float, default=3.0, help="percent; 0 = off")
    p.add_argument("--db", default="data/market.db")
    p.add_argument("--offline", action="store_true", help="skip the download; use stored data only")
    return p.parse_args(argv)


def fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


def grid_table(result: OOSResult) -> None:
    print(
        "\nGrid on the TRAINING period only, ranked by Sharpe (ties: higher return, then smaller windows):"
    )
    print(
        f"{'rank':>4}  {'short/long':<11}{'closed':>7}{'return':>9}{'Sharpe':>8}{'max DD':>8}{'buy&hold':>10}"
    )
    for i, g in enumerate(result.grid, 1):
        mark = "  <- chosen" if g is result.best else ""
        m = g.metrics
        print(f"{i:>4}  {g.short:>4}/{g.long:<6}{m.num_trades:>7}{m.total_return:>9.2%}{m.sharpe:>8.2f}"
              f"{m.max_drawdown:>8.2%}{g.buy_and_hold:>10.2%}{mark}")  # fmt: skip
    print(
        f"Median Sharpe of the {len(result.grid)} pairs: {result.grid_median_sharpe:.2f} "
        f"(the chosen pair's {result.best.metrics.sharpe:.2f} is the best of them, which flatters it)"
    )


def side_by_side(result: OOSResult) -> None:
    c = result.config
    a, b = result.best.metrics, result.out_of_sample.result.metrics
    rows: list[tuple[str, str, str]] = [
        ("Final equity", f"{a.final_equity:,.2f}", f"{b.final_equity:,.2f}"),
        ("Total return", f"{a.total_return:.2%}", f"{b.total_return:.2%}"),
        ("Max drawdown", f"{a.max_drawdown:.2%}", f"{b.max_drawdown:.2%}"),
        ("Sharpe", f"{a.sharpe:.2f}", f"{b.sharpe:.2f}"),
        ("Closed trades", str(a.num_trades), str(b.num_trades)),
        ("Win rate", f"{a.win_rate:.0%}", f"{b.win_rate:.0%}"),
        ("Exposure (dates invested)", exposure(a), exposure(b)),
        (
            "Buy and hold (equal weight)",
            f"{result.best.buy_and_hold:.2%}",
            f"{result.out_of_sample_buy_and_hold:.2%}",
        ),
    ]
    print(f"\nThe chosen pair {result.best.short}/{result.best.long}, side by side:")
    print(f"{'':<30}{'IN-SAMPLE':>16}{'OUT-OF-SAMPLE':>16}")
    print(f"{'':<30}{c.train.start + ' to':>16}{c.test.start + ' to':>16}")
    print(f"{'':<30}{c.train.end:>16}{c.test.end:>16}")
    for name, left, right in rows:
        print(f"{name:<30}{left:>16}{right:>16}")


def exposure(m: Metrics) -> str:
    return "n/a" if m.pct_bars_invested is None else f"{m.pct_bars_invested:.0%}"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    for name, value in (("--max-position", args.max_position), ("--risk-pct", args.risk_pct / 100)):
        if not 0 < value <= 1:
            return fail(
                f"need {name} to be above 0 and at most {'1' if name == '--max-position' else '100'}"
            )
    if (
        args.max_positions < 0
        or not 0 <= args.max_invested <= 100
        or not 0 <= args.daily_loss_limit < 100
    ):
        return fail(
            "need --max-positions >= 0, 0 <= --max-invested <= 100 and 0 <= --daily-loss-limit < 100"
        )
    base = RunConfig(
        symbols=tuple(args.symbols),
        cash=args.cash,
        sizing=args.sizing,
        risk_per_trade=args.risk_pct / 100,
        use_stops=not args.no_stops,
        max_position=args.max_position,
        daily_loss_limit=args.daily_loss_limit / 100 or None,
        max_positions=args.max_positions or None,
        max_invested=args.max_invested / 100 or None,
        db=args.db,
        offline=args.offline,
    )
    config = OOSConfig(
        base=base,
        train=Window(args.train_start, args.train_end),
        test=Window(args.test_start, args.test_end),
        shorts=args.shorts,
        longs=args.longs,
    )
    setup_logging(level=logging.ERROR)  # many runs: keep the console to the report
    try:
        result = run_out_of_sample(config)
    except RunError as e:
        return fail(str(e))

    names = ", ".join(result.in_sample.result.symbols)
    print(f"Out-of-sample check: {names}")
    print(
        f"Choose on {args.train_start} to {args.train_end}, then test untouched on {args.test_start} to {args.test_end}."
    )
    grid_table(result)
    side_by_side(result)
    print(f"\nSharpe: {result.best.metrics.sharpe:.2f} in-sample -> {result.out_of_sample.result.metrics.sharpe:.2f} "
          f"out-of-sample (drop {result.sharpe_drop:.2f}).")  # fmt: skip
    if result.warnings:
        print("\nWARNING: possible overfitting")
        for w in result.warnings:
            print(f"  - {w}")
    else:
        print(
            "\nNo overfitting warning (the Sharpe drop is within the limit and the result did not flip from profit to loss)."
        )
    print(
        "\nNotes: every run starts cold (long windows spend their first bars warming up); one test period is one sample,"
    )
    print(
        "so even a pass is weak evidence. Risk events (kill switch, limits) are not listed here: use run_backtest.py."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
