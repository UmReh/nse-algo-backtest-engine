"""The event loop: feed -> broker fills -> stops -> portfolio -> strategy -> order -> risk -> broker.

Everything is injected, nothing global, so the same loop can later run on paper-trading data
by swapping the feed and broker. Every step is logged so a trade can be traced from signal to fill.

Order of events on each bar (this order is what decides same-bar conflicts):
 1. orders decided on earlier bars fill at this bar's open (a buy whose open is at/below its
    planned stop is cancelled by the broker instead);
 2. stop check: a position whose stop is at/above this bar's low is exited now, at the stop, or
    at the open if the bar gapped below it. The stop is live on the entry bar too;
 3. the portfolio is marked to the close, and the daily loss limit is checked against the previous
    close; 4. the strategy sees the bar.
So if a stop and an MA exit both happen on one bar, the stop exits first and the later MA signal
finds no position (stop wins). An MA exit queued yesterday fills at the open (step 1), before
any intrabar stop, so it wins by being earlier.

Shortcuts: an open position at the end is NOT sold (it stays in final equity at the last close,
since a forced sale would invent a trade); an order placed on the last bar never fills. The
planned stop is absolute (signal close - 2 x ATR); it is not re-based on the actual fill price.
"""

import logging
from dataclasses import dataclass, field, replace
from datetime import date

import pandas as pd

from engine.data.feed import DataFeed
from engine.events import FillEvent, MarketEvent, OrderEvent, Side
from engine.execution.sim_broker import SimBroker
from engine.indicators import ATR
from engine.logging_setup import log_event
from engine.metrics import Metrics, compute_metrics
from engine.portfolio import Portfolio
from engine.risk.manager import RiskManager
from engine.strategy.base import Strategy
from engine.trade_log import entry_risk_pct

log = logging.getLogger("engine.engine")


@dataclass(frozen=True)
class BacktestResult:
    metrics: Metrics
    portfolio: Portfolio  # equity curve, closed trades, final positions
    fills: list[FillEvent]
    stop_fills: list[FillEvent] = field(default_factory=list)  # the exits caused by stops
    cancelled_entries: int = 0  # buys cancelled because the bar opened at/below the planned stop
    daily_limit_days: list[date] = field(default_factory=list)  # days the daily loss limit was hit
    daily_limit_blocked: int = 0  # buy orders rejected because of it


def _log_fill(fill: FillEvent, kind: str, **extra: object) -> None:
    # Prices and money are rounded to 2 decimals in the log only; calculations keep full precision.
    log_event(log, "fill", date=fill.date, side=fill.side.value, qty=fill.quantity, kind=kind,
              price=round(fill.price, 2), commission=round(fill.commission, 2), **extra)  # fmt: skip


def _exit_on_stop(
    bar: MarketEvent, portfolio: Portfolio, risk: RiskManager, broker: SimBroker
) -> list[FillEvent]:
    """Exit every position whose stop was touched. Goes through risk and the broker like any exit."""
    exits = []
    for symbol, qty in list(portfolio.positions.items()):
        stop = portfolio.stop_price(symbol)
        if symbol != bar.symbol or stop is None or bar.low > stop:
            continue
        base = min(
            bar.open, stop
        )  # opened above the stop: filled at the stop; gapped below: at the open
        log_event(log, "stop_triggered", date=bar.date, symbol=symbol, stop=round(stop, 2),
                  low=round(bar.low, 2), open=round(bar.open, 2), base_price=round(base, 2))  # fmt: skip
        order = OrderEvent(symbol, bar.date, Side.SELL, qty)
        decision = risk.review(order, base, portfolio)
        log_event(log, "risk_decision", date=bar.date, approved=decision.approved is not None,
                  reason=decision.reason)  # fmt: skip
        if decision.approved is not None:
            fill = broker.execute_stop(decision.approved, bar, base)
            portfolio.on_fill(fill)
            _log_fill(fill, "stop")
            exits.append(fill)
    return exits


def run_backtest(
    symbol: str,
    bars: pd.DataFrame,
    strategy: Strategy,
    initial_cash: float = 100_000.0,
    risk: RiskManager | None = None,
    broker: SimBroker | None = None,
    position_fraction: float = 0.10,
    sizing: str = "fixed",
    use_stops: bool = True,
) -> BacktestResult:
    """Replay `bars` through the strategy and return metrics. Raises on bad data or no bars.

    Stops exist only for risk-sized buys (fixed sizing orders carry none); `use_stops=False`
    drops the planned stop from every order so the same sizing can be compared without stops."""
    feed = DataFeed(symbol, bars)  # refuses error-level bad data
    risk = RiskManager() if risk is None else risk
    broker = SimBroker() if broker is None else broker
    portfolio = Portfolio(initial_cash, position_fraction, sizing)
    atr = ATR()
    fills: list[FillEvent] = []
    stop_fills: list[FillEvent] = []

    while (bar := feed.next_bar()) is not None:
        log_event(log, "market", date=bar.date, symbol=symbol,
                  open=round(bar.open, 2), close=round(bar.close, 2))  # fmt: skip
        for fill in broker.on_bar(bar):  # orders from earlier bars fill at this bar's open
            extra = {}
            if fill.side is Side.BUY and fill.stop_price is not None:
                # real risk of this entry in % of equity: a gap-up entry has more than was planned
                actual = entry_risk_pct(
                    fill.price, fill.stop_price, fill.quantity, portfolio.equity
                )
                extra = {"planned_risk_pct": round(portfolio.risk_per_trade * 100, 2),
                         "actual_risk_pct": round(actual, 2), "stop": round(fill.stop_price, 2)}  # fmt: skip
            portfolio.on_fill(fill)
            fills.append(fill)
            _log_fill(fill, "order", **extra)
        if use_stops:
            exits = _exit_on_stop(bar, portfolio, risk, broker)
            fills.extend(exits)
            stop_fills.extend(exits)
        day_start_equity = portfolio.equity_curve[-1][1] if portfolio.equity_curve else initial_cash
        portfolio.on_bar(bar)
        atr_now = atr.update(bar)  # includes this bar only, same information as the strategy
        risk.check_equity(portfolio.equity)
        risk.check_daily_loss(
            bar.date, portfolio.equity, day_start_equity
        )  # blocks buys decided today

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
        if not use_stops:
            order = replace(order, stop_price=None)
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
    return BacktestResult(
        metrics, portfolio, fills, stop_fills, len(broker.cancelled),
        list(risk.daily_limit_days), risk.daily_limit_blocked,
    )  # fmt: skip
