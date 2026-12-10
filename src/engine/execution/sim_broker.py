"""Simulated broker: fills approved orders at the next bar's open, with costs.

The close the strategy decided on is not a price you could trade at, so an order placed
after bar t fills at the open of a later bar (enforced here, not just by call order).
It accepts only `ApprovedOrder`, so nothing can skip the risk manager.

v0 costs are fixed: flat brokerage, a percentage for STT/other charges (approximate),
and constant slippage. Shortcut: slippage ignores volume and volatility; v1 adds a model.

Two things differ from the plain next-open rule, both for stops:
- A buy whose bar opens at or below its planned stop is CANCELLED at fill time (no fill, no
  costs): buying only to be stopped out at the same price would just pay costs twice.
- `execute_stop` fills a protective exit on the bar it triggers on, at a price the engine
  chooses (the stop, or the open if the bar gapped through it). It is the only same-bar fill.
"""

import logging

from engine.events import FillEvent, MarketEvent, OrderEvent, Side
from engine.logging_setup import log_event
from engine.risk.manager import ApprovedOrder

log = logging.getLogger(__name__)


class SimBroker:
    """Fills orders with costs. Slippage has two models:
    - "flat": always `slippage_pct` of the price (0.05%).
    - "vol":  max(`slippage_pct`, `vol_k` x ATR/close), so slippage grows when the stock is volatile
      and never drops below the flat floor. The caller passes `volatility` (ATR / close as a fraction,
      from BEFORE the bar being filled); without it the floor applies.
    """

    def __init__(
        self,
        brokerage: float = 20.0,
        charges_pct: float = 0.001,
        slippage_pct: float = 0.0005,
        slippage_mode: str = "flat",
        vol_k: float = 0.05,
    ) -> None:
        if min(brokerage, charges_pct, slippage_pct, vol_k) < 0:
            raise ValueError("costs cannot be negative")
        if slippage_mode not in ("flat", "vol"):
            raise ValueError("slippage_mode must be 'flat' or 'vol'")
        self.brokerage, self.charges_pct, self.slippage_pct = brokerage, charges_pct, slippage_pct
        self.slippage_mode, self.vol_k = slippage_mode, vol_k
        self._pending: list[OrderEvent] = []
        self.cancelled: list[
            OrderEvent
        ] = []  # entries cancelled because the bar opened at/below the stop

    @property
    def pending_orders(self) -> tuple[OrderEvent, ...]:
        """Orders queued for a later bar (read-only copy)."""
        return tuple(self._pending)

    def submit(self, approved: ApprovedOrder) -> None:
        """Queue an order for the next bar. Raw OrderEvents are refused."""
        if not isinstance(approved, ApprovedOrder):
            raise TypeError("broker accepts only ApprovedOrder (orders must pass the risk manager)")
        self._pending.append(approved.order)

    def slippage_rate(self, volatility: float | None) -> float:
        """The fraction of the price that slippage costs on a fill, for the current model."""
        if self.slippage_mode == "vol" and volatility is not None:
            return max(self.slippage_pct, self.vol_k * volatility)
        return self.slippage_pct

    def on_bar(self, bar: MarketEvent, volatility: float | None = None) -> list[FillEvent]:
        """Fill queued orders for this symbol that were placed before this bar."""
        fills, waiting = [], []
        for order in self._pending:
            if not (order.symbol == bar.symbol and bar.date > order.date):
                waiting.append(order)
            elif (
                order.side is Side.BUY
                and order.stop_price is not None
                and bar.open <= order.stop_price
            ):
                self.cancelled.append(order)
                log_event(log, "entry_cancelled", date=bar.date, symbol=order.symbol,
                          reason="opened at/below planned stop", open=round(bar.open, 2),
                          stop=round(order.stop_price, 2))  # fmt: skip
            else:
                fills.append(self._fill(order, bar, volatility))
        self._pending = waiting
        return fills

    def execute_stop(
        self,
        approved: ApprovedOrder,
        bar: MarketEvent,
        reference_price: float,
        volatility: float | None = None,
    ) -> FillEvent:
        """Fill a risk-approved stop-loss sell NOW, on `bar`, at `reference_price` (the stop, or the
        open if it gapped below the stop). A triggered stop is a market order, so slippage and
        costs still apply: the fill is slightly worse than the stop price."""
        if not isinstance(approved, ApprovedOrder):
            raise TypeError("broker accepts only ApprovedOrder (orders must pass the risk manager)")
        order = approved.order
        if order.side is not Side.SELL:
            raise ValueError("execute_stop is for sell orders only")
        price = reference_price * (1 - self.slippage_rate(volatility))
        commission = self.brokerage + self.charges_pct * price * order.quantity
        slipped = (reference_price - price) * order.quantity
        return FillEvent(
            order.symbol, bar.date, Side.SELL, order.quantity, price, commission, None, slipped
        )

    def _fill(self, order: OrderEvent, bar: MarketEvent, volatility: float | None) -> FillEvent:
        """Slippage moves the price against us; brokerage and charges become commission."""
        sign = 1 if order.side is Side.BUY else -1
        price = bar.open * (1 + sign * self.slippage_rate(volatility))
        commission = self.brokerage + self.charges_pct * price * order.quantity
        slipped = abs(price - bar.open) * order.quantity
        return FillEvent(
            order.symbol, bar.date, order.side, order.quantity, price, commission, order.stop_price,
            slipped,
        )  # fmt: skip
