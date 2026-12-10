import { money, percent, plainNumber, signedPercent } from "../lib/format";
import type { BacktestResponse } from "../lib/types";

function Card({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: "gain" | "loss" }) {
  const color = tone === "loss" ? "text-loss" : tone === "gain" ? "text-gain" : "text-forest-900";
  return (
    <div className="card">
      <div className="field-label">{label}</div>
      <div className={`font-serif text-3xl font-medium ${color}`}>{value}</div>
      {sub ? <div className="mt-1 text-xs text-ink-500">{sub}</div> : null}
    </div>
  );
}

export function MetricCards({ data }: { data: BacktestResponse }) {
  const m = data.metrics;
  const tone = m.total_return < 0 ? "loss" : m.total_return > 0 ? "gain" : undefined;
  return (
    <section aria-label="Key metrics" className="grid grid-cols-2 gap-4 xl:grid-cols-3">
      <Card label="Final equity" value={money(m.final_equity)} sub={`${data.symbols.length} symbol(s), ${data.dates} dates`} />
      <Card label="Total return" value={signedPercent(m.total_return)} tone={tone} sub={`Equal-weight buy and hold ${signedPercent(data.equal_weight_buy_and_hold)}`} />
      <Card label="Max drawdown" value={percent(m.max_drawdown)} sub="Worst fall from a peak" />
      <Card label="Sharpe" value={plainNumber(m.sharpe)} sub="Annualised, risk-free rate 0" />
      <Card label="Win rate" value={percent(m.win_rate, 0)} sub={`${m.num_trades} closed trades, ${data.stop_exits} stop exits`} />
      <Card
        label="Exposure"
        value={m.pct_bars_invested === null ? "n/a" : percent(m.pct_bars_invested, 0)}
        sub={m.avg_equity_invested === null ? undefined : `${percent(m.avg_equity_invested, 1)} of equity on average`}
      />
      <Card
        label="Slippage paid"
        value={money(data.slippage_paid)}
        sub={`${data.config.slippage === "vol" ? `Volatility model, k = ${data.config.slippage_k}` : "Flat 0.05%"}; already inside the fill prices`}
      />
    </section>
  );
}
