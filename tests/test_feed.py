import pandas as pd
import pytest

from engine.data.feed import DataFeed

COLS = ["date", "open", "high", "low", "close", "volume"]
ROWS = [
    ("2024-01-03", 102, 106, 101, 104, 30),
    ("2024-01-01", 100, 105, 99, 102, 10),
    ("2024-01-02", 102, 106, 101, 103, 20),
]


def frame(rows=ROWS) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=COLS)
    df["date"] = pd.to_datetime(df["date"])
    return df


def test_bars_come_out_in_date_order_even_if_input_is_shuffled():
    feed = DataFeed("X", frame())
    dates = []
    while (bar := feed.next_bar()) is not None:
        dates.append(bar.date.isoformat())
    assert dates == ["2024-01-01", "2024-01-02", "2024-01-03"]


def test_no_look_ahead_nothing_public_reveals_future_bars():
    feed = DataFeed("X", frame())
    # The public surface is locked: adding a way to see the full history must fail this test.
    assert {n for n in dir(feed) if not n.startswith("_")} == {"symbol", "has_next", "next_bar"}
    last_seen = feed.next_bar()  # emit only the first bar
    assert last_seen.date.isoformat() == "2024-01-01"
    assert feed.symbol == "X"
    assert feed.has_next()


def test_returns_none_after_last_bar_and_keeps_returning_none():
    feed = DataFeed("X", frame())
    for _ in range(3):
        assert feed.next_bar() is not None
    assert not feed.has_next()
    assert feed.next_bar() is None
    assert feed.next_bar() is None


def test_error_level_bad_data_is_refused():
    bad = frame(ROWS + [("2024-01-04", 100, 90, 99, 95, 10)])  # high below low
    with pytest.raises(ValueError, match="high_below_low"):
        DataFeed("X", bad)


def test_warnings_are_allowed_and_empty_data_is_a_finished_feed():
    gap = frame([ROWS[1], ("2024-01-20", 102, 106, 101, 103, 20)])  # 19-day gap = warning only
    assert DataFeed("X", gap).has_next()
    empty = DataFeed("X", pd.DataFrame(columns=COLS))
    assert not empty.has_next()
    assert empty.next_bar() is None
