import { money, percent, plainNumber, plural, pointsVsBuyHold, signedPercent } from "../lib/format";
import type { GlossaryKey } from "../lib/glossary";
import type { BacktestResponse } from "../lib/types";
import { Info } from "./Info";

function Card({ label, value, sub, tone, term, extra }: {
  extra?: { text: string; tone: "gain" | "loss" | "flat" };
  label: string;
  value: string;
  sub?: string;
  tone?: "gain" | "loss";
  term?: GlossaryKey;
}) {
  const color = tone === "loss" ? "text-loss" : tone === "gain" ? "text-gain" : "text-forest-900";
  return (
    <div className="card">
      <div className="field-label">
        {label}
        {term ? <Info term={term} anchor="card" /> : null}
      </div>
      <div className={`text-3xl font-semibold proportional-nums ${color}`}>{value}</div>
      {sub ? <div className="mt-1 text-xs text-ink-500">{sub}</div> : null}
      {extra ? (
        <div className={`mt-0.5 text-xs font-medium ${extra.tone === "loss" ? "text-loss" : extra.tone === "gain" ? "text-gain" : "text-ink-500"}`}>{extra.text}</div>
      ) : null}
    </div>
  );
}

export function MetricCards({ data }: { data: BacktestResponse }) {
  const m = data.metrics;
  const tone = m.total_return < 0 ? "loss" : m.total_return > 0 ? "gain" : undefined;
  const model = data.config.slippage === "vol" ? `volatility model, k = ${data.config.slippage_k}` : "flat 0.05%";
  return (
    <section aria-label="Key metrics" className="space-y-3">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        <Card label="Final equity" value={money(m.final_equity)} sub={`${plural(data.symbols.length, "symbol")} · ${plural(data.dates, "trading day")}`} />
        <Card label="Total return" value={signedPercent(m.total_return)} tone={tone} sub={`Equal-weight buy and hold ${signedPercent(data.equal_weight_buy_and_hold)}`} extra={pointsVsBuyHold(m.total_return, data.equal_weight_buy_and_hold)} />
        <Card label="Max drawdown" term="maxDrawdown" value={percent(m.max_drawdown)} sub="Worst fall from a peak" />
        <Card label="Sharpe" term="sharpe" value={plainNumber(m.sharpe)} sub="Annualised, risk-free rate 0" />
        <Card label="Win rate" value={percent(m.win_rate, 0)} sub={`${m.num_trades} closed trades, ${data.stop_exits} stop exits`} />
        <Card
          label="Exposure"
          term="exposure"
          value={m.pct_bars_invested === null ? "n/a" : percent(m.pct_bars_invested, 0)}
          sub={m.avg_equity_invested === null ? undefined : `${percent(m.avg_equity_invested, 1)} of equity on average`}
        />
      </div>
      <p className="px-5 text-xs text-ink-500" aria-label="Slippage paid">
        Slippage paid <span className="font-medium text-ink-700">{money(data.slippage_paid)}</span> ({model}; already inside the fill prices)
      </p>
    </section>
  );
}
