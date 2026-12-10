"""One function that runs a whole experiment: ingest, load, quality checks, engine, trade list.

The command line and the web API (and so the browser panel) both call `run_config`, so for the same inputs they give
the same numbers by construction; neither contains trading logic. Every failure is a `RunError`
with a one-line message (the CLI prints it, the panel shows it).
"""

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from engine.data.ingest import ingest
from engine.data.quality import Issue, check_bars, load_bars
from engine.engine import BacktestResult, run_portfolio
from engine.execution.sim_broker import SimBroker
from engine.risk.manager import RiskManager
from engine.strategy.ma_crossover import MACrossover
from engine.trade_log import Trade, build_trades


class RunError(Exception):
    """A problem the user can fix (bad input, missing or bad data); the message says what."""


@dataclass(frozen=True)
class RunConfig:
    symbols: tuple[str, ...]
    start: str = "2024-01-01"
    end: str = "2025-01-01"  # exclusive
    short: int = 10
    long: int = 30
    cash: float = 100_000.0
    sizing: str = "risk"
    risk_per_trade: float = 0.02  # share of equity risked per trade (risk sizing)
    use_stops: bool = True
    max_position: float = 0.20  # per-symbol cap, fraction of equity
    daily_loss_limit: float | None = 0.03  # fraction; None = off
    max_positions: int | None = 3  # None = off
    max_invested: float | None = 0.60  # fraction of equity; None = off
    kill_switch: float = 0.20  # drawdown from the equity peak that trips the kill switch
    slippage: str = "flat"  # "flat" (0.05%) or "vol" (max(0.05%, k x ATR/close))
    slippage_k: float = 0.05  # k of the volatility model
    db: str = "data/market.db"
    offline: bool = False  # True: use stored data only (no download)


@dataclass
class RunOutput:
    config: RunConfig
    result: BacktestResult
    trades: list[Trade]
    bars: dict[str, pd.DataFrame]  # the bars each symbol was run on (date-filtered)
    warnings: dict[str, list[Issue]] = field(
        default_factory=dict
    )  # data-quality warnings by symbol
    downloaded: dict[str, int] = field(default_factory=dict)  # new rows stored per symbol


def _load(config: RunConfig) -> dict[str, pd.DataFrame]:
    if not Path(config.db).exists():
        raise RunError(f"no database at {config.db} (run without --offline to download)")
    bars = {}
    try:
        with sqlite3.connect(config.db) as conn:
            for symbol in config.symbols:
                df = load_bars(conn, symbol)
                df = df[(df["date"] >= config.start) & (df["date"] < config.end)]
                if df.empty:
                    raise RunError(f"no data for {symbol} between {config.start} and {config.end}")
                bars[symbol] = df.reset_index(drop=True)
    except sqlite3.Error as e:
        raise RunError(f"cannot read {config.db}: {e}") from e
    return bars


def run_config(config: RunConfig) -> RunOutput:
    symbols = tuple(dict.fromkeys(config.symbols))  # drop duplicates, keep the order given
    if not symbols:
        raise RunError("give at least one symbol")
    config = RunConfig(**{**config.__dict__, "symbols": symbols})
    try:
        MACrossover(config.short, config.long)  # validate now, before any download
        risk = RiskManager(
            max_position_pct=config.max_position,
            max_drawdown=config.kill_switch,
            daily_loss_limit=config.daily_loss_limit,
            max_open_positions=config.max_positions,
            max_total_invested=config.max_invested,
        )
        broker = SimBroker(slippage_mode=config.slippage, vol_k=config.slippage_k)
    except ValueError as e:
        raise RunError(f"invalid setting: {e}") from e

    downloaded: dict[str, int] = {}
    if not config.offline:
        for symbol in symbols:
            try:
                downloaded[symbol] = ingest(symbol, config.start, config.end, config.db)
            except Exception as e:
                raise RunError(f"download failed for {symbol}: {e}") from e
    bars = _load(config)
    warnings = {s: [i for i in check_bars(df) if i.severity == "warning"] for s, df in bars.items()}
    try:
        result = run_portfolio(
            bars,
            lambda _symbol: MACrossover(config.short, config.long),
            config.cash,
            risk=risk,
            broker=broker,
            sizing=config.sizing,
            use_stops=config.use_stops,
            risk_per_trade=config.risk_per_trade,
        )
        trades = build_trades(
            result, {s: float(df["close"].iloc[-1]) for s, df in bars.items()}, config.cash
        )
    except ValueError as e:
        raise RunError(str(e)) from e  # e.g. "bad data for X: high_below_low on 2024-01-25"
    return RunOutput(config, result, trades, bars, warnings, downloaded)
