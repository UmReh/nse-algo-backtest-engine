from dataclasses import FrozenInstanceError
from datetime import date

import pytest

from engine.events import FillEvent, MarketEvent, OrderEvent, Side, SignalEvent, SignalType

D = date(2024, 1, 1)


def bar(**kw) -> MarketEvent:
    args = {"symbol": "RELIANCE.NS", "date": D, "open": 100, "high": 105, "low": 99}
    args |= {"close": 102, "volume": 1000}
    return MarketEvent(**{**args, **kw})


def test_events_hold_their_values():
    assert bar().close == 102
    assert SignalEvent("X", D, SignalType.LONG).signal is SignalType.LONG
    assert OrderEvent("X", D, Side.BUY, 10).quantity == 10
    fill = FillEvent("X", D, Side.SELL, 10, 100.0, 20.0)
    assert (fill.side, fill.price, fill.commission) == (Side.SELL, 100.0, 20.0)


def test_events_are_immutable():
    with pytest.raises(FrozenInstanceError):
        bar().close = 1


@pytest.mark.parametrize("bad", [{"open": 0}, {"close": -1}, {"high": 98}, {"volume": -1}])
def test_market_event_rejects_bad_bars(bad):
    with pytest.raises(ValueError):
        bar(**bad)


@pytest.mark.parametrize("qty", [0, -5])
def test_order_and_fill_reject_non_positive_quantity(qty):
    with pytest.raises(ValueError):
        OrderEvent("X", D, Side.BUY, qty)
    with pytest.raises(ValueError):
        FillEvent("X", D, Side.BUY, qty, 100.0, 0.0)


def test_fill_rejects_bad_price_or_commission():
    with pytest.raises(ValueError):
        FillEvent("X", D, Side.BUY, 1, 0.0, 0.0)
    with pytest.raises(ValueError):
        FillEvent("X", D, Side.BUY, 1, 100.0, -1.0)


def test_order_stop_price_is_optional_and_must_be_positive():
    assert OrderEvent("X", D, Side.BUY, 10).stop_price is None
    assert OrderEvent("X", D, Side.BUY, 10, 95.5).stop_price == 95.5
    with pytest.raises(ValueError):
        OrderEvent("X", D, Side.BUY, 10, 0)


def test_fill_stop_price_is_optional_and_must_be_positive():
    assert FillEvent("X", D, Side.BUY, 10, 100.0, 0.0).stop_price is None
    assert FillEvent("X", D, Side.BUY, 10, 100.0, 0.0, 96.0).stop_price == 96.0
    with pytest.raises(ValueError):
        FillEvent("X", D, Side.BUY, 10, 100.0, 0.0, -1.0)
