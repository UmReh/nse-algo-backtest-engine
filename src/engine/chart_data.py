"""Chart-ready data for a finished run. No plotting here: the panel draws what this returns.

- equity: one point per date, as the engine recorded it;
- drawdown: (running peak - equity) / running peak per date. The starting cash counts as the first
  peak, the same rule as the metrics, so max(drawdown) equals the reported max drawdown;
- per symbol: the price bars and the trade markers (date, price, side, quantity, reason), where the
  reason is "entry", "stop" (a stop-loss exit) or "signal" (the strategy's own exit).
"""

from dataclasses import dataclass, field
from datetime import date

from engine.runner import RunOutput


@dataclass(frozen=True)
class PriceBar:
    date: date
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Marker:
    date: date
    price: float  # the actual fill price, slippage included
    side: str  # "BUY" or "SELL"
    quantity: int
    reason: str  # "entry", "stop" or "signal"


@dataclass(frozen=True)
class SymbolChart:
    price: list[PriceBar] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)


@dataclass(frozen=True)
class ChartData:
    equity: list[tuple[date, float]]
    drawdown: list[tuple[date, float]]  # fractions: 0.05 = 5% below the peak
    symbols: dict[str, SymbolChart]


def build_chart_data(output: RunOutput) -> ChartData:
    result = output.result
    peak, drawdown = output.config.cash, []
    for day, equity in result.portfolio.equity_curve:
        peak = max(peak, equity)
        drawdown.append((day, (peak - equity) / peak))

    stop_exits = {id(f) for f in result.stop_fills}
    symbols = {}
    for symbol, bars in output.bars.items():
        price = [
            PriceBar(r.date.date(), float(r.open), float(r.high), float(r.low), float(r.close))
            for r in bars.itertuples()
        ]
        markers = [
            Marker(
                f.date,
                f.price,
                f.side.value,
                f.quantity,
                "entry" if f.side.value == "BUY" else ("stop" if id(f) in stop_exits else "signal"),
            )
            for f in result.fills
            if f.symbol == symbol
        ]
        symbols[symbol] = SymbolChart(price, markers)
    return ChartData(list(result.portfolio.equity_curve), drawdown, symbols)
