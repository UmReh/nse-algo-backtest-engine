from datetime import date, timedelta
from math import sqrt

import pytest

from engine.metrics import compute_metrics


def curve(values: list[float]) -> list[tuple[date, float]]:
    return [(date(2024, 1, 1) + timedelta(days=i), v) for i, v in enumerate(values)]


def test_max_drawdown_is_the_worst_fall_not_the_last_one():
    m = compute_metrics(curve([100, 120, 90, 130, 117]), [], 100)
    assert m.max_drawdown == pytest.approx(0.25)  # 120 -> 90; the later 130 -> 117 is only 10%


def test_starting_cash_counts_as_the_first_peak():
    assert compute_metrics(curve([90, 95]), [], 100).max_drawdown == pytest.approx(0.10)


def test_total_return_and_final_equity():
    m = compute_metrics(curve([100, 110, 121]), [], 100)
    assert m.final_equity == 121 and m.total_return == pytest.approx(0.21)


def test_sharpe_checked_by_hand():
    # returns +1%, -1%, +3%: mean 1%, sample std 2% -> 0.5 * sqrt(252)
    m = compute_metrics(curve([100, 101, 99.99, 102.9897]), [], 100)
    assert m.sharpe == pytest.approx(0.5 * sqrt(252))


def test_risk_free_rate_lowers_sharpe():
    base = compute_metrics(curve([100, 101, 99.99, 102.9897]), [], 100)
    with_rf = compute_metrics(curve([100, 101, 99.99, 102.9897]), [], 100, risk_free=0.065)
    assert with_rf.sharpe < base.sharpe


def test_win_rate_and_trade_count():
    m = compute_metrics(curve([100, 101]), [50, -20, 10, -5], 100)
    assert (m.win_rate, m.num_trades) == (0.5, 4)
    none = compute_metrics(curve([100, 101]), [], 100)
    assert (none.win_rate, none.num_trades) == (0.0, 0)


def test_flat_or_constant_growth_curves_do_not_divide_by_zero():
    flat = compute_metrics(curve([100, 100, 100]), [], 100)
    assert (flat.total_return, flat.max_drawdown, flat.sharpe) == (0, 0, 0)
    assert compute_metrics(curve([100, 110, 121]), [], 100).sharpe == 0.0  # constant +10%


def test_empty_curve_raises():
    with pytest.raises(ValueError):
        compute_metrics([], [], 100)


def test_exposure_is_share_of_bars_invested_and_average_equity_invested():
    m = compute_metrics(curve([100, 100, 100, 100]), [], 100, invested=[0, 0, 0.1, 0.1])
    assert m.pct_bars_invested == 0.5
    assert m.avg_equity_invested == pytest.approx(0.05)  # flat bars count as 0


def test_exposure_is_none_when_not_given_and_zero_when_never_invested():
    assert compute_metrics(curve([100, 101]), [], 100).pct_bars_invested is None
    never = compute_metrics(curve([100, 100]), [], 100, invested=[0.0, 0.0])
    assert (never.pct_bars_invested, never.avg_equity_invested) == (0.0, 0.0)
