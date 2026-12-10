import csv
import logging
from types import SimpleNamespace

import pytest

from engine.engine import run_backtest
from engine.events import FillEvent, Side, SignalType
from engine.execution.sim_broker import SimBroker
from engine.logging_setup import setup_logging
from engine.strategy.ma_crossover import MACrossover
from engine.trade_log import COLUMNS, _cell, build_trades, entry_risk_pct, write_trade_log
from test_engine import (
    PRELUDE,
    QUIET,
    STOP_BAR,
    ZIGZAG,
    Scripted,
    day,
    flat,
    ohlc,
    read_log,
    stop_run,
)


@pytest.fixture(autouse=True)
def close_handlers():
    yield
    root = logging.getLogger("engine")
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()


def trades_of(result, last_close):
    return build_trades(result, {"X": last_close}, 100_000)


# Scenarios from the stop-loss chunk: 200 shares bought at 100 (open of bar 21), planned stop 96.
def test_normal_stop_trade_row_checked_by_hand():
    (t,) = trades_of(stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)]), 96)
    assert (t.entry_date, t.exit_date, t.exit_reason) == (day(21), day(22), "stop")
    assert (t.entry_price, t.exit_price, t.quantity, t.stop_price) == (100, 96, 200, 96)
    assert t.holding_days == 1  # trading bars between the entry bar and the exit bar
    assert (t.gross_pnl, t.commissions, t.net_pnl) == (-800, 0, -800)  # (96 - 100) x 200
    assert t.return_pct == pytest.approx(-4.0)  # -800 / 20,000
    assert t.r_multiple == pytest.approx(-1.0)  # lost exactly what the stop was meant to risk
    assert (t.planned_risk_pct, t.actual_risk_pct) == (2.0, pytest.approx(0.8))
    assert t.unrealised_pnl is None


def test_gap_down_trade_shows_the_bigger_loss_in_r():
    (t,) = trades_of(stop_run([QUIET, (90, 91, 88, 89), (89, 90, 88, 89)]), 89)
    assert (t.exit_price, t.net_pnl, t.exit_reason) == (90, -2_000, "stop")
    assert t.r_multiple == pytest.approx(-2.5)  # lost 10 a share against the 4 the stop allowed


def test_strategy_exit_trade():
    r = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], plan={21: SignalType.EXIT})
    (t,) = trades_of(r, 96)
    assert (t.exit_reason, t.exit_price, t.net_pnl, t.holding_days) == ("signal", 99, -200, 1)
    assert t.r_multiple == pytest.approx(-0.25)  # -200 / 800 at risk


def test_stop_on_the_entry_bar_holds_zero_bars():
    (t,) = trades_of(stop_run([(97, 98, 94, 95), (95, 96, 94, 95)]), 95)
    assert (t.entry_price, t.exit_price, t.holding_days) == (97, 96, 0)
    assert (t.net_pnl, t.r_multiple) == (-200, pytest.approx(-1.0))
    assert t.actual_risk_pct == pytest.approx(0.2)  # (97 - 96) x 200 / 100,000


def test_costs_are_included_and_net_matches_the_portfolio():
    r = stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], broker=SimBroker())  # default costs
    (t,) = trades_of(r, 96)
    assert t.entry_price == pytest.approx(100.05) and t.exit_price == pytest.approx(95.952)
    assert t.commissions == pytest.approx(40.01 + 39.1904)
    assert t.gross_pnl == pytest.approx(-819.6)
    assert t.net_pnl == pytest.approx(-898.7996) == pytest.approx(r.portfolio.closed_trades[0])


def test_open_position_row_has_unrealised_pnl_and_no_exit():
    r = stop_run([QUIET, (100, 111, 100, 110)])  # stop never hit; held at the end, last close 110
    (t,) = trades_of(r, 110)
    assert t.exit_reason == "open" and t.exit_date is None and t.exit_price is None
    assert t.unrealised_pnl == pytest.approx(2_000)  # (110 - 100) x 200, no costs
    assert (t.net_pnl, t.gross_pnl, t.r_multiple) == (None, None, None)  # nothing realised yet
    assert t.holding_days == 1 and t.stop_price == 96  # bars held so far


def test_fixed_sizing_trade_has_no_stop_or_risk_columns():
    rows = PRELUDE + [QUIET, QUIET, (102, 106, 101, 105), (102, 103, 101, 102)]
    r = run_backtest(
        "X", ohlc(rows), Scripted({20: SignalType.LONG, 22: SignalType.EXIT}),
        broker=SimBroker(0, 0, 0), sizing="fixed",
    )  # fmt: skip
    (t,) = trades_of(r, 102)
    assert (t.quantity, t.exit_reason, t.net_pnl) == (100, "signal", 200)  # (102 - 100) x 100
    assert (t.stop_price, t.planned_risk_pct, t.actual_risk_pct, t.r_multiple) == (None,) * 4


def zigzag(sizing):
    return run_backtest("X", flat(ZIGZAG), MACrossover(2, 3), sizing=sizing), 10.0


SCENARIOS = {
    "stop": lambda: (stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)]), 96),
    "gap": lambda: (stop_run([QUIET, (90, 91, 88, 89), (89, 90, 88, 89)]), 89),
    "stop with costs": lambda: (
        stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)], broker=SimBroker()),
        96,
    ),
    "open": lambda: (stop_run([QUIET, QUIET]), 100),
    "zigzag fixed, default costs": lambda: zigzag("fixed"),
    "zigzag risk, default costs": lambda: zigzag("risk"),
}


@pytest.mark.parametrize("name", SCENARIOS)
def test_csv_net_pnl_always_equals_the_portfolios_closed_trades(name):
    """Permanent check: the trade log can never disagree with the books."""
    r, last = SCENARIOS[name]()
    trades = trades_of(r, last)
    closed = [t for t in trades if t.exit_reason != "open"]
    assert [t.net_pnl for t in closed] == pytest.approx(r.portfolio.closed_trades)
    assert sum(t.net_pnl for t in closed) == pytest.approx(sum(r.portfolio.closed_trades))
    assert len(trades) - len(closed) == len(r.portfolio.positions)  # one open row per open position


def test_zigzag_scenarios_really_have_several_trades():  # guards the invariant test above
    assert len([t for t in trades_of(*zigzag("fixed")) if t.exit_reason != "open"]) >= 2


def fake_result(fills):
    pf = SimpleNamespace(equity_curve=[(day(0), 100_000.0)] * 1, risk_per_trade=0.02)
    return SimpleNamespace(portfolio=pf, fills=fills, stop_fills=[])


def fill(side, qty=10, d=0):
    return FillEvent("X", day(d), side, qty, 100.0, 0.0)


def test_fills_that_do_not_pair_up_raise_instead_of_writing_a_wrong_log():
    with pytest.raises(ValueError):  # a sell with no buy
        build_trades(fake_result([fill(Side.SELL)]), {}, 100_000)
    with pytest.raises(ValueError):  # two buys in a row
        build_trades(fake_result([fill(Side.BUY), fill(Side.BUY)]), {}, 100_000)
    with pytest.raises(ValueError):  # partial sale
        build_trades(fake_result([fill(Side.BUY, 10), fill(Side.SELL, 4)]), {}, 100_000)


def test_actual_risk_matches_the_engine_log(tmp_path):
    setup_logging(tmp_path / "a.log")
    r = stop_run([(104, 105, 103.5, 104), (104, 105, 103.5, 104)])  # gap-up entry: stop is still 96
    (t,) = trades_of(r, 104)
    buy = next(
        e
        for e in read_log(tmp_path / "a.log")
        if e["event"] == "fill" and e["data"]["side"] == "BUY"
    )
    assert t.actual_risk_pct == pytest.approx(1.6) == pytest.approx(buy["data"]["actual_risk_pct"])
    assert entry_risk_pct(104, 96, 200, 100_000) == pytest.approx(1.6)


def test_csv_file_format(tmp_path):
    (t,) = trades_of(stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)]), 96)
    path = tmp_path / "deep" / "dir" / "trades.csv"  # folders are created
    write_trade_log([t], path)
    raw = path.read_bytes()
    assert b"\r" not in raw and raw.endswith(b"\n")  # "\n" endings: identical bytes on every OS
    (row,) = csv.DictReader(raw.decode().splitlines())
    assert list(row) == COLUMNS
    assert (
        row["exit_reason"] == "stop"
        and row["net_pnl"] == "-800.00"
        and row["r_multiple"] == "-1.00"
    )
    assert row["entry_date"] == "2024-01-22" and row["unrealised_pnl"] == ""  # blank, not "None"
    assert row["planned_risk_pct"] == "2.00" and row["actual_risk_pct"] == "0.80"


def test_empty_log_is_header_only_and_rounding_never_prints_negative_zero(tmp_path):
    write_trade_log([], tmp_path / "t.csv")
    assert (tmp_path / "t.csv").read_text().splitlines() == [",".join(COLUMNS)]
    assert _cell(-0.001) == "0.00" and _cell(1234.5678) == "1234.57" and _cell(None) == ""


def test_same_run_writes_identical_bytes(tmp_path):
    for name in ("a.csv", "b.csv"):
        write_trade_log(
            trades_of(stop_run([QUIET, STOP_BAR, (96, 97, 95, 96)]), 96), tmp_path / name
        )
    assert (tmp_path / "a.csv").read_bytes() == (tmp_path / "b.csv").read_bytes()
