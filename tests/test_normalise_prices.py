import importlib.util
import sqlite3
from pathlib import Path

import pandas as pd

from engine.data.ingest import ingest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("normalise", ROOT / "scripts" / "normalise_prices.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

NOISY = 1460.0999755859375  # float32(1460.10) widened to float64, as Yahoo delivers it


def make_db(tmp_path) -> Path:
    path = tmp_path / "m.db"
    noisy = pd.DataFrame(
        {"open": NOISY, "high": NOISY + 1, "low": NOISY - 1, "close": NOISY, "volume": 5},
        index=pd.to_datetime(["2024-01-01", "2024-01-02"]),
    )
    ingest("X.NS", "2024-01-01", "2024-02-01", path, fetch=lambda *a: noisy)  # stored faithfully
    return path


def stored(path) -> list[float]:
    with sqlite3.connect(path) as conn:
        return [r[0] for r in conn.execute("SELECT close FROM bars ORDER BY date")]


def test_rounds_noisy_prices_and_second_run_changes_nothing(tmp_path, capsys):
    path = make_db(tmp_path)
    assert stored(path) == [NOISY, NOISY]  # precondition: the noise really is in the database
    assert script.main(["--db", str(path)]) == 0
    assert "rows changed: 2" in capsys.readouterr().out
    assert stored(path) == [1460.1, 1460.1]
    assert script.main(["--db", str(path)]) == 0
    assert "rows changed: 0" in capsys.readouterr().out


def test_missing_database_is_a_clear_error(tmp_path, capsys):
    assert script.main(["--db", str(tmp_path / "absent.db")]) == 1
    assert "no database" in capsys.readouterr().err
