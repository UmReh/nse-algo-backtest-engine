# Learning Log

Each chunk adds: What I built, Key concepts, Design decision and trade-off,
Likely interview questions (with short answers), How it is tested.

## Chunk 1 — Events (`src/engine/events.py`)

**What I built:** Four immutable event types (MarketEvent, SignalEvent, OrderEvent, FillEvent)
plus the SignalType and Side enums. Every module in the engine takes these as input or output.

**Key concepts:** event-driven architecture, immutability, fail-fast validation,
separation of intent (signal) from sizing (order) and from execution (fill).

**Design decision and trade-off:** Frozen dataclasses instead of plain dicts or mutable classes:
a module cannot silently change an event another module already saw. Validation in
`__post_init__` rejects bad data at the boundary. Alternative: no validation and trust the
data layer; rejected because one bad bar would corrupt P&L far from its source.
SignalEvent has no quantity on purpose: the strategy decides *what*, not *how much*.

**Likely interview questions:**
- Why immutable events? So history cannot be rewritten mid-run; results stay deterministic and
  debugging is easier because an event logged is the event that was processed.
- Why separate Signal, Order and Fill? Each is a different decision owner: strategy, risk/portfolio,
  broker. It lets the risk layer sit between intent and execution and lets the broker be swapped
  for a live one later.
- Why enums for side/signal? A typo like "BUi" fails immediately instead of silently doing nothing.

**How it is tested:** `tests/test_events.py` checks values are stored, events are immutable,
bad bars (non-positive price, high < low, negative volume) are rejected, and non-positive
quantity/price or negative commission is rejected on orders and fills.

## Chunk 2 — Ingestion (`src/engine/data/ingest.py`)

**What I built:** `ingest()` downloads daily bars for one symbol from yfinance and stores them in
a SQLite `bars` table keyed on (symbol, date). Re-running it adds only new rows.

**Key concepts:** idempotency, primary-key constraints, separating data download from
backtesting (no network during a run), adjusted vs unadjusted prices, dependency injection.

**Design decision and trade-off:** Uniqueness is enforced by the database (`PRIMARY KEY` +
`INSERT OR IGNORE`), not by Python checks that could race or be forgotten. Existing rows are
never overwritten, so a later Yahoo revision is ignored: the dataset stays stable and
reproducible at the cost of possibly stale data (alternative: upsert / a refresh flag).
We ask Yahoo for `auto_adjust=False`, which only switches off DIVIDEND adjustment: Yahoo's `Close` is
still adjusted for splits and bonuses (corrected in Chunk 14; this entry originally said "unadjusted",
which was wrong for splits).
The fetcher is passed in as a parameter so tests run with no network.

**Likely interview questions:**
- How do you make ingestion idempotent? A composite primary key on (symbol, date) plus
  INSERT OR IGNORE; the database guarantees no duplicates even if the job is run twice or in parallel.
- Why store data locally instead of calling the API in the backtest? Repeatable results, speed,
  no rate limits, and the data can be inspected and versioned.
- Adjusted vs unadjusted prices? Adjusted prices remove split/dividend jumps but change historical
  prices (and use later information). Yahoo's Close is split/bonus-adjusted even with
  auto_adjust=False, but not dividend-adjusted (see the Chunk 14 corporate-actions Q&A).

**How it is tested:** `tests/test_ingest.py` uses a fake fetcher and a temp database: rows are
stored correctly, a second run adds nothing, overlapping runs add only new dates, existing rows
are not overwritten, and NaN rows are dropped. No network is used.

## Chunk 3 — Data quality checks (`src/engine/data/quality.py`)

**What I built:** `check_bars()` scans a bars DataFrame and returns a list of `Issue`s
(duplicates, non-positive prices, negative volume, high < low, open/close outside the day's range,
long gaps, extreme one-day moves). `load_bars()` reads one symbol from SQLite.

**Key concepts:** garbage in, garbage out; error vs warning severity; report-don't-repair;
survivorship of bad data in backtests; corporate actions (splits) causing big moves.

**Design decision and trade-off:** The checker only reports; it never edits data. Silent repair
hides problems and changes results; auto-filling gaps invents prices. Errors mean "do not trade
on this", warnings (gaps, big moves) mean "a human should look" because real splits, crashes and
holidays can trigger them. Thresholds (5-day gap, 20% move) are parameters, not constants.
Shortcut: no NSE holiday calendar, so a long exchange closure shows as a gap.

**Likely interview questions:**
- Why validate data before backtesting? One bad bar (zero price, duplicate) can create fake
  profits or crash the run; a backtest trusts its data completely.
- Why not just fix bad rows automatically? It hides data problems and makes results depend on
  invisible assumptions; better to surface them and decide explicitly.
- What data problems are specific to equities? Splits/bonuses (huge fake moves in unadjusted
  prices), trading halts, holidays, circuit limits, delistings (survivorship bias).

**How it is tested:** `tests/test_quality.py` uses tiny hand-made DataFrames: clean data gives no
issues; each bad pattern is caught with the right kind; a normal weekend is not flagged as a gap
but a 10-day hole is; a 25% jump is a warning, not an error.

## Chunk 4 — Data feed (`src/engine/data/feed.py`)

**What I built:** `DataFeed` replays one symbol's bars oldest-first, one `MarketEvent` per
`next_bar()` call, then returns `None`. It refuses data that has error-level quality issues.

**Key concepts:** look-ahead bias, encapsulation as a correctness tool, replay-style simulation
(same interface later works for live/paper data), fail-fast on bad data.

**Design decision and trade-off:** Look-ahead is prevented structurally, not by discipline: the
future bars sit in a private list and the only public methods are `has_next` and `next_bar`, so a
strategy cannot peek even by accident. Alternative: hand the strategy the whole DataFrame and ask
it to only use rows up to today; that is one off-by-one bug away from fake profits. The feed also
raises on error-level issues instead of logging them, so one bad row stops the run rather than
silently skewing results. Limitation: one symbol, daily bars (multi-symbol is v1).

**Likely interview questions:**
- What is look-ahead bias and how does your engine prevent it? Using information not available at
  decision time (e.g. today's close to decide today's trade). The feed only emits the current bar,
  and the broker fills at the *next* bar's open; a test locks the feed's public surface.
- Why an event-by-event feed rather than vectorised pandas? Same code path can run live later, and
  it is much harder to leak future data; vectorised is faster but easier to get wrong.
- Why does the feed validate data? A backtest trusts its inputs completely; refusing bad data at
  the door is cheaper than debugging odd P&L later.

**How it is tested:** `tests/test_feed.py`: output order is by date even when input is shuffled;
the feed's public attributes are exactly {symbol, has_next, next_bar} (the no-look-ahead test);
`None` after the last bar, repeatedly; error-level bad data raises; warnings are allowed; empty
data is a finished feed.

## Chunk 5 — Strategy interface and MA crossover (`src/engine/strategy/`)

**What I built:** An abstract `Strategy` with one method, `on_bar(bar) -> SignalEvent | None`, and
`MACrossover(short, long)`: LONG when the short average crosses above the long one, EXIT when it
crosses below. It keeps its own rolling window of closes and no position state.

**Key concepts:** signal vs order (the strategy says *what*, not *how much*), crossover detection
(state change, not state), warm-up period, look-ahead bias, strategy as a pluggable interface.

**Design decision and trade-off:** Signals fire only on the cross bar, so there is no repeated LONG
every day. The strategy does not know whether we hold shares: the portfolio owns that state, and an
EXIT while flat is rejected downstream. Alternative: track position inside the strategy; rejected
because two copies of the truth can disagree. It decides on today's close and the broker fills at
the next open, so no look-ahead. Trade-off: if the short average is already above on the first
readable day there is no signal until a real cross (it does not guess). Long-only, simple averages.

**Likely interview questions:**
- How do you detect a crossover? Compare the sign of (short avg - long avg) now with the previous
  bar; a change from <=0 to >0 is an upward cross. Checking only "short > long" would fire daily.
- Why does the strategy not know the position? Single source of truth in the portfolio; the same
  strategy code can then run on paper data, and strategies stay simple and testable.
- What are the weaknesses of MA crossover? Lagging, whipsaws in sideways markets (many small
  losses), costs eat it up; it works only in trends.

**How it is tested:** `tests/test_ma_crossover.py` uses a series worked out by hand (short=2,
long=3): signals appear on exactly the cross bars; none during warm-up or on flat data; changing
future prices does not change earlier signals (no look-ahead); repeated runs are identical; bad
windows are rejected; the abstract interface cannot be instantiated.

## Chunk 6 — Portfolio (`src/engine/portfolio.py`)

**What I built:** `Portfolio` tracks cash, positions, mark-to-market equity, an equity curve and the
net P&L of each closed trade. It turns a SignalEvent into a sized OrderEvent (10% of equity, whole
shares) and books FillEvents.

**Key concepts:** position sizing, mark-to-market, average-cost accounting, realised vs unrealised
P&L, equity curve, invariants (cash and holdings can never be impossible).

**Design decision and trade-off:** Sizing is a fraction of current equity, so positions scale with
the account (alternative: fixed shares; stop-loss based 2% sizing comes in v1). Buy commission goes
into the cost basis, so a trade's P&L automatically includes both costs. Impossible fills (selling
more than held, spending more than cash) raise errors: they mean a bug upstream, and a loud stop
beats a corrupt book. Known limitation: orders are sized on the last close but fill at the next
open, so the risk manager (Chunk 7) must also check cash.

**Likely interview questions:**
- Realised vs unrealised P&L? Realised is locked in by a sale; unrealised is the paper gain on open
  positions. Equity = cash + positions at market, so it includes both.
- Why include commission in the cost basis? So P&L per trade is net of all costs and a round trip
  at the same price shows a loss equal to the fees, not zero.
- Why size by a fraction of equity? Risk scales with the account; a fixed share count over-bets
  after losses and under-bets after gains.

**How it is tested:** `tests/test_portfolio.py`: a buy/mark/sell story worked out by hand (cash
94,980, equity 100,980, P&L 960, and cash change equals P&L); a round trip at the same price loses
exactly the fees; average cost over two buys; sizing in whole shares; no order for repeat LONG,
EXIT while flat or a too-small account; impossible fills raise; one equity-curve point per bar;
bad settings rejected.

## Chunk 7 — Risk manager (`src/engine/risk/manager.py`)

**What I built:** `RiskManager.review(order, price, portfolio)` approves, resizes or rejects every
order and gives a reason (also logged). Checks: kill switch, max position size (20% of equity),
available cash (with a 2% price buffer), and sells limited to shares held. A kill switch trips
manually or when equity falls 20% below its peak. Approved orders come back as `ApprovedOrder`.

**Key concepts:** pre-trade risk checks, position limits, drawdown, kill switch, defence in depth,
making a bypass structurally hard (a token only the risk manager holds).

**Design decision and trade-off:** Resize instead of reject whenever some quantity is allowed, so
the strategy still gets a (smaller) trade. The kill switch blocks buying but still lets exits through:
being stuck in a falling position is worse than selling. It stays on for the whole run, because a
kill switch that switches itself off defeats its purpose (v1 could add a manual reset). `ApprovedOrder`
can only be created inside this module, and the broker will accept nothing else, so skipping risk
would need a deliberate hack. Python cannot make this unbreakable. Cash is checked with a price
buffer, not the exact cost (gap-ups and commission are unknown at review time); the portfolio's own
errors remain the last safety net.

**Likely interview questions:**
- What does a pre-trade risk check do and why is it separate from the strategy? It enforces limits
  the strategy cannot be trusted to respect (size, cash, drawdown); separation means a buggy or
  over-optimistic strategy cannot bypass them.
- What is a kill switch and when should it trigger? An emergency halt on new risk: manual, or
  automatic on a drawdown/loss limit or abnormal behaviour. Exits stay allowed so you can flatten.
- How do you stop code from bypassing risk? The broker's interface only accepts `ApprovedOrder`,
  which only the risk manager can construct; plus an engine-level test that every order has a
  risk decision (Chunk 11).

**How it is tested:** `tests/test_risk_manager.py`: normal order approved unchanged; oversized order
shrunk to the cap (400 of 500), and rejected when no room is left; existing position counts toward
the cap; cash limit uses the buffer (1,960 shares) and rejects when cash cannot cover one share;
kill switch blocks buys but allows sells; 19% drawdown does not trip it, 21% does, and it stays on
after recovery; sell with no position rejected, oversized sell trimmed; `ApprovedOrder` cannot be
forged; every decision carries a reason; bad settings rejected.

## Chunk 8 — Simulated broker (`src/engine/execution/sim_broker.py`)

**What I built:** `SimBroker` queues approved orders and fills them at a later bar's open. Costs:
flat brokerage (20), 0.1% charges (approximate STT/fees), 0.05% constant slippage (buys fill
higher, sells lower). It accepts only `ApprovedOrder`.

**Key concepts:** fill assumptions, slippage, transaction costs, execution delay, why a backtest
must not trade at the close it just saw, interface-level safety (type check against bypass).

**Design decision and trade-off:** An order can only fill on a bar dated after the order, enforced
inside the broker, so the rule holds even if the engine's call order changes. Costs are fixed
numbers in v0 (a volume/volatility-based slippage model is v1). Slippage is baked into the fill
price and brokerage + charges into the fill's commission, so `FillEvent` needed no change. The
broker knows nothing about cash or positions: risk and portfolio own those checks, which keeps it
swappable for a paper-trading broker later. An order placed on the last bar never fills.

**Likely interview questions:**
- Why fill at the next open and not the signal bar's close? The close is only known once the bar
  ends, so you cannot trade at it; using it overstates performance (a form of look-ahead).
- What is slippage and why model it? The difference between expected and actual price; ignoring
  it and costs makes many strategies look profitable that are not.
- Why must the broker only accept risk-approved orders? So no code path can send an unchecked
  order; the type check turns a bypass into an immediate error.

**How it is tested:** `tests/test_sim_broker.py`: no fill on the order's own bar, fill at the next
open; buy fills at 100.05 with commission 30.005 and sell at 99.95 with 29.995 (worked by hand); a
round trip at an unchanged price loses exactly 70 through the portfolio; raw `OrderEvent` raises
`TypeError`; each order fills once; orders for another symbol stay queued; negative costs rejected.

## Chunk 9 — Metrics (`src/engine/metrics.py`)

**What I built:** `compute_metrics(equity_curve, closed_trades, initial_cash)` returns final equity,
total return, max drawdown, annualised Sharpe, win rate and trade count in a frozen `Metrics`.

**Key concepts:** total return, drawdown (peak-to-trough), Sharpe ratio, win rate vs profit
factor, annualisation (sqrt(252) for daily data), risk-free rate, undefined-metric edge cases.

**Design decision and trade-off:** Plain standard-library maths so each formula is visible and
explainable. Sharpe uses sample std (n-1) and risk-free = 0 (a shortcut: Indian rates are ~6-7%,
so Sharpe is slightly flattered; it is a parameter). Max drawdown counts the starting cash as the
first peak and uses closing equity only (the intraday worst is missed). Undefined cases (flat or
near-constant curve, fewer than two returns, no trades) return 0.0 instead of crashing or giving a
huge number from float noise; an empty curve raises because there is nothing to measure.

**Likely interview questions:**
- What is the Sharpe ratio and what are its limits? Mean excess return / std of returns, annualised.
  It treats upside and downside swings alike, assumes roughly normal returns, and is very noisy on
  one year of data or few trades.
- Why is max drawdown more intuitive than volatility? It is the worst loss an investor would have
  lived through, which is what decides whether they would have kept running the strategy.
- Can a high win rate lose money? Yes: many small wins and a few large losses; look at average win
  vs average loss (profit factor/expectancy) as well.

**How it is tested:** `tests/test_metrics.py`, all worked by hand: drawdown on [100,120,90,130,117]
is 25% (not the later 10%); starting cash counts as a peak; 100->121 is +21%; returns +1/-1/+3%
give Sharpe 0.5*sqrt(252); a risk-free rate lowers Sharpe; win rate 50% on [+50,-20,+10,-5] and 0.0
with no trades; flat and constant-growth curves give Sharpe 0.0; empty curve raises.

## Chunk 10 — Structured logging (`src/engine/logging_setup.py`)

**What I built:** `setup_logging()` attaches a readable console handler (stdout) and an optional
JSON-lines file handler to the `engine` logger; `log_event(logger, name, **fields)` writes a named
event with structured fields. Messages already logged by other modules (the risk manager) flow
through the same handlers.

**Key concepts:** structured logging, audit trail, JSON Lines, determinism of outputs, logger
hierarchy (configuring "engine" only, not the whole program), idempotent setup.

**Design decision and trade-off:** No wall-clock timestamps in v0: entries carry the bar date, so
the same data and parameters give a byte-identical log file (testable, easy to diff two runs). The
cost is that the log does not say when the run happened; real timestamps belong in v3 (live).
JSON lines are readable with grep or pandas and sorted keys keep the layout stable. Calling setup
twice replaces handlers rather than duplicating lines. Shortcut: one file, no rotation. Existing
modules were not changed: the engine will log each risk Decision with its reason.

**Likely interview questions:**
- Why structured (JSON) logs instead of free text? Machines can filter and aggregate them (find every
  rejected order, every fill on a date); free text needs fragile parsing.
- Why log decisions and reasons, not just trades? To answer "why did the system do that?" after the
  fact: audit trail for risk and debugging.
- Why avoid wall-clock time in backtest logs? It makes runs non-reproducible; the simulated date is
  what matters, and identical inputs should give identical outputs.

**How it is tested:** `tests/test_logging_setup.py`: `log_event` writes one valid JSON line with the
expected fields and ISO dates; risk-manager messages are captured with the right logger name; calling
setup twice does not duplicate lines; two identical runs give byte-identical files; the log level is
respected; a missing folder is created and the console line is readable.

## Chunk 11 — The engine loop (`src/engine/engine.py`)

**What I built:** `run_backtest(symbol, bars, strategy, ...)` wires feed, broker, portfolio, risk
manager, strategy, metrics and logging into one event loop and returns metrics, the final portfolio
and the fills. Per bar: fills from earlier orders at this open -> mark to close -> kill-switch check
-> strategy -> sized order -> risk review -> queue for the next bar. Every step is logged.

**Key concepts:** event-driven loop, dependency injection, ordering of events within a bar (fill
before decide), end-to-end tests, audit trail, the same loop reusable for paper trading.

**Design decision and trade-off:** Fills are processed before the strategy sees the bar, so an order
decided on bar t can only fill at bar t+1's open. Components are passed in (risk, broker defaults),
which is what lets tests substitute spies and lets v3 swap the feed/broker. An open position at the
end is left unsold and valued at the last close (a forced sale would invent a trade); an order on the
last bar never fills. The engine does not configure logging: the caller does.

**Likely interview questions:**
- Walk me through one bar of the loop. Fills at the open -> mark-to-market -> kill-switch check ->
  strategy on the bar -> portfolio sizes an order -> risk approves/resizes/rejects -> broker queues it
  for the next bar.
- How do you know there is no look-ahead bias? The feed only emits the current bar, the broker fills
  at a later bar, and an end-to-end test changes all future bars and shows nothing before them changes.
- How would you run this on live data? Replace the feed and broker; strategy, portfolio and risk
  code are unchanged because they only consume events.

**How it is tested:** `tests/test_engine.py` (end to end): a four-bar story worked by hand
(buy 100 at the day-2 open of 102, sell at the day-4 open of 108, P&L exactly 600, final equity
100,600); fills at the next open, not the signal close; changing the last bars changes nothing before
them; every order reaching the broker was approved by risk (spy); a risk manager that rejects
everything gives zero trades; a tripped kill switch stops trading; EXIT without a position does
nothing; no signals leaves equity flat; two runs give identical results and byte-identical logs.

## Chunk 12 — Command-line entry point (`scripts/run_backtest.py`)

**What I built:** A CLI: `run_backtest.py SYMBOL --start --end --short --long --cash --db --log-file
[--offline]`. It downloads (idempotently), loads and quality-checks the data, runs the engine and
prints a report: metrics, closed-trade P&Ls, every fill, any open position, and buy-and-hold for
context. The JSON log is written to a file. v0 is complete.

**Key concepts:** thin entry point over a tested library, exit codes, failing with one clear line
instead of a traceback, offline/reproducible runs, validating inputs before doing slow work.

**Design decision and trade-off:** All logic stays in the engine package; the script only connects
modules, and `main(argv) -> int` is directly testable. Bad input (no data, bad data, invalid
windows, failed download) prints one error line and returns exit code 1. Window arguments are
validated before any network call. `--offline` uses stored data only, so a run is reproducible
without internet. Trade-off: the broad `except Exception` around the download is deliberate (any
library or network error becomes one line) and is limited to that single call.

**Bug found by this chunk's tests:** `save_bars` passed numpy integers straight to sqlite3, which
stores them as raw bytes; reading them back failed (`'bytes' <= int`). Real yfinance data is float
so it never showed, but integer-valued data broke it. Fixed with `float()` and a regression test.
Lesson: a test with "unrealistic" data can find real latent bugs; types at library boundaries matter.

**Likely interview questions:**
- How did you make the backtest reproducible? Data stored locally, `--offline`, deterministic
  engine, no wall-clock in logs: same data and parameters give identical output and log bytes.
- Why keep the CLI thin? So all behaviour is unit-tested in modules; the CLI test only checks
  wiring, output and error handling.
- Name a bug your tests found. The numpy-int-to-SQLite bytes bug above, and how the regression
  test fails without the fix.

**How it is tested:** `tests/test_run_backtest.py` (no network; a temp database built with the fake
fetcher, then `main([...])` called directly): normal run prints the report and writes the log;
unknown symbol, missing database, bad rows in the database and invalid windows each give a one-line
error and exit code 1; two identical runs give identical output and logs. Plus the ingest
regression test for whole-number prices.

## Chunk 13 — Precision and logging hygiene (`ingest.py`, `engine.py`, `scripts/normalise_prices.py`)

**What I built:** Prices are normalised to 2 decimals where they enter the system (`fetch_bars`);
engine log entries round prices and money to 2 decimals; `scripts/normalise_prices.py` repairs rows
stored earlier (idempotent: second run changes 0 rows); tests pin the exact round trip and the
handler count. The `ingest.py` docstring now states what the stored prices really are.

**Interview story: how I traced a precision issue to its source instead of hiding it.** Logs showed
prices like 1460.0999755859375, which smelled like float32. Rounding only for display would have
hidden it while the engine kept trading on noisy numbers. So I traced one value through every stage:

| Stage | dtype | Value for the 2024-04-05 close |
|---|---|---|
| yfinance raw output | float64 | 1460.0999755859375 |
| `fetch_bars` output | float64 | 1460.0999755859375 |
| SQLite column (REAL) | float64 | 1460.0999755859375 |
| `load_bars` | float64 | 1460.0999755859375 |

Everything in our code was already float64; the value is exactly float32(1460.10) widened to float64,
so the precision was lost upstream, in Yahoo's data. "Keep float64 end to end" could not fix that.
The right fix is to normalise at the boundary: NSE ticks are 0.05 (0.01 for some stocks), so rounding
to 2 decimals loses nothing real. Display-only rounding would have been the wrong tool.

**Same discipline on the second report ("duplicate log handlers"):** I checked before fixing. Calling
`setup_logging` three times left exactly one console and one file handler, so the code was already
idempotent. The repeated console lines were the demo running the logger twice on purpose to compare
checksums. The fix was a test that pins the handler count and a label in the demo, not a code change.

**Numbers changed slightly after price normalisation:** on the stored RELIANCE.NS 2024 data, final
equity moved from 99,127.01 to 99,127.04, the first closed trade from -230.94 to -230.91, and the
first buy fill from 1463.71 to 1463.70 (the first trade's entry price). Return, drawdown, Sharpe,
trade count, win rate and all other trades are unchanged. The tiny shift is exactly the float32 noise
removed.

**Key concepts:** normalise data at the boundary, float32 vs float64, tick size, idempotent repair
scripts, diagnosing before fixing, round only for presentation.

**Design decision and trade-off:** Normalising at `fetch_bars` (not `save_bars`) cleans only the real
Yahoo source and keeps storage faithful to whatever it is given. Trade-off: rows stored earlier keep
the noise until `normalise_prices.py` is run, because `INSERT OR IGNORE` never overwrites. Rounding to
2 decimals would be wrong for an instrument with a finer tick than 0.01.

**Likely interview questions:**
- How did you find where the float noise came from? Traced one value through each stage and compared
  dtype and repr; it was already noisy in the raw API output, so it was an upstream data property.
- Why not just round when printing? The engine would still compute on noisy prices and equality
  checks against real tick prices would fail; display rounding hides the issue instead of fixing it.
- How do you repair data that was stored before a fix? An idempotent script that only touches rows
  that need it and reports how many changed, so running it twice is safe and verifiable.

**How it is tested:** `tests/test_ingest.py`: a price of 1460.10 round-trips exactly (`==`), and a
fake Yahoo response with float32-noised values is stored as exactly 1460.10 (fails without the fix).
`tests/test_normalise_prices.py`: noisy rows are rounded (2 changed), a second run changes 0, a missing
database is a clear error. `tests/test_engine.py`: every float in the log is rounded to 2 decimals
while the real fill price stays unrounded (fails without the fix). `tests/test_logging_setup.py`:
repeated setup leaves exactly one console and one file handler.

## Chunk 14 — Honest reporting and edge cases (`metrics.py`, `portfolio.py`, `risk/manager.py`, CLI report)

**What I built:** (1) An exposure metric: the share of bars with an open position and the average
share of equity invested (flat bars count as 0); the portfolio records the invested share every bar.
The CLI shows it next to buy-and-hold with a note that buy-and-hold is 100% invested, so the two are
not like-for-like. (2) The report always states the open position at the end (shares, last close,
value, % of final equity) or "none", and says it is in final equity but not in closed trades or win
rate. (3) Clearer wording: a sell with nothing held is "rejected: nothing to sell", and the demo's
fill-difference line states per-share and total for all shares. (4) The kill switch latches until a
manual `reset()`, which starts a fresh drawdown peak. (5) README limitations on adjusted prices.

**Key concepts:** exposure / time in market, like-for-like comparison, mark-to-market of open
positions, latching safety controls, corporate actions.

**Design decision and trade-off:** A strategy that is invested 32% of the time at about 9% of equity
cannot honestly be compared with buy-and-hold at 100%: part of its small loss is simply being out of
the market, so the report says so. `reset()` re-bases the drawdown peak at the next equity check;
keeping the old peak would re-trip the switch at once, and a switch that clears itself defeats its
purpose, so the engine never resets it (a person decides). The open position is valued at the last
close rather than force-sold, because a forced sale would invent a trade; the cost is that realised
results (win rate, closed-trade P&L) exclude it, which the report states. Unrealised P&L is not
shown (average cost is private to the portfolio).

**Likely interview questions:**
- Why report exposure? Returns of a strategy that is mostly in cash are not comparable with a
  fully invested benchmark; exposure shows how much capital was actually at risk. Return per unit of
  exposure, or comparison with a benchmark held at the same exposure, would be fairer.
- Why does a kill switch latch? Automatic recovery can restart trading into the same failure; real
  firms require a human to investigate and restart. `reset()` is that explicit, logged decision.
- **How would you handle corporate actions?** Store point-in-time UNADJUSTED prices plus a separate
  table of corporate actions (splits, bonuses, dividends, rights) with ex-dates. At each ex-date the
  portfolio adjusts holdings (a 1:1 bonus doubles shares and halves the price; a dividend is a cash
  credit), so the share count and cash are what a real account would have had. The strategy can use
  adjusted prices for signals so splits do not look like crashes, but fills, costs and position
  sizing must use real prices. Yahoo's `Close` is adjusted for splits and bonuses (RELIANCE's 1:1
  bonus of Oct 2024 is already applied to earlier prices) but not for dividends, so signals and
  returns are reasonable while share counts and flat per-order costs are not what was really
  tradeable. Missing dividends understate total return for a long-only holder.

**How it is tested:** `tests/test_metrics.py`: exposure 50% / 5% on a hand-built series, None when not
given. `tests/test_portfolio.py`: invested share after a buy (6,000 / 101,000). `tests/test_engine.py`:
on the 4-bar story exposure is 50% of bars and about 5.35% on average; an open position at the end
is in final equity at the last close (101,800), is not a closed trade, and win rate/trades ignore
it. `tests/test_risk_manager.py`: exact "nothing to sell" text; reset allows buying again, does not
instantly re-trip, and still trips on a fresh 20% fall; a manual trip can be reset.
`tests/test_run_backtest.py`: the report shows exposure with the note, the open position line, or
"Open position: none".

## Chunk 15 — ATR and risk-based position sizing (`indicators.py`, `portfolio.py`, `engine.py`, CLI)

**What I built:** A streaming ATR(14) indicator; risk-based sizing in the portfolio
(`quantity = floor(equity x 2% / (2 x ATR))`, planned stop = signal close - 2 x ATR, stored on the
`OrderEvent` as `stop_price` for the next chunk), still capped by the risk manager; the old 10%-of-equity
sizing kept as `fixed`; CLI options `--sizing fixed|risk` (default `risk`) and `--max-position`.

**Key concepts:** true range (includes gaps), Wilder smoothing, volatility-based position sizing,
risk per trade vs position size, stop distance, the interaction between a sizing rule and a hard cap.

**Design decision and trade-off:** ATR is a streaming object fed one bar at a time, so it cannot see the
future by construction, and it is updated before the strategy so a signal uses the same information the
strategy has. The first true range needs a previous close, so the first ATR is on bar 15 (14 true ranges
that all include gap information); signals before that, or with ATR 0 (flat prices) or a stop at or below
zero, produce no order (logged with the reason) rather than a guessed size. The library defaults to `fixed`
so existing code and tests are unchanged; the CLI defaults to `risk`. Trade-off found on real data: on
RELIANCE the 2% rule asks for 38-43 shares (50-65% of equity) and the 20% position cap cuts every order to
13-15 shares, so the real risk taken is 0.6-0.8%, not 2%. With the default cap, "risk" sizing is really
"20% of equity" and a fixed-vs-risk comparison mostly measures the cap. `--max-position` exposes the cap so the
two effects can be separated (demo section C: same 4 trades, but final equity 99,127 / 98,307 / 95,665 for
fixed, risk with 20% cap, risk with 60% cap: larger positions lose more because this strategy lost money,
which says nothing about which sizing rule is better).

**Likely interview questions:**
- Why is risk-based sizing better than a fixed percentage of equity? A fixed 10% in a calm stock and in a wild
  stock risks very different rupees if the stop is hit. Sizing from the stop distance equalises the loss per
  trade (about 2% of equity), so no single volatile trade dominates the results and position size shrinks when
  volatility rises.
- What is ATR and why Wilder smoothing? Average of the true range, where true range includes the gap from the
  previous close; Wilder smoothing is an exponential-style average with weight 1/period, which reacts gradually.
- Why can the stop be 2 x ATR and not a percentage? It adapts to the instrument's actual volatility, so normal
  noise is less likely to trigger it.
- How do you avoid look-ahead in an indicator? Compute it incrementally from past and current bars only and test
  that changing future bars does not change earlier values.
- What did you find when you tried it? The position cap, not the 2% rule, decided the size on every trade, so I
  made the cap an option and showed all three set-ups side by side.

**How it is tested:** `tests/test_indicators.py`: a 6-bar example worked by hand (true ranges 2, 3, 3, 4, 2;
ATR(3) = 8/3, 28/9, 74/27; the first 3 bars undefined), the default period (None for 14 bars, 2.0 on bar 15),
future bars cannot change earlier values. `tests/test_portfolio.py`: ATR 10 at close 100 gives 100 shares and
stop 80; ATR 7 gives 142 (rounded down); fixed sizing ignores ATR; no order for ATR None, 0 or a non-positive
stop. `tests/test_risk_manager.py`: a risk-sized order of 50 at close 1,000 (stop 960) is resized to 20 by the 20%
cap and keeps its stop. `tests/test_engine.py`: constant range 2 gives ATR exactly 2, so a signal on bar 21
proposes 500 shares with stop 96, which the cap cuts to 200 and fills next day; a signal on bar 6 trades
nothing. `tests/test_run_backtest.py`: default sizing is risk, options accepted and shown, bad values rejected.
(My plan said the stop in the capped example would be 920; the hand-checked test showed it is 960, since the stop
distance is 2 x ATR 20 = 40.)

## Chunk 16 — Stop-loss exits (`engine.py`, `sim_broker.py`, `portfolio.py`, CLI report)

**What I built:** Every risk-sized buy carries a planned stop (from Chunk 15). The planned stop travels
order -> fill -> position. On each bar, if the bar's low is at or below a position's stop, the engine exits it:
at the stop price, or at the bar's open if the bar gapped below the stop. The exit is a normal sell: it goes
through the risk manager, then `SimBroker.execute_stop`, with slippage and costs. A buy whose entry bar opens
at or below its planned stop is cancelled at fill time (no fill, no cost, logged). Every risk-sized buy logs its
planned and actual risk. The portfolio exposes `avg_cost` and `stop_price`; the report shows stop exits, and for an
open position its average cost, stop and unrealised P&L. `--no-stops` compares the same sizing without stops.

**Key concepts:** stop-loss, gap risk, slippage on a triggered stop, intrabar assumptions on daily bars,
ordering of events within a bar, planned vs actual risk, cancelling an order at execution time.

**Design decision and trade-off:**
- *Order of events decides conflicts.* Per bar: fills at the open, then the stop check, then mark to market, then
  the strategy. If a stop and an MA exit land on the same bar, the stop exits first and the later MA signal finds
  no position (stop wins). An MA exit queued yesterday fills at the open, before any intrabar stop, so it wins by
  being earlier. Both are tested.
- *Fill price = min(open, stop), then slippage.* Above the stop you get the stop; if the bar opened below it
  you get the open, because nobody was there to buy at the stop. A triggered stop is a market order, so the fill
  is slightly worse than the stop (95.952 for a 96 stop).
- *The stop is live on the entry bar* (pessimistic: if low <= stop, assume it was hit). The exception is a bar
  that opens at or below the planned stop: buying only to sell at the same price would pay costs twice for
  nothing, so the entry is cancelled.
- *The stop stays absolute.* It is fixed at signal close - 2 x ATR and not re-based on the fill. Trade-off: a
  gap-up entry has a wider real stop distance than planned.

**Planned vs actual risk (note):** the 2% is the plan, sized from the signal bar's close. The real risk is
(fill price - stop) x quantity / equity, known only at the fill, so the log records both. Three things make them
differ: (1) the position cap cuts the size, so the real risk is smaller (0.8% in the test scenario, 0.6-0.8% on
RELIANCE); (2) a gap-up entry makes the distance larger (entry at 104 against a stop of 96 risks 1.6% instead of
0.8%); (3) a gap-down through the stop makes the loss larger than planned (lost 10 a share against 4 planned). A
stop limits risk only if it can be executed at its price; at best it is a trigger, not a guarantee.

**Honest limits:** on daily bars we do not know the order of the open, low and high inside a day. The stop is
assumed to fill at the stop price (or the open) even on a day that crashes through it intraday. On 2024-06-04
(election-result day) RELIANCE opened at 1498 and traded down to 1359; the simulation fills the 1405.47 stop at
1404.76, but a real market order that day could have filled far lower. Only gaps at the open are modelled.

**What the real data showed (not evidence):** with the same sizing and 4 trades, stops ON ended at 97,350 (-2.65%)
with 3 stop exits, stops OFF at 98,307 (-1.69%). The 2024-05-29 buy is the example: with stops it was stopped out
on 2024-06-04 for -629; without stops the MA exit closed it on 2024-07-31 for +650: classic whipsaw. One year and four trades say nothing about
whether stops help; they show the mechanism works and the comparison is possible.

**Likely interview questions:**
- Is a stop-loss a guaranteed price? No. Once triggered it becomes a market order: gaps, thin liquidity and
  fast markets fill below the stop. The backtest models gaps at the open and slippage, and says what it does not model.
- Your stop was at 96 and you lost 2,000 on 200 shares, why? The bar opened at 90, below the stop; you cannot
  sell at 96 when the market starts at 90. That is gap risk, and why position size cannot rely on the stop alone.
- If a stop and a signal-based exit happen on the same bar, which wins and why? The stop, because it is checked
  first in the bar and by then the position is gone; it is a documented, tested ordering, not an accident.
- Why cancel an entry that opens below its stop instead of buying and stopping out? You would pay costs twice
  to end up exactly flat; not entering is the intended behaviour of "buy only if the stop is still below the price".
- What is the difference between planned and actual risk? See the note above.

**How it is tested:** `tests/test_engine.py` (end to end, constant-range bars so ATR = 2, 200 shares, stop 96):
stop hit exits at 96 for -800 and equity 99,200; gap-down exits at the open 90 for -2,000; stop never hit leaves
the position open; same-bar stop and MA exit gives exactly buy and one stop-sell and the MA signal makes no order;
an MA exit queued earlier fills at the open (99) and the stop never fires; stop exit pays slippage and commission
(95.952, 39.19); the stop exit was reviewed by the risk manager; changing bars after the stop bar changes
nothing up to it; entry cancelled when open is below the stop (and when equal): no fills, equity stays 100,000,
the log has the entry_cancelled line with open 95 and stop 96; the stop is live on the entry bar (buy at 97,
stopped out at 96 the same day); planned risk 2.0 and actual risk 0.8 (entry at 100) and 1.6 (gap-up entry at 104);
`use_stops=False` and fixed sizing have no stop exits. `tests/test_sim_broker.py`: cancellation, `execute_stop` costs,
refusal of raw orders and buys. `tests/test_portfolio.py`: stop stored and cleared, `avg_cost` with commission.
`tests/test_events.py` and `tests/test_run_backtest.py`: the new fields and the report. I also checked the tests by
breaking the code on purpose: ignoring the gap fails the gap test; removing the cancellation fails three tests;
disabling stops fails six.

## Chunk 17 — Daily loss limit (`risk/manager.py`, `engine.py`, CLI)

**What I built:** A daily loss limit in the risk manager (default 3%, `--daily-loss-limit`, 0 = off). At each
bar's close the engine compares equity with the previous close's equity (the day's starting equity). If the day
lost *more than* the limit, buy orders decided on that bar are rejected with a reason, a `daily_limit_hit` entry
is logged (day, start equity, equity, loss %, limit %), and the report shows how many days it triggered and how
many buys it blocked. Sells and stop exits are always allowed. It lifts by itself the next day.

**Key concepts:** circuit breaker vs emergency stop, risk limits as pre-trade checks, close-to-close daily P&L,
"more than X%" boundary, limits that reset by construction (state keyed by date) vs limits that latch.

**Daily loss limit vs kill switch (circuit breaker vs emergency stop):**
| | Daily loss limit | Kill switch |
|---|---|---|
| Trigger | day loses more than X% of its starting equity | equity 20% below its peak, or tripped by hand |
| Severity | a bad day, which is normal noise | something may be broken (strategy, data, bug) |
| Effect | blocks new buys decided that day | blocks all new buys |
| Reset | automatic, next day's first bar | manual only (`reset()`), a person decides |
| Why | stops chasing losses after a bad day, then business as usual | a person must find out what went wrong first |
Both always allow sells and stop exits (you must be able to reduce risk), and neither trips or clears the other
(tested). If both apply, the kill-switch reason is shown.

**Design decision and trade-off:** Daily bars show only the close, and an order decided at a close fills at the
next open, so "rest of that day" cannot literally exist. The limit is measured at the close and blocks the buys
decided on that bar, which would otherwise queue for the next open. The block is keyed on the order's date, so
there is no flag to clear: the next day's orders simply carry a later date. Trade-off: it cannot react to a loss
that happens and recovers inside one bar; with intraday data (v3) the same rule would act within the day. The
boundary is strict (exactly 3.00% is fine), and the first bar is measured against the starting cash.

**What the real data showed:** the worst day of the RELIANCE 2024 run was -1.41% (2024-06-04, election results),
so the default 3% limit never triggers; at 1% it triggers on that one day but no buy signal fell on it, so
nothing was blocked and the result is unchanged. A limit can be correct and still do nothing on a given dataset.

**Likely interview questions:**
- What is the difference between a daily loss limit and a kill switch? Circuit breaker vs emergency stop: scope,
  trigger, and above all who resets it (see the table).
- Why should the kill switch not reset itself? Automatic recovery could restart trading into the same failure;
  restarting should be a deliberate, logged human decision. A daily pause is routine, so it can reset itself.
- Why allow sells when a limit is hit? Blocking exits would trap you in the very position that is losing.
- How would you implement this live? Track intraday equity against the day's opening equity on each tick or
  bar, keep a per-day flag, and block order submission while it is set; reset at the session open.
- What is the limitation of testing this on daily bars? Only the close is observed, so it can only block the
  next order, not stop a loss in progress.

**How it is tested:** `tests/test_risk_manager.py`: a hit blocks buys that day with the exact reason ("down 4.00%
today, limit 3%"); exactly 3.00% is fine and 3.01% is a hit; sells are allowed the same day; the next day needs no
reset; a day is counted once; off switch and bad values; default is 3%; it does not trip the kill switch, the kill
switch answers first, and `reset()` leaves the day's limit alone. `tests/test_engine.py` (end to end, hand-checked):
200 shares bought at 100, a gap open to 80 stops out at 80, equity 100,000 -> 96,000 (4.00% down); the buy decided on
that day is rejected, the next day's buy is approved and fills at 80 (240 shares, 20% cap); the log has
`daily_limit_hit` with those exact numbers; with the limit off the same buy goes through a day earlier; a second
scenario where the previous close (105,000) differs from the starting cash proves the loss is measured from the
previous close (4.76%). `tests/test_run_backtest.py`: the report line, the option, and bad values. I also broke the code on
purpose four ways (wrong day-start equity, a limit that never lifts, no blocking, `<=` instead of `<`); the right
tests failed each time.

## Chunk 18 — Trade log CSV (`src/engine/trade_log.py`, CLI)

**What I built:** `build_trades(result, last_prices, initial_cash)` pairs every buy with its sell and returns
`Trade` rows; `write_trade_log` writes them as CSV. Every CLI run writes
`data/trades_<SYMBOL>_<start>_<end>.csv` (so runs do not overwrite each other; `--trade-log PATH` overrides). Columns:
entry and exit (date, price), stop, exit reason (stop / signal / open), holding bars, gross P&L, commissions, net P&L,
unrealised P&L (open trades), return %, planned and actual risk %, and the R-multiple. The README has the column guide.

**Key concepts:** trade-level analysis vs aggregate metrics, R-multiples, planned vs actual risk, reconciliation
(the log must agree with the books), separating realised from unrealised P&L, deterministic output.

**Design decision and trade-off:**
- *Built after the run from the fills, not inside the loop.* The event loop is untouched and the pairing is a pure,
  separately tested function. Trade-off: it relies on the engine's current behaviour (whole-position exits, no
  pyramiding), so unmatched fills raise an error instead of producing a plausible but wrong row.
- *One shared formula for actual risk* (`entry_risk_pct`) is used by the engine's log and the CSV, so the two cannot
  disagree (tested against the log).
- *Realised and unrealised are separate columns,* and an open trade has a blank net P&L, so the two are never summed by
  accident. Cancelled entries are not trades (they never filled) and are only counted in the report.
- *`holding_days` counts trading bars,* not calendar days (a same-bar stop-out is 0): the engine only knows bars, and
  calendar days would be inflated by weekends and holidays.
- *R-multiple* normalises every trade by what its stop was meant to risk, so trades of different sizes and prices are
  comparable.
- *Rounding only when writing* (2 decimals, no "-0.00"); the file is byte-identical for the same run.

**What the real data showed:** the four RELIANCE trades are -0.67R (strategy exit) and -1.16R, -1.11R, -1.14R (stops).
A stop exit is always a little worse than -1R: slippage and costs make the loss bigger than the plan even when the
stop fills at its price. Their actual risk was 0.55-0.79% of equity, not the planned 2%, because the position cap cut
the size. Total net P&L -2,649.54 equals the report's closed-trade sum.

**Likely interview questions:**
- Why keep a trade log when you have metrics? Aggregates hide how results arise: one gap loss or a few outliers can
  dominate. A trade log lets you see the distribution, check exits and costs, and audit any single trade.
- What is an R-multiple? Profit or loss divided by the initial risk of the trade (entry minus stop, times size). It makes
  trades comparable; an edge shows as positive average R, and a -2.5R trade shows a stop that did not protect.
- How do you know the log is right? It is reconciled against the portfolio: the sum of net P&L over closed trades equals
  the portfolio's closed-trade P&L in every scenario (stops, gaps, costs, fixed and risk sizing), as a permanent test.
- Why can a stop-loss exit be worse than -1R? Slippage and commissions on the exit, and gap-downs through the stop.

**How it is tested:** `tests/test_trade_log.py`, using the stop-loss scenarios (200 shares bought at 100, stop 96):
normal stop (exit 96, gross -800, -1.00R, planned 2.0 / actual 0.8, holding 1 bar); gap down (exit 90, -2,000, -2.50R);
strategy exit (exit 99, -200, -0.25R); a stop on the entry bar (0 bars, actual risk 0.2); default costs (commissions
40.01 + 39.19, net -898.80 equal to the portfolio's number); an open position (+2,000 unrealised, blank exit and net);
fixed sizing (blank stop, risk and R columns). The permanent invariant test checks, for six scenarios including
multi-trade ZIGZAG runs with costs, that each row's net P&L and their sum equal `portfolio.closed_trades` and that there
is one open row per open position. Unmatched or partial fills raise. File format: exact header, `\n` endings, blanks not
"None", no "-0.00", folders created, header-only for no trades, identical bytes for the same run. CLI tests: default
file name with symbol and dates, `--trade-log` override, row count in the report, and safe names for symbols like ^NSEI.
Mutation checks (ignoring the exit commission, holding days off by one, labelling every exit "signal", a wrong R
denominator) were each caught.

## Chunk 19a — Multi-symbol engine core (`data/multi_feed.py`, `engine.py`, `portfolio.py`)

**What I built:** `MultiFeed` merges several symbols' bars by date. `run_portfolio` runs them on one shared cash
balance with a two-phase loop per date; `run_backtest` is now a thin single-symbol wrapper over it. The portfolio can
now mark several symbols and record ONE equity point per date (`mark` + `close_day`), and reserve cash for approved
buys that have not filled (`reserve`, `release`, `available_cash`). The risk manager's cash check uses available cash.

**Key concepts:** event ordering across instruments, look-ahead across symbols, shared-resource contention (double
spending cash), stale prices and missing data, per-instrument state vs portfolio state, deterministic ordering.

**Design decision and trade-off:**
- *Two phases per date.* Phase 1 processes what happened (fills, stops) in every symbol, then marks all prices, records
  one equity point and checks the portfolio-wide limits; phase 2 lets each strategy act. Reason: a loss in one symbol
  must be able to block a buy in another on the same date, and the equity point has to include every symbol. The
  alternative (finish one symbol's whole bar before the next) would measure the daily loss and equity half-way through
  a date.
- *No look-ahead across symbols by construction:* the feed releases a date only when asked and nothing from a later date
  exists in any public attribute (surface locked by a test). A spy test shows strategies see (date, symbol) in sorted order.
- *Shared cash needs reservations.* An order approved on date d fills at d+1's open, so two approvals on one date both saw
  the full balance. I predicted this would crash the run and then proved it: with the reservation removed the test fails
  with `ValueError: buy costs 9800.00 but cash is 200.00`. Approved buys now reserve `qty x close x (1 + buffer)` and
  release it when they fill or are cancelled (a cancelled entry is tested to release it).
- *Priority is alphabetical* when several symbols want the same cash on one date: deterministic but arbitrary (ranking by
  signal strength would be the upgrade).
- *Missing bar:* the symbol is simply absent that date. A held position keeps its last close as its mark (stale, logged
  as `missing_bar`), its stop cannot be checked, and its queued orders wait for its next bar.
- *Strategies and ATRs are per symbol* (a factory called once per symbol), because they keep memory.
- *Backward compatibility is the safety net:* all 198 earlier tests passed untouched, the real RELIANCE run still gives
  97,350.46 with 4 trades and 3 stop exits, and its trade-log CSV is byte-identical to the one written before the rewrite.

**Likely interview questions:**
- How do you merge several instruments' data without look-ahead? Process by timestamp: release all of date d's bars, act on
  them, then move on; never expose a later date to any symbol's strategy.
- What goes wrong when several orders share one cash balance? Check-then-act: approvals made before any fill each see the
  full balance, so later fills overspend. Fix by reserving cash at approval time and releasing it on fill or cancel.
- What do you do when a symbol has no bar on a date? Do not invent one: skip the symbol, keep its last mark and flag it as
  stale, do not evaluate its stop, let its orders wait. Inventing prices would hide a data problem.
- Why record equity once per date? Equity is a portfolio property at a point in time; one point per bar would mix prices
  from different symbols at different stages of the date and break returns, drawdown and the daily limit.

**How it is tested:** `tests/test_multi_feed.py`: merged order, absent symbol, no bar from a later date earlier, empty input,
bad symbol named, public surface locked. `tests/test_multi_symbol.py`: a two-symbol story worked by hand (A buys 100 at 102,
B buys 192 at 53, A sells at 108, B at 57; P&L 600 and 768; final cash 101,368; equity 100,000 / 100,300 / 101,184 /
101,176 / 101,368); one equity point per date; the single-symbol wrapper equals the portfolio loop; the shared-cash case
(A takes 98 shares, B is refused); a cancelled entry releases its reservation; a missing bar (sell waits for the next bar, stale
mark, `missing_bar` logged); changing either symbol's future bars changes nothing earlier in either symbol; per-symbol
strategy memory (A's signals are the same alone or with B). Unit tests for `mark`/`close_day`, reservations, the risk
manager using available cash, and the broker's read-only queue. Mutation checks (no reservation, reservations never
released, unsorted dates, one strategy shared by all symbols) were each caught.

## Chunk 19b — Portfolio-level risk caps and fair allocation (`risk/manager.py`, `ranking.py`, `engine.py`)

**What I built:** Two portfolio-wide limits in the risk manager: `max_open_positions` (default 3; approved but unfilled
buys count) and `max_total_invested` (default 60% of equity; counts current position values plus cash reserved for
pending buys). A buy is rejected or resized with reasons such as `rejected: max open positions 3/3 (1 held, 2 pending)`
and `resized 200 -> 96 (portfolio invested cap 15%)`. A new `ranking.py` ranks a date's buys by `(ATR / close, symbol)`:
calmest first, alphabetical on ties, unknown ATR last; the engine reviews exits first and then the ranked buys, and logs a
`buy_ranking` entry. The rule is a single function passed as `buy_priority`.

**Key concepts:** position-level vs portfolio-level risk, concentration risk, capital allocation under constraints,
deterministic tie-breaking, why the order of a queue decides who gets a scarce resource.

**Position-level vs portfolio-level risk:** the per-symbol cap (20%) says no single stock may be too big. It cannot see
that five reasonable positions together are 100% of the account, or that they all fall together. Portfolio-level limits
(number of positions, total invested) bound the sum. The total-invested cap also uses CURRENT values: the per-symbol cap
is only checked when buying, so a winner that has grown to 35% of equity is invisible to it, but not to the portfolio cap
(tested: a position bought at 20% that grew to 35% leaves room for 110 shares instead of 200).

**Why ranking rules matter:** when capital, slots or cash are limited, the order in which requests are reviewed IS the
allocation rule. Alphabetical order silently gives priority to tickers starting with A; the 4-symbol test shows the
consequence: alphabetical buys A, B, C and shuts out D, the calmest stock (1% daily range) while C (4%) gets in. Ranking by
volatility is a defensible, explainable choice (the calmer stock gives more shares for the same risk and is less likely to
hit its stop), but it is only one choice: it is a single swappable function, and a test swaps it.

**Design decision and trade-off:**
- *Pending buys count towards the position cap and the invested cap.* Otherwise several buys approved on one date could all
  squeeze in before any of them fills (the same check-then-act problem as the shared cash in 19a). Reserved cash includes
  the 2% price buffer, so pending buys count slightly more than their plain value.
- *Exits are reviewed before buys* (they only reduce risk), each group in a deterministic order. Sells and stop exits are
  never blocked by either cap (tested).
- *At the defaults the two portfolio caps overlap:* 3 positions x 20% per-symbol cap = 60%. The invested cap earns its keep
  when positions drift or sizes differ.
- *Phase 2 is split* into "every strategy proposes an order" and "review in ranked order". For one symbol the log sequence
  and results are unchanged (RELIANCE still ends at 97,350.46 with a byte-identical trade log).
- *The library defaults are on* (3 positions, 60%). Three existing tests used a 100% position cap to test CASH limits and
  now also pass `max_total_invested=None` (the new cap would otherwise bind first); their intent is unchanged.
- *Ranking uses only information at the signal bar (ATR up to and including it), so there is no look-ahead.* Trade-off: ATR
  / close is a crude measure; an alternative would rank by signal strength or expected return per unit of risk.

**Likely interview questions:**
- Why do you need portfolio-level limits when each position is already capped? Per-position limits ignore how positions add
  up and move together; the portfolio limits bound total exposure and concentration.
- What is concentration risk? Too much of the portfolio depending on one stock, sector or factor; diversification only helps
  if the positions are not all the same bet. (Here the 60% cap and the position count limit it; correlation is not modelled.)
- Why does the order of processing matter with a shared resource? Whoever is served first takes the cash, the slots and the
  exposure room; an arbitrary order (alphabetical, arrival) creates hidden bias, so make the rule explicit and testable.
- How do you know the ranking is not look-ahead? It uses the ATR and close at the signal bar only, and the feed never shows
  a later date.
- Why count pending orders against the caps? Because they will fill at the next open; counting only filled positions lets
  approvals made in the same review pass exceed the limits.

**How it is tested:** `tests/test_ranking.py`: volatility is ATR / close; D 1%, B 2%, A 4%, C 4% sorts D, B, A, C with the
tie broken alphabetically; unknown ATR ranks last; two unknowns fall back to alphabetical; a swapped key works.
`tests/test_risk_manager.py`: a 4th symbol is rejected at 3/3 with the exact reason; 1 held + 2 pending is rejected and
1 held + 1 pending is allowed; the caps can be turned off and bad values are rejected; sells are always allowed at the cap
and over the invested cap; the invested cap resizes by hand (400 held at 50, cap 30% -> 250 shares; with 4,000 reserved ->
150; with 10,000 reserved -> rejected) and sees grown positions. `tests/test_multi_symbol.py` (end to end): with 4 symbols
signalling and 3 slots, D, B and A are bought (50, 100, 100 shares) and C is rejected `3/3 (0 held, 3 pending)`, with the
`buy_ranking` log entry; with A and B held and C and D signalling later, D takes the last slot and C is rejected
`3/3 (2 held, 1 pending)`; a 15% invested cap resizes B from 200 to 96 shares (room 15,000 - 10,200 = 4,800); unknown ATR for
everyone falls back to alphabetical; swapping the rule changes who gets slots; a 20% fall in A (equity -4%) blocks B's buy on
the same date (portfolio-wide daily limit). Mutation checks (pending buys ignored, reserved cash ignored in the invested cap,
alphabetical instead of ranked, most volatile first, sells blocked by the cap) were each caught.

## Chunk 19c — Multi-symbol CLI and report (`runner.py`, `summary.py`, `scripts/run_backtest.py`)

**What I built:** `run_backtest.py` takes several symbols. A new `engine.runner.run_config(RunConfig)` does everything between
"inputs" and "results" (ingest each symbol, load, quality checks per symbol, engine run, trade list) and returns a `RunOutput`;
failures are `RunError` with a one-line message. A new `engine.summary.summarize` produces per-symbol rows (closed trades, win
rate, net P&L, commissions, stop exits, exposure, the symbol's own buy-and-hold, open shares, unrealised P&L) and portfolio totals.
The CLI only parses, calls and prints. New options: `--max-positions` and `--max-invested`. One trade log covers all symbols.

**Key concepts:** separating orchestration from presentation, a single entry point reused by every front end, reconciliation
(per-part numbers must add up to the whole), exposure per instrument, benchmark choice (equal-weight buy and hold).

**Design decision and trade-off:**
- *The runner is the one place experiments are run.* The CLI and (next) the web API call the same function, so they cannot disagree;
  neither contains trading logic. Cost: a refactor of a working CLI, protected by its 28 existing tests plus the real-data check
  (RELIANCE alone still gives 97,350.46, the trade log is byte-identical and the report text is identical).
- *Summary numbers are derived from the trade list and must reconcile:* per-symbol net P&L sums to the portfolio's closed-trade P&L,
  and final equity = start + closed net P&L + unrealised P&L of what is still open (tested with costs and an open position, and
  on the real 4-stock run: -5,000.46 closed + -298.08 open = -5,298.54 = 94,701.46 - 100,000).
- *Per-symbol exposure* = dates on which the symbol was held at the close / all portfolio dates: entry date through the day before the
  exit (an open trade also counts the last date). An independent rebuild from entry and exit dates reproduces the portfolio exposure.
- *Trade-log name:* single symbol unchanged; several symbols `trades_portfolio_<SYM+SYM>_<start>_<end>.csv` (over 4 symbols: first three
  plus `+Nmore`), so different symbol sets never overwrite each other.
- *Bad data or no data in any symbol stops the run and names the symbol* (consistent with the earlier strictness).

**Real 4-stock run (RELIANCE, TCS, HDFCBANK, INFY; 2024-01-01 to 2025-01-01; MA 10/30, risk sizing 2% with ATR stops, defaults):**
| | |
|---|---|
| Final equity | 94,701.46 (return -5.30%), max drawdown 6.51%, Sharpe -1.08 |
| Closed trades | 13, win rate 23%, 7 stop exits; INFY still open (10 shares, unrealised -298.08) |
| Exposure | 70% of dates with any position; on average 20.3% of equity invested |
| Equal-weight buy and hold | +6.72% (RELIANCE -6.15%, TCS +7.44%, HDFCBANK +4.40%, INFY +21.18%) |
| Net P&L by symbol | HDFCBANK -2,795.55 (4 trades), INFY -1,708.56 (2), RELIANCE -2,522.04 (4), TCS +2,025.70 (3) |
| Risk events | daily loss limit 0 days, position cap blocked 0, invested cap limited 1 buy, kill switch not triggered |
Reading it honestly: a trend-following MA crossover with tight ATR stops lost money in a year where buy and hold gained, and INFY's
+21% was missed because both trades were stopped out. That is one year and 13 trades: it shows the machinery works, not that the
strategy is bad or good. RELIANCE alone lost 2,649.54 when run by itself and 2,522.04 inside the portfolio: position sizes depend on
the shared equity, so a symbol's result is not independent of the others.

**Likely interview questions:**
- How do you keep the CLI, API and any UI consistent? One orchestration function that all of them call; they only parse inputs and
  display outputs.
- How do you check a multi-instrument report is right? Reconcile: the parts must sum to the whole (trades, P&L, equity identity),
  and an independent recomputation (exposure from entry/exit dates) must match.
- Is equal-weight buy and hold a fair benchmark? It is context, not a like-for-like comparison: it is 100% invested and rebalancing-free,
  while the strategy is invested 20% of the time on average.

**How it is tested:** `tests/test_runner.py`: bars, warnings and trades per symbol; duplicates run once; one symbol through the runner equals
the engine directly; errors name the problem (no data for NOPE.NS, no database, no symbols, invalid settings, bad data names Y.NS);
the download step reports rows per symbol and wraps failures. `tests/test_summary.py`: the two-symbol story by hand (A +600, B +768,
exposure 40% each, buy and hold 8% and 14%, equal-weight 11%, portfolio exposure 60%); per-symbol sums equal the portfolio; the
equity identity holds with costs and an open position; exposure rebuilt independently matches; the CSV net P&L sum equals the
portfolio's closed trades across symbols. `tests/test_run_backtest.py`: a two-symbol CLI run (rows, totals, risk events), the CSV and
the report reconcile with the runner, default portfolio file name, per-symbol warnings (`warning [X.NS]:`), a symbol without data is
named, `--max-positions` really limits, and the new options are validated. Mutation checks (exposure missing the open trade's last
date, the runner ignoring the position cap, the trade list built from one symbol's price) were each caught.

## Chunk 24a — HTTP API over the engine (`src/api`, `engine/data/catalog.py`)

**What I built:** A FastAPI app with four endpoints: `POST /api/backtest` (all settings in; metrics, per-symbol table, risk events, trades,
equity curve and data-quality warnings out), `GET /api/symbols`, `GET /api/data-quality/{symbol}` and `POST /api/ingest`. Pydantic models
validate requests and shape responses; bad input is a 400 with one readable sentence, an unknown symbol is 404 and a failed download is 502.
`create_app(db_path)` makes the database injectable; CORS allows only the local Vite dev server.

**Key concepts:** thin API layer, request validation at the trust boundary, response models, dependency injection of the database path,
units in field names (`_pct`), idempotent reads vs explicit side effects (downloading).

**Design decision and trade-off:**
- *No trading logic in the API.* It converts JSON to a `RunConfig`, calls `run_config` and `summarize`, and converts the results back. A test
  parses the package and fails if it ever imports the portfolio, risk, strategy, execution, indicator, ranking, engine-loop, metrics or event
  modules. Even listing the stored symbols went into an engine function (`list_symbols`), so the API never writes SQL.
- *Same numbers as the CLI by construction, and proven:* the API result is compared with the CLI's printed final equity, per-symbol net P&L and
  trades, and every cell of every trade against the CSV the CLI wrote; a second comparison uses a binding position cap so a wrongly wired
  setting would show up (the default caps do not bind on the test data).
- *A backtest uses stored data by default (`offline=true`)* so an API call never silently hits the network; downloading is an explicit
  `POST /api/ingest`. The CLI's default is the opposite (it downloads), a deliberate difference for a service.
- *Percent inputs end in `_pct` and 0 means "off"* for the limits, so the panel's number boxes map straight to the fields.
- *The equity curve is passed through as the engine produced it:* computing drawdown or markers in the API would be calculation, so those come
  from an engine function in the chart-data chunk.
- *400 for validation errors instead of FastAPI's default 422:* one error shape for every bad input (pydantic errors and engine `RunError`s).
  Trade-off: 422 is the framework convention; 400 is what the panel and the brief asked for.

**Likely interview questions:**
- Why keep business logic out of the API layer? It can then be tested without HTTP, reused by other front ends (CLI, UI) and cannot drift;
  the API is just translation and validation.
- How do you prove the API and the CLI agree? Same inputs through both, compare the printed headline numbers and every trade row.
- Why validate in the API when the engine validates too? The API is a trust boundary: reject malformed input early with a clear message,
  keep the engine's own checks as the last line of defence.
- Why is the download an explicit endpoint? A read-style request should not trigger slow network side effects; keeping them separate makes
  behaviour predictable and testable.

**How it is tested:** `tests/test_api.py` (29 tests, FastAPI `TestClient`): the response has every field the panel needs; API equals CLI
(headline equity, per-symbol trades and P&L, all CSV cells; and with a binding `--max-positions 1`); 15 bad inputs are 400 with a message
(empty or malformed symbols, negative cash, unknown sizing, short >= long, start >= end, a bad date, percentages out of range, a negative cap,
no stored data), missing fields and broken JSON too, a missing database; defaults equal the CLI defaults; no download happens unless asked;
identical requests give identical JSON; 0 turns limits off; `/api/symbols`, `/api/data-quality` (warnings, errors after inserting a bad row,
404 for unknown) and `/api/ingest` (rows, 502 on failure, 400 on bad body); CORS only for the dev origin; the no-trading-logic import check.
`tests/test_catalog.py` for `list_symbols`. Mutation checks (API ignores the position cap, percent not converted, sizing ignored, a trading
module imported) were each caught. I also started the real server with uvicorn and called it: symbols, a RELIANCE backtest (97,350.46) and `/docs`.

## Chunk 24b — React panel v1 (`frontend/`, plus `risk_per_trade` in the engine, API and CLI)

**What I built:** A browser panel (Vite + React + TypeScript + Tailwind, ivory and deep-green, Inter and Newsreader, rounded cards): a
sidebar form with every setting (symbols with stored-symbol chips, dates, MA windows, sizing, risk %, stops, caps, daily loss limit,
kill switch, slippage placeholder), a Run button with loading and error states, a "download data" button, and results: metric cards,
an equity chart (Recharts), a per-symbol table, risk events, data-quality warnings and a trades table with CSV download. One typed API
client file (`src/lib/api.ts`) talks to the backend; the dev server proxies `/api`. Backend: the form's "risk %" needed
`risk_per_trade` to exist, so it is now a parameter of the engine, `RunConfig`, the API (`risk_per_trade_pct`) and the CLI (`--risk-pct`).

**Key concepts:** separating a display layer from the engine, a single typed API client, dependency injection for testability
(`createApi(fetch, baseUrl)`), rendering components to strings for tests, drift guards between two languages, honest loading and error states.

**Design decision and trade-off:**
- *The frontend does no calculation.* It receives numbers and formats them (rupees with Indian grouping, percentages, dates in UTC so the
  viewer's time zone cannot shift a day, "-0.00" never shown). The CSV it builds uses the same columns and 2-decimal rule as the engine's
  own file. Trade-off: some duplication of the formatting rule, guarded by tests.
- *Two drift guards across the language boundary:* a Vitest test reads `src/engine/trade_log.py` and fails if the CSV columns differ, and
  another reads `src/api/models.py` and fails if a form default differs from the API default.
- *Errors the user can act on:* the API's own sentence is shown for 400 / 404 / 502, and an unreachable API says how to start it.
- *Only the approved packages* (vite, react, react-dom, typescript, tailwindcss, recharts, vitest). Two consequences I chose rather than
  asking for more packages: Tailwind 3 (its own CLI builds the CSS, so no PostCSS or plugin packages) and JSX compiled by Vite itself (no React
  plugin, so no component-state hot reload). Also no `@types/react`, so `tsc` checks the typed library and the tests, not the components;
  the components are covered by the build and by rendering them to HTML in tests. Adding `@types/react`, `@types/react-dom`,
  `@types/node` and `@vitejs/plugin-react` would give full type-checking and hot reload: say the word.
- *The slippage control is visibly disabled* until the slippage chunk, instead of a control that does nothing.
- *What the real data showed about "risk %":* on RELIANCE with the default 20% position cap, 2% and 1% risk give the same 13-share first buy and
  the same result (97,350.46); only 0.5% gets under the cap (10 shares). With the cap lifted to 100% the setting really decides:
  41, 20 and 10 shares and final equity 92,698.87, 96,157.85 and 98,053.45 (a losing strategy loses more the more it risks, which says nothing
  about whether more or less risk is better). It is the cap finding of Chunk 15, now visible in the UI.

**Likely interview questions:**
- Why keep calculations out of the frontend? One source of truth: the numbers on screen are exactly the ones the CLI, the tests and the trade
  log produce; a UI that recomputes can silently disagree.
- How do you test UI code without a browser? Keep logic in pure modules (API client with an injected fetch, formatters) and render components
  to HTML strings for smoke and content checks; reserve browser tests for interaction.
- How do you stop a frontend and backend drifting apart? Shared contracts checked by tests that read both sides, typed response models, and
  one API client file.
- Why a dev-server proxy? The browser sees one origin, so there is no CORS to configure in development (the API still allows the dev origin).

**How it is tested:** Vitest, 33 tests. `api.test.ts`: URLs, methods, JSON bodies, base URL, the symbol URL encoding, errors from 400/404/502 carry the
API's sentence, a non-JSON error body falls back to the status text, a network failure explains how to start the API. `format.test.ts`: rupee
grouping, no negative zero, percentages with and without a sign, UTC dates, the CSV (same columns as the Python source, closed row with blanks, open
row, header-only, quoting, trailing newline), symbol parsing, defaults equal to the API's. `render.test.tsx`: the headline numbers as formatted text,
every section present, per-symbol rows and the open position, "n/a" exposure, CSV button and unrealised text for open trades, risk events in words, a
tripped kill switch highlighted, warnings grouped by symbol, a control for every setting, chosen-symbol chips, a disabled and busy Run button, and the
idle app. Backend: `risk_per_trade` by hand (2% gives 500 shares cut to 200 by the cap, 0.5% gives 125), API and CLI parity at 1% risk, validation. My
first run of the risk test found a real bug (the single-symbol wrapper did not pass the new parameter on); I fixed it. Smoke test: the real backend and the
Vite dev server together, the API through the proxy returns 94,701.46 for the four stocks, and a bad request shows the readable 400 message. I could not
look at the page in a browser (the browser extension was not connected), so the visual styling is unverified.

## Chunk 20 — Chart data from the engine, drawn in the panel (`engine/chart_data.py`, `api`, `frontend`)

**What I built:** `engine.chart_data.build_chart_data(run_output)` returns everything the charts need: the equity curve (one point per date), the
drawdown series, and per symbol the price bars and the trade markers (date, price, side, quantity, reason = entry / stop / signal). The API returns it
under `chart`. In the panel each symbol gets a candlestick chart with arrow markers and a hover legend (lightweight-charts), followed by the equity curve and
a drawdown chart (Recharts). There is no plotting in the engine; the Plotly and HTML export from the old plan is dropped as agreed.

**Key concepts:** separating data from drawing, drawdown as a time series (not just a maximum), trade markers as an audit trail on the price, reconciling a
series with a headline metric, pure mapper functions for UI code that cannot run without a browser.

**Design decision and trade-off:**
- *The drawdown series uses the same rule as the metric* (running peak, starting cash as the first peak) and a test proves `max(series) == max_drawdown`, in
  the engine and again through the API; on the real four stocks both are 6.51%. A second number computed by a second formula would eventually disagree.
- *Marker price is the actual fill price* (slippage included), and the reason distinguishes a stop-loss exit from the strategy's own exit, so the chart
  shows why a trade ended, not only that it did.
- *The API adds a `chart` field and keeps `equity_curve`* so nothing built earlier breaks (a small duplication of the equity points, 133 KB for four
  symbols and a year).
- *Mapping code is separate from drawing code:* `lib/chart.ts` turns rows into candles, marker specs and legend text and is fully unit-tested; the
  component just hands them to the library inside an effect. Trade-off: the canvas drawing itself is not tested (it needs a browser, and the browser
  extension was not connected), so the visual result is unverified here.
- *Shared x-axis:* the earlier plan had one figure with a shared axis; with two libraries the charts are separate cards over the same date range, which is
  simpler but does not sync the crosshair between them.
- *The missing-bar case:* a symbol with no bar on a date simply has fewer price bars; the portfolio equity still has a point for every date (tested).

**Likely interview questions:**
- Why is the drawdown a series and not just one number? It shows when and how long the strategy was under water, which a single maximum hides.
- How do you make sure a chart agrees with the reported statistics? Compute both from the same data with the same rule and test that the series
  reproduces the metric.
- Why keep plotting out of the engine? The engine stays testable and headless; any front end (web, notebook, report) can draw the same data.
- What would you add to the markers? Stop price and planned risk on entries, so the stop level can be drawn as a line.

**How it is tested:** `tests/test_chart_data.py` (11): equity equals the engine's curve (100,000 / 100,300 / 101,184 / 101,176 / 101,368), drawdown by hand (only
date 4 is below its peak: 8 / 101,184), the largest drawdown equals the metric, a hand-built curve that starts below the starting cash gives 10%
on the first date (this replaced a test that could not catch the rule: the first date of a real run always equals the starting cash), a real loss
(99,200 after a stop gives 0.8%), markers per symbol by hand (A buys 100 at 102 and sells at 108, B buys 192 at 53 and sells at 57), a stop exit is
labelled stop, price bars in order, a missing bar, no trades, determinism. `tests/test_api.py`: the response chart equals the engine function and is
consistent with the trades, metrics and equity curve. Vitest (43 in total): mappers (candles, arrow position and colour, marker text, same-date lookup) and
the legend text, plus the new sections in the rendered results. Mutation checks: drawdown ignoring the starting cash, every exit labelled signal, marker
price changed, buys drawn above the bar, a stop coloured like an exit, the results view without the drawdown chart: each was caught.

## Chunk 21 — Out-of-sample check (`engine/out_of_sample.py`, `scripts/out_of_sample.py`, `/api/out-of-sample`, panel tab)

**What I built:** `run_out_of_sample` runs a grid of moving-average windows (short 5/10/20 x long 30/50/100) on a training period only, ranks the pairs by
`(-Sharpe, -total return, short, long)`, takes the best, and runs that pair on a later test period. It reports the grid, the chosen pair in-sample and
out-of-sample side by side, the median Sharpe of the grid, and overfitting warnings (Sharpe drop above 1.0, profit turned into loss, no trades out-of-sample).
The same function backs a CLI (`scripts/out_of_sample.py`), an API endpoint and a panel tab with the ranked grid, two result cards and a warning or
"no warning" banner. The API request models now share one base class of run settings, so the out-of-sample endpoint duplicates no field.

**Key concepts:** overfitting, in-sample vs out-of-sample, selection bias ("the winner of many tries is partly luck"), data leakage, deterministic selection
rules, the sample-size problem (one trade is not evidence).

**Why the best backtest is usually too optimistic:** with nine candidate pairs, even if none had any edge, the best of nine looks good by chance; and the
chosen pair was selected BECAUSE it fit that period (including its noise). The median of the grid is the honest "typical" value; the gap between best and
median, and then to the out-of-sample number, shows how much of the result was selection.

**Design decision and trade-off:**
- *Leakage is prevented by construction and by tests.* Training runs receive `end = training end` (exclusive), so the engine cannot read later rows; the test
  window must start on or after the training end (overlap is an error). Tests: (1) record every date range the engine is given and assert the nine training
  runs end at the training end and only the last run touches the test window; (2) a scramble test replaces the whole test year with a different path and
  asserts the chosen pair, every in-sample number and the in-sample equity curve are identical while the out-of-sample result changes; (3) a guard inside the
  scramble test asserts that a leaky selection WOULD have picked a different pair on that data, so the test cannot pass vacuously.
- *I found my own scramble was too weak.* Mutating the code to rank pairs by the test-period Sharpe slipped past the first scramble test, because on that
  scrambled path the test data happened to prefer the same pair as the training data. I measured which test paths prefer a different pair, switched to one
  (a fast oscillation) and added the guard; the mutation is now caught by three tests.
- *Deterministic ranking:* ties in Sharpe are broken by return, then by smaller windows, so two runs can never disagree (tested by hand on four rows).
- *Cold start:* every run starts with no history, so long windows spend their first bars warming up in both periods alike. Stated, not hidden; using earlier
  bars purely as warm-up would be a fairer test and is a possible upgrade.
- *Warning thresholds are constants with a plain-language reason,* not magic: a Sharpe drop above 1.0 (exactly 1.0 does not warn, tested), a sign flip of the
  return, and no trades out-of-sample (it cannot confirm anything).
- *Downloads happen once for the whole span,* then every run reads stored data.

**What the real data showed (RELIANCE, choose on 2023, test on 2024):** the 2023 winner was 5/50 with Sharpe 1.76, +4.19%, from ONE closed trade, against a
grid median of 1.43. In 2024 the same pair made -2.12% with Sharpe -1.13 over 4 trades: a Sharpe drop of 2.88 and a profit turned into a loss, so both warnings
fired. The four-stock portfolio (RELIANCE, TCS, HDFCBANK, INFY) chose 10/30 (the default pair): 2023 +5.62%, Sharpe 1.01 over 10 closed trades, median 0.81;
2024 -5.30%, Sharpe -1.08 (the same 94,701.46 as the plain four-stock run, as it must be); drop 2.09, both warnings fired. Neither stock selection nor
parameter selection survived into the next year, which is exactly what the check is for. It is one test year, so it is not proof that the strategy has no
edge, only a reason not to believe the in-sample numbers.

**Likely interview questions:**
- What is overfitting and how do you detect it? A model that fits the noise of its training data; detect it by testing on data the choice never saw and
  comparing: a large drop from in-sample to out-of-sample is the symptom.
- How do you make sure there is no look-ahead in your validation? The selection function is only given training data; test data is read only after the pair
  is fixed; a scramble test proves the test data cannot influence the choice, and a guard proves the scramble could have revealed a leak.
- Why is the best of many backtests optimistic? Selection bias: you pick the maximum of noisy estimates, so it is biased upwards; report the median too.
- Why compare to the median? It is the performance you would expect from picking a pair without looking at results.
- What are the limits of one in-sample/out-of-sample split? One test period is one sample; a walk-forward scheme with several splits is more convincing.

**How it is tested:** `tests/test_out_of_sample.py` (12): ranking and tie-breaks by hand ((10,50) beats (20,50) on a full tie because its short window is smaller;
a no-trade pair can win when everything else loses), warning thresholds (drop 1.1 warns, exactly 1.0 does not, profit to loss, no trades), the grid has all nine
pairs ranked and is deterministic, the in-sample numbers are the best row's own, the pair tested is the pair chosen, the date ranges the engine was given, the
scramble test with its guard, invalid pairs skipped and an empty grid is an error, overlapping and backwards windows rejected, a window with no data, and the
download happening once per symbol for the whole span (and failures wrapped). `tests/test_out_of_sample_cli.py` (5): the report sections, the printed numbers
equal the engine's, the warning appears exactly when the engine found one, custom grids and windows, and one-line errors. `tests/test_api.py` (+16): the
response equals the engine, the API and the CLI print the same numbers, defaults, and 12 kinds of bad input are a 400 with a message. Vitest (+14): the client
method and its error message, grid-text parsing, settings without dates and windows, defaults equal to the API's (a test reads the Python file), the view in
both verdict states (warning with each reason, no warning), the chosen badge on the right row, the form, and the tabs. Mutation checks: training runs allowed to
read the test period (2 tests), ranking by the test Sharpe (3 tests), a missing return tie-break, a warning at exactly 1.0, the test run using the wrong pair,
an inverted warning banner, a wrong highlighted row (not caught at first, so the test was tightened), settings leaking dates: all caught.

## Chunk 22 — Volatility-based slippage (`sim_broker.py`, `engine.py`, `runner.py`, CLI, API, panel)

**What I built:** A second slippage model next to the flat one. `flat`: 0.05% of the price on every fill (unchanged, and still the default). `vol`:
`max(0.05%, k x ATR/close)` with k configurable (default 0.05). It applies to every fill, stop exits included. Each fill now records what slippage cost in rupees
and the result carries the total (`slippage_paid`). CLI: `--slippage flat|vol` and `--slippage-k`; API: `slippage` and `slippage_k` on every run request (so also on
the out-of-sample check) and `slippage_paid` in the response; panel: the slippage control (previously a disabled placeholder) works, shows `k` for the volatility model,
and a "Slippage paid" card appears in the results.

**Key concepts:** slippage as a function of volatility (a rough stand-in for market impact and gap risk), a cost floor, ATR/close as a normalised volatility measure,
look-ahead in cost models, separating "price including the cost" from "the cost itself".

**Design decision and trade-off:**
- *The default stays flat.* Making `vol` the default would silently change every headline number from earlier chunks. The new model is one flag away; flipping the default
  later is a one-word change. (Chunk 22's brief said "keep the flat model as an option"; I read "keep" as "not removed" and left the existing default alone.)
- *The floor.* `max(0.05%, k x vol)` means a quiet stock never gets cheaper than under the flat model, so the new model is the old one plus an extra cost on volatile days. With
  k = 0.05 the floor wins below 1% a day, and at 2% and 4% a day slippage is 0.10% and 0.20%.
- *No look-ahead.* The volatility is the ATR at the PREVIOUS close divided by the previous close, which is what a trader knew at the open. A test makes the bar being filled
  absurdly wide (high 130) and shows the slippage does not change, with a control showing that a wide bar BEFORE it does. I also tried a mutation that feeds the filled bar's own
  ATR into the broker; two tests caught it.
- *No ATR yet means the floor,* so early fills in a run are not given a made-up volatility.
- *Slippage lives inside the fill price, and its rupee cost is recorded separately.* P&L, the trade log and the equity curve are unchanged in structure (the CSV has no new column, so
  the flat-mode regression stays byte-identical); the report shows the total paid.
- *k is a modelling assumption, not a measured value.* 0.05 means "slippage is 5% of a typical day's move"; the right value depends on the instrument, the order size and the
  liquidity, none of which this model knows. It is a stress-test knob as much as a model.

**What the real data showed:** RELIANCE, one year, same trades: flat 97,350.46 with 74.87 of slippage; volatility k = 0.05: 97,294.17 with 131.17; k = 0.20: 96,972.30 with 515.28.
The four-stock portfolio: flat 94,701.46 (250.94 of slippage), volatility 94,489.71 (462.68). Slippage roughly doubles under the volatility model at k = 0.05, and the result moves by
tens to hundreds of rupees on a 100,000 account: small, because these trades are small (about 20% of equity at most) and few. It would matter far more with more trades or larger size.

**Likely interview questions:**
- Why does slippage depend on volatility? When prices move more between your decision and your fill, the expected gap between the price you wanted and the price you got is larger; wide
  markets also have thinner books. A flat percentage understates costs exactly when they are highest.
- Why a floor? So the volatility model never says trading is cheaper than the baseline; it only adds cost in volatile conditions.
- How do you avoid look-ahead in a cost model? Use only information available before the fill: the previous bar's ATR and close, never the range of the bar being filled.
- What would a better model include? Order size relative to volume (market impact), the bid-ask spread, time of day; none of which daily bars provide.
- How do you separate "price with slippage" from "slippage paid"? Record the cost on the fill: the price already includes it (so P&L is right), and the total is reported so costs are visible.

**How it is tested:** `tests/test_sim_broker.py` (+5): the rate rule by hand (ATR/close 4% and k 0.05 gives 0.20%; 0.5% falls back to the 0.05% floor; no ATR gives the floor; k = 0 or flat mode ignores volatility),
fills (a buy at 100 fills at 100.2 and a sell at 99.8, 20 rupees of slippage each way), a stop exit pays it (96 becomes 95.808, 38.4 of slippage), flat numbers exactly as before whatever volatility is passed, bad settings
rejected. `tests/test_engine.py` (+5): flat reproduces the old numbers exactly (entry 100.05, stop exit 95.952, 19.6 total); vol on an ATR of exactly 2: entry 100.1, stop exit 95.905714 (ATR 27.5/14 after the quiet
bar), total about 38.86; vol costs more and lowers the result with the same trades; the filled bar's own range is excluded (with a control); no ATR means the floor. Runner, CLI and API: the setting reaches the broker,
the report line names the model, validation, API and CLI print the same slippage and final equity, defaults, 400s, and the out-of-sample endpoint accepts it. Vitest (+3): both models offered, `k` only for the volatility
model, the card with its model text, defaults equal to the API's. Mutation checks: vol ignoring volatility (8 tests), no floor, stops not paying it, a look-ahead version, a permanently shown k field, a card that always says
flat, a select left disabled: all caught.

## Panel polish (no engine changes)

**What I built:** UI fixes only. The candle chart fits all candles on load and for every run, with a "Reset zoom" button; the six metric cards sit in a 1/2/3 column grid, with slippage as a small line underneath; no monospace anywhere; one-line tooltips on Sharpe, max drawdown, exposure and R.

**Key concepts:** responsive layout (CSS decides the size, not fixed pixels); tabular vs proportional figures; accessible tooltips (hover, keyboard focus, tap); fitting a chart's time scale.

**Design decision and trade-off:** the chart's size comes from the container, so it always fills its card, and `fitContent()` runs again after the first layout so a late scrollbar cannot leave it half-fitted. Tabular figures are set once on the body so table columns line up; the few big standalone values use proportional figures, since tabular ones leave a gap after a minus sign. Tooltips are anchored to the whole card so they cannot poke out of a narrow card. The alternative, a tooltip library, was not worth a new dependency. I checked the result with headless-browser screenshots at 1440 and 390 px (1 and 4 symbols), which found a wrapping Reset zoom button, numbers wrapping inside tables, wide axis labels and clipped tooltips.

**Likely interview questions:**
- Why tabular figures? Every digit has the same width, so numbers in a column line up and do not jitter when values change.
- Why not a fixed chart height in pixels? On a phone it overflows or wastes space; letting CSS size the container and the chart follow it works at every width.
- What is Sharpe, in one line? Return per unit of day-to-day volatility, annualised.

**How it is tested:** Vitest renders the components to HTML and checks the grid classes, six cards with no seventh, the four tooltips with text from one glossary, Reset zoom, no-wrap table cells, and a source scan that fails on any monospace font. The Python suite and the RELIANCE regression (97,350.46) are unchanged.

## Case study: 3–4 Jun 2024 election spike

**What I found:** the equity chart of the RELIANCE 2024 risk-sizing run shows a one-day spike. I checked whether it was a chart artefact or an accounting bug. It is real.

| Date | Cash | Shares | Position value | Reserved cash | Equity | RELIANCE close |
|---|---|---|---|---|---|---|
| 31 May | 80,693.65 | 13 | 18,595.20 | 0 | 99,288.85 | 1,430.40 |
| **3 Jun** | 80,693.65 | 13 | **19,634.16** | 0 | **100,327.81** | **1,510.32** |
| 4 Jun | 98,917.31 | 0 | 0 | 0 | 98,917.31 | 1,397.28 |

**Why it happened:** the run held 13 shares bought on 29 May. On 3 Jun, the exit-poll rally day, the stock closed up 5.6%, which adds 13 x 79.92 = 1,038.96 of equity. On 4 Jun, election-result day, it crashed (low 1,359.30, close 1,397.28) and the stop-loss sold the position. After that equity is flat, so one rally day plus one crash day shows as a spike on a long flat line. The "1.01L" on the y-axis was only a tick label; the true peak is 1,00,327.81.

**Why the stop filled at the stop, not at a gap:** the 4 Jun open (1,498.05) was above the stop (1,405.47), so there was no gap through it. The price fell during the day and the low (1,359.30) went below the stop, so the stop order triggered intraday and filled at the stop price minus slippage: 1,404.76. A gap fill (at the open, when the open is already past the stop) only applies when the bar opens beyond the stop.

**How I verified:** I rebuilt cash, shares and equity for every bar independently from the fills and the closing prices, without using the portfolio's own equity. The rebuilt curve matched the engine's equity curve with a maximum difference of 0.0, and no cash was left reserved at the end. No engine change, and the regression stays at 97,350.46.

**Likely interview questions:**
- Your equity curve has a spike. Bug or real? How did you check? I printed cash, position value, reserved cash and equity for that bar and its neighbours, matched the jump to a real price move (a 5.6% rally day that reversed the next day), then rebuilt equity from the fills and closes with separate code and compared it to the engine's curve for every bar: maximum difference 0.0. A bug would show as a mismatch; a real move reconciles to the penny.
- How did your stop-loss behave on the election-result crash? The open was above the stop, so there was no gap; the low went through the stop, so the stop triggered during the day and filled at the stop price less slippage. I do not assume I could sell at the low or the close. If the bar had opened below the stop, the fill would be at the open, which is worse, and the engine handles that case separately.

**How it is tested:** this was an investigation, not new code; the existing tests for stop fills and gap handling already cover the two cases, and the independent rebuild above is the check.

## Panel polish 2 (no trading-logic changes)

**What I built:** readability work on the panel. Marker labels "BUY ×13" / "EXIT" / "STOP" (stop red, signal exit grey); an equity axis in Indian format (₹1,01,000) with a dashed line at starting cash; one date style everywhere ("1 Jan 2024"); "+3.50 pts vs buy-and-hold" on the Total return card; right-aligned numeric columns; risk events as status pills; collapsible sidebar sections with the Run button pinned and a "Last run" line; an empty state.

**Key concepts:** presentation vs calculation (the points gap is the difference of two numbers the engine already returned, and the helper is tested); locale-independent date formatting (Intl gave "Sept" in some browsers, so months are written out); round axis ticks (step of 1, 2 or 5 times a power of ten); native `<details>` for accessible collapsing; the chart licence (the TradingView logo stays, plus a "Charts by TradingView" link).

**Design decision and trade-off:** I tried pinning labels a fixed gap beyond each bar's high/low to avoid overlap, but labels landed on top of candles, so I kept the library's own above/below placement plus extra room at the top and bottom of the price scale. Labels in very crowded stretches can still touch a neighbouring candle; zooming in separates them.

**Likely interview questions:**
- Why show points vs buy-and-hold, not a ratio? Both are returns in percent, so their difference in points reads directly as "how much better or worse than just holding".
- Why format dates by hand? Locale libraries differ between browsers ("Sep" vs "Sept"); a fixed month table gives identical text everywhere and testable output.
- Why do risk events use colour pills? A reviewer scanning the panel should see at once whether any limit fired; green means nothing happened, amber means orders were blocked or resized, red means trading stopped.

**How it is tested:** Vitest (89 tests): date and rupee formats, points helper, last-run text, marker text and colours, axis labels and ticks, pills and the tick mark, right-aligned columns, collapsible sections (Data and Strategy open), the pinned button, the empty state, the attribution link. Checked visually at 1440 px and 390 px (1 and 4 symbols). The engine suite and the RELIANCE regression are untouched.

## Public demo deployment (Vercel)

**What I built:** a read-only "demo mode" so the project can run on the web: one Vercel project serving the React panel as static files and the FastAPI app as a Python function. A build script downloads four NSE stocks for 2023-2024, verifies the download and writes one read-only SQLite file into the function bundle; the data is never committed.

**Key concepts:** serverless functions (no writable disk, no shared memory between instances); least privilege for a public service (no downloads, no CORS by default, bounded request size, per-visitor rate limit); failing the build instead of shipping bad data; keeping the deployed dependency set minimal (the runtime needs pandas, fastapi and pydantic; yfinance only runs at build time).

**Design decision and trade-off:** the guards live in the API layer (`src/api/demo.py`) and are switched on by an environment variable, so the same code serves local use and the demo. The rate limiter keeps counts in memory: simple and dependency-free, but on serverless each warm instance has its own count, so it is a speed bump per instance, not a global quota. A global limit needs the host's firewall or a shared store, which I did not add. `yfinance` is imported on first use, so the function never loads it. Dependencies in `pyproject.toml` were split into the three runtime packages and optional `data` and `dev` groups, so the deployment cannot pull in test tools by accident.

**What the checks caught:** the first build script crashed because the stored dates carry a time ("2023-01-02 00:00:00"); the demo rejected the panel's own default out-of-sample start (1 Jan 2023 is not a trading day), fixed with a 5-day tolerance at the edges; on Windows an unclosed SQLite connection kept the file locked.

**Likely interview questions:**
- How do you protect a public demo of a trading backtester? No downloads or writes (403 and a read-only file), inputs checked against what is stored, small bodies, per-visitor limits, no CORS unless one origin is named, and nothing real behind it: no broker, no keys.
- Why not just commit the database? Price data has licence limits and it goes stale; fetching at build time keeps the repository code-only and the deploy repeatable.
- What are the limits of your rate limiter? It is per process, so it does not stop a distributed attack or share counts between instances; the firewall is the real control.

**How it is tested:** `tests/test_demo.py` (24): the 403 and that Yahoo is never called, runs forced offline even when they ask to download, config endpoint, range and symbol errors, grid cap, a read-only database file, 413 and 411, per-visitor limits and the sliding window, CORS with and without an allowed origin, that `yfinance` is never imported by the API, that the Vercel entry point loads even when registered as a package member, the `vercel.json` routing, the git-ignore rules and the minimal requirements. Six mutations (403 removed, offline not forced, range check off, limiter that never blocks, body limit off, CORS open to everyone) were each applied and caught. Vitest (+7): the relative `/api` paths, 403 and 429 messages shown as they are, the demo note, and the hidden download buttons.
