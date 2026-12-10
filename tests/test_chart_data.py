from datetime import date

import pytest

from engine.chart_data import Marker, PriceBar, build_chart_data
from engine.engine import run_portfolio
from engine.events import SignalType
from engine.execution.sim_broker import SimBroker
from engine.runner import RunConfig, RunOutput
from engine.trade_log import build_trades
from test_engine import PRELUDE, QUIET, STOP_BAR, Scripted, ohlc, run_backtest, stop_run
from test_multi_symbol import factory, frame
from test_summary import A, B, story_output

D1 = date(2024, 1, 1)

# A single-symbol run of the stop scenario: 200 shares bought at 100, planned stop 96, stopped out at 96.
result_bars = ohlc(PRELUDE + [QUIET, STOP_BAR, (96, 97, 95, 96)])


def stop_result(tail):
    return stop_run(tail)


def test_equity_is_the_engines_curve_one_point_per_date():
    out = story_output()
    chart = build_chart_data(out)
    assert chart.equity == out.result.portfolio.equity_curve
    assert [e for _, e in chart.equity] == [100_000, 100_300, 101_184, 101_176, 101_368]


def test_drawdown_series_checked_by_hand():
    chart = build_chart_data(story_output())
    # running peaks 100,000 / 100,300 / 101,184 / 101,184 / 101,368: only date 4 is below its peak
    values = [d for _, d in chart.drawdown]
    assert values[:3] == [0, 0, 0] and values[4] == 0
    assert values[3] == pytest.approx((101_184 - 101_176) / 101_184)  # 8 / 101,184 = 0.0079%
    assert [d for d, _ in chart.drawdown] == [d for d, _ in chart.equity]


def test_the_largest_drawdown_equals_the_reported_max_drawdown():
    out = story_output()
    assert max(d for _, d in build_chart_data(out).drawdown) == pytest.approx(
        out.result.metrics.max_drawdown
    )


def test_starting_cash_counts_as_the_first_peak():
    # a hand-built curve that starts BELOW the starting cash (a real run never does on its first date),
    # so only the "starting cash is the first peak" rule can produce the 10% on the first date
    from types import SimpleNamespace

    curve = [(date(2024, 1, 1), 90.0), (date(2024, 1, 2), 95.0), (date(2024, 1, 3), 110.0)]
    result = SimpleNamespace(portfolio=SimpleNamespace(equity_curve=curve), fills=[], stop_fills=[])
    out = SimpleNamespace(config=RunConfig(symbols=("X",), cash=100.0), result=result, bars={})
    assert [d for _, d in build_chart_data(out).drawdown] == pytest.approx([0.10, 0.05, 0.0])


def test_drawdown_after_a_real_loss_matches_the_metric():
    result = stop_result([QUIET, STOP_BAR, (96, 97, 95, 96)])  # equity ends 99,200 after the stop
    out = RunOutput(RunConfig(symbols=("X",)), result, [], {"X": result_bars})
    chart = build_chart_data(out)
    assert chart.drawdown[-1][1] == pytest.approx(800 / 100_000)
    assert max(d for _, d in chart.drawdown) == pytest.approx(result.metrics.max_drawdown)


def test_markers_carry_date_price_side_quantity_and_reason_per_symbol():
    chart = build_chart_data(story_output())
    assert chart.symbols["A"].markers == [
        Marker(date(2024, 1, 2), 102, "BUY", 100, "entry"),
        Marker(date(2024, 1, 4), 108, "SELL", 100, "signal"),
    ]
    assert chart.symbols["B"].markers == [
        Marker(date(2024, 1, 3), 53, "BUY", 192, "entry"),
        Marker(date(2024, 1, 5), 57, "SELL", 192, "signal"),
    ]


def test_a_stop_loss_exit_is_marked_as_a_stop_not_a_signal():
    result = stop_result([QUIET, STOP_BAR, (96, 97, 95, 96)])
    out = RunOutput(RunConfig(symbols=("X",)), result, [], {"X": result_bars})
    markers = build_chart_data(out).symbols["X"].markers
    assert [(m.side, m.price, m.reason) for m in markers] == [
        ("BUY", 100, "entry"),
        ("SELL", 96, "stop"),
    ]


def test_price_bars_are_the_symbols_own_ohlc_in_order():
    price = build_chart_data(story_output()).symbols["A"].price
    assert price[0] == PriceBar(date(2024, 1, 1), 100, 101, 99, 100)
    assert [p.close for p in price] == [100, 105, 110, 108, 108] and len(price) == 5


def test_a_symbol_with_a_missing_bar_simply_has_fewer_price_bars():
    a_missing = {i: r for i, r in A.items() if i != 2}
    bars = {"A": frame(a_missing), "B": frame(B)}
    result = run_portfolio(bars, factory({"A": {0: SignalType.LONG}}), broker=SimBroker(0, 0, 0))
    out = RunOutput(
        RunConfig(symbols=("A", "B")),
        result,
        build_trades(result, {"A": 108.0, "B": 57.0}, 100_000),
        bars,
    )
    chart = build_chart_data(out)
    assert len(chart.symbols["A"].price) == 4 and len(chart.symbols["B"].price) == 5
    assert len(chart.equity) == 5  # the portfolio still has a point for every date


def test_no_trades_means_no_markers_and_a_flat_drawdown():
    bars = {"X": ohlc([(100, 101, 99, 100)] * 4)}
    result = run_backtest("X", bars["X"], Scripted({}), broker=SimBroker(0, 0, 0))
    chart = build_chart_data(RunOutput(RunConfig(symbols=("X",)), result, [], bars))
    assert chart.symbols["X"].markers == [] and {d for _, d in chart.drawdown} == {0}


def test_same_run_gives_the_same_chart_data():
    assert build_chart_data(story_output()) == build_chart_data(story_output())
