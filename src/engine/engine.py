"""The event loop: feed -> broker fills -> portfolio -> risk -> strategy -> order -> risk -> broker.

Everything is injected, nothing global, so the same loop can later run on paper-trading data
by swapping the feed and broker. Every step is logged so a trade can be traced from signal to fill.

Shortcuts: an open position at the end is NOT sold (it stays in final equity at the last close,
since a forced sale would invent a trade); an order placed on the last bar never fills.
"""

import logging
from dataclasses import dataclass

import pandas as pd

from engine.data.feed import DataFeed
from engine.events import FillEvent
from engine.execution.sim_broker import SimBroker
from engine.indicators import ATR
from engine.logging_setup import log_event
from engine.metrics import Metrics, compute_metrics
from engine.portfolio import Portfolio
from engine.risk.manager import RiskManager
from engine.strategy.base import Strategy

log = logging.getLogger("engine.engine")


@dataclass(frozen=True)
class BacktestResult:
    metrics: Metrics
    portfolio: Portfolio  # equity curve, closed trades, final positions
    fills: list[FillEvent]


def run_backtest(
    symbol: str,
    bars: pd.DataFrame,
    strategy: Strategy,
    initial_cash: float = 100_000.0,
    risk: RiskManager | None = None,
    broker: SimBroker | None = None,
    position_fraction: float = 0.10,
    sizing: str = "fixed",
) -> BacktestResult:
    """Replay `bars` through the strategy and return metrics. Raises on bad data or no bars."""
    feed = DataFeed(symbol, bars)  # refuses error-level bad data
    risk = RiskManager() if risk is None else risk
    broker = SimBroker() if broker is None else broker
    portfolio = Portfolio(initial_cash, position_fraction, sizing)
    atr = ATR()
    fills: list[FillEvent] = []

    while (bar := feed.next_bar()) is not None:
        # Prices and money are rounded to 2 decimals in the log only; calculations keep full precision.
        log_event(log, "market", date=bar.date, symbol=symbol,
                  open=round(bar.open, 2), close=round(bar.close, 2))  # fmt: skip
        for fill in broker.on_bar(bar):  # orders from earlier bars fill at this bar's open
            portfolio.on_fill(fill)
            fills.append(fill)
            log_event(log, "fill", date=fill.date, side=fill.side.value, qty=fill.quantity,
                      price=round(fill.price, 2), commission=round(fill.commission, 2))  # fmt: skip
        portfolio.on_bar(bar)
        atr_now = atr.update(bar)  # includes this bar only, same information as the strategy
        risk.check_equity(portfolio.equity)

        signal = strategy.on_bar(bar)
        if signal is None:
            continue
        log_event(log, "signal", date=bar.date, kind=signal.signal.value)
        order = portfolio.order_from_signal(signal, atr_now)
        if order is None:
            log_event(
                log,
                "no_order",
                date=bar.date,
                atr=None if atr_now is None else round(atr_now, 2),
                reason="nothing to do (flat, already long, too small, or ATR/stop unusable)",
            )
            continue
        stop = None if order.stop_price is None else round(order.stop_price, 2)
        log_event(log, "order", date=bar.date, side=order.side.value, qty=order.quantity, stop=stop)
        decision = risk.review(order, bar.close, portfolio)
        log_event(log, "risk_decision", date=bar.date, approved=decision.approved is not None,
                  reason=decision.reason)  # fmt: skip
        if decision.approved is not None:
            broker.submit(decision.approved)

    metrics = compute_metrics(
        portfolio.equity_curve,
        portfolio.closed_trades,
        initial_cash,
        invested=portfolio.invested_curve,
    )
    return BacktestResult(metrics, portfolio, fills)
