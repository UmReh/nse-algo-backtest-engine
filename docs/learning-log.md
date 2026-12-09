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
