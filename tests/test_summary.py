import pytest

from engine.engine import run_portfolio
from engine.execution.sim_broker import SimBroker
from engine.runner import RunConfig, RunOutput
from engine.summary import summarize
from engine.trade_log import build_trades
from test_multi_symbol import PLANS, A, B, factory, frame


def story_output(**kw) -> RunOutput:
    bars = {"A": frame(A), "B": frame(B)}
    result = run_portfolio(bars, factory(PLANS), broker=SimBroker(0, 0, 0), **kw)
    last = {s: float(df["close"].iloc[-1]) for s, df in bars.items()}
    trades = build_trades(result, last, 100_000)
    return RunOutput(RunConfig(symbols=("A", "B")), result, trades, bars)


def test_two_symbol_story_summary_checked_by_hand():
    s = summarize(story_output())
    a, b = s.symbols
    # A: bought 100 at 102, sold at 108 (+600), held at the close of dates 1 and 2 of 5 -> 40%
    # B: bought 192 at 53, sold at 57 (+768), held at the close of dates 2 and 3 of 5 -> 40%
    assert (a.symbol, a.trades, a.net_pnl, a.win_rate, a.exposure) == ("A", 1, 600, 1.0, 0.4)
    assert (b.symbol, b.trades, b.net_pnl, b.win_rate, b.exposure) == ("B", 1, 768, 1.0, 0.4)
    assert (a.stop_exits, a.open_shares, a.commissions) == (0, 0, 0)
    assert a.buy_and_hold == pytest.approx(0.08) and b.buy_and_hold == pytest.approx(
        0.14
    )  # 108/100, 57/50
    assert s.equal_weight_buy_and_hold == pytest.approx(0.11)
    assert s.metrics.pct_bars_invested == 0.6  # some position on dates 1, 2, 3: 3 of 5 dates
    assert s.dates == 5 and not s.killed and s.position_cap_blocked == 0


def test_per_symbol_numbers_add_up_to_the_portfolio():
    out = story_output()
    s = summarize(out)
    assert sum(r.trades for r in s.symbols) == s.metrics.num_trades == 2
    assert sum(r.net_pnl for r in s.symbols) == pytest.approx(
        sum(out.result.portfolio.closed_trades)
    )
    unrealised = sum(r.unrealised_pnl for r in s.symbols)
    assert s.metrics.final_equity - 100_000 == pytest.approx(
        sum(r.net_pnl for r in s.symbols) + unrealised
    )


def test_final_equity_identity_holds_with_costs_and_open_positions():
    # A is held at the end (no exit planned) and costs are on: closed net + unrealised must still equal the gain
    bars = {"A": frame(A), "B": frame(B)}
    result = run_portfolio(
        bars, factory({"A": {0: PLANS["A"][0]}, "B": PLANS["B"]})
    )  # default costs
    last = {s: float(df["close"].iloc[-1]) for s, df in bars.items()}
    out = RunOutput(
        RunConfig(symbols=("A", "B")), result, build_trades(result, last, 100_000), bars
    )
    s = summarize(out)
    assert [r.open_shares for r in s.symbols] == [100, 0]
    gain = s.metrics.final_equity - 100_000
    assert gain == pytest.approx(
        sum(r.net_pnl for r in s.symbols) + sum(r.unrealised_pnl for r in s.symbols)
    )
    assert s.symbols[0].exposure == pytest.approx(
        4 / 5
    )  # A held at the close of dates 1..4 (still open)


def test_portfolio_exposure_matches_the_dates_rebuilt_from_the_trades():
    out = story_output()
    dates = [d for d, _ in out.result.portfolio.equity_curve]
    held_dates = set()
    for t in out.trades:  # independent of summarize(): rebuild from entry and exit dates
        last = dates.index(t.exit_date) if t.exit_date else len(dates)
        held_dates |= set(range(dates.index(t.entry_date), last))
    assert len(held_dates) / len(dates) == out.result.metrics.pct_bars_invested


def test_csv_net_pnl_sums_across_symbols_equal_the_portfolios_closed_trades():
    out = story_output()
    closed = [t for t in out.trades if t.exit_reason != "open"]
    assert sum(t.net_pnl for t in closed) == pytest.approx(sum(out.result.portfolio.closed_trades))
    assert {t.symbol for t in closed} == {"A", "B"}
