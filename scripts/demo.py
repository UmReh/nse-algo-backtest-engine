"""Manual demo, extended after every chunk so you can watch each piece work.

Usage: .venv/Scripts/python scripts/demo.py [SYMBOL] [START] [END]
Run it twice to watch ingestion stay idempotent (second run adds 0 rows).
"""

import hashlib
import logging
import sqlite3
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, "src")
from engine.data.feed import DataFeed
from engine.data.ingest import ingest
from engine.data.quality import check_bars, load_bars
from engine.events import FillEvent, MarketEvent, OrderEvent, Side
from engine.execution.sim_broker import SimBroker
from engine.logging_setup import log_event, setup_logging
from engine.metrics import compute_metrics
from engine.portfolio import Portfolio
from engine.risk.manager import ApprovedOrder, RiskManager
from engine.strategy.ma_crossover import MACrossover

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
        print(
            f"    close on decision day was {decided_close:.2f}, so the fill differs from it by"
            f" {(f.price - decided_close) * f.quantity:+.2f}"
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

title("Chunk 9: metrics on a full preview run (demo-only loop; the real engine is Chunk 11)")
INITIAL = 100_000
pf4, risk4, broker4 = Portfolio(INITIAL), RiskManager(), SimBroker()
strat, feed = MACrossover(10, 30), DataFeed(symbol, df)
while (b := feed.next_bar()) is not None:
    for f in broker4.on_bar(b):
        pf4.on_fill(f)
    pf4.on_bar(b)
    risk4.check_equity(pf4.equity)
    s = strat.on_bar(b)
    o = pf4.order_from_signal(s) if s is not None else None
    d = risk4.review(o, b.close, pf4) if o is not None else None
    if d is not None and d.approved:
        broker4.submit(d.approved)
m = compute_metrics(pf4.equity_curve, pf4.closed_trades, INITIAL)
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
logged_run("data/demo_run2.log")
h1, h2 = (
    hashlib.sha256(Path(f"data/demo_run{i}.log").read_bytes()).hexdigest()[:16] for i in (1, 2)
)
print(f"\nRun it a second time: checksum run1={h1}  run2={h2}  identical: {h1 == h2}")
