import sqlite3

import numpy as np
import pandas as pd

from engine.data.ingest import ingest


def fake_bars(dates: list[str], close: float = 100.0) -> pd.DataFrame:
    return pd.DataFrame(
        {"open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 500},
        index=pd.to_datetime(dates),
    )


def run(tmp_path, df):
    return ingest("X.NS", "2024-01-01", "2024-02-01", tmp_path / "m.db", lambda *a: df)


def count(tmp_path) -> int:
    with sqlite3.connect(tmp_path / "m.db") as conn:
        return conn.execute("SELECT COUNT(*) FROM bars").fetchone()[0]


def test_ingest_stores_rows(tmp_path):
    assert run(tmp_path, fake_bars(["2024-01-01", "2024-01-02"])) == 2
    with sqlite3.connect(tmp_path / "m.db") as conn:
        row = conn.execute("SELECT * FROM bars ORDER BY date").fetchone()
    assert row == ("X.NS", "2024-01-01", 100.0, 101.0, 99.0, 100.0, 500)


def test_ingest_twice_does_not_duplicate(tmp_path):
    df = fake_bars(["2024-01-01", "2024-01-02"])
    run(tmp_path, df)
    assert run(tmp_path, df) == 0
    assert count(tmp_path) == 2


def test_overlapping_run_adds_only_new_rows(tmp_path):
    run(tmp_path, fake_bars(["2024-01-01", "2024-01-02"]))
    assert run(tmp_path, fake_bars(["2024-01-02", "2024-01-03"])) == 1
    assert count(tmp_path) == 3


def test_existing_rows_are_not_overwritten(tmp_path):
    run(tmp_path, fake_bars(["2024-01-01"], close=100.0))
    run(tmp_path, fake_bars(["2024-01-01"], close=200.0))
    with sqlite3.connect(tmp_path / "m.db") as conn:
        assert conn.execute("SELECT close FROM bars").fetchone()[0] == 100.0


def test_rows_with_nan_are_dropped(tmp_path):
    df = fake_bars(["2024-01-01", "2024-01-02"])
    df.loc["2024-01-02", "close"] = np.nan
    assert run(tmp_path, df) == 1
    assert count(tmp_path) == 1


def test_whole_number_prices_are_stored_as_numbers_not_bytes(tmp_path):
    df = fake_bars(["2024-01-01"])
    df[["open", "high", "low", "close"]] = df[["open", "high", "low", "close"]].astype("int64")
    run(tmp_path, df)
    with sqlite3.connect(tmp_path / "m.db") as conn:
        assert conn.execute("SELECT typeof(open), typeof(close) FROM bars").fetchone() == (
            "real",
            "real",
        )


def test_a_stored_price_round_trips_exactly(tmp_path):
    df = fake_bars(["2024-01-01"], close=1460.10)
    run(tmp_path, df)
    with sqlite3.connect(tmp_path / "m.db") as conn:
        assert conn.execute("SELECT close FROM bars").fetchone()[0] == 1460.10  # exact, not approx


def test_float32_noise_from_yahoo_is_normalised_to_two_decimals(tmp_path, monkeypatch):
    noisy = 1460.0999755859375  # float32(1460.10) widened to float64, as Yahoo delivers it

    class FakeTicker:
        def __init__(self, symbol):
            pass

        def history(self, start, end, auto_adjust):
            assert auto_adjust is False
            idx = pd.to_datetime(["2024-04-05"]).tz_localize("Asia/Kolkata")
            return pd.DataFrame(
                {"Open": noisy, "High": noisy + 5, "Low": noisy - 5, "Close": noisy, "Volume": 7},
                index=idx,
            )

    monkeypatch.setattr("engine.data.ingest.yf.Ticker", FakeTicker)
    ingest("X.NS", "2024-04-01", "2024-04-10", tmp_path / "m.db")  # uses the real fetch_bars
    with sqlite3.connect(tmp_path / "m.db") as conn:
        row = conn.execute("SELECT open, high, low, close FROM bars").fetchone()
    assert row == (1460.10, 1465.10, 1455.10, 1460.10)
