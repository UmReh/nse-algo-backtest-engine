"""Manual demo, extended after every chunk so you can watch each piece work.

Usage: .venv/Scripts/python scripts/demo.py [SYMBOL] [START] [END]
Run it twice to watch ingestion stay idempotent (second run adds 0 rows).
"""

import hashlib
import importlib.util
import logging
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

sys.stdout.reconfigure(
    encoding="utf-8"
)  # the bar-chart characters crash a default Windows (cp1252) console
sys.path.insert(0, "src")
from engine.data.feed import DataFeed
from engine.data.ingest import ingest
from engine.data.quality import check_bars, load_bars
from engine.engine import run_backtest, run_portfolio
from engine.events import FillEvent, MarketEvent, OrderEvent, Side, SignalEvent, SignalType
from engine.execution.sim_broker import SimBroker
from engine.indicators import ATR
from engine.logging_setup import log_event, setup_logging
from engine.portfolio import Portfolio
from engine.risk.manager import ApprovedOrder, RiskManager
from engine.strategy.base import Strategy
from engine.strategy.ma_crossover import MACrossover
from engine.trade_log import build_trades, write_trade_log

symbol, start, end = (
    sys.argv[1:] + ["RELIANCE.NS", "2024-01-01", "2025-01-01"][len(sys.argv) - 1 :]
)[:3]
DB = "data/market.db"
setup_logging(level=logging.WARNING)  # warnings only; Chunk 10 turns on the full log


def title(text: str) -> None:
    print(f"\n{'=' * 8} {text} {'=' * 8}")


title("Chunk 1: events (immutable, validated)")
bar = MarketEvent("DEMO", date(2024, 1, 1), 100, 105, 99, 102, 1000)
print("valid bar:", bar)
for label, make in [
    ("high below low", lambda: MarketEvent("DEMO", date(2024, 1, 1), 100, 90, 99, 95, 10)),
    ("order quantity 0", lambda: OrderEvent("DEMO", date(2024, 1, 1), Side.BUY, 0)),
    ("changing a frozen bar", lambda: setattr(bar, "close", 1)),
]:
    try:
        make()
    except (ValueError, AttributeError) as e:
        print(f"rejected  {label:<22} -> {type(e).__name__}: {e}")

title("Chunk 2: ingestion (download + store, idempotent)")
print(f"Downloading {symbol} {start} -> {end} ...")
print(f"New rows added this run: {ingest(symbol, start, end, DB)}")
with sqlite3.connect(DB) as conn:
    df = load_bars(conn, symbol)
print(f"Rows stored: {len(df)}  ({df['date'].min():%Y-%m-%d} to {df['date'].max():%Y-%m-%d})")
print(f"\n{'date':<12}{'open':>9}{'high':>9}{'low':>9}{'close':>9}{'volume':>12}")
for r in list(df.head(3).itertuples()) + list(df.tail(3).itertuples()):
    print(
        f"{r.date:%Y-%m-%d}  {r.open:>9.2f}{r.high:>9.2f}{r.low:>9.2f}{r.close:>9.2f}{r.volume:>12,}"
    )
closes = df["close"].tolist()
lo, hi = min(closes), max(closes)
step = max(1, len(closes) // 60)
blocks = "▁▂▃▄▅▆▇█"
print(f"\nClose {lo:.2f} to {hi:.2f}")
print("".join(blocks[int((c - lo) / (hi - lo or 1) * 7)] for c in closes[::step]))

title("Chunk 3: quality checks on the stored data")
issues = check_bars(df)
print(f"{len(issues)} issue(s) found in real {symbol} data")
for i in issues[:10]:
    print(f"  [{i.severity}] {i.date} {i.kind}: {i.message}")

print("\nNow the same checks on a copy with 5 deliberately broken rows (database untouched):")
bad = df.head(30).copy()
bad.loc[2, "close"] = -5  # negative price
bad.loc[5, ["high", "low"]] = [90.0, 100.0]  # high below low
bad.loc[8, "volume"] = -1  # negative volume
bad.loc[11, "close"] = bad.loc[11, "high"] * 1.5  # close outside the day's range
bad = bad.drop(range(14, 22))  # remove ~8 trading days -> a gap
for i in check_bars(bad):
    print(f"  [{i.severity}] {i.date} {i.kind}: {i.message}")

title("Chunk 4: feed replays bars one at a time (no future data)")
feed = DataFeed(symbol, df.sample(frac=1, random_state=1))  # shuffled on purpose
print("feed was given SHUFFLED rows; it must still emit oldest first.")
print("public surface:", sorted(n for n in dir(feed) if not n.startswith("_")))
for _ in range(4):
    b = feed.next_bar()
    print(
        f"  emitted {b.date}  close={b.close:>8.2f}   (the feed has revealed nothing after this date)"
    )
rest = 0
while feed.next_bar() is not None:
    rest += 1
print(f"drained {rest} more bars; next_bar() now returns {feed.next_bar()}")
try:
    DataFeed(symbol, bad)
except ValueError as e:
    print(f"corrupted data refused -> ValueError: {e}")

title("Chunk 5: MA crossover strategy (10 / 30) over the real data")
strat = MACrossover(10, 30)
feed = DataFeed(symbol, df)
sigs = []
while (b := feed.next_bar()) is not None:
    s = strat.on_bar(b)
    if s is not None:
        sigs.append(s)
longs = sum(s.signal.value == "LONG" for s in sigs)
print(f"{len(sigs)} signals over {len(df)} bars: {longs} LONG, {len(sigs) - longs} EXIT")
print("\nIndependent check with pandas (the strategy never sees these numbers):")
ma10, ma30 = df["close"].rolling(10).mean(), df["close"].rolling(30).mean()
print(f"{'date':<12}{'signal':<7}{'MA10':>9}{'MA30':>9}")
for s in sigs[:6]:
    i = df.index[df["date"].dt.date == s.date][0]
    print(f"{s.date!s:<12}{s.signal.value:<7}{ma10[i]:>9.2f}{ma30[i]:>9.2f}")
print("(LONG rows: MA10 just rose above MA30; EXIT rows: just fell below.)")

title("Chunk 6: portfolio (cash, positions, equity, P&L)")
print("Story with made-up numbers; check the arithmetic yourself.")
pf = Portfolio(100_000)


def show(step: str) -> None:
    print(
        f"{step:<34} cash={pf.cash:>10,.2f}  shares={pf.positions.get('X', 0):>4}  equity={pf.equity:>10,.2f}"
    )


show("start")
pf.on_bar(MarketEvent("X", date(2024, 1, 1), 50, 50, 50, 50, 1))
show("price is 50")
pf.on_fill(FillEvent("X", date(2024, 1, 2), Side.BUY, 100, 50, 20))
show("bought 100 @ 50, fee 20")
pf.on_bar(MarketEvent("X", date(2024, 1, 2), 60, 60, 60, 60, 1))
show("price rises to 60")
pf.on_fill(FillEvent("X", date(2024, 1, 3), Side.SELL, 100, 60, 20))
show("sold 100 @ 60, fee 20")
print(f"closed trade P&L = {pf.closed_trades[0]:,.2f}   (hand check: (60-50.2)*100 - 20 = 960)")
print(f"cash change = {pf.cash - 100_000:,.2f}  -> equals the P&L because nothing is left open")

print("\nSizing on real data: first LONG signal from the Chunk 5 strategy")
pf = Portfolio(100_000)
strat, feed = MACrossover(10, 30), DataFeed(symbol, df)
while (b := feed.next_bar()) is not None:
    pf.on_bar(b)
    s = strat.on_bar(b)
    if s is not None and s.signal.value == "LONG":
        o = pf.order_from_signal(s)
        print(
            f"{s.date}: close={b.close:.2f}, equity={pf.equity:,.2f} -> proposed {o.side.value} {o.quantity} shares"
        )
        print(
            f"  check: 10% of 100,000 / {b.close:.2f} = {10_000 / b.close:.1f} -> rounded down to whole shares"
        )
        break

title("Chunk 7: risk manager reviews every order")
risk = RiskManager()  # max position 20% of equity, 20% drawdown kill switch, 2% price buffer


def scenario(name: str, order: OrderEvent, port: Portfolio) -> None:
    d = risk.review(order, 50, port)
    out = f"{d.approved.order.side.value} {d.approved.order.quantity}" if d.approved else "REJECTED"
    print(f"{name:<34} asked {order.side.value} {order.quantity:<5} -> {out:<10} {d.reason}")


def account(held: int = 0) -> Portfolio:
    p = Portfolio(100_000)
    p.on_bar(MarketEvent("X", date(2024, 1, 1), 50, 50, 50, 50, 1))
    if held:
        p.on_fill(FillEvent("X", date(2024, 1, 1), Side.BUY, held, 50, 0))
    return p


d0 = date(2024, 1, 1)
print("Account: 100,000 cash, price 50, so the 20% cap is 400 shares.\n")
scenario("normal order", OrderEvent("X", d0, Side.BUY, 100), account())
scenario("too big -> shrunk to the cap", OrderEvent("X", d0, Side.BUY, 500), account())
scenario("already holds 300", OrderEvent("X", d0, Side.BUY, 200), account(300))
scenario("already at the cap", OrderEvent("X", d0, Side.BUY, 10), account(400))
scenario("sell with nothing held", OrderEvent("X", d0, Side.SELL, 5), account())
scenario("sell more than held", OrderEvent("X", d0, Side.SELL, 25), account(10))

print("\nKill switch: equity falls from 100 -> 79 (limit is 20% below the peak):")
for eq in [100, 95, 90, 85, 81, 79]:
    risk.check_equity(eq)
    print(f"  equity {eq:>3}  kill switch {'ON ' if risk.killed else 'off'}")
scenario("buy while switch is on", OrderEvent("X", d0, Side.BUY, 10), account())
scenario("sell while switch is on (exit ok)", OrderEvent("X", d0, Side.SELL, 10), account(10))
print("\nThe switch LATCHES: it stays on until a person calls reset() (the engine never does).")
risk.reset()
print("after reset():")
scenario("buy after reset", OrderEvent("X", d0, Side.BUY, 10), account())
risk.check_equity(79)  # the old peak of 100 is forgotten, so this does not trip it again
print(f"  equity 79 right after reset: kill switch {'ON' if risk.killed else 'off'} (fresh peak)")
scenario("sell with nothing held", OrderEvent("X", d0, Side.SELL, 5), account())

print("\nReal data: first LONG signal -> portfolio order -> risk decision")
pf2, risk2 = Portfolio(100_000), RiskManager()
strat, feed = MACrossover(10, 30), DataFeed(symbol, df)
while (b := feed.next_bar()) is not None:
    pf2.on_bar(b)
    s = strat.on_bar(b)
    if s is not None and s.signal.value == "LONG":
        o = pf2.order_from_signal(s)
        print(f"{s.date}: portfolio proposes {o.side.value} {o.quantity} @ ~{b.close:.2f}")
        print(f"  risk says: {risk2.review(o, b.close, pf2).reason}")
        break
try:
    ApprovedOrder(o, object())
except ValueError as e:
    print(f"forging an approval fails -> ValueError: {e}")

title("Chunk 8: simulated broker fills at the NEXT bar's open, with costs")
broker, risk3, pf3 = SimBroker(), RiskManager(), Portfolio(100_000)
strat, feed = MACrossover(10, 30), DataFeed(symbol, df)
print("Real data, first LONG signal (costs: 20 flat + 0.1% charges + 0.05% slippage):")
decided_close = None
while (b := feed.next_bar()) is not None:
    fills = broker.on_bar(b)  # 1) pending orders fill at THIS bar's open
    for f in fills:
        print(
            f"  next bar {b.date}: open={b.open:.2f}  -> filled {f.side.value} {f.quantity} @ {f.price:.4f}"
        )
        print(f"    slippage paid: {(f.price - b.open) * f.quantity:.2f}")
        print(f"    commission: 20 + 0.1% x {f.price * f.quantity:,.2f} = {f.commission:.2f}")
        per_share = f.price - decided_close
        print(
            f"    close on decision day was {decided_close:.2f}; the fill differs from it by "
            f"{per_share:+.4f} per share = {per_share * f.quantity:+.2f} in total for all "
            f"{f.quantity} shares"
        )
        pf3.on_fill(f)
    if fills:
        break
    pf3.on_bar(b)
    s = strat.on_bar(b)
    if s is not None and s.signal.value == "LONG":
        order = pf3.order_from_signal(s)
        decision = risk3.review(order, b.close, pf3)
        print(
            f"  decision day {b.date}: close={b.close:.2f}, {order.side.value} {order.quantity},"
            f" risk: {decision.reason}"
        )
        broker.submit(decision.approved)
        decided_close = b.close
print(f"  portfolio now: cash={pf3.cash:,.2f}, shares={pf3.positions}")
try:
    broker.submit(order)
except TypeError as e:
    print(f"raw OrderEvent straight to the broker -> TypeError: {e}")

title("Chunk 9: metrics (computed here from the real engine run; the engine itself is Chunk 11)")
INITIAL = 100_000
full_run = run_backtest(symbol, df, MACrossover(10, 30), INITIAL)
pf4, m = full_run.portfolio, full_run.metrics
print(f"{symbol}, MA 10/30, {len(df)} bars, start cash {INITIAL:,}\n")
print(f"final equity   {m.final_equity:>12,.2f}")
print(f"total return   {m.total_return:>12.2%}")
print(f"max drawdown   {m.max_drawdown:>12.2%}   (worst fall from a peak)")
print(f"sharpe         {m.sharpe:>12.2f}   (annualised, risk-free = 0)")
print(f"trades         {m.num_trades:>12}   win rate {m.win_rate:.0%}")
print("closed-trade P&Ls (after all costs):", [round(t, 2) for t in pf4.closed_trades])
last = df["close"].iloc[-1]
held = pf4.positions.get(symbol, 0)
print(
    f"\nCheck: cash {pf4.cash:,.2f} + {held} shares x {last:.2f} = {pf4.cash + held * last:,.2f}"
    f"  (equals final equity: {abs(pf4.cash + held * last - m.final_equity) < 0.01})"
)
print(f"Context: buy-and-hold over the same bars returned {last / df['close'].iloc[0] - 1:.2%}")
print(
    f"Exposure: {m.pct_bars_invested:.0%} of bars had an open position; on average "
    f"{m.avg_equity_invested:.1%} of equity was invested (buy-and-hold is 100%: not like-for-like)"
)

title("Chunk 10: structured logging (JSON lines + readable console)")


def logged_run(path: str) -> None:
    setup_logging(path)
    log = logging.getLogger("engine.demo")
    port, rk = account(), RiskManager()
    for qty in (100, 500):
        rk.review(OrderEvent("X", d0, Side.BUY, qty), 50, port)
    log_event(log, "fill", date=d0, symbol="X", side="BUY", quantity=100, price=50.025)
    rk.check_equity(100)
    rk.check_equity(79)
    rk.review(OrderEvent("X", d0, Side.BUY, 10), 50, port)


print("Console view while the run happens:\n")
logged_run("data/demo_run1.log")
print("\nThe same events as written to data/demo_run1.log (one JSON object per line):\n")
print(Path("data/demo_run1.log").read_text(encoding="utf-8"))
print("Second run, same events, to compare checksums (these console lines repeat on purpose):\n")
logged_run("data/demo_run2.log")
h1, h2 = (
    hashlib.sha256(Path(f"data/demo_run{i}.log").read_bytes()).hexdigest()[:16] for i in (1, 2)
)
print(f"\nRun it a second time: checksum run1={h1}  run2={h2}  identical: {h1 == h2}")

title("Chunk 11: the real engine loop")
print("A) Hand-checkable story (zero costs): buy signal on day 1, exit signal on day 3\n")
rows = [(100, 100), (102, 105), (106, 110), (108, 108)]
story = pd.DataFrame(
    [
        (date(2024, 1, 1 + i), o, max(o, c) + 1, min(o, c) - 1, c, 100)
        for i, (o, c) in enumerate(rows)
    ],
    columns=["date", "open", "high", "low", "close", "volume"],
).assign(date=lambda d: pd.to_datetime(d["date"]))


class Scripted(Strategy):
    def on_bar(self, bar):
        kind = {date(2024, 1, 1): SignalType.LONG, date(2024, 1, 3): SignalType.EXIT}.get(bar.date)
        return SignalEvent(bar.symbol, bar.date, kind) if kind else None


setup_logging("data/story.log")
res = run_backtest("X", story, Scripted(), broker=SimBroker(0, 0, 0))
print("\nfills:", [(f.date.isoformat(), f.side.value, f.quantity, f.price) for f in res.fills])
print("hand check: bought 100 at day-2 OPEN 102, sold at day-4 OPEN 108 -> (108-102) x 100 = 600")
print(
    f"engine says: closed-trade P&L = {res.portfolio.closed_trades}, final equity = {res.metrics.final_equity:,.2f}"
)

setup_logging(level=logging.WARNING)
print("\nB) No look-ahead experiment on real data: scramble the LAST 30 bars, rerun, compare")
scrambled = df.copy()
cut = len(df) - 30
scrambled.loc[cut:, ["open", "high", "low", "close"]] *= 3  # absurd future prices
a = run_backtest(symbol, df, MACrossover(10, 30))
b = run_backtest(symbol, scrambled, MACrossover(10, 30))
ca, cb = a.portfolio.equity_curve, b.portfolio.equity_curve
first_diff = next((i for i, (x, y) in enumerate(zip(ca, cb)) if x != y), None)
print(
    f"scrambled from bar {cut} ({df['date'].iloc[cut]:%Y-%m-%d}); curves identical before that: {ca[:cut] == cb[:cut]}"
)
print(
    f"first difference at bar {first_diff} ({ca[first_diff][0]})  -> the engine never used future data"
)

print("\nC) Audit trail for one real trade (from the JSON log):")
setup_logging("data/real_run.log")
logging.getLogger("engine").handlers[0].setLevel(logging.WARNING)  # demo only: keep console quiet
run_backtest(symbol, df, MACrossover(10, 30))
setup_logging(level=logging.WARNING)
lines = Path("data/real_run.log").read_text(encoding="utf-8").splitlines()
print(f"(full log: data/real_run.log, {len(lines)} lines)  Showing the first BUY, signal to fill:")
sig = next(i for i, ln in enumerate(lines) if '"kind": "LONG"' in ln)
fill = next(i for i in range(sig, len(lines)) if '"event": "fill"' in lines[i])
for ln in [lines[sig - 1]] + [
    x for x in lines[sig : fill + 1] if '"event": "market"' not in x or x is lines[fill - 1]
]:
    print(" ", ln)

title("Chunk 12: the real command-line tool (scripts/run_backtest.py)")
print("Equivalent shell command:")
print(
    f"  .venv/Scripts/python scripts/run_backtest.py {symbol} --start {start} --end {end} --offline\n"
)
spec = importlib.util.spec_from_file_location("run_backtest", "scripts/run_backtest.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
exit_code = cli.main(
    [symbol, "--start", start, "--end", end, "--offline", "--log-file", "data/cli_run.log"]
)
print(f"\nexit code {exit_code}")
print("\nSame tool, bad input (clear one-line errors, exit code 1, no traceback):")
for bad in (["--short", "30", "--long", "10"], ["NOSUCH.NS"]):
    argv = [
        bad[0] if bad[0].endswith(".NS") else symbol,
        *([] if bad[0].endswith(".NS") else bad),
        "--offline",
    ]
    print(f"  args {argv} -> ", end="", flush=True)
    code = cli.main(argv)
    print(f"  (exit code {code})")

title("Chunk 14: open position at the end of the data")
ending_open = pd.DataFrame(
    [
        (date(2024, 1, 1 + i), o, max(o, c) + 1, min(o, c) - 1, c, 100)
        for i, (o, c) in enumerate([(100, 100), (102, 105), (106, 110), (108, 120)])
    ],
    columns=["date", "open", "high", "low", "close", "volume"],
).assign(date=lambda d: pd.to_datetime(d["date"]))


class BuyOnly(Strategy):
    def on_bar(self, bar):
        return (
            SignalEvent(bar.symbol, bar.date, SignalType.LONG)
            if bar.date == date(2024, 1, 1)
            else None
        )


setup_logging(level=logging.WARNING)
r = run_backtest("X", ending_open, BuyOnly(), broker=SimBroker(0, 0, 0))
print("Buy signal on day 1, never sold. Bought 100 at the day-2 open of 102 (cash left 89,800).")
print(
    f"cash {r.portfolio.cash:,.2f}  +  100 shares x last close 120 = {r.portfolio.cash + 100 * 120:,.2f}"
)
print(
    f"engine final equity = {r.metrics.final_equity:,.2f}   closed trades = {r.metrics.num_trades}"
    " (the open position is in equity but not in the trade list or win rate)"
)
print(f"exposure: {r.metrics.pct_bars_invested:.0%} of bars invested")

title("Chunk 15: ATR and risk-based position sizing")
print("A) ATR by hand (period 3). True range = max(H-L, |H-prevClose|, |L-prevClose|)\n")
hand = [(10, 8, 9), (11, 9, 10), (13, 10, 12), (12, 9, 10), (14, 12, 13), (13, 11, 12)]
tiny_atr = ATR(period=3)
print(f"{'bar':<5}{'H':>4}{'L':>4}{'C':>4}   ATR(3)")
for i, (h, lo, c) in enumerate(hand):
    v = tiny_atr.update(MarketEvent("X", date(2024, 1, 1 + i), c, h, lo, c, 1))
    print(f"{i + 1:<5}{h:>4}{lo:>4}{c:>4}   {'undefined' if v is None else f'{v:.4f}'}")
print(
    "hand check: bar4 = (2+3+3)/3 = 2.6667; bar5 = (2.6667*2+4)/3 = 3.1111; bar6 = (3.1111*2+2)/3 = 2.7407"
)

print("\nB) The 2% rule at the real buy signals (each shown as if starting flat with 100,000):")
print(
    f"{'date':<12}{'close':>9}{'ATR':>7}{'stop':>9}{'rule qty':>10}{'rule value':>12}{'after 20% cap':>15}{'risk taken':>12}"
)
atr_b, pf_b, strat_b, feed_b = (
    ATR(),
    Portfolio(100_000, sizing="risk"),
    MACrossover(10, 30),
    DataFeed(symbol, df),
)
shown = 0
while (b := feed_b.next_bar()) is not None and shown < 4:
    pf_b.on_bar(b)
    a = atr_b.update(b)
    s = strat_b.on_bar(b)
    if s is not None and s.signal.value == "LONG":
        o = pf_b.order_from_signal(s, a)
        capped = RiskManager().review(o, b.close, pf_b).approved.order.quantity
        print(
            f"{b.date!s:<12}{b.close:>9.2f}{a:>7.1f}{o.stop_price:>9.2f}{o.quantity:>10}"
            f"{o.quantity * b.close:>12,.0f}{capped:>15}{capped * (b.close - o.stop_price) / 1000:>11.2f}%"
        )
        shown += 1
print("The 20% cap cuts every order: the 2% rule alone would put 50-65% of equity in one stock.")

print("\nC) Same strategy, same data, three sizing set-ups (library defaults for everything else):")
print(
    f"{'set-up':<28}{'final equity':>14}{'return':>9}{'max DD':>8}{'trades':>8}{'bars invested':>15}{'avg invested':>14}"
)
for label, sizing, cap in [
    ("fixed 10% of equity", "fixed", 0.20),
    ("risk 2%, cap 20% (default)", "risk", 0.20),
    ("risk 2%, cap 60%", "risk", 0.60),
]:
    res = run_backtest(
        symbol, df, MACrossover(10, 30), risk=RiskManager(max_position_pct=cap), sizing=sizing
    )
    mm = res.metrics
    print(
        f"{label:<28}{mm.final_equity:>14,.2f}{mm.total_return:>9.2%}{mm.max_drawdown:>8.2%}{mm.num_trades:>8}"
        f"{mm.pct_bars_invested:>15.0%}{mm.avg_equity_invested:>14.1%}"
    )
print(
    "Only the cap-60% row lets the 2% rule actually decide the size; with the 20% cap the cap does."
)

title("Chunk 16: stop-loss exits")
PRELUDE = [
    (100, 101, 99, 100)
] * 21  # open, high, low, close: ATR is exactly 2, so the stop is 100 - 4 = 96


def make_bars(tail):
    rows = PRELUDE + tail
    out = pd.DataFrame(
        [(date(2024, 1, 1) + timedelta(days=i), *r, 100) for i, r in enumerate(rows)],
        columns=["date", "open", "high", "low", "close", "volume"],
    )
    return out.assign(date=lambda d: pd.to_datetime(d["date"]))


class BuyAtIndex20(Strategy):
    def on_bar(self, bar):
        is_20 = bar.date == date(2024, 1, 1) + timedelta(days=20)
        return SignalEvent(bar.symbol, bar.date, SignalType.LONG) if is_20 else None


def quiet_log(path):
    setup_logging(path)
    for h in logging.getLogger("engine").handlers:
        if not isinstance(h, logging.FileHandler):
            h.setLevel(logging.WARNING)


def story(label, tail, expect):
    quiet_log("data/story16.log")
    res = run_backtest(
        "X", make_bars(tail), BuyAtIndex20(), broker=SimBroker(0, 0, 0), sizing="risk"
    )
    print(f"\n{label}")
    for f in res.fills:
        tag = "  <- stop exit" if any(f is x for x in res.stop_fills) else ""
        print(f"  {f.date}  {f.side.value:<4} {f.quantity} @ {f.price:.2f}{tag}")
    if not res.fills:
        print("  no fills at all")
    print(
        f"  closed-trade P&L {res.portfolio.closed_trades}   final equity {res.metrics.final_equity:,.2f}"
        f"   (hand check: {expect})"
    )
    return res


print(
    "Setup: buy signal on 2024-01-21 with ATR 2 -> 200 shares (after the 20% cap), planned stop 96."
)
story(
    "A) Normal stop hit: bar opens 99, trades down to a low of 95 -> exit AT THE STOP (96)",
    [(100, 101, 99.5, 100), (99, 100, 95, 96)],
    "(96 - 100) x 200 = -800",
)
story(
    "B) Gap down: bar OPENS at 90, below the stop -> exit AT THE OPEN (90), not 96",
    [(100, 101, 99.5, 100), (90, 91, 88, 89)],
    "(90 - 100) x 200 = -2000: lost 10 a share, planned 4",
)
story(
    "C) Entry cancelled: the entry bar opens at 95, at/below the planned stop of 96",
    [(95, 96, 94, 95), (95, 96, 94, 95)],
    "no fill, no costs, equity stays 100,000",
)
cancel_line = next(
    ln
    for ln in Path("data/story16.log").read_text(encoding="utf-8").splitlines()
    if "entry_cancelled" in ln
)
print("  log line:", cancel_line)

print("\nD) Planned vs actual risk, logged on every risk-sized buy (planned is 2% of equity):")
for open_ in (100, 104):
    story_rows = [(open_, open_ + 1, open_ - 0.5, open_), (open_, open_ + 1, open_ - 0.5, open_)]
    quiet_log("data/story16.log")
    run_backtest(
        "X", make_bars(story_rows), BuyAtIndex20(), broker=SimBroker(0, 0, 0), sizing="risk"
    )
    line = next(
        ln
        for ln in Path("data/story16.log").read_text(encoding="utf-8").splitlines()
        if '"event": "fill"' in ln and '"BUY"' in ln
    )
    d = __import__("json").loads(line)["data"]
    print(
        f"  entry at open {open_}: stop {d['stop']}, planned risk {d['planned_risk_pct']}%, "
        f"ACTUAL risk {d['actual_risk_pct']}%   ((fill - stop) x qty / equity)"
    )
print("  (a gap-up entry keeps the old absolute stop, so it risks more than planned)")

print("\nE) Real data: same sizing, with and without stops")
print(
    f"{'set-up':<22}{'final equity':>14}{'return':>9}{'max DD':>8}{'trades':>8}{'stop exits':>12}{'cancelled':>11}"
)
runs = {}
for label, stops in [("risk 2%, stops ON", True), ("risk 2%, stops OFF", False)]:
    setup_logging(level=logging.WARNING)
    res = run_backtest(symbol, df, MACrossover(10, 30), sizing="risk", use_stops=stops)
    runs[label] = res
    mm = res.metrics
    print(
        f"{label:<22}{mm.final_equity:>14,.2f}{mm.total_return:>9.2%}{mm.max_drawdown:>8.2%}"
        f"{mm.num_trades:>8}{len(res.stop_fills):>12}{res.cancelled_entries:>11}"
    )
on = runs["risk 2%, stops ON"]
print("\nEvery stop exit on the real data (stop level comes from the buy it protects):")
print(f"{'date':<12}{'stop':>9}{'bar open':>10}{'bar low':>9}{'fill price':>12}")
last_stop = None
for f in on.fills:
    if f.side.value == "BUY":
        last_stop = f.stop_price
    elif any(f is x for x in on.stop_fills):
        row = df[df["date"].dt.date == f.date].iloc[0]
        print(f"{f.date!s:<12}{last_stop:>9.2f}{row.open:>10.2f}{row.low:>9.2f}{f.price:>12.2f}")
print(
    "The fill is a little below the stop (slippage), or at the open when the bar gapped through it."
)

title("Chunk 17: daily loss limit (a circuit breaker, unlike the kill switch)")


class PlanAt(Strategy):
    """Buy signals at the given day indexes (0 = 2024-01-01)."""

    def __init__(self, *indexes):
        self.days = {date(2024, 1, 1) + timedelta(days=i) for i in indexes}

    def on_bar(self, bar):
        return SignalEvent(bar.symbol, bar.date, SignalType.LONG) if bar.date in self.days else None


loss_day = [
    (100, 101, 99.5, 100),
    (80, 81, 79, 80),
    (80, 81, 79.5, 80),
    (80, 81, 79.5, 80),
    (80, 81, 79.5, 80),
]
print(
    "Story: 200 shares bought at 100 (equity 100,000 at that close). The next bar GAPS OPEN to 80:"
)
print("the stop exits at 80, equity falls to 96,000 = down 4.00% on the day, limit is 3%.")
print(
    "Buy signals arrive at the close of that loss day (index 22) and of the day after (index 23).\n"
)
for label, limit in [("limit ON (3%)", 0.03), ("limit OFF", None)]:
    quiet_log("data/story17.log")
    res = run_backtest(
        "X",
        make_bars(loss_day),
        PlanAt(20, 22, 23),
        broker=SimBroker(0, 0, 0),
        sizing="risk",
        risk=RiskManager(daily_loss_limit=limit),
    )
    print(f"{label}:")
    for f in res.fills:
        tag = (
            "  <- stop exit (sells are always allowed)"
            if any(f is x for x in res.stop_fills)
            else ""
        )
        print(f"  {f.date}  {f.side.value:<4} {f.quantity} @ {f.price:.2f}{tag}")
    print(
        f"  days limit hit: {[str(d) for d in res.daily_limit_days]}   buys blocked: {res.daily_limit_blocked}"
    )
    if limit:
        lines = Path("data/story17.log").read_text(encoding="utf-8").splitlines()
        for ln in lines:
            if "daily_limit_hit" in ln or ('"risk_decision"' in ln and '"approved": false' in ln):
                print("  log:", ln[:170])
    print()
print(
    "With the limit ON the buy decided on the loss day is rejected, and the next day's buy is allowed"
)
print(
    "again with no human action. With it OFF, that first buy goes through and fills a day earlier."
)

print(
    "\nSame idea, real data (RELIANCE.NS 2024, risk sizing with stops). Worst day was -1.41% (2024-06-04):"
)
print(f"{'daily limit':<14}{'final equity':>14}{'days hit':>10}{'buys blocked':>14}")
for label, limit in [("3% (default)", 0.03), ("1%", 0.01), ("off", None)]:
    setup_logging(level=logging.WARNING)
    res = run_backtest(
        symbol, df, MACrossover(10, 30), sizing="risk", risk=RiskManager(daily_loss_limit=limit)
    )
    hit = ", ".join(str(d) for d in res.daily_limit_days) or "-"
    print(
        f"{label:<14}{res.metrics.final_equity:>14,.2f}{len(res.daily_limit_days):>10}{res.daily_limit_blocked:>14}   {hit}"
    )
print(
    "On this data the limit rarely matters: no buy signal fell on a bad day, so nothing was blocked."
)
print("\nKill switch vs daily limit:  kill switch = emergency stop, a person must reset();")
print("daily limit = circuit breaker, only that day's buys are blocked and it lifts by itself.")

title("Chunk 18: trade log CSV (one row per trade)")


class ScriptedSignals(Strategy):
    """Emits the given signals on the given day indexes (0 = 2024-01-01)."""

    def __init__(self, plan):
        self.plan = {date(2024, 1, 1) + timedelta(days=i): kind for i, kind in plan.items()}

    def on_bar(self, bar):
        kind = self.plan.get(bar.date)
        return SignalEvent(bar.symbol, bar.date, kind) if kind else None


print("A) Three hand-checkable trades (200 shares bought at 100, planned stop 96, zero costs):\n")
cases = [
    ("normal stop (exit 96)", [(100, 101, 99.5, 100), (99, 100, 95, 96)], {20: SignalType.LONG}),
    ("gap down (exit 90)", [(100, 101, 99.5, 100), (90, 91, 88, 89)], {20: SignalType.LONG}),
    ("strategy exit (sold at open 99)", [(100, 101, 99.5, 100), (99, 100, 95, 96)],
     {20: SignalType.LONG, 21: SignalType.EXIT}),
]  # fmt: skip
print(f"{'case':<34}{'exit':>6}{'reason':>8}{'bars':>6}{'net P&L':>10}{'R':>8}{'actual risk':>13}")
for label, tail, plan in cases:
    setup_logging(level=logging.WARNING)
    res = run_backtest("X", make_bars(tail + [(96, 97, 95, 96)]), ScriptedSignals(plan),
                       broker=SimBroker(0, 0, 0), sizing="risk")  # fmt: skip
    (t,) = build_trades(res, {"X": 96.0}, 100_000)
    print(
        f"{label:<34}{t.exit_price:>6.0f}{t.exit_reason:>8}{t.holding_days:>6}{t.net_pnl:>10,.0f}"
        f"{t.r_multiple:>8.2f}{t.actual_risk_pct:>12.2f}%"
    )
print(
    "R = net P&L / the rupees the stop put at risk (800). -1R = lost exactly the plan; the gap lost 2.5x the plan."
)

print("\nB) Real data: the file written by run_backtest.py (selected columns):")
setup_logging(level=logging.WARNING)
real = run_backtest(symbol, df, MACrossover(10, 30), sizing="risk")
real_trades = build_trades(real, {symbol: float(df["close"].iloc[-1])}, INITIAL)
path = cli.default_trade_log_path(symbol, start, end)
write_trade_log(real_trades, path)
print(f"written to {path}\n")
print(
    f"{'entry date':<12}{'entry':>9}{'qty':>5}{'stop':>9}{'exit':>9}{'reason':>8}{'bars':>6}"
    f"{'net P&L':>10}{'R':>7}{'risk%':>7}"
)
for t in real_trades:
    print(
        f"{t.entry_date!s:<12}{t.entry_price:>9.2f}{t.quantity:>5}{t.stop_price:>9.2f}{t.exit_price:>9.2f}"
        f"{t.exit_reason:>8}{t.holding_days:>6}{t.net_pnl:>10,.2f}{t.r_multiple:>7.2f}{t.actual_risk_pct:>7.2f}"
    )
print(
    f"\nCheck: CSV net P&L sum {sum(t.net_pnl for t in real_trades):,.2f} == closed-trade P&L sum "
    f"{sum(real.portfolio.closed_trades):,.2f}"
)
print("Every stop exit is a bit worse than -1R: slippage and costs push the loss past the plan.")

title("Chunk 19a: several symbols, one portfolio, one shared cash balance")


def ohlc_frame(rows):
    data = [(date(2024, 1, 1) + timedelta(days=i), *r, 100) for i, r in sorted(rows.items())]
    out = pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "volume"])
    return out.assign(date=lambda d: pd.to_datetime(d["date"]))


def plans_for(plans):
    return lambda sym: ScriptedSignals({i: k for i, k in plans.get(sym, {}).items()})


L, X = SignalType.LONG, SignalType.EXIT
A19 = {
    0: (100, 101, 99, 100),
    1: (102, 106, 101, 105),
    2: (105, 111, 104, 110),
    3: (108, 109, 107, 108),
    4: (108, 109, 107, 108),
}
B19 = {
    0: (50, 51, 49, 50),
    1: (50, 53, 49, 52),
    2: (53, 56, 52, 55),
    3: (55, 57, 54, 56),
    4: (57, 58, 56, 57),
}
setup_logging(level=logging.WARNING)

print("A) Two symbols, hand-checkable (zero costs, 10% of equity per entry, 100,000 start)")
print("   A: buy signal day 0, exit signal day 2.   B: buy signal day 1, exit signal day 3.\n")
r = run_portfolio(
    {"A": ohlc_frame(A19), "B": ohlc_frame(B19)},
    plans_for({"A": {0: L, 2: X}, "B": {1: L, 3: X}}),
    broker=SimBroker(0, 0, 0),
)
for f in r.fills:
    print(f"  {f.date}  {f.symbol}  {f.side.value:<4} {f.quantity:>3} @ {f.price:.0f}")
print("  equity per DATE (one point per date, not per bar):")
print("   ", [f"{d:%d}: {e:,.0f}" for d, e in r.portfolio.equity_curve])
print(
    f"  closed-trade P&L {r.portfolio.closed_trades}   hand check: A (108-102) x 100 = 600, B (57-53) x 192 = 768"
)
print(f"  final cash {r.portfolio.cash:,.0f}  (100,000 + 600 + 768 = 101,368)")

print(
    "\nB) Shared cash: both buy on the same date but cash covers only one (all-in sizing, 10,000 start)"
)
flat_a = {i: (100, 101, 99, 100) for i in range(4)}
flat_b = {i: (50, 51, 49, 50) for i in range(4)}
log_path = "data/story19.log"
setup_logging(log_path)
for h in logging.getLogger("engine").handlers:
    if not isinstance(h, logging.FileHandler):
        h.setLevel(logging.WARNING)
r = run_portfolio({"A": ohlc_frame(flat_a), "B": ohlc_frame(flat_b)}, plans_for({"A": {0: L}, "B": {0: L}}),
                  initial_cash=10_000, broker=SimBroker(0, 0, 0), position_fraction=1.0,
                  risk=RiskManager(max_position_pct=1.0, max_total_invested=None))  # fmt: skip
for ln in Path(log_path).read_text(encoding="utf-8").splitlines():
    if '"risk_decision"' in ln:
        d = __import__("json").loads(ln)["data"]
        print(f"  {d['symbol']}: approved={d['approved']}  {d['reason']}")
print(
    f"  fills: {[(f.symbol, f.quantity) for f in r.fills]}   (without the reservation, B's buy was approved too"
)
print("  and the run crashed with: ValueError: buy costs 9800.00 but cash is 200.00)")

print("\nC) A symbol with no bar on a date (A is missing day 2) while we hold it")
a_missing = {i: row for i, row in A19.items() if i != 2}
setup_logging(log_path)
for h in logging.getLogger("engine").handlers:
    if not isinstance(h, logging.FileHandler):
        h.setLevel(logging.WARNING)
r = run_portfolio(
    {"A": ohlc_frame(a_missing), "B": ohlc_frame(B19)},
    plans_for({"A": {0: L, 1: X}}),
    broker=SimBroker(0, 0, 0),
)
print(
    "  fills:",
    [(f.side.value, f.price, str(f.date)[5:]) for f in r.fills],
    " <- the sell waited for A's next bar (day 3)",
)
eq = dict(r.portfolio.equity_curve)
print(
    f"  equity day 1 = {eq[date(2024, 1, 2)]:,.0f}, day 2 = {eq[date(2024, 1, 3)]:,.0f}: A is valued at its last close (stale)"
)
print(
    "  log:",
    next(
        ln for ln in Path(log_path).read_text(encoding="utf-8").splitlines() if "missing_bar" in ln
    )[:140],
)

print("\nD) No look-ahead across symbols: scramble B's bars from day 3, compare with the original")
wild = {**B19, 3: (900, 950, 100, 500), 4: (900, 950, 100, 500)}
setup_logging(level=logging.WARNING)
r1 = run_portfolio(
    {"A": ohlc_frame(A19), "B": ohlc_frame(B19)},
    plans_for({"A": {0: L, 2: X}, "B": {1: L, 3: X}}),
    broker=SimBroker(0, 0, 0),
)
r2 = run_portfolio(
    {"A": ohlc_frame(A19), "B": ohlc_frame(wild)},
    plans_for({"A": {0: L, 2: X}, "B": {1: L, 3: X}}),
    broker=SimBroker(0, 0, 0),
)
print(
    f"  equity before day 3 identical: {r1.portfolio.equity_curve[:3] == r2.portfolio.equity_curve[:3]}; "
    f"after: {[round(e) for _, e in r1.portfolio.equity_curve[3:]]} vs {[round(e) for _, e in r2.portfolio.equity_curve[3:]]}"
)

print(
    "\nE) Regression check: the single-symbol run still goes through the new loop and gives the old answer"
)
setup_logging(level=logging.WARNING)
old = run_backtest(symbol, df, MACrossover(10, 30), sizing="risk")
print(
    f"  {symbol} risk sizing: final equity {old.metrics.final_equity:,.2f} (Chunk 18: 97,350.46), "
    f"{old.metrics.num_trades} trades, {len(old.stop_fills)} stop exits"
)

title("Chunk 19b: portfolio-level caps and fair allocation")
import json as _json


def calm_frame(price, rng, n=24):
    return ohlc_frame({i: (price, price + rng / 2, price - rng / 2, price) for i in range(n)})


def run_logged(frames, plans, **kw):
    quiet_log("data/story19b.log")
    res = run_portfolio(frames, plans_for(plans), broker=SimBroker(0, 0, 0), **kw)
    events = [
        _json.loads(x) for x in Path("data/story19b.log").read_text(encoding="utf-8").splitlines()
    ]
    return res, events


def show_decisions(events):
    for e in events:
        if e["event"] == "buy_ranking":
            vol = {
                s: (f"{v:.0%}" if v is not None else "n/a")
                for s, v in e["data"]["volatility"].items()
            }
            print(f"  ranking ({e['data']['rule']}): {e['data']['order']}   volatility {vol}")
        if e["event"] == "risk_decision" and "symbol" in e["data"]:
            d = e["data"]
            print(
                f"    {d['symbol']}: {'approved' if d['approved'] else 'REJECTED'}  {d['reason']}"
            )


four = {
    "A": calm_frame(100, 4),
    "B": calm_frame(100, 2),
    "C": calm_frame(50, 2),
    "D": calm_frame(200, 2),
}
all_buy = {s: {20: L} for s in "ABCD"}
print("A) Four symbols all signal a buy on the same date; the portfolio allows 3 open positions.")
print("   Volatility = ATR / close: D 1%, B 2%, A 4%, C 4% (A and C tie, alphabetical decides).\n")
res, ev = run_logged(four, all_buy)
show_decisions(ev)
print(f"  -> bought: {sorted((f.symbol, f.quantity) for f in res.fills)}")
alpha, _ = run_logged(four, all_buy, buy_priority=lambda c: (c.symbol,))
print(
    f"  for comparison, plain alphabetical order would have bought {sorted(f.symbol for f in alpha.fills)}"
    " and shut out D, the calmest stock."
)

print("\nB) Pending buys count: A and B are already held; C and D signal two days later (cap 3)")
res, ev = run_logged(four, {"A": {20: L}, "B": {20: L}, "C": {22: L}, "D": {22: L}})
late = [e for e in ev if e["event"] == "risk_decision" and e["data"]["date"] == "2024-01-23"]
for e in late:
    d = e["data"]
    print(f"    {d['symbol']}: {'approved' if d['approved'] else 'REJECTED'}  {d['reason']}")
print("  D takes the last slot (it is still only PENDING), which is enough to turn C away.")

print("\nC) Total invested cap 15%: two equally volatile symbols, 10% of equity each is requested")
pair = {"A": calm_frame(100, 2), "B": calm_frame(50, 1)}
res, ev = run_logged(
    pair,
    {"A": {20: L}, "B": {20: L}},
    risk=RiskManager(max_total_invested=0.15, max_open_positions=None),
)
show_decisions(ev)
print(
    "  A reserves 100 x 100 x 1.02 = 10,200; room left = 15,000 - 10,200 = 4,800 = 96 shares of B at 50."
)

print(
    "\nD) A loss in one symbol blocks a buy in another on the same date (daily loss limit, portfolio-wide)"
)
a = ohlc_frame({0: (100, 101, 99, 100), 1: (100, 101, 79, 80), 2: (80, 81, 79, 80)})
b = ohlc_frame({i: (50, 51, 49, 50) for i in range(3)})
res, ev = run_logged({"A": a, "B": b}, {"A": {0: L}, "B": {1: L}}, position_fraction=0.2)
hit = next(e["data"] for e in ev if e["event"] == "daily_limit_hit")
print(
    f"  A fell 20% on day 1: equity {hit['start_equity']:,.0f} -> {hit['equity']:,.0f} (-{hit['loss_pct']}%, limit {hit['limit_pct']:g}%)"
)
show_decisions([e for e in ev if e["event"] == "risk_decision" and e["data"].get("symbol") == "B"])

print("\nE) Regression: the single-symbol real run is unchanged")
setup_logging(level=logging.WARNING)
old = run_backtest(symbol, df, MACrossover(10, 30), sizing="risk")
print(
    f"  {symbol}: final equity {old.metrics.final_equity:,.2f} (Chunk 18: 97,350.46), {old.metrics.num_trades} trades,"
    f" {len(old.stop_fills)} stop exits"
)

title("Chunk 19c: several symbols from the command line (runner + summary)")
from engine.runner import RunConfig, run_config
from engine.summary import summarize

print(
    "The CLI is now thin: it calls engine.runner.run_config (ingest, load, quality, engine, trades) and prints"
)
print(
    "engine.summary.summarize. Here the same two calls on the symbols stored in the database (offline):\n"
)
stored = [
    s
    for s in ("RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS")
    if s in {r[0] for r in sqlite3.connect(DB).execute("SELECT DISTINCT symbol FROM bars")}
]
if len(stored) >= 2:
    setup_logging(level=logging.WARNING)
    run_out = run_config(
        RunConfig(symbols=tuple(stored), start=start, end=end, db=DB, offline=True)
    )
    sm = summarize(run_out)
    print(
        f"{'symbol':<14}{'trades':>7}{'win rate':>10}{'net P&L':>12}{'exposure':>10}{'buy&hold':>10}"
    )
    for r in sm.symbols:
        print(
            f"{r.symbol:<14}{r.trades:>7}{r.win_rate:>10.0%}{r.net_pnl:>12,.2f}{r.exposure:>10.0%}{r.buy_and_hold:>10.2%}"
        )
    net = sum(r.net_pnl for r in sm.symbols)
    unreal = sum(r.unrealised_pnl for r in sm.symbols)
    print(
        f"\nCheck: closed net P&L {net:,.2f} + unrealised {unreal:,.2f} = {net + unreal:,.2f};"
        f" final equity - start = {sm.metrics.final_equity - 100_000:,.2f}"
    )
    print(
        f"Portfolio: final equity {sm.metrics.final_equity:,.2f}, return {sm.metrics.total_return:.2%}, "
        f"max drawdown {sm.metrics.max_drawdown:.2%}, {sm.metrics.num_trades} closed trades"
    )
else:
    print(
        "(store at least two symbols first: run_backtest.py RELIANCE.NS TCS.NS HDFCBANK.NS INFY.NS)"
    )

title("Chunk 24a: the HTTP API (src/api), called in-process here")
from fastapi.testclient import TestClient

from api.main import create_app

web = TestClient(create_app(DB))
print("GET /api/symbols ->", [(s["symbol"], s["rows"]) for s in web.get("/api/symbols").json()])
resp = web.post("/api/backtest", json={"symbols": [symbol], "start": start, "end": end})
data = resp.json()
print(f"POST /api/backtest -> HTTP {resp.status_code}; keys: {sorted(data)}")
print(
    f"  final equity {data['metrics']['final_equity']:,.2f}, {len(data['trades'])} trades,"
    f" {len(data['equity_curve'])} equity points  (same as the CLI: it calls the same engine function)"
)
bad = web.post("/api/backtest", json={"symbols": [symbol], "start": end, "end": start, "cash": -1})
print(f"bad input -> HTTP {bad.status_code}: {bad.json()['detail']}")
dq = web.get(f"/api/data-quality/{symbol}").json()
print(
    f"GET /api/data-quality/{symbol} -> {dq['rows']} rows, {dq['errors']} errors, {dq['warnings']} warnings"
)
print(
    "Start the real server with: .venv/Scripts/python -m uvicorn api.main:app --reload   (docs at /docs)"
)

title("Chunk 24b: the React panel and its one new backend setting (risk per trade %)")
print(
    "The panel (frontend/) only collects settings and displays what the API returns. Its 'Risk per trade' box"
)
print(
    "needed a backend setting, so risk_per_trade_pct now exists in the engine, the API and the CLI (default 2)."
)
print(
    f"{symbol}, risk sizing. Quantity bought at the first signal depends on the risk % only when the per-symbol cap"
)
print("(default 20%) does not bind first, so the second block lifts the cap to 100%:\n")
print(f"{'risk %':>8}{'cap %':>7}{'first buy (shares)':>20}{'final equity':>16}")
for cap in (20, 100):
    for risk_pct in (2.0, 1.0, 0.5):
        body = {
            "symbols": [symbol],
            "start": start,
            "end": end,
            "risk_per_trade_pct": risk_pct,
            "max_position_pct": cap,
        }
        got = web.post("/api/backtest", json=body).json()
        print(
            f"{risk_pct:>8g}{cap:>7}{got['trades'][0]['quantity']:>20}{got['metrics']['final_equity']:>16,.2f}"
        )
print(
    "\nRun it in the browser: terminal 1 'python -m uvicorn api.main:app --reload', terminal 2 'cd frontend', 'npm install',"
)
print("'npm run dev', then open http://localhost:5173")

title("Chunk 20: chart data from the engine (the panel draws it; nothing is plotted here)")
from engine.chart_data import build_chart_data

chart_out = (
    run_config(RunConfig(symbols=tuple(stored), start=start, end=end, db=DB, offline=True))
    if stored
    else None
)
if chart_out:
    cd = build_chart_data(chart_out)
    peak_dd = max(v for _, v in cd.drawdown)
    print(
        f"{len(stored)} symbol(s); equity {len(cd.equity)} points, drawdown {len(cd.drawdown)} points; "
        f"deepest drawdown {peak_dd:.2%} (metric: {chart_out.result.metrics.max_drawdown:.2%})"
    )
    worst_day, worst = max(cd.drawdown, key=lambda p: p[1])
    print(f"deepest point on {worst_day}")
    for sym, sc in cd.symbols.items():
        print(
            f"\n{sym}: {len(sc.price)} price bars, {len(sc.markers)} trade markers (date, side, qty, fill price, reason)"
        )
        for m in sc.markers[:4]:
            print(f"   {m.date}  {m.side:<4} {m.quantity:>3} @ {m.price:>9.2f}  {m.reason}")
        if len(sc.markers) > 4:
            print(f"   ... {len(sc.markers) - 4} more")
    print(
        "\nThe same data is in the API response under 'chart'; the panel draws the candles and arrows with"
    )
    print(
        "lightweight-charts and the equity and drawdown with Recharts (open http://localhost:5173 after starting both)."
    )

title("Chunk 21: out-of-sample check (choose on one period, test on a later one)")
import math
import tempfile

from engine.data.ingest import ingest as demo_ingest
from engine.out_of_sample import OOSConfig, Window, run_out_of_sample

print(
    "A) The leak test, with a synthetic two-year price path (so you can see the logic, not market luck)"
)


def synthetic_db(closes):
    path = Path(tempfile.mkdtemp()) / "oos_demo.db"
    idx = pd.date_range("2023-01-01", periods=len(closes))
    frame_ = pd.DataFrame({"open": closes, "high": [c + 1 for c in closes], "low": [c - 1 for c in closes],
                           "close": closes, "volume": 100}, index=idx)  # fmt: skip
    demo_ingest("X.NS", "2023-01-01", "2030-01-01", path, fetch=lambda *a: frame_)
    return path


train_year = [100 + 12 * math.sin(i / 12) + 8 * math.sin(i / 37) + 0.03 * i for i in range(365)]
real_test_year = [
    100 + 12 * math.sin(i / 12) + 8 * math.sin(i / 37) + 0.03 * i for i in range(365, 730)
]
scrambled_test_year = [
    150 + 12 * math.sin(i / 3) for i in range(365)
]  # a very different second year
setup_logging(level=logging.CRITICAL)


def oos_for(test_year):
    cfg = OOSConfig(RunConfig(symbols=("X.NS",), sizing="fixed", db=str(synthetic_db(train_year + test_year)), offline=True),
                    Window("2023-01-01", "2024-01-01"), Window("2024-01-01", "2025-01-01"))  # fmt: skip
    return run_out_of_sample(cfg)


a, b = oos_for(real_test_year), oos_for(scrambled_test_year)
print(
    f"  same training year, two different test years -> chosen pair: {a.best.short}/{a.best.long} and {b.best.short}/{b.best.long}"
)
print(
    f"  in-sample Sharpe of the chosen pair:  {a.best.metrics.sharpe:.2f} and {b.best.metrics.sharpe:.2f}  (identical: the test year cannot reach it)"
)
print(
    f"  out-of-sample Sharpe:                 {a.out_of_sample.result.metrics.sharpe:.2f} and {b.out_of_sample.result.metrics.sharpe:.2f}  (this is what changed)"
)

print("\nB) Real data, one stock: RELIANCE.NS, choose on 2023, test on 2024")
if "RELIANCE.NS" in stored:
    r = run_out_of_sample(OOSConfig(RunConfig(symbols=("RELIANCE.NS",), db=DB, offline=True),
                                    Window("2023-01-01", "2024-01-01"), Window("2024-01-01", "2025-01-01")))  # fmt: skip
    print(
        "  grid (best first): "
        + ", ".join(f"{g.short}/{g.long} ({g.metrics.sharpe:.2f})" for g in r.grid[:4])
        + ", ..."
    )
    print(
        f"  chosen {r.best.short}/{r.best.long}: in-sample Sharpe {r.best.metrics.sharpe:.2f} on {r.best.metrics.num_trades} closed trade(s),"
        f" out-of-sample {r.out_of_sample.result.metrics.sharpe:.2f}"
    )
    print(
        f"  median in-sample Sharpe of the grid {r.grid_median_sharpe:.2f}; warnings: {len(r.warnings)}"
    )
    for w in r.warnings:
        print("   -", w[:110])
    print(
        "  Run it yourself: .venv/Scripts/python scripts/out_of_sample.py RELIANCE.NS   (or the Out-of-sample tab in the panel)"
    )
else:
    print("  (run scripts/out_of_sample.py RELIANCE.NS once to download 2023)")

title("Chunk 22: volatility-based slippage (flat model is still the default)")
print(
    "flat: slippage = 0.05% of the price.   vol: slippage = max(0.05%, k x ATR/close), so it grows with volatility.\n"
)
print("A) The rule by hand (k = 0.05):")
from engine.execution.sim_broker import SimBroker as _SimBroker

demo_broker = _SimBroker(slippage_mode="vol", vol_k=0.05)
for vol_pct in (0.5, 1.0, 2.0, 4.0):
    rate = demo_broker.slippage_rate(vol_pct / 100)
    print(
        f"   stock moves {vol_pct:>3}% a day (ATR/close) -> 0.05 x {vol_pct}% = {0.05 * vol_pct:.3f}%  -> slippage {rate:.3%}"
        f"   (a buy at 100 fills at {100 * (1 + rate):.3f})"
    )
print(
    "   below 1% a day the 0.05% floor wins, so a quiet stock is never cheaper than under the flat model.\n"
)
print("B) Same strategy, same data, three slippage settings:")
print(f"{'model':<26}{'final equity':>14}{'slippage paid':>15}")
setup_logging(level=logging.CRITICAL)
for label, mode, k in [
    ("flat 0.05%", "flat", 0.05),
    ("volatility, k = 0.05", "vol", 0.05),
    ("volatility, k = 0.20", "vol", 0.20),
]:
    o = run_config(
        RunConfig(
            symbols=(symbol,),
            start=start,
            end=end,
            db=DB,
            offline=True,
            slippage=mode,
            slippage_k=k,
        )
    )
    print(f"{label:<26}{o.result.metrics.final_equity:>14,.2f}{o.result.slippage_paid:>15,.2f}")
print(
    "\nSlippage is already inside the fill prices (so P&L and the trade log include it); 'slippage paid' is what it cost."
)
print(
    "The volatility used is the ATR at the PREVIOUS close over the previous close: nothing from the bar being filled."
)
