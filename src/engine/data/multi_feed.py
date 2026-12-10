"""Replay several symbols together, one DATE at a time.

For each date the feed hands out every symbol's bar for that date at once (sorted by symbol, so the
order is deterministic), then moves to the next date. Nothing from a later date is ever visible, so
there is no look-ahead across symbols either. A symbol with no bar on a date (holiday, suspension,
a gap in the data) is simply absent from that date's list: the engine must cope with that.

Each symbol is validated by the single-symbol `DataFeed`, so the same quality rules apply and a bad
symbol is named in the error. Like `DataFeed`, the full history is private.
"""

from collections import defaultdict
from datetime import date

import pandas as pd

from engine.data.feed import DataFeed
from engine.events import MarketEvent


class MultiFeed:
    def __init__(self, bars_by_symbol: dict[str, pd.DataFrame]) -> None:
        """Raises ValueError (naming the symbol) if any symbol has error-level bad data."""
        self.symbols = sorted(bars_by_symbol)
        by_date: dict[date, list[MarketEvent]] = defaultdict(list)
        for symbol in self.symbols:
            single = DataFeed(symbol, bars_by_symbol[symbol])  # validates and builds the events
            while (bar := single.next_bar()) is not None:
                by_date[bar.date].append(bar)
        # symbols were visited in sorted order, so each day's list is already sorted by symbol
        self._days = sorted(by_date.items())
        self._next = 0

    def has_next(self) -> bool:
        return self._next < len(self._days)

    def next_date(self) -> tuple[date, list[MarketEvent]] | None:
        """The next date and the bars that exist on it, or None when the data is finished."""
        if not self.has_next():
            return None
        day = self._days[self._next]
        self._next += 1
        return day
