"""Structured logging: one JSON line per event or decision, plus a readable console copy.

No wall-clock timestamps in v0: entries carry the bar date instead (via `log_event`), so two
runs on the same data produce byte-identical log files. Add real timestamps in v3 (live).
Shortcut: a single log file with no rotation, fine for daily-bar backtests.
"""

import json
import logging
import sys
from pathlib import Path


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"level": record.levelname, "logger": record.name, "event": record.getMessage()}
        if data := getattr(record, "data", None):
            entry["data"] = data
        return json.dumps(entry, sort_keys=True, default=str)


class ConsoleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = getattr(record, "data", None)
        extra = " " + " ".join(f"{k}={v}" for k, v in sorted(data.items())) if data else ""
        return f"{record.levelname:<7} {record.getMessage()}{extra}"


def setup_logging(log_file: str | Path | None = None, level: int = logging.INFO) -> None:
    """Configure the 'engine' logger only. Safe to call twice: old handlers are replaced."""
    root = logging.getLogger("engine")
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)
    root.propagate = False
    console = logging.StreamHandler(sys.stdout)  # stdout, so output order matches print()
    console.setFormatter(ConsoleFormatter())
    root.addHandler(console)
    if log_file is not None:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        file = logging.FileHandler(log_file, mode="w", encoding="utf-8")  # fresh file per run
        file.setFormatter(JsonFormatter())
        root.addHandler(file)


def log_event(logger: logging.Logger, event: str, **fields: object) -> None:
    """Log a named event with structured fields (e.g. date, symbol, price)."""
    logger.info(event, extra={"data": fields})
