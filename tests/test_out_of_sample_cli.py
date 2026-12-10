import importlib.util
import logging
from pathlib import Path

import pytest

from engine.out_of_sample import OOSConfig, Window, run_out_of_sample
from engine.runner import RunConfig
from test_out_of_sample import make_db, wave

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "out_of_sample_cli", ROOT / "scripts" / "out_of_sample.py"
)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


@pytest.fixture(autouse=True)
def close_handlers():
    yield
    root = logging.getLogger("engine")
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()


@pytest.fixture
def db(tmp_path):
    return make_db(tmp_path / "m.db", {"X.NS": wave()})


def run(db, *extra):
    return cli.main(["X.NS", "--db", str(db), "--offline", "--sizing", "fixed", *extra])


def test_report_shows_the_grid_the_chosen_pair_and_both_periods_side_by_side(db, capsys):
    assert run(db) == 0
    out = capsys.readouterr().out
    assert "Grid on the TRAINING period only" in out and out.count("<- chosen") == 1
    assert "IN-SAMPLE" in out and "OUT-OF-SAMPLE" in out
    assert "Median Sharpe of the 9 pairs" in out
    grid_rows = [x for x in out.splitlines() if x[:4].strip().isdigit() and "/" in x]
    assert [int(x.split()[0]) for x in grid_rows] == list(range(1, 10))


def test_printed_numbers_are_the_engines_numbers(db, capsys):
    assert run(db) == 0
    out = capsys.readouterr().out
    base = RunConfig(symbols=("X.NS",), sizing="fixed", db=str(db), offline=True)
    r = run_out_of_sample(
        OOSConfig(base, Window("2023-01-01", "2024-01-01"), Window("2024-01-01", "2025-01-01"))
    )
    assert f"The chosen pair {r.best.short}/{r.best.long}, side by side" in out
    assert f"{r.best.metrics.final_equity:,.2f}" in out
    assert f"{r.out_of_sample.result.metrics.final_equity:,.2f}" in out
    assert f"drop {r.sharpe_drop:.2f}" in out


def test_a_warning_is_printed_exactly_when_the_engine_found_one(db, capsys):
    assert run(db) == 0
    out = capsys.readouterr().out
    base = RunConfig(symbols=("X.NS",), sizing="fixed", db=str(db), offline=True)
    r = run_out_of_sample(
        OOSConfig(base, Window("2023-01-01", "2024-01-01"), Window("2024-01-01", "2025-01-01"))
    )
    assert ("WARNING: possible overfitting" in out) == bool(r.warnings)
    assert ("No overfitting warning" in out) == (not r.warnings)


def test_custom_grids_and_windows_are_used(db, capsys):
    assert run(db, "--shorts", "5,10", "--longs", "30", "--test-start", "2024-02-01") == 0
    out = capsys.readouterr().out
    assert "Median Sharpe of the 2 pairs" in out and "then test untouched on 2024-02-01" in out


def test_bad_input_is_a_one_line_error(db, capsys):
    assert run(db, "--test-start", "2023-06-01") == 1  # overlaps the training period
    assert "no overlap" in capsys.readouterr().err
    assert run(db, "--shorts", "50", "--longs", "30") == 1
    assert "no valid window pair" in capsys.readouterr().err
    assert run(db, "--test-start", "2031-01-01", "--test-end", "2032-01-01") == 1
    assert "no data for X.NS" in capsys.readouterr().err
    assert run(db, "--max-invested", "150") == 1
    with pytest.raises(SystemExit):
        run(db, "--shorts", "five")
