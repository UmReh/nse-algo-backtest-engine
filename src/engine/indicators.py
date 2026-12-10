"""Streaming indicators. Each is fed one bar at a time, so it can only know the past and present.

ATR (Average True Range) measures how far a price typically moves in a bar, including gaps.
Used to size positions and place stops in rupees of real volatility, not a fixed percentage.
"""

from statistics import fmean

from engine.events import MarketEvent


class ATR:
    """Wilder's ATR. First value on bar `period + 1` (needs `period` true ranges, and the
    first bar has none because it has no previous close); `update` returns None before that."""

    def __init__(self, period: int = 14) -> None:
        if period < 1:
            raise ValueError("period must be >= 1")
        self.period = period
        self.value: float | None = None
        self._prev_close: float | None = None
        self._warmup: list[float] = []  # true ranges collected until the first ATR exists

    def update(self, bar: MarketEvent) -> float | None:
        """Feed the next bar (oldest first). Returns the ATR including this bar, or None."""
        prev, self._prev_close = self._prev_close, bar.close
        if prev is None:
            return None
        # true range: the day's range, widened to include any gap from the previous close
        tr = max(bar.high - bar.low, abs(bar.high - prev), abs(bar.low - prev))
        if self.value is not None:
            self.value = (self.value * (self.period - 1) + tr) / self.period  # Wilder smoothing
        else:
            self._warmup.append(tr)
            if len(self._warmup) == self.period:
                self.value = fmean(self._warmup)
        return self.value
