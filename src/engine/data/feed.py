"""Replay stored bars one at a time as MarketEvents.

The feed is the only door market data goes through, so look-ahead bias is prevented by
construction: future bars are held in a private list and only handed out one per call.
Nothing public exposes the full history; consumers build their own history from events.
"""

import pandas as pd

from engine.data.quality import check_bars
from engine.events import MarketEvent


class DataFeed:
    """Emits one symbol's daily bars, oldest first, one per `next_bar()` call."""

    def __init__(self, symbol: str, bars: pd.DataFrame) -> None:
        """Refuses data with error-level quality issues so bad rows cannot enter a backtest."""
        self.symbol = symbol
        bars = bars.sort_values("date").reset_index(drop=True)
        errors = [i for i in check_bars(bars) if i.severity == "error"] if len(bars) else []
        if errors:
            raise ValueError(f"bad data for {symbol}: {errors[0].kind} on {errors[0].date}")
        self._events = [
            MarketEvent(
                symbol, r.date.date(), float(r.open), float(r.high), float(r.low),
                float(r.close), int(r.volume),
            )
            for r in bars.itertuples()
        ]  # fmt: skip
        self._next = 0

    def has_next(self) -> bool:
        return self._next < len(self._events)

    def next_bar(self) -> MarketEvent | None:
        """Return the next bar and advance, or None when the data is finished."""
        if not self.has_next():
            return None
        event = self._events[self._next]
        self._next += 1
        return event
