"""Risk manager: reviews every order before it can reach the broker.

It approves, resizes or rejects, and always gives a reason. Approved orders come back
wrapped in `ApprovedOrder`, which only this module can create, so the broker can accept
nothing else and a bypass would be a deliberate violation, not an accident.

Two different brakes, on purpose:
- The KILL SWITCH is an emergency stop. Once tripped (by hand, or by a drawdown from the equity
  peak) it stays on until `reset()` is called, as in real firms where a person must find out what
  went wrong before trading resumes. The engine never resets it by itself.
- The DAILY LOSS LIMIT is a circuit breaker. If a day ends more than X% below its starting equity,
  new buys decided that day are rejected; the next day's buys are allowed again with no human
  action. One bad day is normal noise, so the pause only stops us from chasing the loss.
Neither trips or clears the other. Sells (and stop exits) are always allowed by both.

Position-level vs portfolio-level limits: `max_position_pct` limits ONE symbol; two more limits look at the
whole portfolio, so several individually reasonable positions cannot add up to too much risk (concentration):
- `max_open_positions`: how many different symbols may be held. Buys that are approved but not yet
  filled count, otherwise several buys approved on one date could all squeeze in.
- `max_total_invested`: total value of all positions plus cash reserved for pending buys, as a share
  of equity. It uses CURRENT values, so a winner that has grown leaves less room for new buys, which
  the per-symbol limit (checked only when buying) cannot see.

Daily bars cannot show a loss "during" the day, and an order decided at a bar's close fills at the
next open. So the limit is measured at the close (against the previous close's equity) and blocks
the buys decided on that bar. With intraday data (v3) the same rule would block within the day.

Shortcut: the cash check uses a price buffer instead of exact fill cost (commission and
gap-ups are unknown at review time).
"""

import logging
from dataclasses import dataclass, replace
from datetime import date

from engine.events import OrderEvent, Side
from engine.logging_setup import log_event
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
        self,
        max_position_pct: float = 0.20,
        max_drawdown: float = 0.20,
        price_buffer: float = 0.02,
        daily_loss_limit: float | None = 0.03,
        max_open_positions: int | None = 3,
        max_total_invested: float | None = 0.60,
    ) -> None:
        """`daily_loss_limit` is a fraction of the day's starting equity; `max_total_invested` a fraction
        of equity. For each of the last three, None turns the limit off."""
        if not (0 < max_position_pct <= 1 and 0 < max_drawdown < 1 and price_buffer >= 0):
            raise ValueError("bad risk settings")
        if daily_loss_limit is not None and not 0 < daily_loss_limit < 1:
            raise ValueError("daily_loss_limit must be None or between 0 and 1")
        if max_open_positions is not None and max_open_positions < 1:
            raise ValueError("max_open_positions must be None or at least 1")
        if max_total_invested is not None and not 0 < max_total_invested <= 1:
            raise ValueError("max_total_invested must be None or in (0, 1]")
        self.max_position_pct, self.max_drawdown, self.price_buffer = (
            max_position_pct,
            max_drawdown,
            price_buffer,
        )
        self.daily_loss_limit = daily_loss_limit
        self.max_open_positions, self.max_total_invested = max_open_positions, max_total_invested
        self.position_cap_blocked = 0  # buys rejected because the open-position cap was reached
        self.invested_cap_limited = 0  # buys resized or rejected because of the total-invested cap
        self.killed = False
        self.kill_reason = ""
        self._peak = 0.0
        self._limit_day: date | None = (
            None  # the day the limit was hit; buys dated then are blocked
        )
        self._limit_loss = 0.0  # that day's loss, as a fraction of its starting equity
        self.daily_limit_days: list[date] = []
        self.daily_limit_blocked = 0  # buys rejected because of the daily limit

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

    def check_daily_loss(self, day: date, equity: float, day_start_equity: float) -> None:
        """Hit the daily limit if `day` closed more than the limit below its starting equity.
        Only buys dated `day` are blocked, so the next day needs no reset. A loss of exactly the
        limit does not count ("more than X%")."""
        if self.daily_loss_limit is None or self._limit_day == day:
            return
        if equity < day_start_equity * (1 - self.daily_loss_limit):
            self._limit_day, self._limit_loss = day, 1 - equity / day_start_equity
            self.daily_limit_days.append(day)
            log_event(logger, "daily_limit_hit", date=day, start_equity=round(day_start_equity, 2),
                      equity=round(equity, 2), loss_pct=round(self._limit_loss * 100, 2),
                      limit_pct=round(self.daily_loss_limit * 100, 2))  # fmt: skip

    def review(self, order: OrderEvent, price: float, portfolio: Portfolio) -> Decision:
        """`price` is the latest close, used to value the order."""
        held = portfolio.positions.get(order.symbol, 0)
        if order.side is Side.SELL:
            allowed, limit = min(order.quantity, held), "shares held"
        elif self.killed:
            return self._log(order, None, f"kill switch on: {self.kill_reason}")
        elif order.date == self._limit_day:
            self.daily_limit_blocked += 1
            return self._log(
                order,
                None,
                f"rejected: daily loss limit (down {self._limit_loss * 100:.2f}% today, "
                f"limit {self.daily_loss_limit * 100:g}%)",
            )
        else:
            held_symbols = set(portfolio.positions)
            open_symbols = held_symbols | portfolio.reserved_symbols  # held + approved-but-unfilled
            cap = self.max_open_positions
            if cap is not None and order.symbol not in open_symbols and len(open_symbols) >= cap:
                self.position_cap_blocked += 1
                pending = len(open_symbols - held_symbols)
                return self._log(
                    order,
                    None,
                    f"rejected: max open positions {len(open_symbols)}/{cap} "
                    f"({len(held_symbols)} held, {pending} pending)",
                )
            room = self.max_position_pct * portfolio.equity - held * price
            limits = {"max position size": int(room // price) if room > 0 else 0}
            if self.max_total_invested is not None:
                committed = portfolio.equity - portfolio.available_cash  # positions + reserved cash
                room_total = self.max_total_invested * portfolio.equity - committed
                label = f"portfolio invested cap {self.max_total_invested * 100:g}%"
                limits[label] = int(room_total // price) if room_total > 0 else 0
            limits["available cash"] = int(
                portfolio.available_cash // (price * (1 + self.price_buffer))
            )
            smallest = min(limits.values())
            limit = next(
                name for name, qty in limits.items() if qty == smallest
            )  # ties: first listed
            allowed = min(order.quantity, smallest)
            if allowed < order.quantity and limit.startswith("portfolio invested cap"):
                self.invested_cap_limited += 1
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
