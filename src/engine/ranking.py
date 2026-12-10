"""Who gets capital first when several symbols signal a buy on the same date.

Cash, open-position slots and the invested cap are shared, so the order in which a date's buys are
reviewed decides who gets them. Reviewing in alphabetical order would hand out capital by ticker
name; ranking by a rule is fairer and can be explained. The rule is one function, so swapping it is
one line: pass another key function as `buy_priority` to `run_portfolio`.

Only information available at the signal bar is used (no look-ahead).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class BuyCandidate:
    """A buy that is waiting for capital on one date."""

    symbol: str
    close: float  # the signal bar's close
    atr: float | None  # ATR at the signal bar; None while it is still warming up


def volatility(candidate: BuyCandidate) -> float | None:
    """ATR as a fraction of the price: how much the stock typically moves in a day."""
    if candidate.atr is None:
        return None
    return candidate.atr / candidate.close


def lowest_volatility_first(candidate: BuyCandidate) -> tuple:
    """Sort key: calmer stocks first, alphabetical on ties.

    Why: with a limited number of slots and limited cash, the calmer stock gives more shares for the
    same risk and is less likely to hit its stop. A candidate whose ATR is not known yet sorts last
    (it cannot be compared), and ties fall back to the symbol so the result is always deterministic.
    """
    vol = volatility(candidate)
    return (vol is None, vol if vol is not None else 0.0, candidate.symbol)
