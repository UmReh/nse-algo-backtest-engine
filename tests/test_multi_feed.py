import pandas as pd
import pytest

from engine.data.multi_feed import MultiFeed

COLS = ["date", "open", "high", "low", "close", "volume"]


def frame(days: list[str], price: float = 100.0) -> pd.DataFrame:
    rows = [(d, price, price + 1, price - 1, price, 10) for d in days]
    return pd.DataFrame(rows, columns=COLS).assign(date=lambda x: pd.to_datetime(x["date"]))


def drain(feed: MultiFeed) -> list[tuple[str, list[str]]]:
    out = []
    while (item := feed.next_date()) is not None:
        day, bars = item
        out.append((day.isoformat(), [b.symbol for b in bars]))
    return out


def test_dates_are_merged_in_order_with_symbols_sorted_within_a_date():
    feed = MultiFeed(
        {"B": frame(["2024-01-02", "2024-01-01"]), "A": frame(["2024-01-01", "2024-01-02"])}
    )
    assert feed.symbols == ["A", "B"]
    assert drain(feed) == [("2024-01-01", ["A", "B"]), ("2024-01-02", ["A", "B"])]


def test_a_symbol_without_a_bar_on_a_date_is_absent_that_day():
    feed = MultiFeed(
        {
            "A": frame(["2024-01-01", "2024-01-03"]),
            "B": frame(["2024-01-01", "2024-01-02", "2024-01-03"]),
        }
    )
    assert drain(feed) == [
        ("2024-01-01", ["A", "B"]),
        ("2024-01-02", ["B"]),  # A has no bar: it is simply not there
        ("2024-01-03", ["A", "B"]),
    ]


def test_all_of_a_dates_bars_come_before_any_later_date_no_look_ahead_across_symbols():
    feed = MultiFeed(
        {"A": frame(["2024-01-01", "2024-01-05"]), "B": frame(["2024-01-02", "2024-01-03"])}
    )
    days = [d for d, _ in drain(feed)]
    assert days == sorted(days) == ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-05"]


def test_bar_events_carry_the_right_symbol_and_prices():
    feed = MultiFeed({"A": frame(["2024-01-01"], 100), "B": frame(["2024-01-01"], 50)})
    _, bars = feed.next_date()
    assert [(b.symbol, b.close) for b in bars] == [("A", 100), ("B", 50)]


def test_finished_feed_keeps_returning_none_and_empty_input_is_finished():
    feed = MultiFeed({"A": frame(["2024-01-01"])})
    assert feed.next_date() is not None and not feed.has_next()
    assert feed.next_date() is None and feed.next_date() is None
    assert MultiFeed({}).next_date() is None
    assert MultiFeed({"A": pd.DataFrame(columns=COLS)}).next_date() is None


def test_bad_data_in_one_symbol_is_refused_and_names_the_symbol():
    bad = frame(["2024-01-01"])
    bad.loc[0, "high"] = 50  # high below low
    with pytest.raises(ValueError, match="bad data for B.*high_below_low"):
        MultiFeed({"A": frame(["2024-01-01"]), "B": bad})


def test_public_surface_is_locked():
    feed = MultiFeed({"A": frame(["2024-01-01"])})
    assert {n for n in dir(feed) if not n.startswith("_")} == {"symbols", "has_next", "next_date"}
