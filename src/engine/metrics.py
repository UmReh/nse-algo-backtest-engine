"""Backtest metrics from the portfolio's equity curve and closed-trade P&Ls.

Plain standard-library maths so every formula is visible.
Shortcuts: risk-free rate defaults to 0 (flatters Sharpe; Indian rates are ~6-7%), and
drawdown uses closing equity only, not the intraday worst.
"""

from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from math import sqrt
from statistics import fmean, stdev


@dataclass(frozen=True)
class Metrics:
    final_equity: float
    total_return: float  # 0.21 = +21%
    max_drawdown: float  # positive fraction: 0.25 = worst fall of 25% from a peak
    sharpe: float  # annualised; 0.0 when undefined (flat or too few returns)
    win_rate: float  # winning trades / closed trades; 0.0 with no trades
    num_trades: int
    pct_bars_invested: float | None = None  # share of bars with an open position (None: not given)
    avg_equity_invested: float | None = None  # mean share of equity in positions, flat bars = 0


def compute_metrics(
    equity_curve: list[tuple[date, float]],
    closed_trades: list[float],
    initial_cash: float,
    periods_per_year: int = 252,
    risk_free: float = 0.0,
    invested: list[float] | None = None,
) -> Metrics:
    """`risk_free` is an annual rate. Starting cash counts as the first equity peak.
    `invested` is the share of equity held in positions on each bar (for the exposure fields)."""
    if not equity_curve:
        raise ValueError("empty equity curve: nothing to measure")
    equity = [e for _, e in equity_curve]

    peak, max_dd = initial_cash, 0.0
    for e in equity:
        peak = max(peak, e)
        max_dd = max(max_dd, (peak - e) / peak)

    returns = [b / a - 1 for a, b in pairwise(equity)]
    sd = stdev(returns) if len(returns) >= 2 else 0.0
    # sd below 1e-12 is float noise on a constant series, not real variation
    sharpe = 0.0 if sd < 1e-12 else (fmean(returns) - risk_free / periods_per_year) / sd
    wins = sum(t > 0 for t in closed_trades)
    return Metrics(
        final_equity=equity[-1],
        total_return=equity[-1] / initial_cash - 1,
        max_drawdown=max_dd,
        sharpe=sharpe * sqrt(periods_per_year),
        win_rate=wins / len(closed_trades) if closed_trades else 0.0,
        num_trades=len(closed_trades),
        pct_bars_invested=sum(x > 0 for x in invested) / len(invested) if invested else None,
        avg_equity_invested=fmean(invested) if invested else None,
    )
