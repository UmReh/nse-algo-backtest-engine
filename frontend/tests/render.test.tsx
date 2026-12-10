import { renderToString } from "react-dom/server";
import type { ReactElement } from "react";
import { describe, expect, it } from "vitest";
import { App } from "../src/App";
import { MetricCards } from "../src/components/MetricCards";
import { PerSymbolTable } from "../src/components/PerSymbolTable";
import { Results } from "../src/components/Results";
import { RiskEventsPanel, WarningsPanel } from "../src/components/RiskPanels";
import { Sidebar, type SidebarProps } from "../src/components/Sidebar";
import { TradesTable } from "../src/components/TradesTable";
import type { Api } from "../src/lib/api";
import { DEFAULT_REQUEST } from "../src/lib/form";
import { sample } from "./fixtures";

// React inserts <!-- --> between adjacent text nodes; remove them so the assertions read like the screen
const render = (element: ReactElement): string => renderToString(element).replace(/<!-- -->/g, "");
const noop = () => undefined;
const sidebarProps: SidebarProps = {
  form: DEFAULT_REQUEST,
  symbolText: "RELIANCE.NS",
  stored: [
    { symbol: "RELIANCE.NS", rows: 246, first_date: "2024-01-01", last_date: "2024-12-31" },
    { symbol: "TCS.NS", rows: 246, first_date: "2024-01-01", last_date: "2024-12-31" },
  ],
  loading: false,
  downloading: false,
  onForm: noop,
  onSymbolText: noop,
  onRun: noop,
  onDownload: noop,
};

describe("results view", () => {
  const html = render(<Results data={sample} />);

  it("shows the headline numbers exactly as the API sent them, formatted for reading", () => {
    expect(html).toContain("Final equity");
    expect(html).toContain("₹1,01,368.00");
    expect(html).toContain("+1.37%");
    expect(html).toContain("Max drawdown");
    expect(html).toContain("1.53%");
    expect(html).toContain("Sharpe");
    expect(html).toContain("1.25");
    expect(html).toContain("Win rate");
    expect(html).toContain("50%");
    expect(html).toContain("Exposure");
    expect(html).toContain("60%");
  });

  it("has every section the panel promises", () => {
    for (const section of ["Key metrics", "Price chart A", "Price chart B", "Equity curve", "Drawdown", "Per symbol", "Risk events", "Data quality", "Trades"]) {
      expect(html).toContain(`aria-label="${section}"`);
    }
  });

  it("draws one price chart per symbol with its marker count and the hover hint", () => {
    expect(html).toContain("2 trade marker(s)");
    expect(html).toContain("1 trade marker(s)");
    expect(html).toContain("Hover a candle for the exact values");
    expect(html.indexOf("Price chart A")).toBeLessThan(html.indexOf("Equity curve"));
  });

  it("explains the drawdown chart in plain words", () => {
    expect(html).toContain("How far equity is below its previous peak");
  });

  it("lists the per-symbol rows and the open position", () => {
    const table = render(<PerSymbolTable rows={sample.per_symbol} />);
    expect(table).toContain(">A<");
    expect(table).toContain(">B<");
    expect(table).toContain("10 sh, ₹2,000.00");
    expect(table).toContain("-₹800.00");
    expect(table).toContain("+8.00%");
  });

  it("shows exposure as n/a when the API has none", () => {
    const data = { ...sample, metrics: { ...sample.metrics, pct_bars_invested: null, avg_equity_invested: null } };
    expect(render(<MetricCards data={data} />)).toContain("n/a");
  });

  it("offers the CSV download and shows open trades without realised numbers", () => {
    const t = render(<TradesTable trades={sample.trades} fileName="trades.csv" />);
    expect(t).toContain("Download CSV");
    expect(t).toContain("(2)");
    expect(t).toContain("₹2,000.00 unrealised");
    expect(t).toContain("open");
    expect(render(<TradesTable trades={[]} fileName="t.csv" />)).toContain("No trades in this run.");
  });
});

describe("risk and data-quality panels", () => {
  it("reports each risk event in words", () => {
    const html = render(<RiskEventsPanel risk={sample.risk} />);
    expect(html).toContain("triggered on 1 day(s)");
    expect(html).toContain("1 buy order(s) blocked");
    expect(html).toContain("2 buy order(s) blocked");
    expect(html).toContain("3 buy order(s) resized or rejected");
    expect(html).toContain("not triggered");
  });

  it("makes a tripped kill switch impossible to miss", () => {
    const risk = { ...sample.risk, killed: true, kill_reason: "equity 79.00 is over 20% below peak 100.00" };
    const html = render(<RiskEventsPanel risk={risk} />);
    expect(html).toContain("ON: equity 79.00 is over 20% below peak 100.00");
    expect(html).toContain("text-loss");
  });

  it("groups warnings by symbol and says when there are none", () => {
    const html = render(<WarningsPanel warnings={sample.warnings} downloaded={sample.downloaded} />);
    expect(html).toContain("(2)");
    expect(html).toContain("close moved more than 20% in one day");
    expect(html).toContain("A 12 new rows");
    expect(render(<WarningsPanel warnings={{ A: [] }} downloaded={{}} />)).toContain("No data-quality warnings.");
  });
});

describe("sidebar form", () => {
  const html = render(<Sidebar {...sidebarProps} />);

  it("has a control for every setting", () => {
    for (const label of [
      "Symbols", "Start", "End (exclusive)", "Use stored data only", "Short window", "Long window", "Sizing",
      "Risk per trade (%)", "Stop-loss exits", "Max position per symbol (%)", "Starting cash", "Max open positions",
      "Max invested (%)", "Daily loss limit (%)", "Kill switch (%)", "Slippage", "Run backtest",
    ]) {
      expect(html, label).toContain(label);
    }
  });

  it("starts from the defaults and offers the stored symbols as chips", () => {
    expect(html).toContain('value="10"');
    expect(html).toContain('value="30"');
    expect(html).toContain('value="2024-01-01"');
    expect(html).toContain(">TCS.NS<");
  });

  it("marks the chosen symbols and disables the Run button while a run is in progress", () => {
    expect(html).toMatch(/bg-forest-700[^"]*"[^>]*>RELIANCE.NS</);
    expect(html).not.toContain("Running…");
    const busy = render(<Sidebar {...sidebarProps} loading />);
    expect(busy).toContain("Running…");
    expect(busy).toContain('aria-busy="true"');
    expect(busy).toMatch(/<button[^>]*disabled=""[^>]*aria-busy="true"|<button[^>]*aria-busy="true"[^>]*disabled=""/);
  });

  it("shows that downloading is in progress", () => {
    expect(render(<Sidebar {...sidebarProps} downloading />)).toContain("Downloading…");
  });
});

describe("app shell", () => {
  it("starts idle with a plain invitation to run, and never calculates anything itself", () => {
    const api = { symbols: async () => [], backtest: async () => sample, dataQuality: async () => ({}), ingest: async () => ({}) } as unknown as Api;
    const html = render(<App api={api} />);
    expect(html).toContain("Ready when you are");
    expect(html).toContain("Run backtest");
    expect(html).not.toContain('role="alert"');
  });
});
