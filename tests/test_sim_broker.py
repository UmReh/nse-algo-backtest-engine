from datetime import date

import pytest

from engine.events import FillEvent, MarketEvent, OrderEvent, Side
from engine.execution.sim_broker import SimBroker
from engine.portfolio import Portfolio
from engine.risk.manager import RiskManager

D1, D2, D3 = date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3)


def bar(day: date, open_: float, symbol: str = "X") -> MarketEvent:
    return MarketEvent(symbol, day, open_, open_ + 1, open_ - 1, open_, 100)


def approved(side: Side, qty: int, symbol: str = "X"):
    """Get an ApprovedOrder the legitimate way: through the risk manager."""
    p = Portfolio(1_000_000)
    p.on_bar(bar(D1, 100, symbol))
    if side is Side.SELL:
        p.on_fill(FillEvent(symbol, D1, Side.BUY, qty, 100, 0))
    order = OrderEvent(symbol, D1, side, qty)
    return RiskManager(max_position_pct=1.0).review(order, 100, p).approved


def test_order_fills_at_next_bars_open_never_the_same_bar():
    b = SimBroker()
    b.submit(approved(Side.BUY, 100))
    assert b.on_bar(bar(D1, 100)) == []  # same bar as the order: no fill
    (fill,) = b.on_bar(bar(D2, 100))
    assert fill.date == D2


def test_buy_and_sell_costs_worked_out_by_hand():
    b = SimBroker()  # 20 flat, 0.1% charges, 0.05% slippage
    b.submit(approved(Side.BUY, 100))
    (buy,) = b.on_bar(bar(D2, 100))
    assert buy.price == pytest.approx(100.05)
    assert buy.commission == pytest.approx(20 + 0.001 * 10_005)  # 30.005
    b.submit(approved(Side.SELL, 100))
    (sell,) = b.on_bar(bar(D2, 100))  # order dated D1 so it is ready
    assert sell.price == pytest.approx(99.95)
    assert sell.commission == pytest.approx(29.995)


def test_round_trip_at_unchanged_price_loses_exactly_the_costs():
    b, p = SimBroker(), Portfolio(100_000)
    p.on_bar(bar(D1, 100))
    b.submit(approved(Side.BUY, 100))
    for f in b.on_bar(bar(D2, 100)):
        p.on_fill(f)
    b.submit(approved(Side.SELL, 100))
    for f in b.on_bar(bar(D3, 100)):
        p.on_fill(f)
    # slippage 5 + 5, commission 30.005 + 29.995 = 70
    assert p.closed_trades == [pytest.approx(-70)]


def test_raw_order_event_is_refused():
    with pytest.raises(TypeError):
        SimBroker().submit(OrderEvent("X", D1, Side.BUY, 10))


def test_each_order_fills_only_once():
    b = SimBroker()
    b.submit(approved(Side.BUY, 10))
    assert len(b.on_bar(bar(D2, 100))) == 1
    assert b.on_bar(bar(D3, 100)) == []


def test_order_for_another_symbol_stays_queued():
    b = SimBroker()
    b.submit(approved(Side.BUY, 10, symbol="Y"))
    assert b.on_bar(bar(D2, 100, symbol="X")) == []
    assert len(b.on_bar(bar(D3, 100, symbol="Y"))) == 1


def test_negative_costs_rejected():
    with pytest.raises(ValueError):
        SimBroker(brokerage=-1)


def approved_with_stop(stop: float | None, side: Side = Side.BUY, qty: int = 100):
    p = Portfolio(1_000_000)
    p.on_bar(bar(D1, 100))
    if side is Side.SELL:
        p.on_fill(FillEvent("X", D1, Side.BUY, qty, 100, 0))
    order = OrderEvent("X", D1, side, qty, stop)
    return RiskManager(max_position_pct=1.0).review(order, 100, p).approved


def test_buy_is_cancelled_when_the_bar_opens_at_or_below_its_planned_stop():
    for open_ in (95, 96):  # below the stop, and exactly at it
        b = SimBroker()
        b.submit(approved_with_stop(96))
        assert b.on_bar(bar(D2, open_)) == []  # no fill, so no costs either
        assert len(b.cancelled) == 1
        assert b.on_bar(bar(D3, 100)) == []  # and it does not come back later


def test_buy_above_its_planned_stop_fills_and_carries_the_stop():
    b = SimBroker()
    b.submit(approved_with_stop(96))
    (fill,) = b.on_bar(bar(D2, 97))
    assert fill.stop_price == 96 and b.cancelled == []


def test_a_sell_is_never_cancelled_by_a_stop_rule():
    b = SimBroker()
    b.submit(approved_with_stop(None, Side.SELL))
    assert len(b.on_bar(bar(D2, 50))) == 1


def test_execute_stop_applies_slippage_and_costs_on_the_bar_it_triggers():
    b = SimBroker()  # 20 flat, 0.1% charges, 0.05% slippage
    fill = b.execute_stop(approved_with_stop(None, Side.SELL, 200), bar(D1, 100), 96.0)
    assert fill.date == D1  # the bar it triggers on, not a later one
    assert fill.price == pytest.approx(96 * 0.9995)  # 95.952: a stop is not a guaranteed price
    assert fill.commission == pytest.approx(20 + 0.001 * 95.952 * 200)  # 39.1904


def test_execute_stop_refuses_raw_orders_and_buys():
    with pytest.raises(TypeError):
        SimBroker().execute_stop(OrderEvent("X", D1, Side.SELL, 10), bar(D1, 100), 96.0)
    with pytest.raises(ValueError):
        SimBroker().execute_stop(approved_with_stop(None, Side.BUY), bar(D1, 100), 96.0)


def test_pending_orders_is_a_read_only_view_of_the_queue():
    b = SimBroker()
    b.submit(approved(Side.BUY, 10))
    queue = b.pending_orders
    assert [o.quantity for o in queue] == [10] and isinstance(queue, tuple)
    b.on_bar(bar(D2, 100))  # the order fills, so the queue empties
    assert b.pending_orders == () and len(queue) == 1  # the earlier snapshot did not change
