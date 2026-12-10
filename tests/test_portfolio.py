from datetime import date, timedelta

import pytest

from engine.events import FillEvent, MarketEvent, OrderEvent, Side, SignalEvent, SignalType
from engine.portfolio import Portfolio

D = date(2024, 1, 1)


def bar(price: float, day: int = 0) -> MarketEvent:
    return MarketEvent("X", D + timedelta(days=day), price, price, price, price, 100)


def fill(side: Side, qty: int, price: float, fee: float = 0.0) -> FillEvent:
    return FillEvent("X", D, side, qty, price, fee)


def test_buy_mark_sell_pnl_checked_by_hand():
    p = Portfolio(100_000)
    p.on_bar(bar(50))
    p.on_fill(fill(Side.BUY, 100, 50, 20))
    assert p.cash == 94_980  # 100000 - 5000 - 20
    assert p.positions == {"X": 100}
    assert p.equity == 99_980  # only the 20 fee is lost so far
    p.on_bar(bar(60, 1))
    assert p.equity == 100_980  # 94980 + 100*60
    p.on_fill(fill(Side.SELL, 100, 60, 20))
    assert p.cash == 100_960 and p.positions == {}
    assert p.closed_trades == [pytest.approx(960)]  # (60-50.2)*100 - 20
    assert p.cash - 100_000 == pytest.approx(p.closed_trades[0])


def test_round_trip_at_same_price_loses_exactly_the_costs():
    p = Portfolio(10_000)
    p.on_fill(fill(Side.BUY, 10, 100, 10))
    p.on_fill(fill(Side.SELL, 10, 100, 10))
    assert p.closed_trades == [pytest.approx(-20)]


def test_second_buy_uses_average_cost():
    p = Portfolio(10_000)
    p.on_fill(fill(Side.BUY, 10, 100))
    p.on_fill(fill(Side.BUY, 10, 120))  # average 110
    p.on_fill(fill(Side.SELL, 20, 130))
    assert p.closed_trades == [pytest.approx(400)]


def test_sizing_is_fraction_of_equity_in_whole_shares():
    p = Portfolio(100_000, position_fraction=0.10)
    p.on_bar(bar(50))
    order = p.order_from_signal(SignalEvent("X", D, SignalType.LONG))
    assert order == OrderEvent("X", D, Side.BUY, 200)  # 10% of 100000 / 50


def test_no_order_for_repeat_long_exit_while_flat_or_tiny_account():
    p = Portfolio(100)
    p.on_bar(bar(50))
    assert p.order_from_signal(SignalEvent("X", D, SignalType.EXIT)) is None  # flat
    assert p.order_from_signal(SignalEvent("X", D, SignalType.LONG)) is None  # 10% buys 0 shares
    rich = Portfolio(100_000)
    rich.on_bar(bar(50))
    rich.on_fill(fill(Side.BUY, 10, 50))
    assert rich.order_from_signal(SignalEvent("X", D, SignalType.LONG)) is None  # already long
    exit_order = rich.order_from_signal(SignalEvent("X", D, SignalType.EXIT))
    assert exit_order == OrderEvent("X", D, Side.SELL, 10)  # sells the whole position


def test_impossible_fills_raise():
    p = Portfolio(1_000)
    with pytest.raises(ValueError, match="cash"):
        p.on_fill(fill(Side.BUY, 100, 50))
    with pytest.raises(ValueError, match="only hold"):
        p.on_fill(fill(Side.SELL, 1, 50))


def test_equity_curve_has_one_point_per_bar():
    p = Portfolio(1_000)
    for i, price in enumerate([10, 11, 12]):
        p.on_bar(bar(price, i))
    assert [d for d, _ in p.equity_curve] == [D + timedelta(days=i) for i in range(3)]
    assert len(p.equity_curve) == 3


@pytest.mark.parametrize("cash,frac", [(0, 0.1), (-5, 0.1), (100, 0), (100, 1.5)])
def test_bad_settings_rejected(cash, frac):
    with pytest.raises(ValueError):
        Portfolio(cash, frac)


def test_invested_curve_records_the_share_of_equity_in_positions():
    p = Portfolio(100_000)
    p.on_bar(bar(50))
    assert p.invested_curve == [0.0]  # flat
    p.on_fill(fill(Side.BUY, 100, 50))  # cash 95,000
    p.on_bar(bar(60, 1))  # equity 95,000 + 6,000
    assert p.invested_curve[1] == pytest.approx(6_000 / 101_000)
