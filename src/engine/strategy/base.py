"""Strategy interface.

A strategy sees one bar at a time and may answer with a signal. It never sees the feed,
the portfolio or the broker, so it cannot peek at the future or at account state.
Any strategy that implements `on_bar` plugs into the engine unchanged (also in paper mode).
"""

from abc import ABC, abstractmethod

from engine.events import MarketEvent, SignalEvent


class Strategy(ABC):
    @abstractmethod
    def on_bar(self, bar: MarketEvent) -> SignalEvent | None:
        """Called once per bar, oldest first. Return a signal, or None to do nothing."""
