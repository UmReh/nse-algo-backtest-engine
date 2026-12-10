import pandas as pd

from engine.data.quality import check_bars


def make(rows: list[tuple]) -> pd.DataFrame:
    """rows: (date, open, high, low, close, volume)"""
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])
    df["date"] = pd.to_datetime(df["date"])
    return df


GOOD = [("2024-01-01", 100, 105, 99, 102, 10), ("2024-01-02", 102, 106, 101, 104, 10)]


def kinds(rows: list[tuple]) -> list[str]:
    return [i.kind for i in check_bars(make(rows))]


def test_clean_data_has_no_issues():
    assert check_bars(make(GOOD)) == []


def test_duplicate_date_caught():
    assert kinds(GOOD + [GOOD[0]]) == ["duplicate"]


def test_non_positive_price_caught():
    assert "bad_price" in kinds([("2024-01-01", 0, 105, 99, 102, 10)])
    assert "bad_price" in kinds([("2024-01-01", 100, 105, 99, -1, 10)])


def test_negative_volume_caught():
    assert kinds([("2024-01-01", 100, 105, 99, 102, -5)]) == ["bad_volume"]


def test_high_below_low_caught():
    assert kinds([("2024-01-01", 100, 95, 99, 98, 10)]) == ["high_below_low"]


def test_close_outside_range_caught():
    assert kinds([("2024-01-01", 100, 105, 99, 110, 10)]) == ["outside_range"]


def test_long_gap_warned_but_weekend_is_fine():
    weekend = [("2024-01-05", 100, 105, 99, 102, 10), ("2024-01-08", 102, 106, 101, 104, 10)]
    assert check_bars(make(weekend)) == []
    gap = [("2024-01-01", 100, 105, 99, 102, 10), ("2024-01-11", 102, 106, 101, 104, 10)]
    issues = check_bars(make(gap))
    assert [(i.kind, i.severity, i.date) for i in issues] == [("gap", "warning", "2024-01-11")]


def test_big_move_is_warning_not_error():
    jump = [("2024-01-01", 100, 105, 99, 100, 10), ("2024-01-02", 120, 130, 119, 125, 10)]
    issues = check_bars(make(jump))
    assert [(i.kind, i.severity) for i in issues] == [("big_move", "warning")]
