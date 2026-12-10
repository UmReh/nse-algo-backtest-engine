"""Moving-average crossover: the first strategy.

LONG when the short average crosses above the long average, EXIT when it crosses below.
It builds its own history from the bars it is given (never from the feed), keeps no
position state (the portfolio owns that), and decides on today's close; the broker
fills at the next bar's open.
"""

from collections import deque
from statistics import fmean

from engine.events import MarketEvent, SignalEvent, SignalType
from engine.strategy.base import Strategy


class MACrossover(Strategy):
    def __init__(self, short: int = 10, long: int = 30) -> None:
        if not 0 < short < long:
            raise ValueError("need 0 < short < long")
        self.short, self.long = short, long
        self._closes: deque[float] = deque(maxlen=long)
        self._prev_diff: float | None = None  # short avg minus long avg on the previous bar

    def on_bar(self, bar: MarketEvent) -> SignalEvent | None:
        """Signal only on the bar where the averages cross, not on every bar after."""
        self._closes.append(bar.close)
        if len(self._closes) < self.long:
            return None  # warm-up: not enough history for the long average
        closes = list(self._closes)
        diff = fmean(closes[-self.short :]) - fmean(closes)
        prev, self._prev_diff = self._prev_diff, diff
        if prev is None:
            return None  # a cross needs two readings; starting already above is not a cross
        if prev <= 0 < diff:
            return SignalEvent(bar.symbol, bar.date, SignalType.LONG)
        if prev >= 0 > diff:
            return SignalEvent(bar.symbol, bar.date, SignalType.EXIT)
        return None
