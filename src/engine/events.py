"""Event types passed between engine components.

Events are frozen (immutable) so no module can rewrite history after the fact;
this supports the determinism rule. Validation runs at creation so bad data is
rejected at the point it enters the system, not three modules later.
"""

from dataclasses import dataclass
from datetime import date
from enum import Enum


class SignalType(Enum):
    LONG = "LONG"
    EXIT = "EXIT"


class Side(Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True)
class MarketEvent:
    """One daily bar. Emitted by the feed; the strategy's only view of the market."""

    symbol: str
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int

    def __post_init__(self) -> None:
        if min(self.open, self.high, self.low, self.close) <= 0:
            raise ValueError("prices must be positive")
        if self.high < self.low:
            raise ValueError("high must be >= low")
        if self.volume < 0:
            raise ValueError("volume must be >= 0")


@dataclass(frozen=True)
class SignalEvent:
    """Strategy intent (LONG or EXIT). Carries no size: sizing is not the strategy's job."""

    symbol: str
    date: date
    signal: SignalType


@dataclass(frozen=True)
class OrderEvent:
    """A proposed order. Must pass the risk manager before the broker sees it."""

    symbol: str
    date: date
    side: Side
    quantity: int
    stop_price: float | None = None  # planned stop-loss for a buy; used from Chunk 16

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        if self.stop_price is not None and self.stop_price <= 0:
            raise ValueError("stop_price must be positive")


@dataclass(frozen=True)
class FillEvent:
    """Result of execution: actual price and cost, which the portfolio books."""

    symbol: str
    date: date
    side: Side
    quantity: int
    price: float
    commission: float
    stop_price: float | None = (
        None  # copied from the buy order; the portfolio keeps it with the position
    )
    slippage: float = 0.0  # what slippage cost in rupees: |fill price - reference price| x quantity

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        if self.price <= 0:
            raise ValueError("price must be positive")
        if self.commission < 0:
            raise ValueError("commission must be >= 0")
        if self.stop_price is not None and self.stop_price <= 0:
            raise ValueError("stop_price must be positive")
