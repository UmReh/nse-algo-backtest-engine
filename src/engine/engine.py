"""The event loop: feed -> broker fills -> stops -> portfolio -> strategy -> order -> risk -> broker.

Everything is injected, nothing global, so the same loop can later run on paper-trading data
by swapping the feed and broker. Every step is logged so a trade can be traced from signal to fill.

The loop runs one DATE at a time, in two phases, over every symbol that has a bar that date:
 Phase 1 (what happened today), for each symbol's bar in turn:
   1. orders decided on earlier bars fill at this bar's open (a buy whose open is at/below its
      planned stop is cancelled by the broker instead);
   2. stop check: a position whose stop is at/above this bar's low is exited now, at the stop, or
      at the open if the bar gapped below it. The stop is live on the entry bar too.
   Then ALL the date's bars are marked to their closes, ONE equity point is recorded, and the
   kill switch and daily loss limit look at the whole portfolio's equity.
 Phase 2 (what to do about it): each symbol's strategy sees its bar, and signals become orders
   that the risk manager reviews. So a loss in one symbol blocks buys in every symbol that date.
Order inside a symbol: the stop exits first and the later MA signal finds no position (stop wins);
an MA exit queued yesterday fills at the open, before any intrabar stop, so it wins by being
earlier. Within a date, symbols are handled in alphabetical order (deterministic, but it means an
earlier symbol gets first call on shared cash: a known, documented limitation).

Shared cash: an approved buy fills at the NEXT open, so two buys approved on one date would both
see the full cash balance. Approved buys therefore reserve cash until they fill or are cancelled.
A symbol with no bar on a date is not processed that day: a held position keeps its last close as
its mark (stale, logged as `missing_bar`), its stop cannot be checked, and its queued orders wait
for its next bar.

Shortcuts: an open position at the end is NOT sold (it stays in final equity at the last close,
since a forced sale would invent a trade); an order placed on the last bar never fills. The
planned stop is absolute (signal close - 2 x ATR); it is not re-based on the actual fill price.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date

import pandas as pd

from engine.data.multi_feed import MultiFeed
from engine.events import FillEvent, MarketEvent, OrderEvent, Side
from engine.execution.sim_broker import SimBroker
from engine.indicators import ATR
from engine.logging_setup import log_event
from engine.metrics import Metrics, compute_metrics
from engine.portfolio import Portfolio
from engine.ranking import BuyCandidate, lowest_volatility_first, volatility
from engine.risk.manager import RiskManager
from engine.strategy.base import Strategy
from engine.trade_log import entry_risk_pct

log = logging.getLogger("engine.engine")


@dataclass(frozen=True)
class BacktestResult:
    metrics: Metrics
    portfolio: Portfolio  # equity curve (one point per date), closed trades, final positions
    fills: list[FillEvent]
    stop_fills: list[FillEvent] = field(default_factory=list)  # the exits caused by stops
    cancelled_entries: int = 0  # buys cancelled because the bar opened at/below the planned stop
    daily_limit_days: list[date] = field(default_factory=list)  # days the daily loss limit was hit
    daily_limit_blocked: int = 0  # buy orders rejected because of it
    symbols: list[str] = field(default_factory=list)  # every symbol that was run, sorted
    position_cap_blocked: int = 0  # buys rejected because the open-position cap was reached
    invested_cap_limited: int = 0  # buys resized or rejected by the total-invested cap
    killed: bool = False  # the kill switch was on at the end of the run
    kill_reason: str = ""
    slippage_paid: float = (
        0.0  # total rupees slippage cost over all fills (prices already include it)
    )


def _volatility_before(symbol: str, atrs: dict[str, ATR], portfolio: Portfolio) -> float | None:
    """ATR / close as a fraction, from BEFORE the bar being filled: the ATR at the previous close over the
    previous close. This is what a trader knew at the open. None until the ATR exists."""
    atr, close = atrs.get(symbol), portfolio.last_price(symbol)
    if atr is None or atr.value is None or not close:
        return None
    return atr.value / close


def _round(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


def _log_fill(fill: FillEvent, kind: str, **extra: object) -> None:
    # Prices and money are rounded to 2 decimals in the log only; calculations keep full precision.
    log_event(log, "fill", date=fill.date, side=fill.side.value, qty=fill.quantity, kind=kind,
              price=round(fill.price, 2), commission=round(fill.commission, 2), **extra)  # fmt: skip


def _exit_on_stop(
    bar: MarketEvent,
    portfolio: Portfolio,
    risk: RiskManager,
    broker: SimBroker,
    volatility: float | None = None,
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
            fill = broker.execute_stop(decision.approved, bar, base, volatility)
            portfolio.on_fill(fill)
            _log_fill(fill, "stop")
            exits.append(fill)
    return exits


def _fill_pending(
    bar: MarketEvent, portfolio: Portfolio, broker: SimBroker, volatility: float | None = None
) -> list[FillEvent]:
    """Orders from earlier bars fill at this bar's open."""
    fills = []
    for fill in broker.on_bar(bar, volatility):
        extra = {}
        if fill.side is Side.BUY and fill.stop_price is not None:
            # real risk of this entry in % of equity: a gap-up entry has more than was planned
            actual = entry_risk_pct(fill.price, fill.stop_price, fill.quantity, portfolio.equity)
            extra = {"planned_risk_pct": round(portfolio.risk_per_trade * 100, 2),
                     "actual_risk_pct": round(actual, 2), "stop": round(fill.stop_price, 2)}  # fmt: skip
        portfolio.on_fill(fill)
        fills.append(fill)
        _log_fill(fill, "order", **extra)
    return fills


def _propose(
    bar: MarketEvent,
    strategy: Strategy,
    atr_now: float | None,
    portfolio: Portfolio,
    use_stops: bool,
) -> OrderEvent | None:
    """Phase 2a for one symbol: the strategy sees its bar and any signal becomes a sized order."""
    signal = strategy.on_bar(bar)
    if signal is None:
        return None
    log_event(log, "signal", date=bar.date, symbol=bar.symbol, kind=signal.signal.value)
    order = portfolio.order_from_signal(signal, atr_now)
    if order is None:
        log_event(
            log,
            "no_order",
            date=bar.date,
            symbol=bar.symbol,
            atr=None if atr_now is None else round(atr_now, 2),
            reason="nothing to do (flat, already long, too small, or ATR/stop unusable)",
        )
        return None
    if not use_stops:
        order = replace(order, stop_price=None)
    stop = None if order.stop_price is None else round(order.stop_price, 2)
    log_event(log, "order", date=bar.date, symbol=bar.symbol, side=order.side.value,
              qty=order.quantity, stop=stop)  # fmt: skip
    return order


def _review_and_queue(
    order: OrderEvent, bar: MarketEvent, portfolio: Portfolio, risk: RiskManager, broker: SimBroker
) -> None:
    """Phase 2b: the risk manager reviews the order; an approved one is queued for the next open."""
    decision = risk.review(order, bar.close, portfolio)
    log_event(log, "risk_decision", date=bar.date, symbol=bar.symbol,
              approved=decision.approved is not None, reason=decision.reason)  # fmt: skip
    if decision.approved is not None:
        broker.submit(decision.approved)
        if order.side is Side.BUY:  # it fills at the next open: set the cash aside until then
            qty = decision.approved.order.quantity
            portfolio.reserve(order.symbol, qty * bar.close * (1 + risk.price_buffer))


def run_portfolio(
    bars_by_symbol: dict[str, pd.DataFrame],
    strategy_factory: Callable[[str], Strategy],
    initial_cash: float = 100_000.0,
    risk: RiskManager | None = None,
    broker: SimBroker | None = None,
    position_fraction: float = 0.10,
    sizing: str = "fixed",
    use_stops: bool = True,
    buy_priority: Callable[[BuyCandidate], tuple] = lowest_volatility_first,
    risk_per_trade: float = 0.02,
) -> BacktestResult:
    """Replay several symbols on one shared cash balance. Raises on bad data or no bars.

    `strategy_factory(symbol)` is called once per symbol, because strategies keep per-symbol memory.
    Stops exist only for risk-sized buys (fixed sizing orders carry none); `use_stops=False`
    drops the planned stop from every order so the same sizing can be compared without stops.
    `buy_priority` is the sort key that ranks a date's buys (see ranking.py). `risk_per_trade` is the share
    of equity risked per trade by risk sizing (0.02 = 2%)."""
    feed = MultiFeed(bars_by_symbol)  # refuses error-level bad data, naming the symbol
    risk = RiskManager() if risk is None else risk
    broker = SimBroker() if broker is None else broker
    portfolio = Portfolio(initial_cash, position_fraction, sizing, risk_per_trade)
    strategies: dict[str, Strategy] = {}
    atrs: dict[str, ATR] = {}
    fills: list[FillEvent] = []
    stop_fills: list[FillEvent] = []

    while (today := feed.next_date()) is not None:
        day, bars = today
        day_start_equity = portfolio.equity_curve[-1][1] if portfolio.equity_curve else initial_cash

        # ---- phase 1: what happened today, in every symbol that has a bar
        for bar in bars:
            log_event(log, "market", date=bar.date, symbol=bar.symbol,
                      open=round(bar.open, 2), close=round(bar.close, 2))  # fmt: skip
            vol = _volatility_before(
                bar.symbol, atrs, portfolio
            )  # known before this bar: no look-ahead
            fills.extend(_fill_pending(bar, portfolio, broker, vol))
            if use_stops:
                exits = _exit_on_stop(bar, portfolio, risk, broker, vol)
                fills.extend(exits)
                stop_fills.extend(exits)
        pending_buys = {o.symbol for o in broker.pending_orders if o.side is Side.BUY}
        for symbol in (
            portfolio.reserved_symbols - pending_buys
        ):  # filled or cancelled: cash is free
            portfolio.release(symbol)
        for bar in bars:
            portfolio.mark(bar)
        present = {bar.symbol for bar in bars}
        for symbol, qty in portfolio.positions.items():
            if symbol not in present:  # held, but no bar today: stale mark, no stop check
                log_event(log, "missing_bar", date=day, symbol=symbol, shares=qty,
                          last_close=round(portfolio.last_price(symbol), 2))  # fmt: skip
        portfolio.close_day(day)
        atr_now = {bar.symbol: atrs.setdefault(bar.symbol, ATR()).update(bar) for bar in bars}
        risk.check_equity(portfolio.equity)
        risk.check_daily_loss(day, portfolio.equity, day_start_equity)  # blocks buys decided today

        # ---- phase 2: what to do about it. 2a: every strategy sees its bar and proposes an order.
        proposals: list[tuple[MarketEvent, OrderEvent, float | None]] = []
        for bar in bars:
            if bar.symbol not in strategies:
                strategies[bar.symbol] = strategy_factory(bar.symbol)
            atr = atr_now[bar.symbol]
            order = _propose(bar, strategies[bar.symbol], atr, portfolio, use_stops)
            if order is not None:
                proposals.append((bar, order, atr))
        # 2b: exits are reviewed first (they only reduce risk), then the buys, best-ranked first,
        # because shared cash, position slots and the invested cap go to whoever is reviewed first.
        exits = [p for p in proposals if p[1].side is Side.SELL]
        buys = sorted(
            (p for p in proposals if p[1].side is Side.BUY),
            key=lambda p: buy_priority(BuyCandidate(p[0].symbol, p[0].close, p[2])),
        )
        if len(buys) > 1:
            log_event(
                log,
                "buy_ranking",
                date=day,
                rule=getattr(buy_priority, "__name__", "custom"),
                order=[b.symbol for b, _, _ in buys],
                volatility={
                    b.symbol: _round(volatility(BuyCandidate(b.symbol, b.close, a)))
                    for b, _, a in buys
                },
            )
        for bar, order, _ in exits + buys:
            _review_and_queue(order, bar, portfolio, risk, broker)

    metrics = compute_metrics(
        portfolio.equity_curve,
        portfolio.closed_trades,
        initial_cash,
        invested=portfolio.invested_curve,
    )
    return BacktestResult(
        metrics, portfolio, fills, stop_fills, len(broker.cancelled),
        list(risk.daily_limit_days), risk.daily_limit_blocked, list(feed.symbols),
        risk.position_cap_blocked, risk.invested_cap_limited, risk.killed, risk.kill_reason,
        sum(f.slippage for f in fills),
    )  # fmt: skip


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
    risk_per_trade: float = 0.02,
) -> BacktestResult:
    """Single-symbol shortcut over `run_portfolio` (same loop, same results)."""
    return run_portfolio(
        {symbol: bars}, lambda _symbol: strategy, initial_cash, risk, broker, position_fraction,
        sizing, use_stops, risk_per_trade=risk_per_trade,
    )  # fmt: skip
