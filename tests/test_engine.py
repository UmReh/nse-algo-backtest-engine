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


# ---------------------------------------------------------------- stop-loss exits (Chunk 16)
# 21 flat bars (open = close = 100, range 99-101) make ATR exactly 2. A buy signal on bar 21
# (index 20) sizes 500 shares (2% of 100,000 / stop distance 4), the 20% cap cuts it to 200,
# and the planned stop is 100 - 4 = 96. The buy fills at the next open.
PRELUDE = [(100, 101, 99, 100)] * 21
QUIET = (100, 101, 99.5, 100)  # a bar whose low (99.5) stays above the 96 stop


def ohlc(rows) -> pd.DataFrame:
    df = pd.DataFrame(
        [(day(i), *r, 100) for i, r in enumerate(rows)],
        columns=["date", "open", "high", "low", "close", "volume"],
    )
    return df.assign(date=lambda d: pd.to_datetime(d["date"]))


def stop_run(tail, plan=None, broker=None, **kwargs):
    strategy = Scripted({20: SignalType.LONG, **(plan or {})})
    return run_backtest(
        "X",
        ohlc(PRELUDE + tail),
        strategy,
        broker=broker or SimBroker(0, 0, 0),
        sizing="risk",
        **kwargs,
    )


def read_log(path) -> list[dict]:
    import json

    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


STOP_BAR = (99, 100, 95, 96)  # opens above the stop (99), trades down through 96 to a low of 95


def test_stop_hit_exits_at_the_stop_price():
    r = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)])
    assert [(f.side.value, f.quantity, f.price, f.date) for f in r.fills] == [
        ("BUY", 200, 100, day(21)),
        ("SELL", 200, 96, day(22)),  # the stop, not the 95 low and not the 96 close of the bar
    ]
    assert r.portfolio.closed_trades == [-800]  # (96 - 100) x 200
    assert r.metrics.final_equity == 99_200 and r.portfolio.positions == {}
    assert r.stop_fills == [r.fills[1]]


def test_gap_down_through_the_stop_exits_at_the_open_with_a_bigger_loss():
    r = stop_run([QUIET, (90, 91, 88, 89), (89, 90, 88, 89)])
    assert r.fills[1].price == 90  # the open, not the 96 stop: nobody was there to buy at 96
    assert r.portfolio.closed_trades == [-2_000]  # 10 a share lost, against 4 a share planned
    assert r.metrics.final_equity == 98_000


def test_stop_never_hit_leaves_the_position_open():
    r = stop_run([QUIET, QUIET, QUIET])
    assert r.stop_fills == [] and r.portfolio.positions == {"X": 200}
    assert r.metrics.final_equity == 100_000 and r.portfolio.closed_trades == []


def test_stop_and_ma_exit_on_the_same_bar_stop_wins(tmp_path):
    setup_logging(tmp_path / "a.log")
    # the EXIT signal comes at the close of the bar whose low hit the stop
    r = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96), (96, 97, 95, 96)], plan={22: SignalType.EXIT})
    assert [f.side.value for f in r.fills] == ["BUY", "SELL"] and len(r.stop_fills) == 1
    log = read_log(tmp_path / "a.log")
    assert not [
        e for e in log if e["event"] == "order" and e["data"]["side"] == "SELL"
    ]  # no second exit
    assert any(e["event"] == "no_order" and e["data"]["date"] == str(day(22)) for e in log)


def test_an_ma_exit_that_fills_at_the_open_beats_a_stop_later_in_the_same_bar():
    # EXIT is decided at the close of the quiet bar (index 21); it fills at the next open (99),
    # before that bar's low of 95 could trigger the stop. Earlier in time wins.
    r = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], plan={21: SignalType.EXIT})
    assert [(f.side.value, f.price) for f in r.fills] == [("BUY", 100), ("SELL", 99)]
    assert r.stop_fills == [] and r.portfolio.closed_trades == [-200]


def test_stop_exit_pays_slippage_and_commission():
    r = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], broker=SimBroker())
    stop_fill = r.stop_fills[0]
    assert stop_fill.price == pytest.approx(96 * 0.9995)  # a triggered stop is a market order
    assert stop_fill.commission == pytest.approx(20 + 0.001 * 96 * 0.9995 * 200)


def test_stop_exit_goes_through_the_risk_manager():
    risk = SpyRisk()
    r = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], risk=risk)
    assert [(a.order.side.value, a.order.quantity) for a in risk.approved] == [
        ("BUY", 200),
        ("SELL", 200),
    ]
    assert len(r.stop_fills) == 1


def test_changing_bars_after_the_stop_changes_nothing_up_to_it():
    calm = stop_run([QUIET, STOP_BAR] + [(96, 97, 95, 96)] * 3)
    wild = stop_run([QUIET, STOP_BAR] + [(500, 600, 400, 550)] * 3)
    cut = 23  # bars 0..22 are everything up to and including the stop bar
    assert calm.portfolio.equity_curve[:cut] == wild.portfolio.equity_curve[:cut]
    assert [f for f in calm.fills if f.date <= day(22)] == [
        f for f in wild.fills if f.date <= day(22)
    ]


def test_entry_cancelled_when_the_bar_opens_below_the_planned_stop(tmp_path):
    setup_logging(tmp_path / "a.log")
    r = stop_run([(95, 96, 94, 95), (95, 96, 94, 95), (95, 96, 94, 95)])  # opens at 95, stop is 96
    assert r.fills == [] and r.portfolio.positions == {} and r.cancelled_entries == 1
    assert {e for _, e in r.portfolio.equity_curve} == {
        100_000
    }  # no fill, no costs, equity untouched
    cancelled = [e for e in read_log(tmp_path / "a.log") if e["event"] == "entry_cancelled"]
    assert len(cancelled) == 1
    assert cancelled[0]["data"]["reason"] == "opened at/below planned stop"
    assert (cancelled[0]["data"]["open"], cancelled[0]["data"]["stop"]) == (95.0, 96.0)


def test_entry_is_also_cancelled_when_the_open_equals_the_stop():
    r = stop_run([(96, 97, 95, 96), (96, 97, 95, 96)], broker=SimBroker())  # default costs
    assert r.fills == [] and r.cancelled_entries == 1 and r.portfolio.cash == 100_000


def test_stop_is_live_on_the_entry_bar():
    # opens at 97 (above the stop, so the buy goes ahead) and trades down to 94 the same day
    r = stop_run([(97, 98, 94, 95), (95, 96, 94, 95)])
    assert [(f.side.value, f.price, f.date) for f in r.fills] == [
        ("BUY", 97, day(21)),
        ("SELL", 96, day(21)),  # stopped out on the day it was bought
    ]
    assert r.portfolio.closed_trades == [-200]


@pytest.mark.parametrize("open_,expected_actual", [(100, 0.8), (104, 1.6)])
def test_buy_fill_logs_planned_and_actual_risk(tmp_path, open_, expected_actual):
    setup_logging(tmp_path / "a.log")
    stop_run([(open_, open_ + 1, open_ - 0.5, open_), (open_, open_ + 1, open_ - 0.5, open_)])
    fill = next(
        e
        for e in read_log(tmp_path / "a.log")
        if e["event"] == "fill" and e["data"]["side"] == "BUY"
    )
    assert fill["data"]["planned_risk_pct"] == 2.0
    # (fill price - stop) x quantity / equity: 4 x 200 / 100,000 = 0.8%; a gap-up entry at 104 risks 8 x 200 = 1.6%
    assert fill["data"]["actual_risk_pct"] == expected_actual
    assert fill["data"]["stop"] == 96.0


def test_use_stops_false_ignores_the_planned_stop():
    r = stop_run([QUIET, (90, 91, 88, 89), (89, 90, 88, 89)], use_stops=False)
    assert r.stop_fills == [] and r.portfolio.positions == {"X": 200}
    assert r.fills[0].stop_price is None


def test_fixed_sizing_has_no_stops():
    crash = ohlc([(100, 101, 99, 100)] * 21 + [(100, 101, 99, 100), (60, 61, 50, 55)])
    r = run_backtest(
        "X", crash, Scripted({20: SignalType.LONG}), broker=SimBroker(0, 0, 0), sizing="fixed"
    )
    assert r.stop_fills == [] and r.portfolio.positions == {
        "X": 100
    }  # still holding through the crash


# ------------------------------------------------------------ daily loss limit (Chunk 17)
# 200 shares are bought at 100 (equity 100,000 at that day's close). The next bar gaps open to 80:
# the stop exits at 80, cash is 80,000 + 200 x 80 = 96,000, a 4% loss on the day (limit 3%).
GAP_DAY = (80, 81, 79, 80)
CALM_80 = (80, 81, 79.5, 80)


def limit_run(**kwargs):
    # buy signals on bar index 20, 22 (the loss day) and 23 (the day after)
    plan = {22: SignalType.LONG, 23: SignalType.LONG}
    return stop_run([QUIET, GAP_DAY, CALM_80, CALM_80, CALM_80], plan=plan, **kwargs)


def test_daily_limit_blocks_the_buy_decided_on_the_loss_day_and_allows_the_next_days(tmp_path):
    setup_logging(tmp_path / "a.log")
    r = limit_run()
    assert [(f.side.value, f.date, f.price, f.quantity) for f in r.fills] == [
        ("BUY", day(21), 100, 200),
        ("SELL", day(22), 80, 200),  # the stop exit is allowed on the loss day
        ("BUY", day(24), 80, 240),  # decided on day 23, 20% cap: 0.2 x 96,000 / 80
    ]
    assert r.daily_limit_days == [day(22)] and r.daily_limit_blocked == 1
    log = read_log(tmp_path / "a.log")
    hit = next(e for e in log if e["event"] == "daily_limit_hit")
    assert hit["data"] == {"date": str(day(22)), "start_equity": 100_000.0, "equity": 96_000.0,
                           "loss_pct": 4.0, "limit_pct": 3.0}  # fmt: skip
    decisions = [e["data"] for e in log if e["event"] == "risk_decision"]
    on_loss_day = [d for d in decisions if d["date"] == str(day(22)) and not d["approved"]]
    assert len(on_loss_day) == 1 and on_loss_day[0]["reason"].startswith(
        "rejected: daily loss limit"
    )
    assert next(d for d in decisions if d["date"] == str(day(23)))["approved"] is True


def test_without_the_daily_limit_the_same_buy_goes_through():
    r = limit_run(risk=RiskManager(daily_loss_limit=None))
    assert r.daily_limit_days == [] and r.daily_limit_blocked == 0
    assert (r.fills[2].side.value, r.fills[2].date) == (
        "BUY",
        day(23),
    )  # decided on day 22, filled day 23


def test_a_calm_run_never_triggers_the_daily_limit():
    r = stop_run([QUIET, QUIET, QUIET])
    assert r.daily_limit_days == [] and r.daily_limit_blocked == 0


def test_daily_limit_does_not_trip_the_kill_switch():
    risk = RiskManager()
    limit_run(risk=risk)
    assert risk.daily_limit_days and not risk.killed  # a 4% day is a pause, not an emergency stop


def test_daily_loss_is_measured_from_the_previous_close_not_from_the_starting_cash(tmp_path):
    setup_logging(tmp_path / "a.log")
    # day 21 closes at 125: equity 80,000 + 200 x 125 = 105,000. Day 22 closes at 100 (low 100 stays
    # above the 96 stop): equity 100,000. That is 0% against the starting cash but 4.76% against
    # the previous close, which is what counts.
    r = stop_run([(100, 126, 99.5, 125), (125, 126, 100, 100), QUIET])
    hit = next(e for e in read_log(tmp_path / "a.log") if e["event"] == "daily_limit_hit")
    assert r.daily_limit_days == [day(22)] and r.stop_fills == []
    assert (hit["data"]["start_equity"], hit["data"]["equity"], hit["data"]["loss_pct"]) == (
        105_000.0,
        100_000.0,
        4.76,
    )


def test_risk_per_trade_scales_the_position_size_by_hand():
    # risk 2% -> 2,000 / stop distance 4 = 500 shares, cut to 200 by the 20% cap.
    # risk 0.5% -> 500 / 4 = 125 shares, below the cap, so the risk setting decides.
    assert stop_run([QUIET, QUIET]).fills[0].quantity == 200
    assert stop_run([QUIET, QUIET], risk_per_trade=0.005).fills[0].quantity == 125
    assert (
        stop_run([QUIET, QUIET], risk_per_trade=0.01).fills[0].quantity == 200
    )  # 250, capped at 200


# ------------------------------------------------------------ volatility-based slippage (Chunk 22)
def costs(mode: str) -> SimBroker:
    return SimBroker(brokerage=0, charges_pct=0, slippage_mode=mode, vol_k=0.05)


def test_flat_slippage_reproduces_the_old_numbers_exactly():
    r = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], broker=costs("flat"))
    assert r.fills[0].price == pytest.approx(100 * 1.0005) and r.stop_fills[
        0
    ].price == pytest.approx(96 * 0.9995)
    assert r.slippage_paid == pytest.approx(10.0 + 9.6)  # (100.05-100) x 200 + (96-95.952) x 200


def test_vol_slippage_uses_the_atr_known_before_each_fill_checked_by_hand():
    r = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], broker=costs("vol"))
    # entry on bar 22: ATR before it is exactly 2 on a close of 100 -> 2%; 0.05 x 2% = 0.10% beats the 0.05% floor
    assert r.fills[0].price == pytest.approx(100 * 1.001)
    # stop exit on bar 23: the ATR now includes the QUIET bar (true range 1.5): (2 x 13 + 1.5) / 14 = 1.964286,
    # volatility 1.964286 / 100, rate 0.05 x that = 0.0982%, exit = 96 x (1 - 0.000982143) = 95.905714
    assert r.stop_fills[0].price == pytest.approx(96 * (1 - 0.05 * (27.5 / 14) / 100))
    assert r.slippage_paid == pytest.approx(
        20.0 + (96 - 95.905714) * 200, rel=1e-4
    )  # about 38.86 against 19.6 flat


def test_vol_slippage_costs_more_than_flat_and_lowers_the_result():
    flat = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], broker=costs("flat"))
    vol = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], broker=costs("vol"))
    assert vol.slippage_paid > flat.slippage_paid
    assert vol.metrics.final_equity < flat.metrics.final_equity
    assert [f.quantity for f in vol.fills] == [
        f.quantity for f in flat.fills
    ]  # same trades, only costlier


def test_the_volatility_used_never_includes_the_bar_being_filled():
    base = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], broker=costs("vol")).stop_fills[0].price
    wild_stop_bar = (
        99,
        130,
        95,
        96,
    )  # a huge high on the very bar that is filled: it must not change its slippage
    assert (
        stop_run([QUIET, wild_stop_bar, (96, 97, 95, 96)], broker=costs("vol")).stop_fills[0].price
        == base
    )
    wild_prior_bar = (
        100,
        110,
        99.5,
        100,
    )  # but a wild bar BEFORE it is known, so it does change it (the control)
    assert (
        stop_run([wild_prior_bar, STOP_BAR, (96, 97, 95, 96)], broker=costs("vol"))
        .stop_fills[0]
        .price
        != base
    )


def test_without_an_atr_yet_the_floor_applies_even_in_vol_mode():
    # a buy signal on bar 6: the ATR needs 15 bars, so the fill on bar 7 uses the 0.05% floor
    r = run_backtest(
        "X", flat([100] * 12), Scripted({5: SignalType.LONG}), broker=costs("vol"), sizing="fixed"
    )
    assert r.fills[0].price == pytest.approx(100 * 1.0005)
