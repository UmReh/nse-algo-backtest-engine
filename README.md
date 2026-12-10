# algo-engine: an event-driven backtester with a risk layer

A small, readable backtesting engine for Indian equities (NSE daily bars), with a FastAPI layer and a React panel on top. A strategy emits signals, a **risk manager** approves, resizes or rejects every order, a simulated broker fills it at the **next bar's open** with slippage and costs, and a portfolio books the result. The same event flow is meant to run later on paper-trading data without touching the strategy.

I built it to learn how real trading systems work and to be able to explain every line in an interview, so it favours clarity, tests and honest numbers over clever code. There is **no broker connection and no real money**: it is a learning and portfolio project.

![Results: metrics, candlestick charts with trade markers](docs/images/panel-results.png)

## Screenshots

| | |
|---|---|
| ![Equity curve with a dashed line at starting cash](docs/images/panel-equity.png) | ![Trades table with R-multiples](docs/images/panel-trades.png) |
| ![Out-of-sample check: chosen on 2023, tested on 2024](docs/images/panel-out-of-sample.png) | |

Equity curve (4 stocks, 2024), trades with R-multiples, and the out-of-sample tab. All taken from the real app at 1440 px.

## Architecture

```mermaid
flowchart LR
    subgraph Engine["engine (Python, standard library + pandas)"]
        D[("SQLite<br/>daily bars")] --> Q["quality checks"]
        Q --> F["feed<br/>one bar at a time"]
        F -->|MarketEvent| S["strategy<br/>MA crossover"]
        S -->|SignalEvent| P1["portfolio<br/>size from stop"]
        P1 -->|OrderEvent| R["risk manager<br/>can never be bypassed"]
        R -->|approved or resized| B["simulated broker<br/>next open, slippage, costs"]
        B -->|FillEvent| P2["portfolio<br/>cash, positions, equity"]
        P2 --> M["metrics, trade log,<br/>audit log"]
    end
    M --> API["FastAPI<br/>validates and calls the engine"]
    API --> UI["React panel<br/>displays what the engine returns"]
```

**No trading logic lives in the API or the UI.** The API calls the same `engine.runner.run_config` and `engine.summary.summarize` as the command line (a test compares the numbers), and the panel only formats what it receives.

## Key features

- **Risk layer on every order.** Max position size, a portfolio cap on open positions and on total invested capital, a daily loss limit (circuit breaker that resets next day) and a drawdown **kill switch** (latches until reset). Each decision, including *why* an order was resized or rejected, is logged. A test proves nothing reaches the broker without passing the risk manager.
- **Stop-losses with gap handling.** Risk-based sizing risks 2% of equity per trade with a stop of 2 x ATR. If a bar's low reaches the stop it exits at the stop, or at the open if the bar gapped below it (so the loss can exceed the plan). An entry whose bar opens at or below its stop is cancelled.
- **Costs are always included.** Brokerage, approximate STT/charges, and slippage (flat 0.05%, or a volatility model `max(0.05%, k x ATR/close)` that uses only data known before the fill). Total slippage paid is reported.
- **Multi-symbol portfolio.** Shared cash with reservations, so two buys approved on the same date cannot spend the same money; when several symbols signal on the same day, buys are ranked by a stated rule (ATR/close), not by ticker name.
- **Trade log with R-multiples.** One CSV for all symbols: entry, exit, reason, net P&L, planned vs actual risk, R.
- **Out-of-sample check.** Pick MA windows on one period, test the winner untouched on a later one, and warn when the Sharpe collapses or a profit turns into a loss.
- **Audit log.** One JSON line per event and decision. No wall-clock timestamps, so two runs on the same data produce byte-identical logs.
- **Deterministic.** Same data and parameters give the same output.

## Honest results

2024 daily bars, default settings (MA 10/30, 2% risk per trade, stops on, flat slippage). The strategy **lost money** in both runs.

| Run | Final equity (start ₹1,00,000) | Return | Equal-weight buy and hold | Sharpe | Slippage paid |
|---|---|---|---|---|---|
| RELIANCE.NS | ₹97,350.46 | -2.65% | -6.15% | -1.33 | ₹74.87 |
| RELIANCE, TCS, HDFCBANK, INFY | ₹94,701.46 | -5.30% | +6.72% | -1.08 | ₹250.94 |

On RELIANCE it "beat" buy-and-hold only because the stock fell; across four stocks it trailed it by 12 points. A trend-following MA crossover on one year of daily bars is not an edge, and this project does not claim one.

**Out-of-sample finding (overfitting).** Choosing among 9 window pairs on 2023 and testing the winner untouched on 2024: on the four stocks the chosen 10/30 pair had Sharpe **+1.01 and +5.62%** in-sample, then **-1.08 and -5.30%** out-of-sample. On RELIANCE alone the winner (5/50) went from Sharpe 1.76 to -1.13. The panel flags both as possible overfitting. This is why the check exists: the best of many tries is optimistic.

**Case study: 3-4 Jun 2024.** A one-day spike in the RELIANCE equity curve looked like a bug. It was real: the exit-poll rally (+5.6%) lifted the open 13-share position, then results day crashed the stock and the stop-loss exited at the stop, not at a gap. I rebuilt equity independently from the fills and it matched the engine to a maximum difference of 0.0. Details and interview Q&A in the learning log.

## How to run

Python 3.11+ and a recent Node (developed on Node 24). The commands below are for **Windows (Git Bash)**, where the virtual environment's Python is `.venv/Scripts/python`; on macOS or Linux use `python3.11 -m venv .venv` and `.venv/bin/python`.

> Windows note: plain `python` may be an older install (here it was 3.8). Create the environment with the `py` launcher, `py -3.11`, so it really is 3.11.

```bash
# one-time setup
py -3.11 -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"      # engine + API, plus yfinance, pytest, ruff, uvicorn

# command line: download data (first run), backtest, print the report
.venv/Scripts/python scripts/run_backtest.py RELIANCE.NS --start 2024-01-01 --end 2025-01-01
.venv/Scripts/python scripts/run_backtest.py RELIANCE.NS TCS.NS HDFCBANK.NS INFY.NS      # one portfolio
.venv/Scripts/python scripts/out_of_sample.py RELIANCE.NS TCS.NS HDFCBANK.NS INFY.NS      # choose on 2023, test on 2024
.venv/Scripts/python scripts/demo.py                                                    # step-by-step demo of every module

# web panel: two terminals
.venv/Scripts/python -m uvicorn api.main:app --reload       # API at http://127.0.0.1:8000/docs
cd frontend && npm install && npm run dev                # panel at http://localhost:5173
```

Useful CLI options: `--short/--long` (MA windows), `--sizing fixed|risk`, `--no-stops`, `--slippage flat|vol`, `--max-positions`, `--max-invested`, `--daily-loss-limit`, `--offline` (stored data only), `--log-file`. Market data comes from Yahoo Finance and is stored in `data/market.db` (git-ignored); backtests read only the database, so runs are repeatable.

## Testing

```bash
.venv/Scripts/python -m pytest -q          # 391 tests
.venv/Scripts/python -m ruff check .
cd frontend && npm test                # 99 Vitest tests
cd frontend && npm run typecheck && npm run build
```

- **391 Python tests** (one file per module, small hand-made datasets whose answers can be checked by hand) and **99 Vitest tests** (API client, formatting, CSV, components rendered to HTML, and drift-guard tests that read the Python source so the UI cannot silently disagree with the engine).
- **No look-ahead, tested at several levels:** the feed exposes no future bars; indicators and signals do not change when later bars are made wild; an end-to-end test changes future bars and checks nothing before them moves; the out-of-sample test **scrambles the test period** and asserts the training choice and in-sample numbers are identical, and records every date range the engine was given.
- **Mutation checks by hand:** after writing tests I deliberately broke the code (for example ignored volatility in the slippage model, skipped the risk manager, removed a cost) and confirmed the tests failed, then confirmed the mutation had really been applied. This is manual, not an automated mutation-testing tool.
- Regression: RELIANCE 2024 with default settings must stay at ₹97,350.46, with a byte-identical trade log.

## Trade log: CSV column guide

Every run writes one row per trade to `data/trades_<SYMBOL>_<start>_<end>.csv` (so runs do not overwrite each
other); `--trade-log PATH` overrides the location. Blank means "not applicable". Money and prices are rounded to
2 decimals in the file only.

| Column | Meaning |
|---|---|
| `symbol`, `quantity` | what was traded and how many shares |
| `entry_date`, `entry_price` | the entry bar and the actual fill price (slippage included) |
| `stop_price` | the planned stop-loss (risk sizing only; blank for fixed sizing) |
| `exit_date`, `exit_price` | the exit bar and fill price; blank while the trade is still open |
| `exit_reason` | `stop` (stop-loss), `signal` (the strategy's own exit) or `open` (still held at the end) |
| `holding_days` | number of **trading bars** between the entry bar and the exit bar (a same-bar stop-out is 0); for an open trade, bars held so far. It is not calendar days, so weekends and holidays do not count |
| `gross_pnl` | `(exit - entry) x quantity`; slippage is already inside the prices |
| `commissions` | entry + exit brokerage and charges |
| `net_pnl` | `gross_pnl - commissions`: the realised P&L. The sum over closed trades always equals the portfolio's closed-trade P&L (a permanent test) |
| `unrealised_pnl` | open trades only: `(last close - entry) x quantity - entry commission`; the exit costs are still to pay |
| `return_pct` | `net_pnl` as a percent of the entry cost (entry value + entry commission) |
| `planned_risk_pct` | the share of equity the sizing aimed to risk (2%) |
| `actual_risk_pct` | `(entry - stop) x quantity / equity before the entry`; the cap makes it smaller and a gap-up entry makes it larger than planned |
| `r_multiple` | `net_pnl / ((entry - stop) x quantity)`: -1 means lost exactly what the stop was meant to risk, -2.5 means a gap lost 2.5 times the plan |

Entries that were cancelled (the bar opened at or below the planned stop) never filled, so they are not trades and
do not appear in the file; the report counts them.

## Live demo

**Live demo: https://nse-algo-backtest-engine.vercel.app/** (a read-only demo: four NSE stocks, 2023-2024, no downloads).

It is one Vercel project: the React panel as static files and the FastAPI app as a Python function (`api/index.py`). The demo database is **never stored in this repository**. During the Vercel build, `scripts/build_demo_data.py` downloads RELIANCE.NS, TCS.NS, HDFCBANK.NS and INFY.NS for 2023-01-01 to 2025-01-01 with yfinance, checks the download is complete (enough rows, the right dates, no data-quality errors), and writes one read-only SQLite file (about 200 KB) into the function bundle. `*.db` is git-ignored, and the build fails rather than shipping an empty database if Yahoo blocks the build machine. Because the demo downloads fresh data, numbers can differ from the ones above by a few paise (the RELIANCE run shows 97,350.42 instead of 97,350.46).

With `DEMO_MODE=1`:
- `POST /api/ingest` answers 403 "disabled in the public demo", runs always use the stored data, and the panel hides the download buttons and shows "Demo: stored data for 4 NSE stocks, 2023-2024".
- Symbols and dates are checked against what is stored, with a message that names the available range. The out-of-sample grid is capped at 16 window pairs.
- Request bodies are capped at 16 KB, there are no CORS permissions unless you set `ALLOWED_ORIGINS` (the panel and API share one site), and each visitor gets 20 backtests and 4 out-of-sample checks per minute (429 after that). That limit is kept in memory, so on a serverless host it is per warm instance, not global; for a hard global limit add a rule in Vercel's firewall.

Deploy steps:
1. Push this repository to GitHub and import it in Vercel (**Root Directory:** `./`, **Framework Preset:** Other). `vercel.json` supplies the install command, the build command (`scripts/vercel_build.sh`), the output folder (`frontend/dist`) and the `/api/*` routing.
2. Add the environment variable `DEMO_MODE` = `1` (optionally `ALLOWED_ORIGINS` if another site must call the API).
3. Deploy. The function installs only the runtime `dependencies` in `pyproject.toml` (fastapi, pydantic, pandas and what they need; about 173 MB unzipped for Linux, under the 225 MB limit). yfinance is used only by the build step (`requirements-build.txt`), in a virtual environment outside the project folder so it is never packed into the function.
4. To try the demo configuration locally: `.venv/Scripts/python scripts/build_demo_data.py`, then `DEMO_MODE=1 .venv/Scripts/python -m uvicorn --app-dir api index:app --port 8001` and, in `frontend/`, `API_URL=http://127.0.0.1:8001 npm run dev`.

## Limitations and next steps

- **Prices:** Yahoo's close is adjusted for splits and bonuses but **not for dividends**, so share counts differ from what was really tradeable (returns and signals are fine). Total-return prices would be better.
- **Daily bars only**, so stops are checked against each day's high and low and the order of events inside a day is unknown; intraday data would sharpen fills.
- **One strategy** (moving-average crossover) and a simple sizing rule. A second strategy, such as mean reversion, would show whether the engine is really strategy-agnostic.
- **One out-of-sample split is one sample.** Next: **walk-forward testing** (roll the train/test window) and a parameter sweep reported as a distribution, not a single winner.
- Costs are approximations (flat brokerage, percentage charges); no market-impact model.
- Then: paper trading on delayed live data through the same strategy code. Live orders are out of scope.

## Project layout and learning notes

```
src/engine/    events, data (ingest, quality, feed), strategy, risk, execution, portfolio, metrics, runner, out_of_sample
src/api/       FastAPI layer (validation, routing, demo-mode guards)
api/index.py   Vercel entry point (exposes the same app)
vercel.json    deployment: static panel + Python function
frontend/      React + Vite + TypeScript panel (Tailwind, Recharts, lightweight-charts)
scripts/       command-line entry points and the demo
tests/         one test file per module
docs/          learning-log.md, images/
```

Built chunk by chunk, with a written plan, tests and a learning-log entry for each chunk (what it does, the trade-off, likely interview questions with model answers): see **[docs/learning-log.md](docs/learning-log.md)**.

Chart attribution: price charts use [TradingView Lightweight Charts](https://www.tradingview.com/).
