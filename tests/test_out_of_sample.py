import math
import sqlite3
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

from engine.data.ingest import ingest
from engine.metrics import Metrics
from engine.out_of_sample import (
    GridRow,
    OOSConfig,
    Window,
    overfit_warnings,
    pick_best,
    rank_key,
    run_out_of_sample,
)
from engine.runner import RunConfig, RunError, run_config

TRAIN = Window("2023-01-01", "2024-01-01")
TEST = Window("2024-01-01", "2025-01-01")


def wave(n: int = 730, scale: float = 1.0) -> list[float]:
    """A deterministic price path with two cycles and a slow drift, so crossovers happen at every window."""
    return [
        (100 + 12 * math.sin(i / 12) + 8 * math.sin(i / 37) + 0.03 * i) * scale for i in range(n)
    ]


def make_db(path: Path, series: dict[str, list[float]], start: str = "2023-01-01") -> Path:
    for symbol, closes in series.items():
        idx = pd.date_range(start, periods=len(closes))
        df = pd.DataFrame(
            {"open": closes, "high": [c + 1 for c in closes], "low": [c - 1 for c in closes],
             "close": closes, "volume": 100},
            index=idx,
        )  # fmt: skip
        ingest(symbol, start, "2030-01-01", path, fetch=lambda *a, df=df: df)
    return path


def metrics(sharpe: float, ret: float = 0.0, trades: int = 3) -> Metrics:
    return Metrics(100_000 * (1 + ret), ret, 0.05, sharpe, 0.5, trades)


def row(short: int, long: int, sharpe: float, ret: float = 0.0) -> GridRow:
    return GridRow(short, long, metrics(sharpe, ret), 0.0)


def config(db, **kw) -> OOSConfig:
    base = RunConfig(symbols=("X.NS",), cash=100_000.0, sizing="fixed", db=str(db), offline=True)
    return OOSConfig(base=base, train=TRAIN, test=TEST, **kw)


@pytest.fixture
def db(tmp_path):
    return make_db(tmp_path / "m.db", {"X.NS": wave()})


# ---------------------------------------------------------------- the selection rule, by hand
def test_best_is_highest_sharpe_then_higher_return_then_smaller_windows():
    rows = [
        row(5, 30, 1.0, 0.05),
        row(10, 30, 1.5, 0.04),
        row(10, 50, 1.5, 0.06),
        row(20, 50, 1.5, 0.06),
    ]
    assert [(r.short, r.long) for r in sorted(rows, key=rank_key)] == [
        (10, 50),
        (20, 50),
        (10, 30),
        (5, 30),
    ]
    assert (pick_best(rows).short, pick_best(rows).long) == (
        10,
        50,
    )  # Sharpe tie 1.5, return tie 0.06: smaller short
    assert pick_best(list(reversed(rows))) == pick_best(rows)  # the input order never matters


def test_a_pair_that_never_trades_can_win_when_everything_else_loses():
    rows = [row(5, 30, -0.4, -0.02), row(10, 50, 0.0, 0.0)]  # no trades: Sharpe 0.0, return 0
    assert pick_best(rows).short == 10


# ------------------------------------------------------------------------- the warnings, by hand
def test_warning_thresholds():
    assert any(
        "Sharpe fell" in w for w in overfit_warnings(metrics(1.5), metrics(0.4))
    )  # drop 1.1 > 1.0
    assert (
        overfit_warnings(metrics(1.5), metrics(0.5)) == []
    )  # a drop of exactly 1.0 is not "much worse"
    assert overfit_warnings(metrics(0.5), metrics(1.2)) == []  # out-of-sample better: fine
    assert any(
        "lost" in w for w in overfit_warnings(metrics(0.2, 0.03), metrics(0.1, -0.02))
    )  # profit became loss
    assert any(
        "no closed trades" in w for w in overfit_warnings(metrics(0.2), metrics(0.0, 0.0, trades=0))
    )
    assert overfit_warnings(metrics(0.2, 0.03), metrics(0.1, 0.01)) == []


# --------------------------------------------------------------------- the whole procedure
def test_grid_has_every_valid_pair_ranked_best_first_and_is_deterministic(db):
    r = run_out_of_sample(config(db))
    assert sorted((g.short, g.long) for g in r.grid) == [
        (s, lg) for s in (5, 10, 20) for lg in (30, 50, 100)
    ]
    assert r.grid == sorted(r.grid, key=rank_key) and r.best == r.grid[0]
    again = run_out_of_sample(config(db))
    assert again.grid == r.grid and again.best == r.best
    assert again.out_of_sample.result.metrics == r.out_of_sample.result.metrics


def test_summary_numbers_are_consistent(db):
    r = run_out_of_sample(config(db))
    assert r.grid_median_sharpe == sorted(g.metrics.sharpe for g in r.grid)[4]  # the middle of nine
    assert r.sharpe_drop == pytest.approx(
        r.best.metrics.sharpe - r.out_of_sample.result.metrics.sharpe
    )
    assert (
        r.best.metrics == r.in_sample.result.metrics
    )  # the in-sample figures are the best row's own
    assert r.best.metrics.num_trades > 0  # the synthetic path really produces trades


def test_the_pair_that_is_tested_out_of_sample_is_the_pair_that_was_chosen(db):
    r = run_out_of_sample(config(db))
    assert (r.out_of_sample.config.short, r.out_of_sample.config.long) == (
        r.best.short,
        r.best.long,
    )
    assert (r.out_of_sample.config.start, r.out_of_sample.config.end) == (TEST.start, TEST.end)
    alone = run_config(replace(r.out_of_sample.config))
    assert alone.result.metrics == r.out_of_sample.result.metrics


def test_training_runs_never_read_at_or_past_the_end_of_the_training_window(db, monkeypatch):
    seen = []
    import engine.out_of_sample as module

    real = module.run_config

    def spy(cfg):
        seen.append((cfg.start, cfg.end, cfg.short, cfg.long))
        return real(cfg)

    monkeypatch.setattr(module, "run_config", spy)
    r = run_out_of_sample(config(db))
    training, final = seen[:-1], seen[-1]
    assert len(training) == 9 and all(
        s == TRAIN.start and e == TRAIN.end for s, e, _, _ in training
    )
    assert final == (
        TEST.start,
        TEST.end,
        r.best.short,
        r.best.long,
    )  # only the last run touches the test window


def test_scrambling_the_test_period_changes_nothing_about_the_choice_or_the_in_sample_numbers(
    tmp_path,
):
    original = make_db(tmp_path / "a.db", {"X.NS": wave()})
    # same training year; the test year is replaced by a fast oscillation, a path on which the TEST data
    # would prefer a different pair than the training data does
    fast = [150 + 12 * math.sin(i / 3) for i in range(365)]
    scrambled = make_db(tmp_path / "b.db", {"X.NS": wave()[:365] + fast})
    with sqlite3.connect(original) as conn:
        train_a = conn.execute(
            "SELECT * FROM bars WHERE date < '2024-01-01' ORDER BY date"
        ).fetchall()
        test_a = conn.execute(
            "SELECT * FROM bars WHERE date >= '2024-01-01' ORDER BY date"
        ).fetchall()
    with sqlite3.connect(scrambled) as conn:
        train_b = conn.execute(
            "SELECT * FROM bars WHERE date < '2024-01-01' ORDER BY date"
        ).fetchall()
        test_b = conn.execute(
            "SELECT * FROM bars WHERE date >= '2024-01-01' ORDER BY date"
        ).fetchall()
    assert train_a == train_b and test_a != test_b  # only the test period was scrambled

    def best_pair_by_test_data(
        db,
    ):  # what a LEAKY selection would choose: the pair that is best on the test year
        cfg = config(db)
        scored = {}
        for sh in (5, 10, 20):
            for lg in (30, 50, 100):
                out = run_config(
                    replace(cfg.base, start=TEST.start, end=TEST.end, short=sh, long=lg)
                )
                scored[(sh, lg)] = out.result.metrics.sharpe
        return min(scored, key=lambda k: (-scored[k], k))

    a, b = run_out_of_sample(config(original)), run_out_of_sample(config(scrambled))
    # guard: a leak would be visible here, because the test data prefers a different pair than the training data
    assert best_pair_by_test_data(scrambled) != (a.best.short, a.best.long)
    assert (a.best.short, a.best.long) == (
        b.best.short,
        b.best.long,
    )  # the choice cannot see the test year
    assert (
        a.grid == b.grid and a.grid_median_sharpe == b.grid_median_sharpe
    )  # every in-sample number identical
    assert a.in_sample.result.portfolio.equity_curve == b.in_sample.result.portfolio.equity_curve
    assert (
        a.out_of_sample.result.metrics != b.out_of_sample.result.metrics
    )  # while the test result did change


def test_invalid_pairs_are_skipped_and_an_empty_grid_is_an_error(db):
    r = run_out_of_sample(config(db, shorts=(20, 40), longs=(30,)))
    assert [(g.short, g.long) for g in r.grid] == [(20, 30)]  # 40 is not smaller than 30
    with pytest.raises(RunError, match="no valid window pair"):
        run_out_of_sample(config(db, shorts=(40,), longs=(30,)))


def test_overlapping_or_backwards_windows_are_rejected(db):
    cfg = config(db)
    with pytest.raises(RunError, match="no overlap"):
        run_out_of_sample(replace(cfg, test=Window("2023-12-01", "2025-01-01")))
    with pytest.raises(RunError, match="must start before it ends"):
        run_out_of_sample(replace(cfg, train=Window("2024-01-01", "2023-01-01")))
    r = run_out_of_sample(
        replace(cfg, test=Window("2024-02-01", "2025-01-01"))
    )  # a gap between them is fine
    assert r.out_of_sample.config.start == "2024-02-01"


def test_a_window_without_data_is_a_clear_error(db):
    with pytest.raises(RunError, match="no data for X.NS between 2030-01-01"):
        run_out_of_sample(replace(config(db), test=Window("2030-01-01", "2031-01-01")))


def test_downloads_once_for_the_whole_span_and_wraps_failures(tmp_path, monkeypatch):
    calls = []

    def fake(symbol, start, end, db_path):
        calls.append((symbol, start, end))
        make_db(Path(db_path), {symbol: wave()})
        return 1

    monkeypatch.setattr("engine.out_of_sample.ingest", fake)
    cfg = config(tmp_path / "m.db")
    cfg = replace(cfg, base=replace(cfg.base, offline=False, symbols=("X.NS", "Y.NS")))
    run_out_of_sample(cfg)
    assert calls == [
        ("X.NS", "2023-01-01", "2025-01-01"),
        ("Y.NS", "2023-01-01", "2025-01-01"),
    ]  # once each, full span

    def boom(*a):
        raise OSError("boom")

    monkeypatch.setattr("engine.out_of_sample.ingest", boom)
    with pytest.raises(RunError, match="download failed for X.NS: boom"):
        run_out_of_sample(replace(cfg, base=replace(cfg.base, symbols=("X.NS",))))
