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
            "--short", "2", "--long", "3", "--sizing", "fixed", "--log-file", str(tmp_path / "run.log"), "--trade-log", str(tmp_path / "trades.csv"), *extra]  # fmt: skip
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


def test_report_shows_exposure_with_the_like_for_like_note(db, tmp_path, capsys):
    assert run(db, tmp_path) == 0
    out = capsys.readouterr().out
    assert "Exposure" in out and "of bars invested" in out
    assert "not a like-for-like comparison" in out


def test_report_shows_the_open_position_at_the_end(db, tmp_path, capsys):
    assert run(db, tmp_path) == 0  # ZIGZAG data ends with 777 shares still held
    out = capsys.readouterr().out
    assert "Open position: 777 X.NS @ last close 10.00" in out
    assert "included in final equity, but not counted in closed trades" in out


def test_report_says_so_when_there_is_no_open_position(tmp_path, capsys):
    path = tmp_path / "flat.db"
    idx = pd.date_range("2024-01-01", periods=20)
    df = pd.DataFrame(
        {"open": 10.0, "high": 11.0, "low": 9.0, "close": 10.0, "volume": 1}, index=idx
    )
    ingest("X.NS", "2024-01-01", "2024-03-01", path, fetch=lambda *a: df)  # never trades
    assert run(path, tmp_path) == 0
    assert "Open position: none" in capsys.readouterr().out


def plain_args(db, tmp_path, *extra):
    return ["X.NS", "--db", str(db), "--offline", "--end", "2024-03-01", "--short", "2", "--long", "3",
            "--log-file", str(tmp_path / "run.log"), "--trade-log", str(tmp_path / "trades.csv"), *extra]  # fmt: skip


def test_default_sizing_is_risk_and_shows_in_the_report(db, tmp_path, capsys):
    assert cli.main(plain_args(db, tmp_path)) == 0  # no --sizing given
    out = capsys.readouterr().out
    assert "Sizing: risk (2% of equity at risk per trade, stop = 2 x ATR(14))" in out
    assert "position cap 20% of equity" in out
    # ZIGZAG has three buy signals; the first two come before bar 15, when the ATR is not ready, so
    # they are skipped. Only the last one trades (fixed sizing would have made 5 fills).
    assert out.count("BUY") == 1 and "SELL" not in out


def test_sizing_fixed_and_max_position_are_accepted_and_reported(db, tmp_path, capsys):
    assert cli.main(plain_args(db, tmp_path, "--sizing", "fixed", "--max-position", "0.6")) == 0
    out = capsys.readouterr().out
    assert "Sizing: fixed (10% of equity per entry), position cap 60% of equity" in out
    assert "BUY" in out


def test_bad_sizing_or_max_position_is_rejected(db, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(plain_args(db, tmp_path, "--sizing", "weird"))
    assert exc.value.code == 2  # argparse's own usage error
    assert cli.main(plain_args(db, tmp_path, "--max-position", "1.5")) == 1
    assert "--max-position" in capsys.readouterr().err


def test_report_for_an_open_risk_sized_position_shows_cost_stop_and_unrealised_pnl(
    db, tmp_path, capsys
):
    assert run(db, tmp_path, "--sizing", "risk") == 0  # ZIGZAG: one late buy, still open at the end
    out = capsys.readouterr().out
    assert "Stops: on" in out and "Stop exits" in out
    assert "Open position:" in out and "average cost" in out and "unrealised P&L" in out
    assert "stop none" not in out  # a risk-sized entry carries its stop


def test_stop_status_line_for_each_mode(db, tmp_path, capsys):
    assert run(db, tmp_path, "--sizing", "fixed") == 0
    assert "Stops: none (fixed sizing has no stops)" in capsys.readouterr().out
    assert run(db, tmp_path, "--sizing", "risk", "--no-stops") == 0
    out = capsys.readouterr().out
    assert "Stops: off (--no-stops)" in out and "stop none" in out  # position opened without a stop


def test_report_shows_the_daily_loss_limit_and_how_often_it_triggered(db, tmp_path, capsys):
    assert run(db, tmp_path) == 0  # default limit 3%
    assert "Daily loss limit 3%: triggered on" in capsys.readouterr().out


def test_daily_loss_limit_option_is_applied(db, tmp_path, capsys):
    assert run(db, tmp_path, "--daily-loss-limit", "0.5") == 0
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith("Daily loss limit"))
    assert "0.5%" in line and "triggered on 0 day(s)" not in line  # ZIGZAG has 28% drops in a day
    assert run(db, tmp_path, "--daily-loss-limit", "0") == 0
    assert "Daily loss limit            off" in capsys.readouterr().out


def test_bad_daily_loss_limit_is_a_clear_error(db, tmp_path, capsys):
    for bad in ("-1", "100"):
        assert run(db, tmp_path, "--daily-loss-limit", bad) == 1
        assert "--daily-loss-limit" in capsys.readouterr().err


def test_trade_log_default_name_includes_symbol_and_dates_and_is_written(
    db, tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(
        tmp_path
    )  # the default path is relative: data/trades_<SYMBOL>_<start>_<end>.csv
    args = ["X.NS", "--db", str(db), "--offline", "--start", "2024-01-01", "--end", "2024-03-01",
            "--short", "2", "--long", "3", "--sizing", "fixed", "--log-file", str(tmp_path / "run.log")]  # fmt: skip
    assert cli.main(args) == 0
    expected = tmp_path / "data" / "trades_X.NS_2024-01-01_2024-03-01.csv"
    assert expected.exists()
    out = capsys.readouterr().out
    assert "Trade log written to data/trades_X.NS_2024-01-01_2024-03-01.csv" in out
    rows = expected.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("symbol,entry_date,entry_price") and len(rows) > 1


def test_trade_log_option_overrides_the_default_path(db, tmp_path, capsys):
    custom = tmp_path / "mine" / "t.csv"
    assert run(db, tmp_path, "--trade-log", str(custom)) == 0
    lines = custom.read_text(encoding="utf-8").splitlines()
    out = capsys.readouterr().out
    assert f"({len(lines) - 1} trade(s)" in out  # the report's count matches the rows in the file
    assert not (tmp_path / "data").exists()  # and nothing was written to the default location


def test_default_trade_log_path_is_safe_for_odd_symbols():
    assert cli.default_trade_log_path("RELIANCE.NS", "2024-01-01", "2025-01-01") == (
        "data/trades_RELIANCE.NS_2024-01-01_2025-01-01.csv"
    )
    assert cli.default_trade_log_path("^NSEI", "2024-01-01", "2025-01-01") == (
        "data/trades__NSEI_2024-01-01_2025-01-01.csv"
    )


# ------------------------------------------------------------ several symbols (Chunk 19c)
@pytest.fixture
def db2(tmp_path):
    from test_runner import make_db

    return make_db(tmp_path / "two.db", {"X.NS": ZIGZAG, "Y.NS": [c * 5 for c in ZIGZAG]})


def run2(db, tmp_path, *extra, symbols=("X.NS", "Y.NS")):
    args = [*symbols, "--db", str(db), "--offline", "--end", "2024-03-01", "--short", "2", "--long", "3",
            "--sizing", "fixed", "--log-file", str(tmp_path / "run.log"),
            "--trade-log", str(tmp_path / "trades.csv"), *extra]  # fmt: skip
    return cli.main(args)


def test_two_symbol_run_prints_per_symbol_rows_and_portfolio_totals(db2, tmp_path, capsys):
    assert run2(db2, tmp_path) == 0
    out = capsys.readouterr().out
    assert "Portfolio backtest: 2 symbols (X.NS, Y.NS)" in out and "one shared cash balance" in out
    assert "Per symbol" in out and "Portfolio totals" in out and "Risk events" in out
    rows = {
        line.split()[0]: line for line in out.splitlines() if line.startswith(("X.NS ", "Y.NS "))
    }
    assert set(rows) == {"X.NS", "Y.NS"}
    assert "(sum)" in out and "Kill switch: not triggered" in out


def test_per_symbol_numbers_in_the_report_add_up_to_the_portfolio_and_the_csv(
    db2, tmp_path, capsys
):
    import csv

    from engine.runner import RunConfig, run_config

    assert run2(db2, tmp_path) == 0
    out = capsys.readouterr().out
    reference = run_config(RunConfig(symbols=("X.NS", "Y.NS"), end="2024-03-01", short=2, long=3,
                                     sizing="fixed", db=str(db2), offline=True))  # fmt: skip
    sum_line = next(line for line in out.splitlines() if line.startswith("(sum)"))
    printed_total = float(sum_line.split()[2].replace(",", ""))  # trades, then net P&L
    assert printed_total == pytest.approx(sum(reference.result.portfolio.closed_trades), abs=0.01)
    with open(tmp_path / "trades.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    closed = [float(r["net_pnl"]) for r in rows if r["exit_reason"] != "open"]
    assert {r["symbol"] for r in rows} == {"X.NS", "Y.NS"}  # one CSV covers all symbols
    assert sum(closed) == pytest.approx(sum(reference.result.portfolio.closed_trades), abs=0.01)
    assert len(closed) == reference.result.metrics.num_trades


def test_portfolio_trade_log_default_name_has_portfolio_symbols_and_dates(
    db2, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    args = ["X.NS", "Y.NS", "--db", str(db2), "--offline", "--start", "2024-01-01", "--end", "2024-03-01",
            "--short", "2", "--long", "3", "--sizing", "fixed", "--log-file", str(tmp_path / "run.log")]  # fmt: skip
    assert cli.main(args) == 0
    assert (tmp_path / "data" / "trades_portfolio_X.NS+Y.NS_2024-01-01_2024-03-01.csv").exists()


def test_default_trade_log_names_for_one_few_and_many_symbols():
    d = cli.default_trade_log_path
    assert (
        d("RELIANCE.NS", "2024-01-01", "2025-01-01")
        == "data/trades_RELIANCE.NS_2024-01-01_2025-01-01.csv"
    )
    assert d(["RELIANCE.NS"], "2024-01-01", "2025-01-01") == d(
        "RELIANCE.NS", "2024-01-01", "2025-01-01"
    )
    assert d(["A.NS", "B.NS"], "s", "e") == "data/trades_portfolio_A.NS+B.NS_s_e.csv"
    assert (
        d(["A", "B", "C", "D", "E", "F"], "s", "e") == "data/trades_portfolio_A+B+C+3more_s_e.csv"
    )


def test_data_quality_warnings_are_shown_per_symbol_when_several(db2, tmp_path, capsys):
    assert run2(db2, tmp_path) == 0
    out = capsys.readouterr().out
    assert "warning [X.NS]:" in out and "warning [Y.NS]:" in out
    assert run(db2, tmp_path) == 0  # a single symbol keeps the old, untagged format
    assert "warning: 2024-" in capsys.readouterr().out


def test_a_symbol_without_data_stops_the_run_and_is_named(db2, tmp_path, capsys):
    assert run2(db2, tmp_path, symbols=("X.NS", "NOPE.NS")) == 1
    assert "no data for NOPE.NS" in capsys.readouterr().err


def test_max_positions_option_limits_how_many_symbols_are_held(db2, tmp_path, capsys):
    assert run2(db2, tmp_path, "--max-positions", "1") == 0
    blocked = next(
        x for x in capsys.readouterr().out.splitlines() if "Max open positions: blocked" in x
    )
    assert (
        "blocked 0" not in blocked
    )  # both symbols signal on the same dates: the second is turned away
    assert run2(db2, tmp_path, "--max-positions", "0") == 0  # 0 = off
    assert "blocked 0 buy order(s)" in capsys.readouterr().out


def test_new_limit_options_are_validated(db2, tmp_path, capsys):
    assert run2(db2, tmp_path, "--max-positions", "-1") == 1
    assert "--max-positions" in capsys.readouterr().err
    assert run2(db2, tmp_path, "--max-invested", "150") == 1
    assert "--max-invested" in capsys.readouterr().err


def test_risk_pct_option_is_validated_and_shown(db, tmp_path, capsys):
    assert run(db, tmp_path, "--sizing", "risk", "--risk-pct", "0.5") == 0
    assert "0.5% of equity at risk per trade" in capsys.readouterr().out
    for bad in ("0", "101", "-1"):
        assert run(db, tmp_path, "--risk-pct", bad) == 1
        assert "--risk-pct" in capsys.readouterr().err


# ------------------------------------------------------------ slippage (Chunk 22)
def test_report_shows_the_slippage_paid_and_which_model(db, tmp_path, capsys):
    assert run(db, tmp_path) == 0
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("Slippage paid"))
    assert "flat 0.05% of the price" in line and float(line.split()[2].replace(",", "")) > 0
    assert run(db, tmp_path, "--slippage", "vol", "--slippage-k", "0.2") == 0
    vol_line = next(
        x for x in capsys.readouterr().out.splitlines() if x.startswith("Slippage paid")
    )
    assert "volatility model: max(0.05%, 0.2 x ATR/close)" in vol_line


def test_slippage_options_are_validated(db, tmp_path, capsys):
    assert run(db, tmp_path, "--slippage-k", "-1") == 1
    assert "--slippage-k" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        run(db, tmp_path, "--slippage", "weird")


def test_the_portfolio_report_also_shows_the_slippage_paid(db2, tmp_path, capsys):
    assert run2(db2, tmp_path, "--slippage", "vol") == 0
    assert "Slippage paid" in capsys.readouterr().out
