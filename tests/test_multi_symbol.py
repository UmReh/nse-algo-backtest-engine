import json
import logging
from datetime import date, timedelta

import pandas as pd
import pytest

from engine.engine import run_backtest, run_portfolio
from engine.events import SignalEvent, SignalType
from engine.execution.sim_broker import SimBroker
from engine.logging_setup import setup_logging
from engine.risk.manager import RiskManager
from engine.strategy.base import Strategy
from test_engine import ZIGZAG, stop_run

D0 = date(2024, 1, 1)
LONG, EXIT = SignalType.LONG, SignalType.EXIT


def day(i: int) -> date:
    return D0 + timedelta(days=i)


def frame(rows: dict[int, tuple]) -> pd.DataFrame:
    """rows: {day index: (open, high, low, close)}. A missing index means no bar that day."""
    data = [(day(i), *r, 100) for i, r in sorted(rows.items())]
    out = pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "volume"])
    return out.assign(date=lambda d: pd.to_datetime(d["date"]))


class Plan(Strategy):
    """Emits the planned signal on the planned day indexes."""

    def __init__(self, plan: dict[int, SignalType]) -> None:
        self.plan = {day(i): s for i, s in plan.items()}

    def on_bar(self, bar):
        s = self.plan.get(bar.date)
        return SignalEvent(bar.symbol, bar.date, s) if s else None


def factory(plans: dict[str, dict[int, SignalType]]):
    return lambda symbol: Plan(plans.get(symbol, {}))


@pytest.fixture(autouse=True)
def close_handlers():
    yield
    root = logging.getLogger("engine")
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()


def read_log(path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


# ---- the hand-checked two-symbol story (zero costs, fixed sizing = 10% of equity per entry)
A = {0: (100, 101, 99, 100), 1: (102, 106, 101, 105), 2: (105, 111, 104, 110),
     3: (108, 109, 107, 108), 4: (108, 109, 107, 108)}  # fmt: skip
B = {0: (50, 51, 49, 50), 1: (50, 53, 49, 52), 2: (53, 56, 52, 55),
     3: (55, 57, 54, 56), 4: (57, 58, 56, 57)}  # fmt: skip
PLANS = {"A": {0: LONG, 2: EXIT}, "B": {1: LONG, 3: EXIT}}


def story(a=A, b=B, **kw):
    return run_portfolio(
        {"A": frame(a), "B": frame(b)}, factory(PLANS), broker=SimBroker(0, 0, 0), **kw
    )


def test_two_symbol_story_checked_by_hand():
    r = story()
    # A: signal day 0 (equity 100,000 -> 10,000 / 100 = 100 shares), bought day-1 open 102.
    # B: signal day 1 (equity 89,800 + 100 x 105 = 100,300 -> 10,030 // 52 = 192 shares), bought day-2 open 53.
    # A: EXIT signal day 2, sold day-3 open 108.  B: EXIT signal day 3, sold day-4 open 57.
    assert [(f.symbol, f.side.value, f.quantity, f.price, f.date) for f in r.fills] == [
        ("A", "BUY", 100, 102, day(1)),
        ("B", "BUY", 192, 53, day(2)),
        ("A", "SELL", 100, 108, day(3)),
        ("B", "SELL", 192, 57, day(4)),
    ]
    assert r.portfolio.closed_trades == [600, 768]  # A: (108-102) x 100; B: (57-53) x 192
    assert r.portfolio.cash == 101_368 and r.portfolio.positions == {}
    assert r.metrics.final_equity == 101_368 and r.symbols == ["A", "B"]


def test_one_equity_point_per_date_not_per_bar():
    r = story()
    assert [d for d, _ in r.portfolio.equity_curve] == [day(i) for i in range(5)]
    # day 1: cash 89,800 + A 100 x 105.  day 2: cash 79,624 + A 100 x 110 + B 192 x 55.
    # day 3: A sold (cash 90,424) + B 192 x 56.  day 4: B sold.
    assert [e for _, e in r.portfolio.equity_curve] == [100_000, 100_300, 101_184, 101_176, 101_368]
    assert r.metrics.pct_bars_invested == 0.6  # invested on dates 1, 2 and 3 of 5


def test_single_symbol_wrapper_gives_the_same_result_as_the_portfolio_loop():
    plan = Plan({0: LONG, 2: EXIT})
    one = run_backtest("A", frame(A), plan, broker=SimBroker(0, 0, 0))
    same = run_portfolio(
        {"A": frame(A)}, lambda s: Plan({0: LONG, 2: EXIT}), broker=SimBroker(0, 0, 0)
    )
    assert one.fills == same.fills and one.portfolio.equity_curve == same.portfolio.equity_curve


# ---- shared cash
FLAT_A = {i: (100, 101, 99, 100) for i in range(4)}
FLAT_B = {i: (50, 51, 49, 50) for i in range(4)}


def test_two_buys_on_one_date_cannot_spend_the_same_cash_twice(tmp_path):
    setup_logging(tmp_path / "a.log")
    # all-in sizing: A (alphabetically first) takes almost all the cash, so B must be refused
    r = run_portfolio(
        {"A": frame(FLAT_A), "B": frame(FLAT_B)}, factory({"A": {0: LONG}, "B": {0: LONG}}),
        initial_cash=10_000, broker=SimBroker(0, 0, 0), position_fraction=1.0,
        risk=RiskManager(max_position_pct=1.0),
    )  # fmt: skip
    # A: 100 shares asked, 10,000 // (100 x 1.02) = 98 allowed, reserving 9,996. B sees 4 left: rejected.
    assert [(f.symbol, f.quantity) for f in r.fills] == [("A", 98)]
    decisions = [e["data"] for e in read_log(tmp_path / "a.log") if e["event"] == "risk_decision"]
    assert [(d["symbol"], d["approved"]) for d in decisions] == [("A", True), ("B", False)]
    assert "available cash" in decisions[1]["reason"]
    assert r.portfolio.cash == 10_000 - 98 * 100
    assert r.portfolio.reserved_symbols == set()  # the reservation was released when A filled


def test_a_cancelled_entry_releases_its_reserved_cash():
    r = stop_run([(95, 96, 94, 95), (95, 96, 94, 95)])  # opens below the planned stop: cancelled
    assert r.cancelled_entries == 1
    assert r.portfolio.reserved_symbols == set() and r.portfolio.available_cash == r.portfolio.cash


# ---- missing bars
def test_missing_bar_is_handled_safely_stale_mark_and_the_order_waits(tmp_path):
    setup_logging(tmp_path / "a.log")
    a_without_day_2 = {
        i: r for i, r in A.items() if i != 2
    }  # A has no bar on day 2 (e.g. suspended)
    r = run_portfolio(
        {"A": frame(a_without_day_2), "B": frame(FLAT_B | {4: (50, 51, 49, 50)})},
        factory({"A": {0: LONG, 1: EXIT}}), broker=SimBroker(0, 0, 0),
    )  # fmt: skip
    # A is bought at the day-1 open (102). Its EXIT signal on day 1 would fill on the next bar, but
    # A has no bar on day 2, so the sell waits and fills at the day-3 open (108).
    assert [(f.side.value, f.price, f.date) for f in r.fills] == [
        ("BUY", 102, day(1)),
        ("SELL", 108, day(3)),
    ]
    equity = dict(r.portfolio.equity_curve)
    assert equity[day(2)] == equity[day(1)] == 100_300  # A is valued at its last close (105): stale
    missing = [e["data"] for e in read_log(tmp_path / "a.log") if e["event"] == "missing_bar"]
    assert missing == [{"date": str(day(2)), "symbol": "A", "shares": 100, "last_close": 105.0}]


def test_a_symbol_that_never_has_a_bar_on_some_dates_does_not_break_the_run():
    late = {i: r for i, r in B.items() if i >= 3}  # B only starts on day 3
    r = run_portfolio({"A": frame(A), "B": frame(late)}, factory({"A": {0: LONG, 2: EXIT}}),
                      broker=SimBroker(0, 0, 0))  # fmt: skip
    assert [d for d, _ in r.portfolio.equity_curve] == [day(i) for i in range(5)]
    assert r.portfolio.closed_trades == [600]


# ---- no look-ahead across symbols
def test_strategies_see_bars_in_date_order_across_all_symbols():
    seen = []

    class Spy(Strategy):
        def on_bar(self, bar):
            seen.append((bar.date, bar.symbol))

    run_portfolio({"B": frame(B), "A": frame(A)}, lambda s: Spy(), broker=SimBroker(0, 0, 0))
    assert seen == sorted(seen)  # dates never go backwards, and A comes before B within a date
    assert len(seen) == 10


@pytest.mark.parametrize("scrambled", ["A", "B"])
def test_changing_one_symbols_future_bars_changes_nothing_earlier_in_any_symbol(scrambled):
    wild = {i: (900, 950, 100, 500) for i in (3, 4)}  # bars from day 3 on are absurd
    base = story()
    changed = story(**{scrambled.lower(): {**(A if scrambled == "A" else B), **wild}})
    cut = 3  # equity points and fills before day 3 depend only on bars up to day 2
    assert base.portfolio.equity_curve[:cut] == changed.portfolio.equity_curve[:cut]
    assert [f for f in base.fills if f.date < day(cut)] == [
        f for f in changed.fills if f.date < day(cut)
    ]
    assert (
        base.portfolio.equity_curve != changed.portfolio.equity_curve
    )  # the change did matter later


def test_quality_error_in_one_symbol_stops_the_run_and_names_it():
    bad = {**B, 2: (53, 40, 52, 55)}  # high below low
    with pytest.raises(ValueError, match="bad data for B"):
        story(b=bad)


def test_each_symbol_gets_its_own_strategy_with_its_own_memory(tmp_path):
    from engine.strategy.ma_crossover import MACrossover

    made = []

    def make(symbol):
        made.append(symbol)
        return MACrossover(2, 3)

    zig = frame({i: (c, c + 1, c - 1, c) for i, c in enumerate(ZIGZAG)})
    flat = frame({i: (50, 51, 49, 50) for i in range(len(ZIGZAG))})
    setup_logging(tmp_path / "both.log")
    run_portfolio({"A": zig, "B": flat}, make, broker=SimBroker(0, 0, 0))
    assert made == ["A", "B"]  # one strategy per symbol, created once

    def signals(path, symbol):
        return [
            (e["data"]["date"], e["data"]["kind"])
            for e in read_log(path)
            if e["event"] == "signal" and e["data"]["symbol"] == symbol
        ]

    both = signals(tmp_path / "both.log", "A")
    setup_logging(tmp_path / "alone.log")
    run_portfolio({"A": zig}, make, broker=SimBroker(0, 0, 0))
    assert both and both == signals(
        tmp_path / "alone.log", "A"
    )  # B's bars never leak into A's signals
    assert signals(tmp_path / "both.log", "B") == []  # a flat series never crosses
