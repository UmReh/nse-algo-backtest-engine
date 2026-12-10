import logging
from datetime import date, timedelta

import pandas as pd
import pytest

from engine.engine import run_backtest
from engine.events import SignalEvent, SignalType
from engine.execution.sim_broker import SimBroker
from engine.logging_setup import setup_logging
from engine.risk.manager import ApprovedOrder, Decision, RiskManager
from engine.strategy.base import Strategy
from engine.strategy.ma_crossover import MACrossover

D0 = date(2024, 1, 1)


def day(i: int) -> date:
    return D0 + timedelta(days=i)


def bars(pairs: list[tuple[float, float]]) -> pd.DataFrame:
    """pairs of (open, close), one per day starting 2024-01-01"""
    rows = [(day(i), o, max(o, c) + 1, min(o, c) - 1, c, 100) for i, (o, c) in enumerate(pairs)]
    return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"]).assign(
        date=lambda d: pd.to_datetime(d["date"])
    )


def flat(closes: list[float]) -> pd.DataFrame:
    return bars([(c, c) for c in closes])


class Scripted(Strategy):
    """Emits the given signal on the given day offsets (0 = first bar)."""

    def __init__(self, plan: dict[int, SignalType]) -> None:
        self.plan = {day(i): s for i, s in plan.items()}

    def on_bar(self, bar):
        s = self.plan.get(bar.date)
        return SignalEvent(bar.symbol, bar.date, s) if s else None


@pytest.fixture(autouse=True)
def close_handlers():
    yield
    root = logging.getLogger("engine")
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()


TINY = bars([(100, 100), (102, 105), (106, 110), (108, 108)])
TINY_PLAN = {0: SignalType.LONG, 2: SignalType.EXIT}


def test_pnl_on_a_tiny_dataset_checked_by_hand():
    r = run_backtest("X", TINY, Scripted(TINY_PLAN), broker=SimBroker(0, 0, 0))
    # signal on day-1 close (100) -> 10% of 100,000 = 100 shares, bought at day-2 OPEN 102
    # signal on day-3 -> sold at day-4 OPEN 108: (108 - 102) * 100 = 600
    assert [(f.side.value, f.quantity, f.price, f.date) for f in r.fills] == [
        ("BUY", 100, 102, day(1)),
        ("SELL", 100, 108, day(3)),
    ]
    assert r.portfolio.cash == 100_600 and r.portfolio.positions == {}
    assert r.portfolio.closed_trades == [600]
    assert r.metrics.final_equity == 100_600 and r.metrics.total_return == pytest.approx(0.006)
    assert len(r.portfolio.equity_curve) == 4


def test_orders_fill_at_the_next_open_never_the_signal_bars_close():
    r = run_backtest("X", TINY, Scripted(TINY_PLAN), broker=SimBroker(0, 0, 0))
    assert r.fills[0].price == 102  # next open; the signal bar had closed at 100


ZIGZAG = [10, 10, 10, 12, 14, 14, 10, 10, 10, 12, 14, 16, 16, 12, 10, 10, 12, 14, 14, 10]


def test_no_look_ahead_end_to_end_changing_future_bars_changes_nothing_before_them():
    cut = 12
    wild = ZIGZAG[:cut] + [1000, 5, 1000, 5, 500, 9, 900, 7]
    a = run_backtest("X", flat(ZIGZAG), MACrossover(2, 3))
    b = run_backtest("X", flat(wild), MACrossover(2, 3))
    before = [f for f in a.fills if f.date < day(cut)]
    assert before, "test is only meaningful if trades happen before the cut"
    assert before == [f for f in b.fills if f.date < day(cut)]
    assert a.portfolio.equity_curve[:cut] == b.portfolio.equity_curve[:cut]


class SpyRisk(RiskManager):
    def __init__(self) -> None:
        super().__init__()
        self.approved: list[ApprovedOrder] = []

    def review(self, order, price, portfolio):
        d = super().review(order, price, portfolio)
        if d.approved:
            self.approved.append(d.approved)
        return d


class SpyBroker(SimBroker):
    def __init__(self) -> None:
        super().__init__()
        self.submitted: list[ApprovedOrder] = []

    def submit(self, approved):
        self.submitted.append(approved)
        super().submit(approved)


def test_every_order_reaching_the_broker_was_approved_by_risk():
    risk, broker = SpyRisk(), SpyBroker()
    r = run_backtest("X", flat(ZIGZAG), MACrossover(2, 3), risk=risk, broker=broker)
    assert broker.submitted and r.fills
    assert all(isinstance(s, ApprovedOrder) for s in broker.submitted)
    assert [id(s) for s in broker.submitted] == [id(s) for s in risk.approved]


def test_a_risk_manager_that_rejects_everything_means_no_trades_at_all():
    class RejectAll(RiskManager):
        def review(self, order, price, portfolio):
            return Decision(None, "no")

    r = run_backtest("X", flat(ZIGZAG), MACrossover(2, 3), risk=RejectAll())
    assert r.fills == [] and r.portfolio.cash == 100_000


def test_kill_switch_stops_trading():
    risk = RiskManager()
    risk.trip("test")
    r = run_backtest("X", flat(ZIGZAG), MACrossover(2, 3), risk=risk)
    assert r.fills == [] and r.portfolio.positions == {}


def test_cannot_sell_without_a_position():
    plan = {0: SignalType.EXIT, 1: SignalType.EXIT}
    r = run_backtest("X", flat([10, 10, 10]), Scripted(plan))
    assert r.fills == [] and r.portfolio.cash == 100_000


def test_no_signals_leaves_equity_flat():
    r = run_backtest("X", flat([10, 11, 12]), Scripted({}))
    assert {e for _, e in r.portfolio.equity_curve} == {100_000}
    assert r.metrics.total_return == 0 and r.metrics.num_trades == 0


def test_runs_are_deterministic_including_log_files(tmp_path):
    results = []
    for name in ["one.log", "two.log"]:
        setup_logging(tmp_path / name)
        results.append(run_backtest("X", flat(ZIGZAG), MACrossover(2, 3)))
    assert results[0].portfolio.equity_curve == results[1].portfolio.equity_curve
    assert (tmp_path / "one.log").read_bytes() == (tmp_path / "two.log").read_bytes()
    text = (tmp_path / "one.log").read_text(encoding="utf-8")
    for event in ["market", "signal", "order", "risk_decision", "fill"]:
        assert f'"event": "{event}"' in text


def test_log_entries_round_prices_and_money_to_two_decimals(tmp_path):
    import json

    setup_logging(tmp_path / "a.log")
    scaled = flat([c * 1.0123456789 for c in ZIGZAG])  # prices with many decimals
    r = run_backtest("X", scaled, MACrossover(2, 3))
    assert r.fills and r.fills[0].price != round(r.fills[0].price, 2)  # real values stay unrounded
    floats = [
        v
        for line in (tmp_path / "a.log").read_text(encoding="utf-8").splitlines()
        for v in json.loads(line).get("data", {}).values()
        if isinstance(v, float)
    ]
    assert floats and all(v == round(v, 2) for v in floats)


def test_exposure_on_the_hand_checked_story():
    r = run_backtest("X", TINY, Scripted(TINY_PLAN), broker=SimBroker(0, 0, 0))
    # held at the close of days 2 and 3 only: 100 shares x 105 and x 110 against cash 89,800
    expected_avg = (10_500 / 100_300 + 11_000 / 100_800) / 4
    assert r.metrics.pct_bars_invested == 0.5
    assert r.metrics.avg_equity_invested == pytest.approx(expected_avg)  # about 5.35%


def test_open_position_at_the_end_is_marked_to_the_last_close_and_in_final_equity():
    ending_open = bars([(100, 100), (102, 105), (106, 110), (108, 120)])
    r = run_backtest("X", ending_open, Scripted({0: SignalType.LONG}), broker=SimBroker(0, 0, 0))
    # bought 100 at the day-2 open of 102 (cash 89,800); never sold; last close is 120
    assert r.portfolio.positions == {"X": 100}
    assert r.portfolio.cash == 89_800
    assert (
        r.metrics.final_equity == 89_800 + 100 * 120
    )  # 101,800: position counted at the last close
    assert r.portfolio.closed_trades == [] and r.metrics.num_trades == 0  # not a closed trade


def order_log(path) -> list[dict]:
    import json

    entries = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    return [e for e in entries if e.get("logger") == "engine.engine"]


def test_risk_sizing_end_to_end_checked_by_hand(tmp_path):
    # every bar: open = close = 100, high 101, low 99 -> true range exactly 2, so ATR = 2 once ready
    setup_logging(tmp_path / "a.log")
    r = run_backtest(
        "X",
        flat([100] * 30),
        Scripted({20: SignalType.LONG}),
        broker=SimBroker(0, 0, 0),
        sizing="risk",
    )
    # equity 100,000 x 2% = 2,000 at risk; stop distance 2 x 2 = 4 -> 500 shares; stop 96.
    # 500 shares = 50% of equity, so the risk manager's 20% cap resizes it to 200.
    order = next(e for e in order_log(tmp_path / "a.log") if e["event"] == "order")
    assert (order["data"]["qty"], order["data"]["stop"]) == (500, 96.0)
    assert [(f.quantity, f.price) for f in r.fills] == [
        (200, 100)
    ]  # filled the next day at the open
    assert r.portfolio.positions == {"X": 200}


def test_no_trade_while_the_atr_is_still_warming_up(tmp_path):
    setup_logging(tmp_path / "a.log")
    r = run_backtest(
        "X",
        flat([100] * 30),
        Scripted({5: SignalType.LONG}),
        broker=SimBroker(0, 0, 0),
        sizing="risk",
    )
    assert r.fills == [] and r.portfolio.cash == 100_000
    skipped = [e for e in order_log(tmp_path / "a.log") if e["event"] == "no_order"]
    assert skipped and skipped[0]["data"]["atr"] is None  # the log says why: no ATR yet


def test_fixed_sizing_is_still_available_and_unchanged():
    r = run_backtest(
        "X",
        flat([100] * 30),
        Scripted({5: SignalType.LONG}),
        broker=SimBroker(0, 0, 0),
        sizing="fixed",
    )
    assert [f.quantity for f in r.fills] == [100]  # 10% of 100,000 / 100, whatever the ATR
