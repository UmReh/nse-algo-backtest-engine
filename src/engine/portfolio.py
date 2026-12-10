"""Portfolio: the book of record for cash, positions, equity and closed-trade P&L.

It turns signals into sized orders (step 3 of the data flow) and books fills (step 6).
Average-cost accounting: commission paid on a buy goes into the cost basis, so a trade's
P&L already includes both the buy and the sell costs.
"""

from datetime import date

from engine.events import FillEvent, MarketEvent, OrderEvent, Side, SignalEvent, SignalType


class Portfolio:
    def __init__(self, initial_cash: float, position_fraction: float = 0.10) -> None:
        if initial_cash <= 0 or not 0 < position_fraction <= 1:
            raise ValueError("need initial_cash > 0 and 0 < position_fraction <= 1")
        self.cash = initial_cash
        self.position_fraction = position_fraction
        self.positions: dict[str, int] = {}
        self.equity_curve: list[tuple[date, float]] = []
        self.invested_curve: list[float] = []  # share of equity held in positions, per bar
        self.closed_trades: list[float] = []  # net P&L of each sale, costs included
        self._avg_cost: dict[str, float] = {}  # per share, commission included
        self._last_price: dict[str, float] = {}

    @property
    def equity(self) -> float:
        """Cash plus positions valued at the latest known prices."""
        return self.cash + sum(q * self._last_price[s] for s, q in self.positions.items())

    def on_bar(self, bar: MarketEvent) -> None:
        """Mark to market at the bar's close and record one equity-curve point."""
        self._last_price[bar.symbol] = bar.close
        self.equity_curve.append((bar.date, self.equity))
        self.invested_curve.append((self.equity - self.cash) / self.equity)

    def order_from_signal(self, signal: SignalEvent) -> OrderEvent | None:
        """Size an order, or None if there is nothing to do (the risk manager still reviews it)."""
        held = self.positions.get(signal.symbol, 0)
        if signal.signal is SignalType.EXIT:
            return OrderEvent(signal.symbol, signal.date, Side.SELL, held) if held else None
        if held:
            return None  # already long: ignore repeat LONG
        price = self._last_price[signal.symbol]  # sized on last close; fill happens at next open
        qty = int(self.position_fraction * self.equity // price)
        return OrderEvent(signal.symbol, signal.date, Side.BUY, qty) if qty > 0 else None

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
        else:
            if fill.quantity > held:
                raise ValueError(f"sell {fill.quantity} but only hold {held}")
            proceeds = fill.quantity * fill.price - fill.commission
            self.cash += proceeds
            self.closed_trades.append(proceeds - fill.quantity * self._avg_cost[s])
            if fill.quantity == held:
                del self.positions[s], self._avg_cost[s]
            else:
                self.positions[s] = held - fill.quantity
