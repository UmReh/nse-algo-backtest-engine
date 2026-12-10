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
import { GLOSSARY } from "../src/lib/glossary";
import type { SymbolChart } from "../src/lib/types";
import { DEFAULT_REQUEST } from "../src/lib/form";
import { Info } from "../src/components/Info";
import { PriceChart } from "../src/components/PriceChart";
import { OutOfSamplePanel, type OosForm } from "../src/components/OutOfSamplePanel";
import { OutOfSampleView } from "../src/components/OutOfSampleView";
import { oosSample, sample } from "./fixtures";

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
  it("shows each risk event as a status pill: amber with the count, green when nothing happened", () => {
    const html = render(<RiskEventsPanel risk={sample.risk} />);
    expect(html).toContain("Triggered on 1 day(s)");
    expect(html).toContain("23 Jan 2024; 1 buy order(s) blocked");
    expect(html).toContain("2 buy order(s) blocked");
    expect(html).toContain("3 buy order(s) resized or rejected");
    expect(html).toContain("1 cancelled");
    expect((html.match(/bg-amber-50/g) ?? []).length).toBe(4);
    expect((html.match(/bg-forest-50/g) ?? []).length).toBe(1); // only the kill switch is clean
    expect(html).toContain("Not triggered");
    const quiet = render(<RiskEventsPanel risk={{ ...sample.risk, daily_limit_days: [], daily_limit_blocked: 0, position_cap_blocked: 0, invested_cap_limited: 0, cancelled_entries: 0 }} />);
    expect((quiet.match(/Not triggered/g) ?? []).length).toBe(5);
    expect(quiet).not.toContain("bg-amber-50");
  });

  it("makes a tripped kill switch impossible to miss", () => {
    const risk = { ...sample.risk, killed: true, kill_reason: "equity 79.00 is over 20% below peak 100.00" };
    const html = render(<RiskEventsPanel risk={risk} />);
    expect(html).toContain(">ON<");
    expect(html).toContain("equity 79.00 is over 20% below peak 100.00");
    expect(html).toContain("bg-loss/10");
  });

  it("groups warnings by symbol and says when there are none", () => {
    const html = render(<WarningsPanel warnings={sample.warnings} downloaded={sample.downloaded} />);
    expect(html).toContain("(2)");
    expect(html).toContain("close moved more than 20% in one day");
    expect(html).toContain("A 12 new rows");
    const clean = render(<WarningsPanel warnings={{ A: [] }} downloaded={{}} />);
    expect(clean).toContain("No data-quality warnings.");
    expect(clean).toContain("✓");
    expect(html).not.toContain("✓");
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

describe("out-of-sample view", () => {
  const html = render(<OutOfSampleView data={oosSample} />);

  it("puts the in-sample and out-of-sample results side by side with the exact numbers", () => {
    expect(html).toContain("In-sample against out-of-sample");
    expect(html).toContain("₹1,04,190.00"); // 100,000 x (1 + 4.19%)
    expect(html).toContain("+4.19%");
    expect(html).toContain("-2.12%");
    expect(html).toContain("1.76");
    expect(html).toContain("-1.13");
    expect(html).toContain("(drop 2.89)");
    expect(html).toContain("pair 5/50");
  });

  it("shows the overfitting warning with each reason when the API raised one", () => {
    expect(html).toContain("Possible overfitting");
    expect(html).toContain("Sharpe fell from 1.76 in-sample");
    expect(html).toContain("lost 2.12% out-of-sample");
    expect(html).not.toContain("No overfitting warning");
  });

  it("says plainly when there is no warning", () => {
    const quiet = render(<OutOfSampleView data={{ ...oosSample, overfit_warning: false, warnings: [] }} />);
    expect(quiet).toContain("No overfitting warning");
    expect(quiet).not.toContain("Possible overfitting");
  });

  it("ranks the grid, highlights the chosen pair once and explains the median", () => {
    expect(html).toContain("Grid on the training period");
    expect((html.match(/>chosen</g) ?? []).length).toBe(1);
    const rows = html.split("<tr").slice(2); // skip the header row
    const marked = rows.filter((r) => r.includes(">chosen<"));
    expect(marked).toHaveLength(1);
    expect(marked[0]).toContain("5 / 50"); // the badge is on the pair the API chose, not on some other row
    expect(rows.find((r) => r.includes("5 / 30"))).not.toContain(">chosen<");
    expect(html.indexOf("5 / 50")).toBeLessThan(html.indexOf("10 / 30"));
    expect(html).toContain("Median Sharpe of the 3 pairs: 1.56");
    expect(html).toContain("flatters it");
  });

  it("is honest about the limitation", () => {
    expect(html).toContain("one sample");
  });
});

describe("out-of-sample form", () => {
  const form: OosForm = {
    train_start: "2023-01-01", train_end: "2024-01-01", test_start: "2024-01-01", test_end: "2025-01-01",
    shorts: "5, 10, 20", longs: "30, 50, 100",
  };
  const props = { form, symbols: ["RELIANCE.NS"], loading: false, downloading: false, onForm: noop, onRun: noop, onDownload: noop };

  it("has a control for every window and grid and says how the grids were read", () => {
    const html = render(<OutOfSamplePanel {...props} />);
    for (const label of ["Training start", "Training end (exclusive)", "Test start", "Test end (exclusive)", "Short windows", "Long windows", "Run out-of-sample check"]) {
      expect(html, label).toContain(label);
    }
    expect(html).toContain("3 value(s): 5, 10, 20");
    expect(html).toContain("RELIANCE.NS");
  });

  it("shows progress and disables the run button while the grid runs", () => {
    const html = render(<OutOfSamplePanel {...props} loading />);
    expect(html).toContain("Running the grid…");
    expect(html).toContain('aria-busy="true"');
  });

  it("shows how many values were understood when the text is odd", () => {
    expect(render(<OutOfSamplePanel {...props} form={{ ...form, shorts: "x, y" }} />)).toContain("0 value(s): none");
  });
});

describe("tabs", () => {
  it("offers the backtest view and the out-of-sample view, starting on the backtest", () => {
    const api = { symbols: async () => [], backtest: async () => sample } as unknown as Api;
    const html = render(<App api={api} />);
    expect(html).toContain(">Backtest<");
    expect(html).toContain(">Out-of-sample<");
    expect(html).toMatch(/aria-selected="true"[^>]*>Backtest</);
    expect(html).toContain("Ready when you are");
    expect(html).not.toContain("Out-of-sample check");
  });
});

describe("slippage controls and card", () => {
  it("offers both models and only asks for k when the volatility model is chosen", () => {
    const flat = render(<Sidebar {...sidebarProps} />);
    expect(flat).toContain("Flat 0.05%");
    expect(flat).toContain("Volatility-based");
    expect(flat).not.toContain("k (× ATR/close)");
    expect(flat).not.toMatch(/<select[^>]*disabled[^>]*>\s*<option value="flat"/);
    const vol = render(<Sidebar {...sidebarProps} form={{ ...DEFAULT_REQUEST, slippage: "vol", slippage_k: 0.2 }} />);
    expect(vol).toContain("k (× ATR/close)");
    expect(vol).toContain("grows when the stock is volatile");
    expect(vol).toContain("value=\"0.2\"");
  });

  it("shows the total slippage paid with the model that produced it", () => {
    const flat = render(<MetricCards data={sample} />);
    expect(flat).toContain("Slippage paid");
    expect(flat).toContain("₹131.17");
    expect(flat).toContain("flat 0.05%; already inside the fill prices");
    const vol = { ...sample, config: { ...sample.config, slippage: "vol" as const, slippage_k: 0.1 } };
    expect(render(<MetricCards data={vol} />)).toContain("volatility model, k = 0.1");
  });
});

describe("panel polish", () => {
  it("lays the six metric cards out as 1, 2 and 3 columns and keeps slippage out of the grid", () => {
    const html = render(<MetricCards data={sample} />);
    expect(html).toContain("grid-cols-1");
    expect(html).toContain("sm:grid-cols-2");
    expect(html).toContain("xl:grid-cols-3");
    expect((html.match(/<div class="card">/g) ?? []).length).toBe(6); // no seventh card sitting alone
    expect(html).toMatch(/<p class="[^"]*text-xs[^"]*" aria-label="Slippage paid">/); // a small line instead
  });

  it("puts big numbers in Inter, not in the serif heading font", () => {
    // the body sets tabular figures for every number (tested in format.test.ts); the few big standalone values use
    // proportional figures, because tabular ones leave a wide gap after a minus sign ("- 2.65%")
    const html = render(<MetricCards data={sample} />);
    expect(html).toContain("proportional-nums");
    expect(html).not.toContain("font-serif");
  });

  it("never lets a table cell wrap its number: the card scrolls sideways instead", () => {
    for (const html of [
      render(<TradesTable trades={sample.trades} fileName="t.csv" />),
      render(<PerSymbolTable rows={sample.per_symbol} />),
      render(<OutOfSampleView data={oosSample} />),
    ]) {
      const cells = html.match(/<td class="[^"]*"/g) ?? [];
      expect(cells.length).toBeGreaterThan(5);
      expect(cells.every((c) => c.includes("whitespace-nowrap"))).toBe(true);
    }
  });

  it("keeps the Reset zoom button and the marker count on one line each, wrapping the header instead", () => {
    const html = render(<PriceChart symbol="A" chart={sample.chart.symbols["A"] as SymbolChart} />);
    expect(html).toMatch(/<button[^>]*whitespace-nowrap[^>]*>Reset zoom/);
    expect(html).toMatch(/<span class="whitespace-nowrap[^"]*">2 trade marker\(s\)/);
    expect(html).toContain("flex-wrap");
  });

  it("explains Sharpe, max drawdown and exposure on the cards in one line each", () => {
    const html = render(<MetricCards data={sample} />);
    expect((html.match(/role="tooltip"/g) ?? []).length).toBe(3);
    for (const key of ["sharpe", "maxDrawdown", "exposure"] as const) expect(html).toContain(GLOSSARY[key]);
  });

  it("explains R on the trades table and exposure on the per-symbol table", () => {
    expect(render(<TradesTable trades={sample.trades} fileName="t.csv" />)).toContain(GLOSSARY.rMultiple);
    expect(render(<PerSymbolTable rows={sample.per_symbol} />)).toContain(GLOSSARY.exposure);
  });

  it("explains the same terms in the out-of-sample cards", () => {
    const html = render(<OutOfSampleView data={oosSample} />);
    expect((html.match(/role="tooltip"/g) ?? []).length).toBe(6); // three terms in each of the two cards
  });

  it("builds a tooltip that works by hover, keyboard focus and tap, and can open to the left near an edge", () => {
    const html = render(<Info term="rMultiple" align="right" />);
    expect(html).toContain(`aria-label="${GLOSSARY.rMultiple}"`);
    expect(html).toContain("tabindex=\"0\"");
    expect(html).toContain("group-hover:block");
    expect(html).toContain("group-focus-within:block");
    expect(html).toContain("right-0");
    expect(render(<Info term="sharpe" />)).toContain("left-0");
  });

  it("gives each candle chart a Reset zoom button and a size that comes from CSS, not fixed pixels", () => {
    const html = render(<PriceChart symbol="A" chart={sample.chart.symbols["A"] as SymbolChart} />);
    expect(html).toContain("Reset zoom");
    expect(html).toContain("h-64");
    expect(html).toContain("sm:h-80");
    expect(html).not.toContain("height:320");
  });
});

describe("tooltip placement", () => {
  it("anchors card tooltips to the whole card so they cannot overflow it", () => {
    const html = render(<Info term="sharpe" anchor="card" />);
    expect(html).toContain("inset-x-4");
    expect(html).not.toContain("relative"); // the surrounding .card is the positioned ancestor
    const iconBubble = render(<Info term="sharpe" />);
    expect(iconBubble).toContain("relative");
    expect(iconBubble).toContain("max-w-[calc(100vw-3rem)]"); // never wider than the screen
  });

  it("uses card-anchored tooltips on the metric cards and the table headers", () => {
    expect(render(<MetricCards data={sample} />).match(/inset-x-4/g)?.length).toBe(3);
    expect(render(<TradesTable trades={sample.trades} fileName="t.csv" />)).toContain("inset-x-4");
    expect(render(<PerSymbolTable rows={sample.per_symbol} />)).toContain("inset-x-4");
  });

  it("keeps a table scrolling sideways inside its card, not the card itself, so tooltips are never clipped", () => {
    const html = render(<PerSymbolTable rows={sample.per_symbol} />);
    expect(html).toMatch(/<section class="card" aria-label="Per symbol">/);
    expect(html).toContain("overflow-x-auto");
  });
});

describe("panel polish 2", () => {
  const results = render(<Results data={sample} />);

  it("writes every date as 1 Jan 2024, including the header", () => {
    expect(results).toContain("1 Jan 2024 to 1 Mar 2024");
    expect(results).not.toMatch(/\d{4}-\d{2}-\d{2}/);
  });

  it("words the Final equity line as 'N symbol · M trading days', singular when it is one", () => {
    const one = render(<MetricCards data={{ ...sample, symbols: ["A"], dates: 1 }} />);
    expect(one).toContain("1 symbol · 1 trading day<");
    expect(render(<MetricCards data={{ ...sample, symbols: ["A", "B", "C", "D"], dates: 246 }} />)).toContain("4 symbols · 246 trading days");
    expect(one).not.toContain("symbol(s)");
  });

  it("lines the Slippage paid text up with the card text (same 1.25rem side padding)", () => {
    expect(render(<MetricCards data={sample} />)).toMatch(/<p class="px-5 [^"]*" aria-label="Slippage paid">/);
  });

  it("shows how the strategy compares with buy-and-hold, in points, on the Total return card", () => {
    const cards = render(<MetricCards data={sample} />);
    expect(cards).toContain("+4.37 pts vs buy-and-hold");
    expect(cards).toMatch(/text-gain">\+4.37 pts/);
    const behind = { ...sample, equal_weight_buy_and_hold: 0.2 };
    expect(render(<MetricCards data={behind} />)).toMatch(/text-loss">-18.63 pts/);
  });

  it("right-aligns every numeric column, header and cells, with tabular figures", () => {
    const trades = render(<TradesTable trades={sample.trades} fileName="t.csv" />);
    const per = render(<PerSymbolTable rows={sample.per_symbol} />);
    for (const h of ["Qty", "In", "Out", "Bars", "Net P&amp;L", "R"]) expect(trades).toMatch(new RegExp(`<th[^>]*text-right[^>]*>${h}`));
    for (const h of ["Symbol", "Entry", "Exit", "Reason"]) expect(trades).toMatch(new RegExp(`<th[^>]*text-left[^>]*>${h}`));
    for (const h of ["Trades", "Win rate", "Net P&amp;L", "Exposure", "Stop exits", "Buy and hold"]) expect(per).toMatch(new RegExp(`<th[^>]*text-right[^>]*>${h}`));
    expect((trades.match(/text-right tabular-nums/g) ?? []).length).toBeGreaterThanOrEqual(2 * 6);
    expect((per.match(/text-right tabular-nums/g) ?? []).length).toBeGreaterThanOrEqual(sample.per_symbol.length * 6);
    expect(render(<OutOfSampleView data={oosSample} />)).toContain("text-right tabular-nums");
  });

  it("explains the equity chart's dashed line in rupees and keeps the TradingView attribution", () => {
    expect(results).toContain("Dashed line: starting cash ₹1,00,000.00");
    const chart = render(<PriceChart symbol="A" chart={sample.chart.symbols["A"] as SymbolChart} />);
    expect(chart).toContain('href="https://www.tradingview.com/"');
    expect(chart).toContain("Charts by TradingView");
    expect(chart).toContain('rel="noopener noreferrer"');
  });

  it("makes the sidebar sections collapsible, with only Data and Strategy open at first", () => {
    const side = render(<Sidebar {...sidebarProps} />);
    const sections = [...side.matchAll(/<details([^>]*)>\s*<summary[^>]*>([^<]*)</g)];
    expect(sections.map((m) => m[2])).toEqual(["Data", "Strategy", "Sizing and risk", "Portfolio limits", "Costs"]);
    expect(sections.map((m) => m[1]?.includes("open"))).toEqual([true, true, false, false, false]);
    expect(side).toContain("Short window"); // a collapsed section still keeps its fields in the form
    expect(side).toContain("Kill switch (%)");
  });

  it("pins the Run button to the bottom of the sidebar, with the last run under it", () => {
    const idle = render(<Sidebar {...sidebarProps} />);
    expect(idle).toMatch(/sticky bottom-0[^"]*"><button type="submit"/);
    // the footer is solid ivory with a 1px #E4DCCB top border and an upward shadow, and the sections leave room for it:
    // padding 7rem = the footer's 6rem + 1rem, with the footer pulled up over that padding by its own height
    expect(idle).toMatch(/sticky bottom-0[^"]*-mt-24 h-24 border-t border-\[#E4DCCB\] bg-ivory-50[^"]*shadow-\[0_-8px_14px_-8px/);
    expect(idle).toContain("pb-28");
    expect(idle).toContain("Not run yet");
    expect(render(<Sidebar {...sidebarProps} lastRun="Last run: 14:05 · 1.2 s" />)).toContain("Last run: 14:05 · 1.2 s");
    expect(idle).toContain("1 Jan 2024 to 31 Dec 2024"); // stored-symbol tooltips use the same date style
  });

  it("shows a real empty state with three steps before the first run", () => {
    const api = { symbols: async () => [], backtest: async () => sample } as unknown as Api;
    const html = render(<App api={api} />);
    expect(html).toContain("Ready when you are");
    expect(html).toContain("Press Run backtest at the bottom of the sidebar.");
    expect((html.match(/<li class="flex gap-3">/g) ?? []).length).toBe(3);
  });
});

describe("public demo", () => {
  const note = "Demo: stored data for 4 NSE stocks, 2023–2024";

  it("hides the download button and the stored-only toggle and shows the demo note", () => {
    const demo = render(<Sidebar {...sidebarProps} demoNote={note} />);
    expect(demo).toContain(note);
    expect(demo).not.toContain("Download data for these symbols");
    expect(demo).not.toContain("Use stored data only");
    const normal = render(<Sidebar {...sidebarProps} />);
    expect(normal).toContain("Download data for these symbols");
    expect(normal).toContain("Use stored data only");
    expect(normal).not.toContain("Demo:");
  });

  it("hides the out-of-sample download button in the demo", () => {
    const props = { form: { train_start: "2023-01-01", train_end: "2024-01-01", test_start: "2024-01-01", test_end: "2025-01-01", shorts: "5, 10, 20", longs: "30, 50, 100" } as OosForm, symbols: ["A.NS"], loading: false, downloading: false, onForm: noop, onRun: noop, onDownload: noop };
    expect(render(<OutOfSamplePanel {...props} demo />)).not.toContain("Download data for the whole span");
    expect(render(<OutOfSamplePanel {...props} />)).toContain("Download data for the whole span");
  });

  it("starts as a normal (non-demo) panel until the API says otherwise", () => {
    const api = { symbols: async () => [], config: async () => ({ demo: false, symbols: [], first_date: null, last_date: null }) } as unknown as Api;
    const html = render(<App api={api} />);
    expect(html).not.toContain("Demo:");
    expect(html).toContain("Download data for these symbols");
  });
});
