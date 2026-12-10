import importlib.util
import logging
import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from engine.data.ingest import ingest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("run_backtest", ROOT / "scripts" / "run_backtest.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)

ZIGZAG = [10, 10, 10, 12, 14, 14, 10, 10, 10, 12, 14, 16, 16, 12, 10, 10, 12, 14, 14, 10]


@pytest.fixture(autouse=True)
def close_handlers():
    yield
    root = logging.getLogger("engine")
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "m.db"
    idx = pd.date_range("2024-01-01", periods=len(ZIGZAG))
    df = pd.DataFrame(
        {"open": ZIGZAG, "high": [c + 1 for c in ZIGZAG], "low": [c - 1 for c in ZIGZAG],
         "close": ZIGZAG, "volume": 100},
        index=idx,
    )  # fmt: skip
    ingest("X.NS", "2024-01-01", "2024-03-01", path, fetch=lambda *a: df)
    return path


def run(db, tmp_path, *extra, symbol="X.NS"):
    args = [symbol, "--db", str(db), "--offline", "--end", "2024-03-01",
            "--short", "2", "--long", "3", "--log-file", str(tmp_path / "run.log"), *extra]  # fmt: skip
    return cli.main(args)


def test_normal_run_prints_report_and_writes_log(db, tmp_path, capsys):
    assert run(db, tmp_path) == 0
    out = capsys.readouterr().out
    assert "Final equity" in out and "X.NS" in out and "BUY" in out and "SELL" in out
    assert (tmp_path / "run.log").read_text(encoding="utf-8").strip()


def test_no_data_for_symbol_is_a_clear_error(db, tmp_path, capsys):
    assert run(db, tmp_path, symbol="NOPE.NS") == 1
    assert "no data for NOPE.NS" in capsys.readouterr().err


def test_missing_database_is_a_clear_error(tmp_path, capsys):
    assert run(tmp_path / "absent.db", tmp_path) == 1
    assert "no database" in capsys.readouterr().err


def test_bad_data_in_the_database_is_refused_without_a_traceback(db, tmp_path, capsys):
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO bars VALUES ('X.NS','2024-02-01',100,90,99,95,10)")  # high < low
    assert run(db, tmp_path) == 1
    assert "bad data" in capsys.readouterr().err


def test_invalid_windows_are_a_clear_error(db, tmp_path, capsys):
    assert run(db, tmp_path, "--short", "30", "--long", "10") == 1
    assert "--short" in capsys.readouterr().err


def test_two_identical_runs_give_identical_output_and_logs(db, tmp_path, capsys):
    outputs, logs = [], []
    for _ in range(2):
        assert run(db, tmp_path) == 0
        outputs.append(capsys.readouterr().out)
        logs.append((tmp_path / "run.log").read_bytes())
    assert outputs[0] == outputs[1] and logs[0] == logs[1]
