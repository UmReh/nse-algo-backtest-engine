"""Out-of-sample check: pick the moving-average windows on one period, test them on a later one.

Trying many parameter pairs and keeping the best one makes the best result optimistic: part of it is
luck. Only data the choice never saw can say how good the pair really is. Here the grid is run on the
TRAINING window only (the runs are given the window's end, so later rows are never read), the best
pair is chosen by a deterministic rule, and only then is that pair run on the TEST window.

Limitation: every run starts cold (no history before its window), so long windows spend their first
bars warming up in both periods alike.
"""

from dataclasses import dataclass, replace
from datetime import date
from statistics import median

from engine.data.ingest import ingest
from engine.metrics import Metrics
from engine.runner import RunConfig, RunError, RunOutput, run_config
from engine.summary import summarize

DEFAULT_SHORTS = (5, 10, 20)
DEFAULT_LONGS = (30, 50, 100)
SHARPE_DROP_WARNING = (
    1.0  # warn when Sharpe falls by more than this from in-sample to out-of-sample
)


@dataclass(frozen=True)
class Window:
    start: str  # ISO date
    end: str  # ISO date, exclusive


@dataclass(frozen=True)
class OOSConfig:
    base: (
        RunConfig  # symbols, cash, sizing, caps, db, offline...; its dates and windows are ignored
    )
    train: Window
    test: Window
    shorts: tuple[int, ...] = DEFAULT_SHORTS
    longs: tuple[int, ...] = DEFAULT_LONGS


@dataclass(frozen=True)
class GridRow:
    short: int
    long: int
    metrics: Metrics
    buy_and_hold: float  # equal-weight buy and hold over the same window (context)


@dataclass(frozen=True)
class OOSResult:
    config: OOSConfig
    grid: list[GridRow]  # ranked, best first
    best: GridRow
    in_sample: RunOutput  # the best pair on the training window
    out_of_sample: RunOutput  # the best pair on the test window
    out_of_sample_buy_and_hold: float
    grid_median_sharpe: (
        float  # the typical in-sample Sharpe: how much choosing the best flattered it
    )
    sharpe_drop: float  # in-sample Sharpe minus out-of-sample Sharpe
    warnings: list[str]


def rank_key(row: GridRow) -> tuple:
    """Best Sharpe first; ties by higher total return, then smaller windows (so it is deterministic)."""
    return (-row.metrics.sharpe, -row.metrics.total_return, row.short, row.long)


def pick_best(rows: list[GridRow]) -> GridRow:
    return min(rows, key=rank_key)


def overfit_warnings(in_sample: Metrics, out_of_sample: Metrics) -> list[str]:
    found = []
    drop = in_sample.sharpe - out_of_sample.sharpe
    if drop > SHARPE_DROP_WARNING:
        found.append(
            f"Sharpe fell from {in_sample.sharpe:.2f} in-sample to {out_of_sample.sharpe:.2f} "
            f"out-of-sample (a drop of {drop:.2f}): the in-sample result was probably luck or overfitting"
        )
    if in_sample.total_return > 0 > out_of_sample.total_return:
        found.append(
            f"the pair made {in_sample.total_return:.2%} in-sample but lost {-out_of_sample.total_return:.2%} out-of-sample"
        )
    if out_of_sample.num_trades == 0:
        found.append("the out-of-sample run made no closed trades, so it cannot confirm anything")
    return found


def _check_windows(train: Window, test: Window) -> None:
    for name, w in (("training", train), ("test", test)):
        if date.fromisoformat(w.start) >= date.fromisoformat(w.end):
            raise RunError(f"the {name} period must start before it ends")
    if date.fromisoformat(test.start) < date.fromisoformat(train.end):
        raise RunError(
            "the test period must start on or after the end of the training period (no overlap)"
        )


def run_out_of_sample(config: OOSConfig) -> OOSResult:
    _check_windows(config.train, config.test)
    pairs = sorted({(s, lg) for s in config.shorts for lg in config.longs if 0 < s < lg})
    if not pairs:
        raise RunError(
            "no valid window pair: every short window must be smaller than a long window"
        )

    base = config.base
    if not base.offline:  # download the whole span once; every run below reads stored data
        for symbol in dict.fromkeys(base.symbols):
            try:
                ingest(symbol, config.train.start, config.test.end, base.db)
            except Exception as e:
                raise RunError(f"download failed for {symbol}: {e}") from e
    stored = replace(base, offline=True)

    rows, outputs = [], {}
    for (
        short,
        long,
    ) in pairs:  # training window only: the runs never read rows at or after train.end
        out = run_config(
            replace(stored, start=config.train.start, end=config.train.end, short=short, long=long)
        )
        outputs[(short, long)] = out
        rows.append(
            GridRow(short, long, out.result.metrics, summarize(out).equal_weight_buy_and_hold)
        )
    rows.sort(key=rank_key)
    best = rows[0]

    test_out = run_config(
        replace(
            stored, start=config.test.start, end=config.test.end, short=best.short, long=best.long
        )
    )
    in_sample = outputs[(best.short, best.long)]
    return OOSResult(
        config=config,
        grid=rows,
        best=best,
        in_sample=in_sample,
        out_of_sample=test_out,
        out_of_sample_buy_and_hold=summarize(test_out).equal_weight_buy_and_hold,
        grid_median_sharpe=median(r.metrics.sharpe for r in rows),
        sharpe_drop=best.metrics.sharpe - test_out.result.metrics.sharpe,
        warnings=overfit_warnings(best.metrics, test_out.result.metrics),
    )
