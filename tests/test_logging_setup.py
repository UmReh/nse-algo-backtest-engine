import json
import logging
from datetime import date

import pytest

from engine.events import MarketEvent, OrderEvent, Side
from engine.logging_setup import log_event, setup_logging
from engine.portfolio import Portfolio
from engine.risk.manager import RiskManager

log = logging.getLogger("engine.test")


@pytest.fixture(autouse=True)
def close_handlers():
    yield
    root = logging.getLogger("engine")
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()


def lines(path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def test_log_event_writes_one_json_line_with_fields(tmp_path):
    setup_logging(tmp_path / "a.log")
    log_event(log, "fill", date=date(2024, 1, 2), price=100.05)
    (line,) = lines(tmp_path / "a.log")
    assert json.loads(line) == {
        "level": "INFO",
        "logger": "engine.test",
        "event": "fill",
        "data": {"date": "2024-01-02", "price": 100.05},
    }


def test_messages_from_other_engine_modules_are_captured(tmp_path):
    setup_logging(tmp_path / "a.log")
    p = Portfolio(100_000)
    p.on_bar(MarketEvent("X", date(2024, 1, 1), 50, 50, 50, 50, 1))
    RiskManager().review(OrderEvent("X", date(2024, 1, 1), Side.BUY, 100), 50, p)
    entry = json.loads(lines(tmp_path / "a.log")[0])
    assert entry["logger"] == "engine.risk.manager" and "approved" in entry["event"]


def test_calling_setup_twice_does_not_duplicate_lines(tmp_path):
    setup_logging(tmp_path / "a.log")
    setup_logging(tmp_path / "a.log")
    log_event(log, "once")
    assert len(lines(tmp_path / "a.log")) == 1


def test_two_identical_runs_give_byte_identical_files(tmp_path):
    for name in ["one.log", "two.log"]:
        setup_logging(tmp_path / name)
        log_event(log, "bar", date=date(2024, 1, 1), close=100.0, symbol="X")
        log_event(log, "signal", symbol="X", date=date(2024, 1, 1), kind="LONG")
    assert (tmp_path / "one.log").read_bytes() == (tmp_path / "two.log").read_bytes()


def test_level_is_respected(tmp_path):
    setup_logging(tmp_path / "a.log", level=logging.WARNING)
    log_event(log, "ignored")  # INFO
    log.warning("kept")
    assert [json.loads(x)["event"] for x in lines(tmp_path / "a.log")] == ["kept"]


def test_missing_folder_is_created_and_console_is_readable(tmp_path, capsys):
    setup_logging(tmp_path / "deep" / "dir" / "a.log")
    log_event(log, "fill", price=100)
    assert (tmp_path / "deep" / "dir" / "a.log").exists()
    assert capsys.readouterr().out.strip() == "INFO    fill price=100"


def test_repeated_setup_leaves_exactly_one_console_and_one_file_handler(tmp_path):
    for _ in range(3):
        setup_logging(tmp_path / "a.log")
    handlers = logging.getLogger("engine").handlers
    assert sum(type(h) is logging.StreamHandler for h in handlers) == 1  # console
    assert sum(type(h) is logging.FileHandler for h in handlers) == 1
    assert len(handlers) == 2
