"""Simulated broker: fills approved orders at the next bar's open, with costs.

The close the strategy decided on is not a price you could trade at, so an order placed
after bar t fills at the open of a later bar (enforced here, not just by call order).
It accepts only `ApprovedOrder`, so nothing can skip the risk manager.

v0 costs are fixed: flat brokerage, a percentage for STT/other charges (approximate),
and constant slippage. Shortcut: slippage ignores volume and volatility; v1 adds a model.
"""

from engine.events import FillEvent, MarketEvent, OrderEvent, Side
from engine.risk.manager import ApprovedOrder


class SimBroker:
    def __init__(
        self, brokerage: float = 20.0, charges_pct: float = 0.001, slippage_pct: float = 0.0005
    ) -> None:
        if min(brokerage, charges_pct, slippage_pct) < 0:
            raise ValueError("costs cannot be negative")
        self.brokerage, self.charges_pct, self.slippage_pct = brokerage, charges_pct, slippage_pct
        self._pending: list[OrderEvent] = []

    def submit(self, approved: ApprovedOrder) -> None:
        """Queue an order for the next bar. Raw OrderEvents are refused."""
        if not isinstance(approved, ApprovedOrder):
            raise TypeError("broker accepts only ApprovedOrder (orders must pass the risk manager)")
        self._pending.append(approved.order)

    def on_bar(self, bar: MarketEvent) -> list[FillEvent]:
        """Fill queued orders for this symbol that were placed before this bar."""
        fills, waiting = [], []
        for order in self._pending:
            ready = order.symbol == bar.symbol and bar.date > order.date
            (fills if ready else waiting).append(self._fill(order, bar) if ready else order)
        self._pending = waiting
        return fills

    def _fill(self, order: OrderEvent, bar: MarketEvent) -> FillEvent:
        """Slippage moves the price against us; brokerage and charges become commission."""
        sign = 1 if order.side is Side.BUY else -1
        price = bar.open * (1 + sign * self.slippage_pct)
        commission = self.brokerage + self.charges_pct * price * order.quantity
        return FillEvent(order.symbol, bar.date, order.side, order.quantity, price, commission)
