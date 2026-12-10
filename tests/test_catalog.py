import sqlite3

from engine.data.catalog import SymbolInfo, list_symbols
from test_runner import make_db


def test_lists_each_symbol_with_rows_and_date_range_alphabetically(tmp_path):
    db = make_db(tmp_path / "m.db", {"TCS.NS": [10, 11, 12], "ABC.NS": [5, 6]})
    assert list_symbols(db) == [
        SymbolInfo("ABC.NS", 2, "2024-01-01", "2024-01-02"),
        SymbolInfo("TCS.NS", 3, "2024-01-01", "2024-01-03"),
    ]


def test_missing_or_empty_database_gives_an_empty_list(tmp_path):
    assert list_symbols(tmp_path / "absent.db") == []
    sqlite3.connect(tmp_path / "empty.db").close()  # a file with no bars table
    assert list_symbols(tmp_path / "empty.db") == []
