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
Step-by-step demo of every module: `.venv/Scripts/python scripts/demo.py`.
