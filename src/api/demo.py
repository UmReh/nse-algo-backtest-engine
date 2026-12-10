"""Guards for a public deployment ("demo mode", DEMO_MODE=1). No trading logic and no engine imports.

The demo serves a small read-only database, so: downloads are refused, every run uses stored data
only, requests must stay inside the stored dates and symbols, bodies are small, and each visitor
(IP address) gets a limited number of the expensive runs per minute.

Shortcut: the rate limiter keeps its counts in this process's memory. On a serverless host each
warm instance has its own memory, so the limit is per instance, not global. It stops a loop from one
visitor hammering one instance; a hard global limit needs the host's firewall or a shared store.
"""

import os
import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import Request

MAX_BODY_BYTES = 16 * 1024  # a real request is well under 2 KB
MAX_WINDOW_PAIRS = 16  # out-of-sample grid: short windows x long windows
RATE_LIMITS = {"/api/backtest": 20, "/api/out-of-sample": 4}  # requests per minute per visitor
WINDOW_SECONDS = 60.0
MAX_TRACKED_VISITORS = 10_000
SLACK_DAYS = 5  # a request may start/end this far outside the stored dates (weekends, holidays: 1 Jan is never a trading day)


def demo_enabled() -> bool:
    return os.environ.get("DEMO_MODE") == "1"


def allowed_origins() -> list[str]:
    """Origins allowed to call the API from another site. Empty (the default) means none: the
    panel is served from the same site as the API, so it needs no CORS permission at all."""
    return [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]


def client_ip(request: Request) -> str:
    """The visitor's address. Vercel sets these headers itself (a visitor cannot choose them);
    anywhere else they can be spoofed, which only matters if you rely on the limit there."""
    for header in ("x-vercel-forwarded-for", "x-real-ip"):
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RateLimiter:
    """At most `limit` requests per `window` seconds for each key (sliding window)."""

    def __init__(
        self,
        limit: int,
        window: float = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit, self.window, self.clock = limit, window, clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = self.clock()
        if len(self._hits) > MAX_TRACKED_VISITORS:  # bound the memory a flood of addresses can use
            self._hits.clear()
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True


@dataclass(frozen=True)
class StoredRange:
    """What the database holds for the symbols a request asks about."""

    first: date  # earliest date every requested symbol has
    last: date  # latest date every requested symbol has


def range_error(stored: dict[str, tuple[str, str]], symbols: list[str], start: date, end: date):
    """A readable message when the request asks for symbols or dates the demo database lacks,
    otherwise None. `stored` maps symbol -> (first_date, last_date) as ISO strings; `end` is exclusive."""
    missing = [s for s in dict.fromkeys(symbols) if s not in stored]
    if missing:
        have = ", ".join(sorted(stored))
        return f"{', '.join(missing)} is not in the demo data. Available symbols: {have}."
    first = max(date.fromisoformat(stored[s][0]) for s in symbols)
    last = min(date.fromisoformat(stored[s][1]) for s in symbols)
    slack = timedelta(days=SLACK_DAYS)
    if start < first - slack or end > last + timedelta(days=1) + slack:
        return (
            f"The demo has data from {first.isoformat()} to {last.isoformat()}; "
            f"choose dates inside that range (you asked for {start.isoformat()} to "
            f"{end.isoformat()}, where the end date is exclusive)."
        )
    return None
