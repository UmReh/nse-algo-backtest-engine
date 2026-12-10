from pathlib import Path

import pandas as pd
import pytest

from engine.data.ingest import ingest
from engine.runner import RunConfig, RunError, run_config
from test_engine import ZIGZAG


def make_db(path: Path, series: dict[str, list[float]]) -> Path:
    """A database with one symbol per entry, daily bars from 2024-01-01 (range +/- 1 around the close)."""
    for symbol, closes in series.items():
        idx = pd.date_range("2024-01-01", periods=len(closes))
        df = pd.DataFrame(
            {"open": closes, "high": [c + 1 for c in closes], "low": [c - 1 for c in closes],
             "close": closes, "volume": 100},
            index=idx,
        )  # fmt: skip
        ingest(symbol, "2024-01-01", "2024-03-01", path, fetch=lambda *a, df=df: df)
    return path


@pytest.fixture
def two_symbol_db(tmp_path):
    return make_db(tmp_path / "m.db", {"X.NS": ZIGZAG, "Y.NS": [c * 5 for c in ZIGZAG]})


def config(db, **kw) -> RunConfig:
    base = {"symbols": ("X.NS", "Y.NS"), "end": "2024-03-01", "short": 2, "long": 3,
            "sizing": "fixed", "db": str(db), "offline": True}  # fmt: skip
    return RunConfig(**{**base, **kw})


def test_run_returns_bars_trades_and_warnings_for_every_symbol(two_symbol_db):
    out = run_config(config(two_symbol_db))
    assert out.result.symbols == ["X.NS", "Y.NS"]
    assert set(out.bars) == set(out.warnings) == {"X.NS", "Y.NS"}
    assert (
        len(out.bars["X.NS"]) == len(ZIGZAG) and out.downloaded == {}
    )  # offline: nothing downloaded
    assert {t.symbol for t in out.trades} == {"X.NS", "Y.NS"}
    assert (
        out.warnings["X.NS"] and out.warnings["X.NS"][0].kind
    )  # ZIGZAG has big moves: warnings, not errors


def test_duplicate_symbols_are_run_once(two_symbol_db):
    out = run_config(config(two_symbol_db, symbols=("X.NS", "X.NS", "Y.NS")))
    assert out.config.symbols == ("X.NS", "Y.NS") and out.result.symbols == ["X.NS", "Y.NS"]


def test_single_symbol_through_the_runner_equals_the_engine_directly(two_symbol_db):
    from engine.engine import run_backtest
    from engine.strategy.ma_crossover import MACrossover

    out = run_config(config(two_symbol_db, symbols=("X.NS",)))
    direct = run_backtest("X.NS", out.bars["X.NS"], MACrossover(2, 3), sizing="fixed")
    assert out.result.fills == direct.fills
    assert out.result.portfolio.equity_curve == direct.portfolio.equity_curve


def test_errors_are_one_line_run_errors_that_name_the_problem(two_symbol_db, tmp_path):
    with pytest.raises(RunError, match="no data for NOPE.NS between"):
        run_config(config(two_symbol_db, symbols=("X.NS", "NOPE.NS")))
    with pytest.raises(RunError, match="no database at"):
        run_config(config(tmp_path / "absent.db"))
    with pytest.raises(RunError, match="at least one symbol"):
        run_config(config(two_symbol_db, symbols=()))
    with pytest.raises(RunError, match="invalid setting"):
        run_config(config(two_symbol_db, short=30, long=10))
    with pytest.raises(RunError, match="invalid setting"):
        run_config(config(two_symbol_db, max_invested=2.0))


def test_bad_data_in_one_symbol_stops_the_run_and_names_it(tmp_path):
    import sqlite3

    db = make_db(tmp_path / "m.db", {"X.NS": ZIGZAG, "Y.NS": ZIGZAG})
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO bars VALUES ('Y.NS','2024-02-05',100,90,99,95,10)"
        )  # high below low
    with pytest.raises(RunError, match="bad data for Y.NS"):
        run_config(config(db))


def test_download_step_reports_rows_per_symbol_and_wraps_failures(tmp_path, monkeypatch):
    calls = []

    def fake_ingest(symbol, start, end, db):
        calls.append(symbol)
        if symbol == "BAD.NS":
            raise OSError("boom")
        make_db(Path(db), {symbol: ZIGZAG})
        return len(ZIGZAG)

    monkeypatch.setattr("engine.runner.ingest", fake_ingest)
    out = run_config(config(tmp_path / "m.db", symbols=("A.NS", "B.NS"), offline=False))
    assert out.downloaded == {"A.NS": len(ZIGZAG), "B.NS": len(ZIGZAG)} and calls == [
        "A.NS",
        "B.NS",
    ]
    with pytest.raises(RunError, match="download failed for BAD.NS: boom"):
        run_config(config(tmp_path / "m2.db", symbols=("BAD.NS",), offline=False))


# ------------------------------------------------------------ slippage setting (Chunk 22)
def test_the_slippage_setting_reaches_the_broker_and_costs_more_in_vol_mode(tmp_path):
    from test_out_of_sample import make_db as long_db
    from test_out_of_sample import wave

    db = long_db(tmp_path / "s.db", {"X.NS": wave(200)})
    shared = {"symbols": ("X.NS",), "start": "2023-01-01", "end": "2023-12-31", "sizing": "fixed"}
    flat = run_config(config(db, **shared))
    vol = run_config(config(db, **shared, slippage="vol"))
    assert flat.result.slippage_paid > 0
    assert vol.result.slippage_paid > flat.result.slippage_paid  # same trades, costlier fills
    assert vol.result.metrics.final_equity < flat.result.metrics.final_equity
    assert [f.quantity for f in vol.result.fills] == [f.quantity for f in flat.result.fills]


def test_bad_slippage_settings_are_a_run_error_before_any_download(two_symbol_db):
    with pytest.raises(RunError, match="invalid setting"):
        run_config(config(two_symbol_db, slippage="weird"))
    with pytest.raises(RunError, match="invalid setting"):
        run_config(config(two_symbol_db, slippage="vol", slippage_k=-1))
