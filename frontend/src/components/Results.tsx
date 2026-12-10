import { shortDate } from "../lib/format";
import type { BacktestResponse } from "../lib/types";
import { DrawdownChart } from "./DrawdownChart";
import { EquityChart } from "./EquityChart";
import { MetricCards } from "./MetricCards";
import { PerSymbolTable } from "./PerSymbolTable";
import { PriceChart } from "./PriceChart";
import { RiskEventsPanel, WarningsPanel } from "./RiskPanels";
import { TradesTable } from "./TradesTable";

export function Results({ data }: { data: BacktestResponse }) {
  const c = data.config;
  return (
    <div className="space-y-6">
      <p className="text-sm text-ink-500">
        {data.symbols.join(", ")} · {shortDate(c.start)} to {shortDate(c.end)} · MA {c.short}/{c.long} · {c.sizing === "risk" ? `risk ${c.risk_per_trade_pct}%` : "fixed sizing"}
      </p>
      <MetricCards data={data} />
      {data.symbols.map((symbol) => {
        const sc = data.chart.symbols[symbol];
        return sc ? <PriceChart key={symbol} symbol={symbol} chart={sc} /> : null;
      })}
      <EquityChart points={data.chart.equity} startingCash={c.cash} />
      <DrawdownChart points={data.chart.drawdown} />
      <PerSymbolTable rows={data.per_symbol} />
      <RiskEventsPanel risk={data.risk} />
      <WarningsPanel warnings={data.warnings} downloaded={data.downloaded} />
      <TradesTable trades={data.trades} fileName={`trades_${data.symbols.join("+")}_${c.start}_${c.end}.csv`} />
    </div>
  );
}
