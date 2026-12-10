import ast
import csv
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from engine.trade_log import _cell
from test_engine import ZIGZAG
from test_run_backtest import cli
from test_runner import make_db

ROOT = Path(__file__).resolve().parent.parent
BODY = {"symbols": ["X.NS", "Y.NS"], "start": "2024-01-01", "end": "2024-03-01",
        "short": 2, "long": 3, "sizing": "fixed"}  # fmt: skip


@pytest.fixture
def db(tmp_path):
    return make_db(tmp_path / "m.db", {"X.NS": ZIGZAG, "Y.NS": [c * 5 for c in ZIGZAG]})


@pytest.fixture
def client(db):
    return TestClient(create_app(str(db)))


def test_response_has_everything_the_panel_needs(client):
    r = client.post("/api/backtest", json=BODY)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"config", "symbols", "dates", "metrics", "per_symbol", "equal_weight_buy_and_hold",
                         "stop_exits", "risk", "trades", "equity_curve", "chart", "warnings", "downloaded"}  # fmt: skip
    assert body["symbols"] == ["X.NS", "Y.NS"] and body["dates"] == len(ZIGZAG)
    assert [r["symbol"] for r in body["per_symbol"]] == ["X.NS", "Y.NS"]
    assert len(body["equity_curve"]) == len(ZIGZAG) and body["downloaded"] == {}
    assert set(body["warnings"]) == {"X.NS", "Y.NS"} and body["config"]["sizing"] == "fixed"


def test_api_results_match_the_cli_exactly_for_the_same_inputs(client, db, tmp_path, capsys):
    csv_path = tmp_path / "t.csv"
    cli_args = ["X.NS", "Y.NS", "--db", str(db), "--offline", "--end", "2024-03-01", "--short", "2",
                "--long", "3", "--sizing", "fixed", "--log-file", str(tmp_path / "run.log"),
                "--trade-log", str(csv_path)]  # fmt: skip
    assert cli.main(cli_args) == 0
    printed = capsys.readouterr().out
    body = client.post("/api/backtest", json=BODY).json()

    final_line = next(x for x in printed.splitlines() if x.startswith("Final equity"))
    assert f"{body['metrics']['final_equity']:,.2f}" in final_line  # the same headline number
    rows = {
        x.split()[0]: x.split() for x in printed.splitlines() if x.startswith(("X.NS ", "Y.NS "))
    }
    for r in body["per_symbol"]:  # per-symbol rows: trades and net P&L, as printed by the CLI
        tokens = rows[r["symbol"]]
        assert int(tokens[1]) == r["trades"]
        assert float(tokens[3].replace(",", "")) == pytest.approx(r["net_pnl"], abs=0.005)
    with open(csv_path, encoding="utf-8") as f:
        csv_rows = list(csv.DictReader(f))
    assert len(csv_rows) == len(body["trades"])
    for csv_row, trade in zip(csv_rows, body["trades"], strict=True):  # every cell of every trade
        assert {k: _cell(trade[k]) for k in csv_row} == csv_row


@pytest.mark.parametrize(
    "change",
    [
        {"symbols": []},
        {"symbols": ["X NS;"]},
        {"cash": -5},
        {"cash": 0},
        {"sizing": "weird"},
        {"short": 30, "long": 10},
        {"short": 5, "long": 5},
        {"start": "2024-03-01", "end": "2024-01-01"},
        {"start": "2024-13-45"},
        {"max_invested_pct": 150},
        {"max_position_pct": 0},
        {"daily_loss_limit_pct": 100},
        {"kill_switch_pct": 0},
        {"max_positions": -1},
        {"symbols": ["NOPE.NS"]},  # valid format but no stored data
    ],
)
def test_bad_input_is_a_400_with_a_readable_message(client, change):
    r = client.post("/api/backtest", json={**BODY, **change})
    assert r.status_code == 400
    assert isinstance(r.json()["detail"], str) and len(r.json()["detail"]) > 5


def test_missing_fields_and_broken_json_are_400_too(client):
    assert client.post("/api/backtest", json={"symbols": ["X.NS"]}).status_code == 400
    r = client.post(
        "/api/backtest", content="{not json", headers={"content-type": "application/json"}
    )
    assert r.status_code == 400


def test_a_missing_database_is_a_clear_400(tmp_path):
    r = TestClient(create_app(str(tmp_path / "absent.db"))).post("/api/backtest", json=BODY)
    assert r.status_code == 400 and "no database" in r.json()["detail"]


def test_defaults_match_the_cli_defaults(client):
    cfg = client.post("/api/backtest", json=BODY).json()["config"]
    assert (cfg["max_position_pct"], cfg["max_positions"], cfg["max_invested_pct"]) == (
        20.0,
        3,
        60.0,
    )
    assert (cfg["daily_loss_limit_pct"], cfg["kill_switch_pct"], cfg["offline"]) == (
        3.0,
        20.0,
        True,
    )


def test_default_is_stored_data_only_so_no_download_is_attempted(client, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the backtest must not download unless offline=false")

    monkeypatch.setattr("engine.runner.ingest", boom)
    assert client.post("/api/backtest", json=BODY).status_code == 200


def test_identical_requests_give_identical_json(client):
    assert (
        client.post("/api/backtest", json=BODY).json()
        == client.post("/api/backtest", json=BODY).json()
    )


def test_limits_can_be_switched_off_with_zero(client):
    body = {**BODY, "max_positions": 0, "max_invested_pct": 0, "daily_loss_limit_pct": 0}
    r = client.post("/api/backtest", json=body)
    assert r.status_code == 200 and r.json()["risk"]["position_cap_blocked"] == 0


def test_symbols_endpoint_lists_stored_data(client, tmp_path):
    assert client.get("/api/symbols").json() == [
        {"symbol": "X.NS", "rows": 20, "first_date": "2024-01-01", "last_date": "2024-01-20"},
        {"symbol": "Y.NS", "rows": 20, "first_date": "2024-01-01", "last_date": "2024-01-20"},
    ]
    assert TestClient(create_app(str(tmp_path / "none.db"))).get("/api/symbols").json() == []


def test_data_quality_endpoint(client, db):
    import sqlite3

    body = client.get("/api/data-quality/X.NS").json()
    assert (body["symbol"], body["rows"], body["errors"]) == ("X.NS", 20, 0)
    assert body["warnings"] >= 1 and {i["severity"] for i in body["issues"]} == {"warning"}
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO bars VALUES ('X.NS','2024-02-05',100,90,99,95,10)"
        )  # high below low
    assert client.get("/api/data-quality/X.NS").json()["errors"] >= 1
    assert client.get("/api/data-quality/NOPE.NS").status_code == 404
    assert client.get("/api/data-quality/bad symbol;").status_code in (400, 404)


def test_ingest_endpoint_reports_rows_and_wraps_download_failures(client, monkeypatch):
    calls = []

    def fake_ingest(symbol, start, end, db):
        calls.append((symbol, start, end))
        if symbol == "BAD.NS":
            raise OSError("boom")
        return 7

    monkeypatch.setattr("api.main.ingest", fake_ingest)
    body = {"symbols": ["A.NS", "B.NS"], "start": "2024-01-01", "end": "2024-02-01"}
    r = client.post("/api/ingest", json=body)
    assert r.status_code == 200 and r.json() == {"rows_added": {"A.NS": 7, "B.NS": 7}}
    assert calls[0] == ("A.NS", "2024-01-01", "2024-02-01")
    r = client.post("/api/ingest", json={**body, "symbols": ["BAD.NS"]})
    assert r.status_code == 502 and "download failed for BAD.NS: boom" in r.json()["detail"]
    assert client.post("/api/ingest", json={**body, "symbols": []}).status_code == 400
    assert client.post("/api/ingest", json={**body, "start": "2024-03-01"}).status_code == 400


def test_cors_allows_only_the_local_dev_server(client):
    ok = client.get("/api/symbols", headers={"Origin": "http://localhost:5173"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    other = client.get("/api/symbols", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in other.headers


def test_the_api_contains_no_trading_logic_it_imports_no_trading_modules():
    forbidden = ("engine.portfolio", "engine.risk", "engine.strategy", "engine.execution", "engine.indicators",
                 "engine.ranking", "engine.engine", "engine.metrics", "engine.events")  # fmt: skip
    imported = set()
    for path in (ROOT / "src" / "api").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
            elif isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
    assert imported, "found no imports: the check itself is broken"
    assert not [m for m in imported if m.startswith(forbidden)]


def test_a_binding_cap_gives_the_same_blocked_count_in_the_api_and_the_cli(
    client, db, tmp_path, capsys
):
    cli_args = ["X.NS", "Y.NS", "--db", str(db), "--offline", "--end", "2024-03-01", "--short", "2",
                "--long", "3", "--sizing", "fixed", "--max-positions", "1",
                "--log-file", str(tmp_path / "run.log"), "--trade-log", str(tmp_path / "t.csv")]  # fmt: skip
    assert cli.main(cli_args) == 0
    line = next(
        x for x in capsys.readouterr().out.splitlines() if "Max open positions: blocked" in x
    )
    printed = int(line.split("blocked")[1].split()[0])
    api = client.post("/api/backtest", json={**BODY, "max_positions": 1}).json()
    assert printed >= 1 and api["risk"]["position_cap_blocked"] == printed


@pytest.mark.parametrize("bad", [0, -1, 101])
def test_risk_per_trade_must_be_a_sensible_percent(client, bad):
    assert client.post("/api/backtest", json={**BODY, "risk_per_trade_pct": bad}).status_code == 400


def test_a_non_default_risk_percent_gives_the_same_trades_in_the_api_and_the_cli(
    client, db, tmp_path, capsys
):
    csv_path = tmp_path / "t.csv"
    cli_args = ["X.NS", "Y.NS", "--db", str(db), "--offline", "--end", "2024-03-01", "--short", "2",
                "--long", "3", "--sizing", "risk", "--risk-pct", "1", "--max-position", "1.0",
                "--log-file", str(tmp_path / "run.log"), "--trade-log", str(csv_path)]  # fmt: skip
    assert cli.main(cli_args) == 0
    assert "1% of equity at risk per trade" in capsys.readouterr().out
    body = {**BODY, "sizing": "risk", "risk_per_trade_pct": 1, "max_position_pct": 100}
    api = client.post("/api/backtest", json=body).json()
    with open(csv_path, encoding="utf-8") as f:
        csv_rows = list(csv.DictReader(f))
    assert csv_rows and len(csv_rows) == len(api["trades"])
    for csv_row, trade in zip(csv_rows, api["trades"], strict=True):
        assert {k: _cell(trade[k]) for k in csv_row} == csv_row
    default = client.post("/api/backtest", json={**body, "risk_per_trade_pct": 2}).json()
    assert api["trades"][0]["quantity"] < default["trades"][0]["quantity"]  # 1% risks less than 2%


# ------------------------------------------------------------------ chart data (Chunk 20)
def test_chart_data_in_the_response_is_exactly_what_the_engine_builds(client, db):
    from engine.chart_data import build_chart_data
    from engine.runner import RunConfig, run_config

    chart = client.post("/api/backtest", json=BODY).json()["chart"]
    out = run_config(RunConfig(symbols=("X.NS", "Y.NS"), end="2024-03-01", short=2, long=3,
                               sizing="fixed", db=str(db), offline=True))  # fmt: skip
    expected = build_chart_data(out)
    assert [(p["date"], p["value"]) for p in chart["equity"]] == [
        (d.isoformat(), v) for d, v in expected.equity
    ]
    assert [(p["date"], p["value"]) for p in chart["drawdown"]] == [
        (d.isoformat(), v) for d, v in expected.drawdown
    ]
    assert set(chart["symbols"]) == {"X.NS", "Y.NS"}
    for symbol, sc in expected.symbols.items():
        got = chart["symbols"][symbol]
        assert [b["close"] for b in got["price"]] == [b.close for b in sc.price]
        assert [
            (m["date"], m["side"], m["price"], m["quantity"], m["reason"]) for m in got["markers"]
        ] == [(m.date.isoformat(), m.side, m.price, m.quantity, m.reason) for m in sc.markers]


def test_chart_is_consistent_with_the_rest_of_the_response(client):
    body = client.post("/api/backtest", json=BODY).json()
    chart = body["chart"]
    assert max(p["value"] for p in chart["drawdown"]) == pytest.approx(
        body["metrics"]["max_drawdown"]
    )
    assert [p["value"] for p in chart["equity"]] == [p["equity"] for p in body["equity_curve"]]
    closed = sum(t["exit_reason"] != "open" for t in body["trades"])
    markers = sum(len(sc["markers"]) for sc in chart["symbols"].values())
    assert markers == 2 * closed + (
        len(body["trades"]) - closed
    )  # a buy and a sell per closed trade, a buy if open
    reasons = {m["reason"] for sc in chart["symbols"].values() for m in sc["markers"]}
    assert reasons <= {"entry", "stop", "signal"} and "entry" in reasons
