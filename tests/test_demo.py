"""The public-demo guards: no downloads, stored data only, bounded requests, per-visitor limits."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tomllib
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import engine.runner
from api.demo import RateLimiter, range_error
from api.main import create_app
from test_engine import ZIGZAG
from test_runner import make_db

ROOT = Path(__file__).resolve().parent.parent
BODY = {"symbols": ["X.NS", "Y.NS"], "start": "2024-01-01", "end": "2024-01-21",
        "short": 2, "long": 3, "sizing": "fixed"}  # fmt: skip
OOS = {"symbols": ["X.NS"], "train_start": "2024-01-01", "train_end": "2024-01-11",
       "test_start": "2024-01-11", "test_end": "2024-01-21", "shorts": [2], "longs": [3, 4],
       "sizing": "fixed"}  # fmt: skip


@pytest.fixture
def db(tmp_path):
    return make_db(tmp_path / "m.db", {"X.NS": ZIGZAG, "Y.NS": [c * 5 for c in ZIGZAG]})


@pytest.fixture
def demo(db):
    return TestClient(create_app(str(db), demo=True))


# ---- downloads are off -------------------------------------------------------------------------


def test_ingest_is_refused_in_the_demo_and_never_reaches_yahoo(demo, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("the demo must not download")

    monkeypatch.setattr("api.main.ingest", boom)
    r = demo.post(
        "/api/ingest", json={"symbols": ["X.NS"], "start": "2024-01-01", "end": "2024-02-01"}
    )
    assert r.status_code == 403 and r.json() == {"detail": "disabled in the public demo"}


def test_a_run_that_asks_to_download_uses_stored_data_only_in_the_demo(demo, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("the demo must not download")

    monkeypatch.setattr(engine.runner, "ingest", boom)
    assert demo.post("/api/backtest", json={**BODY, "offline": False}).status_code == 200
    assert demo.post("/api/out-of-sample", json={**OOS, "offline": False}).status_code == 200


def test_outside_demo_mode_ingest_is_not_blocked(db, monkeypatch):
    monkeypatch.setattr("api.main.ingest", lambda *a, **k: 7)
    r = TestClient(create_app(str(db), demo=False)).post(
        "/api/ingest", json={"symbols": ["X.NS"], "start": "2024-01-01", "end": "2024-02-01"}
    )
    assert r.status_code == 200 and r.json() == {"rows_added": {"X.NS": 7}}


def test_demo_mode_follows_the_environment_variable(db, monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "1")
    assert TestClient(create_app(str(db))).get("/api/config").json()["demo"] is True
    monkeypatch.setenv("DEMO_MODE", "0")
    assert TestClient(create_app(str(db))).get("/api/config").json()["demo"] is False


def test_config_tells_the_panel_what_the_demo_holds(demo, db):
    body = demo.get("/api/config").json()
    assert body == {"demo": True, "symbols": ["X.NS", "Y.NS"],
                    "first_date": "2024-01-01", "last_date": "2024-01-20"}  # fmt: skip
    assert TestClient(create_app(str(db), demo=False)).get("/api/config").json() == {
        "demo": False, "symbols": [], "first_date": None, "last_date": None}  # fmt: skip


# ---- requests must fit the stored data ---------------------------------------------------------


def test_dates_outside_the_stored_range_get_a_clear_error(demo):
    r = demo.post("/api/backtest", json={**BODY, "start": "2023-06-01"})
    assert r.status_code == 400
    assert "demo has data from 2024-01-01 to 2024-01-20" in r.json()["detail"]
    assert "2023-06-01" in r.json()["detail"]
    assert demo.post("/api/backtest", json={**BODY, "end": "2024-02-15"}).status_code == 400
    assert demo.post("/api/backtest", json=BODY).status_code == 200  # the full range is fine
    late = {**OOS, "test_end": "2025-01-01"}
    assert "demo has data" in demo.post("/api/out-of-sample", json=late).json()["detail"]


def test_a_symbol_that_is_not_stored_is_named_with_the_available_ones(demo):
    r = demo.post("/api/backtest", json={**BODY, "symbols": ["X.NS", "ZZZ.NS"]})
    assert r.status_code == 400
    assert r.json()["detail"] == "ZZZ.NS is not in the demo data. Available symbols: X.NS, Y.NS."


def test_the_out_of_sample_grid_is_capped_in_the_demo_only(db):
    big = {**OOS, "shorts": [2, 3, 4, 5, 6], "longs": [7, 8, 9, 10]}  # 20 pairs
    r = TestClient(create_app(str(db), demo=True)).post("/api/out-of-sample", json=big)
    assert r.status_code == 400 and "at most 16 window pairs" in r.json()["detail"]
    assert (
        "window pairs"
        not in TestClient(create_app(str(db), demo=False)).post("/api/out-of-sample", json=big).text
    )


def test_range_error_uses_the_overlap_of_the_requested_symbols():
    stored = {"A": ("2023-01-02", "2024-12-31"), "B": ("2023-03-01", "2024-06-28")}
    assert range_error(stored, ["A"], date(2023, 1, 2), date(2025, 1, 1)) is None
    assert range_error(stored, ["A", "B"], date(2023, 3, 1), date(2024, 6, 29)) is None
    assert "2023-03-01 to 2024-06-28" in range_error(
        stored, ["A", "B"], date(2023, 1, 2), date(2024, 6, 1)
    )
    assert range_error(stored, ["A", "A"], date(2023, 1, 2), date(2024, 1, 1)) is None
    # 1 Jan is never a trading day, so the panel's default 2023-01-01 start must be accepted
    assert range_error(stored, ["A"], date(2023, 1, 1), date(2025, 1, 1)) is None
    assert (
        range_error(stored, ["A"], date(2022, 12, 20), date(2025, 1, 1)) is not None
    )  # well before the data
    assert (
        range_error(stored, ["A"], date(2023, 1, 2), date(2025, 1, 20)) is not None
    )  # well after it


def test_the_demo_works_on_a_read_only_database_file(db):
    db.chmod(stat.S_IREAD)  # how the deployment ships it
    try:
        client = TestClient(create_app(str(db), demo=True))
        assert client.get("/api/symbols").status_code == 200
        assert client.post("/api/backtest", json=BODY).status_code == 200
    finally:
        db.chmod(stat.S_IWRITE | stat.S_IREAD)


# ---- size limit, rate limit, CORS --------------------------------------------------------------


def test_oversized_bodies_are_refused_before_they_are_read(demo):
    r = demo.post(
        "/api/backtest", content=b"x" * 20_000, headers={"content-type": "application/json"}
    )
    assert r.status_code == 413 and r.json() == {"detail": "request too large"}
    assert (
        demo.post("/api/backtest", json=BODY).status_code == 200
    )  # a normal request is a few hundred bytes


def test_a_post_without_a_length_is_refused(demo):
    def chunks():
        yield b"{}"

    r = demo.post("/api/backtest", content=chunks(), headers={"content-type": "application/json"})
    assert r.status_code == 411


def test_each_visitor_has_a_per_minute_limit_on_backtests(demo, monkeypatch):
    first = {"x-vercel-forwarded-for": "203.0.113.5"}
    for _ in range(20):
        assert demo.post("/api/backtest", json=BODY, headers=first).status_code == 200
    r = demo.post("/api/backtest", json=BODY, headers=first)
    assert r.status_code == 429 and r.headers["retry-after"] == "60"
    assert "20 runs of this kind per minute" in r.json()["detail"]
    other = {"x-vercel-forwarded-for": "203.0.113.9"}
    assert (
        demo.post("/api/backtest", json=BODY, headers=other).status_code == 200
    )  # someone else is fine
    assert demo.get("/api/symbols", headers=first).status_code == 200  # cheap reads are not limited


def test_the_out_of_sample_check_has_a_tighter_limit(demo):
    for _ in range(4):
        assert demo.post("/api/out-of-sample", json=OOS).status_code == 200
    assert demo.post("/api/out-of-sample", json=OOS).status_code == 429


def test_there_is_no_rate_limit_outside_demo_mode(db):
    client = TestClient(create_app(str(db), demo=False))
    assert all(client.post("/api/backtest", json=BODY).status_code == 200 for _ in range(22))


def test_the_limiter_slides_with_time_and_forgets_idle_visitors():
    now = [0.0]
    limiter = RateLimiter(2, window=60, clock=lambda: now[0])
    assert limiter.allow("a") and limiter.allow("a") and not limiter.allow("a")
    assert limiter.allow("b")
    now[0] = 59.9
    assert not limiter.allow("a")
    now[0] = 60.1
    assert limiter.allow("a")


def test_demo_sends_no_cors_headers_unless_an_origin_is_allowed(db, monkeypatch):
    origin = {"origin": "https://evil.example"}
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    plain = TestClient(create_app(str(db), demo=True)).get("/api/symbols", headers=origin)
    assert "access-control-allow-origin" not in plain.headers
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://demo.example.com")
    client = TestClient(create_app(str(db), demo=True))
    ok = client.get("/api/symbols", headers={"origin": "https://demo.example.com"})
    assert ok.headers["access-control-allow-origin"] == "https://demo.example.com"
    assert "access-control-allow-origin" not in client.get("/api/symbols", headers=origin).headers


def test_the_local_dev_origin_is_still_allowed_outside_the_demo(db):
    r = TestClient(create_app(str(db), demo=False)).get(
        "/api/symbols", headers={"origin": "http://localhost:5173"}
    )
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


# ---- the deployment pieces ---------------------------------------------------------------------


def test_the_runtime_does_not_import_yfinance():
    code = "import sys, engine.runner, api.main; print('yfinance' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, check=True)  # fmt: skip
    assert out.stdout.strip() == "False"


@pytest.mark.parametrize("module_name", ["index", "api.index"])
def test_the_vercel_entry_point_exposes_the_app_even_if_loaded_as_a_package_member(module_name, db):
    code = f"""
import importlib.util, sys
spec = importlib.util.spec_from_file_location({module_name!r}, r'{ROOT / "api" / "index.py"}')
module = importlib.util.module_from_spec(spec)
sys.modules[{module_name!r}] = module
spec.loader.exec_module(module)
from starlette.testclient import TestClient
r = TestClient(module.app).get('/api/config')
print(r.status_code, r.json()['demo'])
"""
    env = {**os.environ, "PYTHONPATH": "", "ALGO_DB": str(db), "DEMO_MODE": "1"}
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ROOT, check=False
    )
    assert out.stdout.strip() == "200 True", out.stderr[-600:]


def test_vercel_json_builds_the_panel_and_routes_api_to_the_function():
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert config["outputDirectory"] == "frontend/dist"
    assert {"source": "/api/(.*)", "destination": "/api/index"} in config["rewrites"]
    function = config["functions"]["api/index.py"]
    assert "api/market.db" in function["includeFiles"] and "src/**" in function["includeFiles"]
    assert (ROOT / "api" / "index.py").exists() and (ROOT / "scripts" / "vercel_build.sh").exists()


def test_price_data_can_never_be_committed():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").split()
    assert {"*.db", "*.sqlite", "api/market.db", "/data/"} <= set(ignored)


def test_the_function_installs_only_what_it_needs():
    names = {
        line.split("==")[0].lower()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    }
    assert names == {"fastapi", "pydantic", "pandas"}  # no yfinance, uvicorn, pytest or httpx
    # Vercel installs from pyproject.toml: exactly these, with the same pins, and no optional group
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    pins = (ROOT / "requirements.txt").read_text(encoding="utf-8").split("\n")
    assert sorted(project["dependencies"]) == sorted(x for x in pins if x and not x.startswith("#"))


def ignored_by(patterns: str, files: list[str], tmp_path: Path) -> list[str]:
    """Which of `files` the ignore patterns remove, using git's own gitignore matching."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text(patterns, encoding="utf-8")
    # bytes, not text: Windows text mode would add \r to every path and nothing would match properly
    out = subprocess.run(
        ["git", "-C", str(tmp_path), "-c", "core.excludesFile=", "check-ignore", "--no-index", "--stdin"],
        input="\n".join(files).encode(), capture_output=True, check=False,
    )  # fmt: skip
    return out.stdout.decode().splitlines()


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_vercelignore_removes_no_code(tmp_path):
    files = [
        p.relative_to(ROOT).as_posix()
        for folder in ("src", "api", "scripts", "frontend/src")
        for p in (ROOT / folder).rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    ]
    assert "src/engine/data/ingest.py" in files and "api/index.py" in files
    patterns = (ROOT / ".vercelignore").read_text(encoding="utf-8")
    assert ignored_by(patterns, files, tmp_path / "real") == []
    # the check itself works: the unanchored pattern that broke the first deploy is caught
    assert "src/engine/data/ingest.py" in ignored_by("data\n", files, tmp_path / "bad")


def test_only_network_errors_are_blamed_on_yahoo():
    sys.path.insert(0, str(ROOT / "scripts"))
    from build_demo_data import is_network_error

    assert is_network_error(ConnectionError("refused")) and is_network_error(TimeoutError())
    assert not is_network_error(ModuleNotFoundError("No module named 'engine.data.ingest'"))
    assert not is_network_error(KeyError("close")) and not is_network_error(PermissionError("x"))


def test_nothing_big_is_packed_into_the_function():
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    excluded = config["functions"]["api/index.py"]["excludeFiles"]
    for pattern in ("frontend/**", "tests/**", "docs/**", "scripts/**", "node_modules/**",
                    ".venv/**", ".build-venv/**", "**/*.md"):  # fmt: skip
        assert pattern in excluded
    assert "src/" not in excluded and "api/" not in excluded
    assert len(excluded) <= 256  # Vercel's limit for this field
    # the build's own virtual environment must be created outside the project folder
    script = (ROOT / "scripts" / "vercel_build.sh").read_text(encoding="utf-8")
    assert 'VENV="${TMPDIR:-/tmp}/build-venv"' in script
    assert "venv .build-venv" not in script
