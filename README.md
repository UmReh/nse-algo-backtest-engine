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
.venv/Scripts/python scripts/run_backtest.py RELIANCE.NS TCS.NS HDFCBANK.NS INFY.NS   # several symbols, one portfolio
.venv/Scripts/python -m pytest -q
```

Options: `--short/--long` (MA windows), `--cash`, `--db`, `--log-file`, `--offline` (use stored data only).
`--sizing fixed|risk` (default `risk`): `fixed` buys 10% of equity per entry; `risk` risks 2% of equity per trade
with a stop of 2 x ATR(14) below the entry, so every trade risks about the same rupees whatever the stock's
volatility. `risk` needs 15 bars of history for the ATR; signals before that are skipped.
With `--sizing risk` every buy carries a planned stop-loss (signal close - 2 x ATR). On each bar, if the bar's low reaches
the stop the position is exited: at the stop, or at the open if the bar gapped below it (so the loss can exceed the plan),
with slippage and costs like any exit. A buy whose bar opens at or below its stop is cancelled (no fill, no cost). The stop
is checked before the strategy each bar, so a stop and an MA exit on the same bar resolve in favour of the stop.
`--no-stops` ignores the stops, to compare the same sizing with and without them. The report shows stop exits, and for an
open position its average cost, stop and unrealised P&L.
`--daily-loss-limit` (percent, default 3, `0` = off): if a day ends more than this far below its starting equity,
buy orders decided that day are rejected; sells and stop exits are still allowed and the next day starts fresh.
`--slippage flat|vol` (default `flat`) chooses the slippage model: `flat` costs 0.05% of the price on every fill; `vol` costs
`max(0.05%, k x ATR/close)` with `--slippage-k` (default 0.05), so fills get worse when the stock is volatile, and a quiet stock is never cheaper than
under the flat model. It applies to every fill, stop exits included, and uses only the ATR known before the bar being filled. The report shows the total
slippage paid (it is already inside the fill prices, so P&L and the trade log include it).
`--max-positions N` (default 3, `0` = off) and `--max-invested PCT` (default 60, `0` = off) are the portfolio-wide caps for
several symbols. `--max-position` (default 0.20, ONE symbol's cap): the risk manager's cap on a position's value as a share of equity. With the default
cap, `risk` sizing is usually cut back by the cap (on RELIANCE the 2% rule asks for 50-65% of equity), so the cap,
not the 2% rule, decides the size; try `--max-position 0.6` to let the 2% rule govern.
Step-by-step demo of every module: `.venv/Scripts/python scripts/demo.py`.

## Web API (FastAPI)

The browser panel talks to a small HTTP API in `src/api`. It contains no trading logic: it calls the same engine functions as the
command line (`engine.runner.run_config`, `engine.summary.summarize`), so the numbers are identical (a test compares them).

```
.venv/Scripts/python -m uvicorn api.main:app --reload
```
Then open http://127.0.0.1:8000/docs for the interactive documentation. The database is `data/market.db`; set the `ALGO_DB`
environment variable to use another file.

| Endpoint | What it does |
|---|---|
| `POST /api/backtest` | all settings in; metrics, per-symbol table, risk events, trades, equity curve, data-quality warnings out |
| `GET /api/symbols` | symbols stored in the database, with row counts and date range |
| `GET /api/data-quality/{symbol}` | every data-quality issue of a stored symbol (errors and warnings) |
| `POST /api/out-of-sample` | choose MA windows on a training period, test them on a later one: ranked grid, in-sample vs out-of-sample, warnings |
| `POST /api/ingest` | download symbols from Yahoo into the database (explicit; a backtest never downloads unless `offline` is false) |

Inputs use percent with a `_pct` suffix (`max_position_pct`, `max_invested_pct`, `daily_loss_limit_pct`, `kill_switch_pct`);
`max_positions`, `max_invested_pct` and `daily_loss_limit_pct` turn the limit off at 0. Bad input is an HTTP 400 with one readable
message, an unknown symbol on the data-quality route is 404, and a failed download is 502. Example:
`curl -X POST localhost:8000/api/backtest -H "content-type: application/json" -d '{"symbols":["RELIANCE.NS"],"start":"2024-01-01","end":"2025-01-01"}'`

## Out-of-sample check

Trying many parameter pairs and keeping the best makes the best result optimistic: part of it is luck. `scripts/out_of_sample.py` runs a small grid of
moving-average windows (short 5/10/20 x long 30/50/100) on a TRAINING period only, picks the best pair by Sharpe (ties: higher return, then smaller
windows), and then tests that pair, untouched, on a later period:

```
.venv/Scripts/python scripts/out_of_sample.py RELIANCE.NS                       # choose on 2023, test on 2024
.venv/Scripts/python scripts/out_of_sample.py RELIANCE.NS TCS.NS HDFCBANK.NS INFY.NS --shorts 5,10,20 --longs 30,50,100
```
It prints the ranked grid, the chosen pair's in-sample and out-of-sample results side by side, the median Sharpe of the grid (how much picking the best
flattered it), and warns when the Sharpe fell by more than 1.0, when a profit turned into a loss, or when the test period made no trades. The test period
must start on or after the training end (otherwise it is an error), and the training runs never read a row on or after the training end (tested by
scrambling the test period and by recording every date range the engine was given). Every run starts cold, so long windows spend their first bars
warming up; one test period is one sample, so even a pass is weak evidence. The same check is `POST /api/out-of-sample` and the "Out-of-sample" tab of
the panel.

## Browser panel (React)

A small panel in `frontend/` (Vite, React, TypeScript, Tailwind, Recharts) lets you set everything in a form and see the results.
It does no calculations: it sends your settings to the API and displays what the engine returns (numbers are only formatted).
Start the backend and the frontend together, in two terminals:

```
# terminal 1, from the project root
.venv/Scripts/python -m uvicorn api.main:app --reload

# terminal 2
cd frontend
npm install          # first time only
npm run dev          # builds the CSS once, then starts the panel at http://localhost:5173
```
Charts: for each symbol a candlestick chart with arrows at every trade (green up-arrow = entry, dark down-arrow = the strategy's exit, red
down-arrow = a stop-loss exit; hover for the exact open, high, low, close and any trade that day), then the equity curve and a drawdown chart
(how far equity is below its previous peak; hover for the exact percentage). The data comes from the engine (`engine.chart_data`) through the
`chart` field of `/api/backtest`: the panel only draws it. Candles use `lightweight-charts`, equity and drawdown use Recharts.

Open http://localhost:5173. The dev server forwards `/api` to the backend on port 8000, so there is nothing else to configure.
Symbols that are already stored appear as chips; "Download data" fetches missing ones (the backtest itself uses stored data unless you
untick "Use stored data only"). If the API is not running the panel says how to start it.

Other commands (in `frontend/`): `npm test` (Vitest: API client, formatting, CSV, components rendered to HTML), `npm run typecheck`,
`npm run build`, and `npm run css:watch` in a third terminal if you change Tailwind classes while the dev server runs.

The sidebar has the slippage model (flat 0.05% or volatility-based with its k) and the results show the total slippage paid. Honest notes: the panel needs internet only for the Inter and Newsreader web fonts (it falls back to system fonts). The React
components are compiled by Vite but not type-checked, because `@types/react` is not one of the approved packages; the typed library
files (types, API client, formatting) are checked by `npm run typecheck`. Slippage is a real control now (flat or volatility-based).

## Multiple symbols

Pass several symbols to `run_backtest.py`: every symbol is ingested, data-quality warnings are shown per symbol, and the
report has a per-symbol table (trades, win rate, net P&L, exposure, stop exits, the symbol's own buy-and-hold, open shares)
plus portfolio totals and a risk-events block (daily limit, position cap, invested cap, kill switch). One trade log covers
all symbols: `data/trades_portfolio_<SYM+SYM...>_<start>_<end>.csv`. The CLI is a thin layer over `engine.runner.run_config`
and `engine.summary.summarize`, so any other front end gets the same numbers.


`engine.engine.run_portfolio({symbol: bars, ...}, strategy_factory)` runs several stocks on one shared cash balance.
The loop goes one **date** at a time: first everything that happened that date in every symbol (fills at the open,
stop checks), then all prices are marked, ONE equity point is recorded, and the kill switch and daily loss limit look
at the whole portfolio; only then does each symbol's strategy see its bar and place orders. Rules worth knowing:
- **Who gets capital first:** on a date when several symbols signal a buy, exits are reviewed first, then the buys are
  ranked by `engine.ranking.lowest_volatility_first` (ATR / close, calmest first, alphabetical on ties; a symbol whose ATR
  is not known yet ranks last). The rule is one function and is swappable via `run_portfolio(..., buy_priority=...)`.
  The `buy_ranking` log entry shows the order and each symbol's volatility.
- **Portfolio-level risk** (on top of the per-symbol position cap): `max_open_positions` (default 3; approved but unfilled
  buys count) and `max_total_invested` (default 60% of equity, using current position values plus cash reserved for
  pending buys). A buy is rejected or resized with a clear reason such as `max open positions 3/3 (1 held, 2 pending)` or
  `portfolio invested cap 60%`. Sells and stop exits are never blocked. The daily loss limit and kill switch already use
  the whole portfolio's equity.
- Approved buys **reserve cash** until they fill or are cancelled, otherwise two buys approved on one date would both
  spend the same cash.
- A symbol with **no bar** on a date (holiday, suspension, data gap) is not processed that day: a held position keeps
  its last close as its value (stale, logged as `missing_bar`), its stop cannot be checked, and its queued orders wait
  for its next bar.
- Bad data in any symbol stops the run and names the symbol. The single-symbol `run_backtest` is a thin wrapper over
  this loop and gives identical results.

## Trade log (CSV column guide)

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

## Risk controls

Two brakes that work differently on purpose:
- **Daily loss limit (circuit breaker):** a day that loses more than the limit from its starting equity blocks new buys
  decided that day, then lifts automatically the next day. One bad day is normal noise; the pause only stops us
  chasing the loss. Logged as `daily_limit_hit`, and the report shows how many days it triggered.
- **Kill switch (emergency stop):** described below. It needs a person to investigate and reset it.

On daily bars the loss can only be measured at the close, and an order decided at the close fills at the next open, so
"blocked that day" means "buys decided on that day's bar". With intraday data it would block within the day.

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
- Stops are simulated on daily bars: a stop is assumed to fill at the stop price (or the open on a gap) even on a day
  that crashes through it intraday, so real fills on violent days would be worse than shown. The planned stop is fixed
  at the signal close and is not re-based on the actual fill price, so a gap-up entry risks more than the planned 2%
  (the log shows planned and actual risk for every risk-sized buy).
- The daily loss limit is measured close to close (previous close's equity to today's close), not intraday, so it
  cannot react to a loss that happens and recovers within one bar.
