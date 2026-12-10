"""HTTP API over the engine. It only calls engine functions and converts their results to JSON.

There is no trading logic here (a test enforces that this package imports none of the portfolio,
risk, strategy, execution or indicator modules). Errors the user can fix are 400 with a readable
message; an unknown symbol is 404; a failed download is 502.

With DEMO_MODE=1 (a public deployment, see api/demo.py) downloads are refused with 403, runs use the
stored data only and must stay inside the stored symbols and dates, request bodies are capped, and
each visitor has a per-minute limit on backtests.

Start it:  uvicorn api.main:app --reload     then open http://127.0.0.1:8000/docs
The database is data/market.db unless the ALGO_DB environment variable says otherwise.
"""

import os
from dataclasses import replace
from datetime import date

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.demo import (
    MAX_BODY_BYTES,
    MAX_WINDOW_PAIRS,
    RATE_LIMITS,
    RateLimiter,
    allowed_origins,
    client_ip,
    demo_enabled,
    range_error,
)
from api.models import (
    BacktestRequest,
    BacktestResponse,
    ChartOut,
    ConfigOut,
    DataQualityResponse,
    DatedValue,
    EquityPoint,
    GridRowOut,
    IngestRequest,
    IngestResponse,
    IssueOut,
    MetricsOut,
    OutOfSampleRequest,
    OutOfSampleResponse,
    PeriodOut,
    RiskEventsOut,
    RunSettings,
    SymbolChartOut,
    SymbolOut,
    SymbolRowOut,
    TradeOut,
    WindowPairOut,
    check_symbol,
)
from engine.chart_data import build_chart_data
from engine.data.catalog import list_symbols, load_symbol_bars
from engine.data.ingest import ingest
from engine.data.quality import check_bars
from engine.out_of_sample import OOSConfig, Window, run_out_of_sample
from engine.runner import RunConfig, RunError, RunOutput, run_config
from engine.summary import summarize

DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]  # the Vite dev server


def base_config(req: RunSettings, db: str) -> RunConfig:
    """The settings shared by every kind of run. Percent inputs become the fractions the engine uses;
    0 means the limit is off. Dates and windows are filled in by the caller."""
    return RunConfig(
        symbols=tuple(req.symbols),
        cash=req.cash,
        sizing=req.sizing,
        use_stops=req.stops,
        risk_per_trade=req.risk_per_trade_pct / 100,
        max_position=req.max_position_pct / 100,
        daily_loss_limit=req.daily_loss_limit_pct / 100 or None,
        max_positions=req.max_positions or None,
        max_invested=req.max_invested_pct / 100 or None,
        kill_switch=req.kill_switch_pct / 100,
        slippage=req.slippage,
        slippage_k=req.slippage_k,
        db=db,
        offline=req.offline,
    )


def to_config(req: BacktestRequest, db: str) -> RunConfig:
    return replace(
        base_config(req, db),
        start=req.start.isoformat(),
        end=req.end.isoformat(),
        short=req.short,
        long=req.long,
    )


def period(out: RunOutput, short: int, long: int, buy_and_hold: float) -> PeriodOut:
    return PeriodOut(
        start=date.fromisoformat(out.config.start),
        end=date.fromisoformat(out.config.end),
        short=short,
        long=long,
        metrics=MetricsOut.model_validate(out.result.metrics),
        buy_and_hold=buy_and_hold,
    )


def create_app(db_path: str | None = None, demo: bool | None = None) -> FastAPI:
    db = db_path or os.environ.get("ALGO_DB", "data/market.db")
    demo = demo_enabled() if demo is None else demo
    app = FastAPI(title="Algo engine API", version="0.1")
    origins = allowed_origins() if demo else DEV_ORIGINS
    if origins:  # a demo with no ALLOWED_ORIGINS sends no CORS headers: same-site use only
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST"],
            allow_headers=["*"],
        )
    limiters = {path: RateLimiter(limit) for path, limit in RATE_LIMITS.items()}

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.method == "POST":
            length = request.headers.get("content-length")
            if length is None or not length.isdigit():
                return JSONResponse(status_code=411, content={"detail": "length required"})
            if int(length) > MAX_BODY_BYTES:
                return JSONResponse(status_code=413, content={"detail": "request too large"})
            limiter = limiters.get(request.url.path) if demo else None
            if limiter is not None and not limiter.allow(client_ip(request)):
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": "60"},
                    content={
                        "detail": f"The demo allows {limiter.limit} runs of this kind per minute "
                        "per visitor. Please wait a minute and try again."
                    },
                )
        return await call_next(request)

    def stored_ranges() -> dict[str, tuple[str, str]]:
        return {s.symbol: (s.first_date, s.last_date) for s in list_symbols(db)}

    def check_demo(symbols: list[str], start: date, end: date) -> None:
        message = range_error(stored_ranges(), symbols, start, end) if demo else None
        if message:
            raise HTTPException(status_code=400, detail=message)

    @app.exception_handler(RequestValidationError)
    async def bad_input(_: Request, exc: RequestValidationError) -> JSONResponse:
        parts = [
            f"{'.'.join(str(p) for p in e['loc'][1:]) or 'request'}: "
            f"{e['msg'].removeprefix('Value error, ')}"
            for e in exc.errors()
        ]
        return JSONResponse(status_code=400, content={"detail": "; ".join(parts)})

    @app.exception_handler(RunError)
    async def run_error(_: Request, exc: RunError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.get("/api/config", response_model=ConfigOut)
    def config():
        if not demo:
            return ConfigOut(demo=False)
        stored = list_symbols(db)
        return ConfigOut(
            demo=True,
            symbols=[s.symbol for s in stored],
            first_date=max((date.fromisoformat(s.first_date) for s in stored), default=None),
            last_date=min((date.fromisoformat(s.last_date) for s in stored), default=None),
        )

    @app.get("/api/symbols", response_model=list[SymbolOut])
    def symbols():
        return list_symbols(db)

    @app.get("/api/data-quality/{symbol}", response_model=DataQualityResponse)
    def data_quality(symbol: str):
        try:
            check_symbol(symbol)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        bars = load_symbol_bars(db, symbol)
        if bars.empty:
            raise HTTPException(status_code=404, detail=f"no stored data for {symbol}")
        issues = check_bars(bars)
        return DataQualityResponse(
            symbol=symbol,
            rows=len(bars),
            errors=sum(i.severity == "error" for i in issues),
            warnings=sum(i.severity == "warning" for i in issues),
            issues=[IssueOut.model_validate(i) for i in issues],
        )

    @app.post("/api/ingest", response_model=IngestResponse)
    def ingest_symbols(req: IngestRequest):
        if demo:
            raise HTTPException(status_code=403, detail="disabled in the public demo")
        added: dict[str, int] = {}
        for symbol in dict.fromkeys(req.symbols):
            try:
                added[symbol] = ingest(symbol, req.start.isoformat(), req.end.isoformat(), db)
            except Exception as e:  # any download problem is reported, not raised
                raise HTTPException(
                    status_code=502, detail=f"download failed for {symbol}: {e}"
                ) from e
        return IngestResponse(rows_added=added)

    @app.post("/api/backtest", response_model=BacktestResponse)
    def backtest(req: BacktestRequest):
        check_demo(req.symbols, req.start, req.end)
        out = run_config(
            replace(to_config(req, db), offline=True if demo else req.offline)
        )  # a RunError becomes a 400 above
        s = summarize(out)
        chart = build_chart_data(out)
        return BacktestResponse(
            config=req,
            symbols=out.result.symbols,
            dates=s.dates,
            metrics=MetricsOut.model_validate(s.metrics),
            per_symbol=[SymbolRowOut.model_validate(r) for r in s.symbols],
            equal_weight_buy_and_hold=s.equal_weight_buy_and_hold,
            stop_exits=s.stop_exits,
            risk=RiskEventsOut(
                daily_limit_days=s.daily_limit_days,
                daily_limit_blocked=s.daily_limit_blocked,
                position_cap_blocked=s.position_cap_blocked,
                invested_cap_limited=s.invested_cap_limited,
                cancelled_entries=s.cancelled_entries,
                killed=s.killed,
                kill_reason=s.kill_reason,
            ),
            trades=[TradeOut.model_validate(t) for t in out.trades],
            equity_curve=[
                EquityPoint(date=d, equity=e) for d, e in out.result.portfolio.equity_curve
            ],
            slippage_paid=out.result.slippage_paid,
            chart=ChartOut(
                equity=[DatedValue(date=d, value=v) for d, v in chart.equity],
                drawdown=[DatedValue(date=d, value=v) for d, v in chart.drawdown],
                symbols={k: SymbolChartOut.model_validate(v) for k, v in chart.symbols.items()},
            ),
            warnings={
                sym: [IssueOut.model_validate(i) for i in iss] for sym, iss in out.warnings.items()
            },
            downloaded=out.downloaded,
        )

    @app.post("/api/out-of-sample", response_model=OutOfSampleResponse)
    def out_of_sample(req: OutOfSampleRequest):
        check_demo(req.symbols, req.train_start, req.test_end)
        if demo and len(req.shorts) * len(req.longs) > MAX_WINDOW_PAIRS:
            raise HTTPException(
                status_code=400,
                detail=f"The demo tries at most {MAX_WINDOW_PAIRS} window pairs "
                f"(you asked for {len(req.shorts) * len(req.longs)}).",
            )
        r = run_out_of_sample(
            OOSConfig(
                base=replace(base_config(req, db), offline=True if demo else req.offline),
                train=Window(req.train_start.isoformat(), req.train_end.isoformat()),
                test=Window(req.test_start.isoformat(), req.test_end.isoformat()),
                shorts=tuple(req.shorts),
                longs=tuple(req.longs),
            )
        )  # a RunError (overlap, no data, no valid pair, download failure) becomes a 400 above
        return OutOfSampleResponse(
            config=req,
            grid=[
                GridRowOut(
                    short=g.short,
                    long=g.long,
                    metrics=MetricsOut.model_validate(g.metrics),
                    buy_and_hold=g.buy_and_hold,
                )
                for g in r.grid
            ],
            best=WindowPairOut(short=r.best.short, long=r.best.long),
            in_sample=period(r.in_sample, r.best.short, r.best.long, r.best.buy_and_hold),
            out_of_sample=period(
                r.out_of_sample, r.best.short, r.best.long, r.out_of_sample_buy_and_hold
            ),
            grid_median_sharpe=r.grid_median_sharpe,
            sharpe_drop=r.sharpe_drop,
            overfit_warning=bool(r.warnings),
            warnings=r.warnings,
        )

    return app


app = create_app()
