from datetime import date, timedelta

import pytest

from engine.events import MarketEvent, SignalType
from engine.strategy.base import Strategy
from engine.strategy.ma_crossover import MACrossover


def bars(closes: list[float]) -> list[MarketEvent]:
    return [
        MarketEvent("X", date(2024, 1, 1) + timedelta(days=i), c, c, c, c, 100)
        for i, c in enumerate(closes)
    ]


def signals(closes: list[float], short: int = 2, long: int = 3) -> list[tuple[int, SignalType]]:
    strat = MACrossover(short, long)
    out = [(i, strat.on_bar(b)) for i, b in enumerate(bars(closes))]
    return [(i, s.signal) for i, s in out if s is not None]


# Hand-worked with short=2, long=3 (short avg - long avg):
#   i=2: 0 (first reading)   i=3: 11-10.67=+0.33 -> crosses up -> LONG
#   i=4: +1  i=5: +0.67 (still above, no signal)
#   i=6: 12-12.67=-0.67 -> crosses down -> EXIT   i=7: negative, no repeat
CLOSES = [10, 10, 10, 12, 14, 14, 10, 10]


def test_signals_fire_only_on_the_cross_bars():
    assert signals(CLOSES) == [(3, SignalType.LONG), (6, SignalType.EXIT)]


def test_no_signal_during_warm_up_or_on_flat_data():
    assert signals([10, 20]) == []  # fewer than `long` bars
    assert signals([10] * 20) == []


def test_no_look_ahead_future_bars_cannot_change_earlier_signals():
    prefix = CLOSES[:5]
    wild_future = prefix + [1000, 1, 1000, 1, 5]
    assert signals(wild_future[:5]) == signals(prefix) == [(3, SignalType.LONG)]
    assert [s for s in signals(wild_future) if s[0] < 5] == signals(prefix)


def test_same_data_gives_same_signals():
    assert signals(CLOSES) == signals(CLOSES)


@pytest.mark.parametrize("short,long", [(3, 3), (5, 3), (0, 3), (-1, 3)])
def test_bad_windows_rejected(short, long):
    with pytest.raises(ValueError):
        MACrossover(short, long)


def test_strategy_interface_cannot_be_instantiated_without_on_bar():
    with pytest.raises(TypeError):
        Strategy()
