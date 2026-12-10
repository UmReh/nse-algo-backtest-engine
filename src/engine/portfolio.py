"""Portfolio: the book of record for cash, positions, equity and closed-trade P&L.

It turns signals into sized orders (step 3 of the data flow) and books fills (step 6).
Average-cost accounting: commission paid on a buy goes into the cost basis, so a trade's
P&L already includes both the buy and the sell costs.
"""

from datetime import date

from engine.events import FillEvent, MarketEvent, OrderEvent, Side, SignalEvent, SignalType


class Portfolio:
    def __init__(
        self,
        initial_cash: float,
        position_fraction: float = 0.10,
        sizing: str = "fixed",
        risk_per_trade: float = 0.02,
        atr_multiple: float = 2.0,
    ) -> None:
        if initial_cash <= 0 or not 0 < position_fraction <= 1:
            raise ValueError("need initial_cash > 0 and 0 < position_fraction <= 1")
        if sizing not in ("fixed", "risk") or not 0 < risk_per_trade <= 1 or atr_multiple <= 0:
            raise ValueError(
                "need sizing 'fixed' or 'risk', 0 < risk_per_trade <= 1, atr_multiple > 0"
            )
        self.cash = initial_cash
        self.position_fraction = position_fraction
        self.sizing, self.risk_per_trade, self.atr_multiple = sizing, risk_per_trade, atr_multiple
        self.positions: dict[str, int] = {}
        self.equity_curve: list[tuple[date, float]] = []
        self.invested_curve: list[float] = []  # share of equity held in positions, per bar
        self.closed_trades: list[float] = []  # net P&L of each sale, costs included
        self._avg_cost: dict[str, float] = {}  # per share, commission included
        self._stops: dict[str, float] = {}  # planned stop-loss of each open position
        self._last_price: dict[str, float] = {}
        self._reserved: dict[
            str, float
        ] = {}  # cash set aside for approved buys that have not filled yet

    @property
    def equity(self) -> float:
        """Cash plus positions valued at the latest known prices."""
        return self.cash + sum(q * self._last_price[s] for s, q in self.positions.items())

    @property
    def available_cash(self) -> float:
        """Cash not already promised to approved buys that fill at the next open. With several
        symbols two buys can be approved on the same date; both would see the full cash balance,
        so approved buys reserve cash until they fill or are cancelled."""
        return self.cash - sum(self._reserved.values())

    @property
    def reserved_symbols(self) -> set[str]:
        return set(self._reserved)

    def reserve(self, symbol: str, amount: float) -> None:
        """Set cash aside for a pending buy. At most one pending buy exists per symbol."""
        self._reserved[symbol] = amount

    def release(self, symbol: str) -> None:
        self._reserved.pop(symbol, None)

    def last_price(self, symbol: str) -> float | None:
        """Latest known close of a symbol (stale if it had no bar recently); None if never seen."""
        return self._last_price.get(symbol)

    def avg_cost(self, symbol: str) -> float | None:
        """Average entry price per share including the buy commission; None when flat."""
        return self._avg_cost.get(symbol)

    def stop_price(self, symbol: str) -> float | None:
        """Planned stop-loss of the open position; None when flat or opened without a stop."""
        return self._stops.get(symbol)

    def mark(self, bar: MarketEvent) -> None:
        """Value this symbol at the bar's close. With several symbols, mark every bar of the date
        first, then call `close_day` once."""
        self._last_price[bar.symbol] = bar.close

    def close_day(self, day: date) -> None:
        """Record ONE equity-curve point for the date, after all its bars have been marked."""
        self.equity_curve.append((day, self.equity))
        self.invested_curve.append((self.equity - self.cash) / self.equity)

    def on_bar(self, bar: MarketEvent) -> None:
        """Single-symbol shortcut: mark the bar and close its day."""
        self.mark(bar)
        self.close_day(bar.date)

    def order_from_signal(self, signal: SignalEvent, atr: float | None = None) -> OrderEvent | None:
        """Size an order, or None if there is nothing to do (the risk manager still reviews it).

        'fixed' sizing buys a fixed fraction of equity. 'risk' sizing risks `risk_per_trade` of equity
        between the entry and a stop `atr_multiple` x ATR below it, so every trade risks about the
        same rupees whatever the stock's volatility. It needs a usable ATR, otherwise no order."""
        held = self.positions.get(signal.symbol, 0)
        if signal.signal is SignalType.EXIT:
            return OrderEvent(signal.symbol, signal.date, Side.SELL, held) if held else None
        if held:
            return None  # already long: ignore repeat LONG
        price = self._last_price[signal.symbol]  # sized on last close; fill happens at next open
        if self.sizing == "fixed":
            qty, stop = int(self.position_fraction * self.equity // price), None
        else:
            if atr is None or atr <= 0:
                return None  # ATR still warming up, or flat prices: no stop distance to size from
            stop_distance = self.atr_multiple * atr
            stop = price - stop_distance
            if stop <= 0:
                return None  # volatility so large the stop would be below zero
            qty = int(self.equity * self.risk_per_trade // stop_distance)
        return OrderEvent(signal.symbol, signal.date, Side.BUY, qty, stop) if qty > 0 else None

    def on_fill(self, fill: FillEvent) -> None:
        """Book a fill. Impossible fills mean an upstream bug, so they raise instead of continuing."""
        s, held = fill.symbol, self.positions.get(fill.symbol, 0)
        self._last_price.setdefault(s, fill.price)
        if fill.side is Side.BUY:
            cost = fill.quantity * fill.price + fill.commission
            if cost > self.cash:
                raise ValueError(f"buy costs {cost:.2f} but cash is {self.cash:.2f}")
            basis = held * self._avg_cost.get(s, 0.0) + cost
            self.cash -= cost
            self.positions[s] = held + fill.quantity
            self._avg_cost[s] = basis / self.positions[s]
            if fill.stop_price is not None:
                self._stops[s] = fill.stop_price
        else:
            if fill.quantity > held:
                raise ValueError(f"sell {fill.quantity} but only hold {held}")
            proceeds = fill.quantity * fill.price - fill.commission
            self.cash += proceeds
            self.closed_trades.append(proceeds - fill.quantity * self._avg_cost[s])
            if fill.quantity == held:
                del self.positions[s], self._avg_cost[s]
                self._stops.pop(s, None)
            else:
                self.positions[s] = held - fill.quantity
