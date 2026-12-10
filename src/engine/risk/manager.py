"""Risk manager: reviews every order before it can reach the broker.

It approves, resizes or rejects, and always gives a reason. Approved orders come back
wrapped in `ApprovedOrder`, which only this module can create, so the broker can accept
nothing else and a bypass would be a deliberate violation, not an accident.

The kill switch latches: once tripped (by hand or by drawdown) it stays on until `reset()` is
called, as in real firms where a person decides when trading may resume. The engine never
resets it by itself, so in a backtest a tripped switch stops buying for the rest of the run.

Shortcut: the cash check uses a price buffer instead of exact fill cost (commission and
gap-ups are unknown at review time).
"""

import logging
from dataclasses import dataclass, replace

from engine.events import OrderEvent, Side
from engine.portfolio import Portfolio

logger = logging.getLogger(__name__)
_TOKEN = object()  # only RiskManager holds this


@dataclass(frozen=True)
class ApprovedOrder:
    order: OrderEvent
    _token: object

    def __post_init__(self) -> None:
        if self._token is not _TOKEN:
            raise ValueError("ApprovedOrder can only be created by RiskManager")


@dataclass(frozen=True)
class Decision:
    approved: ApprovedOrder | None  # None means rejected
    reason: str


class RiskManager:
    def __init__(
        self, max_position_pct: float = 0.20, max_drawdown: float = 0.20, price_buffer: float = 0.02
    ) -> None:
        if not (0 < max_position_pct <= 1 and 0 < max_drawdown < 1 and price_buffer >= 0):
            raise ValueError("bad risk settings")
        self.max_position_pct, self.max_drawdown, self.price_buffer = (
            max_position_pct,
            max_drawdown,
            price_buffer,
        )
        self.killed = False
        self.kill_reason = ""
        self._peak = 0.0

    def trip(self, reason: str) -> None:
        """Kill switch: block all new buying for the rest of the run."""
        if not self.killed:
            self.killed, self.kill_reason = True, reason
            logger.warning("KILL SWITCH: %s", reason)

    def reset(self) -> None:
        """Manual restart. The drawdown peak starts fresh at the next equity check; keeping the
        old peak would re-trip the switch immediately."""
        self.killed, self.kill_reason, self._peak = False, "", 0.0
        logger.warning("KILL SWITCH RESET")

    def check_equity(self, equity: float) -> None:
        """Trip the kill switch if equity has fallen too far below its peak."""
        self._peak = max(self._peak, equity)
        if equity < self._peak * (1 - self.max_drawdown):
            self.trip(
                f"equity {equity:,.2f} is over {self.max_drawdown:.0%} below peak {self._peak:,.2f}"
            )

    def review(self, order: OrderEvent, price: float, portfolio: Portfolio) -> Decision:
        """`price` is the latest close, used to value the order."""
        held = portfolio.positions.get(order.symbol, 0)
        if order.side is Side.SELL:
            allowed, limit = min(order.quantity, held), "shares held"
        elif self.killed:
            return self._log(order, None, f"kill switch on: {self.kill_reason}")
        else:
            room = self.max_position_pct * portfolio.equity - held * price
            by_position = int(room // price) if room > 0 else 0
            by_cash = int(portfolio.cash // (price * (1 + self.price_buffer)))
            allowed = min(order.quantity, by_position, by_cash)
            limit = "max position size" if by_position <= by_cash else "available cash"
        if allowed <= 0:
            if order.side is Side.SELL:
                return self._log(order, None, "rejected: nothing to sell")
            return self._log(order, None, f"rejected: no room ({limit})")
        if allowed < order.quantity:
            return self._log(order, allowed, f"resized {order.quantity} -> {allowed} ({limit})")
        return self._log(order, allowed, "approved: within limits")

    def _log(self, order: OrderEvent, qty: int | None, reason: str) -> Decision:
        approved = ApprovedOrder(replace(order, quantity=qty), _TOKEN) if qty else None
        logger.info("%s %s x%s: %s", order.side.value, order.symbol, order.quantity, reason)
        return Decision(approved, reason)
