"""Per-symbol and portfolio summary of a finished run.

Everything here is derived from the trade list and the engine's own results, so the numbers must
add up (the tests check that): per-symbol net P&L sums to the portfolio's closed-trade P&L, and
final equity = starting cash + closed net P&L + unrealised P&L of what is still open.
"""

from dataclasses import dataclass
from datetime import date
from statistics import fmean

from engine.engine import BacktestResult
from engine.metrics import Metrics
from engine.runner import RunOutput


@dataclass(frozen=True)
class SymbolSummary:
    symbol: str
    trades: int  # closed trades
    win_rate: float  # winners / closed trades; 0.0 with no trades
    net_pnl: float  # realised, after costs
    commissions: float  # paid on closed trades
    stop_exits: int
    exposure: float  # share of the portfolio's dates on which this symbol was held at the close
    buy_and_hold: float  # the symbol's own return over the same bars, no strategy
    open_shares: int
    unrealised_pnl: float  # open position only, valued at the last close (exit costs still to pay)


@dataclass(frozen=True)
class PortfolioSummary:
    symbols: list[SymbolSummary]
    metrics: Metrics
    dates: int  # number of dates in the equity curve
    equal_weight_buy_and_hold: float  # simple average of the symbols' own returns (not rebalanced)
    stop_exits: int
    cancelled_entries: int
    daily_limit_days: list[date]
    daily_limit_blocked: int
    position_cap_blocked: int
    invested_cap_limited: int
    killed: bool
    kill_reason: str


def summarize(output: RunOutput) -> PortfolioSummary:
    result: BacktestResult = output.result
    dates = len(result.portfolio.equity_curve)
    rows = []
    for symbol in result.symbols:
        mine = [t for t in output.trades if t.symbol == symbol]
        closed = [t for t in mine if t.exit_reason != "open"]
        open_ = [t for t in mine if t.exit_reason == "open"]
        # held at the close of every date from the entry bar up to (not including) the exit bar;
        # a trade still open is also held at the last bar's close, so it gets one more date
        held = sum(t.holding_days for t in closed) + sum(t.holding_days + 1 for t in open_)
        closes = output.bars[symbol]["close"]
        rows.append(
            SymbolSummary(
                symbol=symbol,
                trades=len(closed),
                win_rate=sum(t.net_pnl > 0 for t in closed) / len(closed) if closed else 0.0,
                net_pnl=sum(t.net_pnl for t in closed),
                commissions=sum(t.commissions for t in closed),
                stop_exits=sum(t.exit_reason == "stop" for t in closed),
                exposure=held / dates if dates else 0.0,
                buy_and_hold=float(closes.iloc[-1] / closes.iloc[0] - 1),
                open_shares=sum(t.quantity for t in open_),
                unrealised_pnl=sum(t.unrealised_pnl for t in open_),
            )
        )
    return PortfolioSummary(
        symbols=rows,
        metrics=result.metrics,
        dates=dates,
        equal_weight_buy_and_hold=fmean(r.buy_and_hold for r in rows) if rows else 0.0,
        stop_exits=len(result.stop_fills),
        cancelled_entries=result.cancelled_entries,
        daily_limit_days=list(result.daily_limit_days),
        daily_limit_blocked=result.daily_limit_blocked,
        position_cap_blocked=result.position_cap_blocked,
        invested_cap_limited=result.invested_cap_limited,
        killed=result.killed,
        kill_reason=result.kill_reason,
    )
