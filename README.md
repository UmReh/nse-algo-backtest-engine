# algo-engine

A small, clean, event-driven backtesting engine for Indian equities (NSE daily data).
Flow: market data -> strategy -> risk manager -> simulated broker -> portfolio -> metrics.
Built chunk by chunk as a learning project; every module is tested and documented.
The same engine is meant to later run on paper-trading data without changing the strategy.
No real broker connection and no real money: this is a learning and portfolio project.

## How to run

```
python -m venv .venv            # Python 3.11+ (on Windows: py -3.11 -m venv .venv)
.venv/Scripts/python -m pip install -e .
.venv/Scripts/python scripts/run_backtest.py RELIANCE.NS --start 2024-01-01 --end 2025-01-01
.venv/Scripts/python -m pytest -q
```

Options: `--short/--long` (MA windows), `--cash`, `--db`, `--log-file`, `--offline` (use stored data only).
`--sizing fixed|risk` (default `risk`): `fixed` buys 10% of equity per entry; `risk` risks 2% of equity per trade
with a stop of 2 x ATR(14) below the entry, so every trade risks about the same rupees whatever the stock's
volatility. `risk` needs 15 bars of history for the ATR; signals before that are skipped.
`--max-position` (default 0.20): the risk manager's cap on a position's value as a share of equity. With the default
cap, `risk` sizing is usually cut back by the cap (on RELIANCE the 2% rule asks for 50-65% of equity), so the cap,
not the 2% rule, decides the size; try `--max-position 0.6` to let the 2% rule govern.
Step-by-step demo of every module: `.venv/Scripts/python scripts/demo.py`.

## Risk controls

Every order goes through the risk manager (max position size, cash check). The kill switch latches:
once tripped (manually or by a 20% drawdown from the equity peak) it blocks all new buying until
`RiskManager.reset()` is called. As in real firms, a person decides when trading may resume, so the
engine never resets it by itself. Sells stay allowed so open positions can be closed.

## Limitations

- **Prices are adjusted by Yahoo for splits and bonuses, but not for dividends.** For example
  RELIANCE's 1:1 bonus in Oct 2024 is already applied to earlier prices, so share counts (and flat
  per-order costs) differ from what was really tradeable. Signals and returns are fine; dividends
  are missing from returns.
- One symbol, daily bars, long-only; results from one year and a handful of trades are not evidence
  that a strategy works.
- Costs are fixed approximations (flat brokerage, 0.1% charges, constant slippage).
- An open position at the end is valued at the last close, not sold; it is excluded from closed-trade
  P&L and win rate. The report shows it separately.
- Exposure is reported because buy-and-hold is 100% invested, so the two are not like-for-like.
