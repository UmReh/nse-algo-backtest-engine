import type { BacktestResponse } from "../lib/types";
import { EquityChart } from "./EquityChart";
import { MetricCards } from "./MetricCards";
import { PerSymbolTable } from "./PerSymbolTable";
import { RiskEventsPanel, WarningsPanel } from "./RiskPanels";
import { TradesTable } from "./TradesTable";

export function Results({ data }: { data: BacktestResponse }) {
  const c = data.config;
  return (
    <div className="space-y-6">
      <p className="text-sm text-ink-500">
        {data.symbols.join(", ")} · {c.start} to {c.end} · MA {c.short}/{c.long} · {c.sizing === "risk" ? `risk ${c.risk_per_trade_pct}%` : "fixed sizing"}
      </p>
      <MetricCards data={data} />
      <EquityChart points={data.equity_curve} />
      <PerSymbolTable rows={data.per_symbol} />
      <RiskEventsPanel risk={data.risk} />
      <WarningsPanel warnings={data.warnings} downloaded={data.downloaded} />
      <TradesTable trades={data.trades} fileName={`trades_${data.symbols.join("+")}_${c.start}_${c.end}.csv`} />
    </div>
  );
}
