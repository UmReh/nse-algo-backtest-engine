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


def long_signal() -> SignalEvent:
    return SignalEvent("X", D, SignalType.LONG)


def risk_portfolio(price: float = 100) -> Portfolio:
    p = Portfolio(100_000, sizing="risk")
    p.on_bar(bar(price))
    return p


def test_risk_sizing_quantity_and_stop_checked_by_hand():
    # 2% of 100,000 = 2,000 at risk; stop distance = 2 x ATR 10 = 20 -> 100 shares; stop = 100 - 20
    order = risk_portfolio().order_from_signal(long_signal(), atr=10)
    assert (order.side, order.quantity, order.stop_price) == (Side.BUY, 100, 80)


def test_risk_sizing_rounds_down_to_whole_shares():
    order = risk_portfolio().order_from_signal(long_signal(), atr=7)  # 2,000 / 14 = 142.857
    assert (order.quantity, order.stop_price) == (142, 86)


def test_fixed_sizing_ignores_atr_and_has_no_stop():
    p = Portfolio(100_000)  # default is fixed
    p.on_bar(bar(50))
    order = p.order_from_signal(long_signal(), atr=3)
    assert (order.quantity, order.stop_price) == (200, None)


@pytest.mark.parametrize("atr", [None, 0, -1, 50, 60])
def test_risk_sizing_makes_no_order_without_a_usable_atr_or_stop(atr):
    # None: still warming up; 0: flat prices (division by zero); 50 and 60: stop would be at or below 0
    assert risk_portfolio().order_from_signal(long_signal(), atr=atr) is None


def test_exit_orders_have_no_stop_and_bad_sizing_is_rejected():
    p = risk_portfolio()
    p.on_fill(fill(Side.BUY, 10, 100))
    assert p.order_from_signal(SignalEvent("X", D, SignalType.EXIT), atr=10).stop_price is None
    with pytest.raises(ValueError):
        Portfolio(100_000, sizing="weird")


def test_stop_is_stored_with_the_position_and_cleared_when_it_closes():
    p = Portfolio(100_000)
    assert p.stop_price("X") is None and p.avg_cost("X") is None  # flat
    p.on_fill(FillEvent("X", D, Side.BUY, 100, 50, 20, 45.0))
    assert p.stop_price("X") == 45.0
    p.on_fill(fill(Side.SELL, 100, 60, 20))
    assert p.stop_price("X") is None and p.avg_cost("X") is None


def test_avg_cost_includes_the_buy_commission():
    p = Portfolio(100_000)
    p.on_fill(fill(Side.BUY, 100, 50, 20))  # (5,000 + 20) / 100
    assert p.avg_cost("X") == pytest.approx(50.2)
    p.on_fill(fill(Side.SELL, 40, 60, 0))  # a partial sale keeps the average cost and the stop
    assert p.avg_cost("X") == pytest.approx(50.2)


def test_a_buy_without_a_stop_leaves_no_stop():
    p = Portfolio(100_000)
    p.on_fill(fill(Side.BUY, 10, 50))
    assert p.stop_price("X") is None


def test_marking_several_symbols_then_closing_the_day_gives_one_equity_point():
    p = Portfolio(100_000)
    p.on_fill(FillEvent("A", D, Side.BUY, 100, 50, 0))  # 95,000 cash
    p.on_fill(FillEvent("B", D, Side.BUY, 10, 100, 0))  # 94,000 cash
    p.mark(MarketEvent("A", D, 60, 60, 60, 60, 1))
    p.mark(MarketEvent("B", D, 90, 90, 90, 90, 1))
    assert p.equity_curve == []  # marking alone records nothing
    p.close_day(D)
    assert p.equity_curve == [(D, 94_000 + 100 * 60 + 10 * 90)]  # one point for the date
    assert p.invested_curve == [pytest.approx((6_000 + 900) / 100_900)]


def test_last_price_is_none_until_a_symbol_has_been_marked():
    p = Portfolio(1_000)
    assert p.last_price("X") is None
    p.on_bar(bar(50))
    assert p.last_price("X") == 50


def test_reserved_cash_is_not_available_until_released():
    p = Portfolio(10_000)
    p.reserve("A", 6_000)
    assert p.cash == 10_000 and p.available_cash == 4_000 and p.reserved_symbols == {"A"}
    p.reserve("B", 3_000)
    assert p.available_cash == 1_000
    p.release("A")
    p.release("A")  # releasing twice is harmless
    assert p.available_cash == 7_000 and p.reserved_symbols == {"B"}
