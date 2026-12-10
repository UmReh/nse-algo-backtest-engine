from datetime import date, timedelta

import pytest

from engine.events import MarketEvent
from engine.indicators import ATR


def bar(i: int, high: float, low: float, close: float) -> MarketEvent:
    return MarketEvent("X", date(2024, 1, 1) + timedelta(days=i), close, high, low, close, 100)


# (high, low, close) per bar. True range = max(H-L, |H-prevC|, |L-prevC|):
#   bar2: max(2, |11-9|=2, |9-9|=0)    = 2
#   bar3: max(3, |13-10|=3, |10-10|=0) = 3
#   bar4: max(3, |12-12|=0, |9-12|=3)  = 3   (a gap down widens the range)
#   bar5: max(2, |14-10|=4, |12-10|=2) = 4   (a gap up widens the range)
#   bar6: max(2, |13-13|=0, |11-13|=2) = 2
HAND = [(10, 8, 9), (11, 9, 10), (13, 10, 12), (12, 9, 10), (14, 12, 13), (13, 11, 12)]


def test_atr_matches_a_hand_calculation():
    atr = ATR(period=3)
    values = [atr.update(bar(i, *b)) for i, b in enumerate(HAND)]
    assert values[:3] == [None, None, None]  # bar 1 has no previous close; 3 true ranges needed
    assert values[3] == pytest.approx(8 / 3)  # (2 + 3 + 3) / 3
    assert values[4] == pytest.approx(28 / 9)  # (8/3 * 2 + 4) / 3   Wilder smoothing
    assert values[5] == pytest.approx(74 / 27)  # (28/9 * 2 + 2) / 3
    assert atr.value == values[5]


def test_default_period_is_14_and_the_first_14_bars_are_undefined():
    atr = ATR()
    values = [atr.update(bar(i, 101, 99, 100)) for i in range(20)]  # constant range 2, no gaps
    assert values[:14] == [None] * 14
    assert values[14] == 2.0 and values[19] == 2.0


def test_future_bars_cannot_change_earlier_values():
    def run(rows):
        atr = ATR(period=3)
        return [atr.update(bar(i, *b)) for i, b in enumerate(rows)]

    wild_future = HAND[:4] + [(500, 1, 250), (900, 2, 3)]
    assert run(wild_future)[:4] == run(HAND)[:4]


def test_bad_period_rejected():
    with pytest.raises(ValueError):
        ATR(0)
