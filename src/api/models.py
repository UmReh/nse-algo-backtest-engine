"""Request and response models of the API.

Percent-style inputs carry a `_pct` suffix so units are never ambiguous; for the limits, 0 turns the
limit off. The response models mirror the engine's own result objects (read with `from_attributes`),
so nothing is recalculated here.
"""

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SYMBOL_PATTERN = re.compile(r"^[A-Za-z0-9.^_-]{1,20}$")


def check_symbol(symbol: str) -> str:
    if not SYMBOL_PATTERN.match(symbol):
        raise ValueError(
            f"'{symbol}' is not a valid symbol (letters, digits, . ^ _ - only, up to 20)"
        )
    return symbol


class SymbolsMixin(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=20)

    @field_validator("symbols")
    @classmethod
    def valid_symbols(cls, symbols: list[str]) -> list[str]:
        return [check_symbol(s) for s in symbols]


class BacktestRequest(SymbolsMixin):
    start: date
    end: date  # exclusive
    short: int = Field(10, ge=1, description="short moving-average window")
    long: int = Field(30, ge=2, description="long moving-average window")
    cash: float = Field(100_000.0, gt=0)
    sizing: Literal["fixed", "risk"] = "risk"
    stops: bool = True
    risk_per_trade_pct: float = Field(
        2.0, gt=0, le=100, description="equity risked per trade (risk sizing)"
    )
    max_position_pct: float = Field(20.0, gt=0, le=100, description="one symbol's cap, % of equity")
    max_positions: int = Field(3, ge=0, description="open positions at once; 0 = off")
    max_invested_pct: float = Field(
        60.0, ge=0, le=100, description="all positions, % of equity; 0 = off"
    )
    daily_loss_limit_pct: float = Field(3.0, ge=0, lt=100, description="0 = off")
    kill_switch_pct: float = Field(
        20.0, gt=0, lt=100, description="drawdown from the peak that trips it"
    )
    offline: bool = Field(True, description="use stored data only; False downloads first")

    @model_validator(mode="after")
    def consistent(self) -> "BacktestRequest":
        if self.start >= self.end:
            raise ValueError("start must be before end")
        if self.short >= self.long:
            raise ValueError("short window must be smaller than long window")
        return self


class IngestRequest(SymbolsMixin):
    start: date
    end: date

    @model_validator(mode="after")
    def ordered(self) -> "IngestRequest":
        if self.start >= self.end:
            raise ValueError("start must be before end")
        return self


class FromEngine(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MetricsOut(FromEngine):
    final_equity: float
    total_return: float
    max_drawdown: float
    sharpe: float
    win_rate: float
    num_trades: int
    pct_bars_invested: float | None
    avg_equity_invested: float | None


class SymbolRowOut(FromEngine):
    symbol: str
    trades: int
    win_rate: float
    net_pnl: float
    commissions: float
    stop_exits: int
    exposure: float
    buy_and_hold: float
    open_shares: int
    unrealised_pnl: float


class RiskEventsOut(BaseModel):
    daily_limit_days: list[date]
    daily_limit_blocked: int
    position_cap_blocked: int
    invested_cap_limited: int
    cancelled_entries: int
    killed: bool
    kill_reason: str


class TradeOut(FromEngine):
    symbol: str
    entry_date: date
    entry_price: float
    quantity: int
    stop_price: float | None
    exit_date: date | None
    exit_price: float | None
    exit_reason: str
    holding_days: int
    gross_pnl: float | None
    commissions: float | None
    net_pnl: float | None
    unrealised_pnl: float | None
    return_pct: float | None
    planned_risk_pct: float | None
    actual_risk_pct: float | None
    r_multiple: float | None


class EquityPoint(BaseModel):
    date: date
    equity: float


class IssueOut(FromEngine):
    date: str
    kind: str
    severity: str
    message: str


class DatedValue(BaseModel):
    date: date
    value: float


class PriceBarOut(FromEngine):
    date: date
    open: float
    high: float
    low: float
    close: float


class MarkerOut(FromEngine):
    date: date
    price: float
    side: str  # "BUY" or "SELL"
    quantity: int
    reason: str  # "entry", "stop" or "signal"


class SymbolChartOut(FromEngine):
    price: list[PriceBarOut]
    markers: list[MarkerOut]


class ChartOut(BaseModel):
    equity: list[DatedValue]
    drawdown: list[DatedValue]  # fractions below the running peak
    symbols: dict[str, SymbolChartOut]


class BacktestResponse(BaseModel):
    config: BacktestRequest
    symbols: list[str]
    dates: int
    metrics: MetricsOut
    per_symbol: list[SymbolRowOut]
    equal_weight_buy_and_hold: float
    stop_exits: int
    risk: RiskEventsOut
    trades: list[TradeOut]
    equity_curve: list[EquityPoint]
    chart: ChartOut
    warnings: dict[str, list[IssueOut]]
    downloaded: dict[str, int]


class SymbolOut(FromEngine):
    symbol: str
    rows: int
    first_date: str
    last_date: str


class DataQualityResponse(BaseModel):
    symbol: str
    rows: int
    errors: int
    warnings: int
    issues: list[IssueOut]


class IngestResponse(BaseModel):
    rows_added: dict[str, int]
