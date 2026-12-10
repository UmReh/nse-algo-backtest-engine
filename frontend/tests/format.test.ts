import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  CSV_COLUMNS,
  money,
  moneyCompact, moneyWhole, plural, demoNote, pointsVsBuyHold, lastRunText,
  percent,
  plainNumber,
  shortDate,
  signedPercent,
  tradesToCsv,
} from "../src/lib/format";
import { GLOSSARY } from "../src/lib/glossary";
import { DEFAULT_OOS, DEFAULT_REQUEST, joinSymbols, parseIntList, parseSymbols, settingsOf } from "../src/lib/form";
import type { Trade } from "../src/lib/types";

const closed: Trade = {
  symbol: "X.NS", entry_date: "2024-01-22", entry_price: 100, quantity: 200, stop_price: 96,
  exit_date: "2024-01-23", exit_price: 96, exit_reason: "stop", holding_days: 1, gross_pnl: -800,
  commissions: 0, net_pnl: -800, unrealised_pnl: null, return_pct: -4, planned_risk_pct: 2,
  actual_risk_pct: 0.8, r_multiple: -1,
};
const open: Trade = {
  ...closed, exit_date: null, exit_price: null, exit_reason: "open", gross_pnl: null,
  commissions: null, net_pnl: null, unrealised_pnl: 2000, return_pct: null, r_multiple: null,
};

describe("number and date formatting", () => {
  it("formats rupees with Indian grouping and 2 decimals", () => {
    expect(money(100000)).toBe("₹1,00,000.00");
    expect(money(1234.5)).toBe("₹1,234.50");
    expect(money(-1234.5)).toBe("-₹1,234.50");
  });

  it("shortens money for chart axes so the labels do not eat the plot", () => {
    expect(moneyCompact(100800)).toBe("₹1.01L");
    expect(moneyCompact(99900)).toBe("₹99.9K");
    expect(moneyCompact(94000)).toBe("₹94K");
    expect(moneyCompact(12500000)).toBe("₹1.25Cr");
    expect(moneyCompact(-1500)).toBe("-₹1.5K");
    expect(moneyCompact(-0.001)).toBe("₹0");
  });

  it("never shows negative zero", () => {
    expect(money(-0.001)).toBe("₹0.00");
    expect(plainNumber(-0.004)).toBe("0.00");
    expect(percent(-0.00001)).toBe("0.00%");
  });

  it("formats fractions as percentages, with an optional sign", () => {
    expect(percent(0.053)).toBe("5.30%");
    expect(percent(-0.0087)).toBe("-0.87%");
    expect(percent(0.1234, 1)).toBe("12.3%");
    expect(signedPercent(0.0672)).toBe("+6.72%");
    expect(signedPercent(-0.053)).toBe("-5.30%");
    expect(signedPercent(0)).toBe("0.00%");
  });

  it("shows dates the same for every viewer (UTC) and keeps unparseable text", () => {
    expect(shortDate("2024-04-05")).toBe("5 Apr 2024");
    expect(shortDate("2024-12-31")).toBe("31 Dec 2024");
    expect(shortDate("2024-01-01")).toBe("1 Jan 2024");
    expect(shortDate("2024-09-06")).toBe("6 Sep 2024"); // some browsers write "Sept"; this panel never does
    expect(shortDate("not a date")).toBe("not a date");
  });
});

describe("trade CSV", () => {
  it("has the same columns, in the same order, as the engine's trade log", () => {
    const python = readFileSync(new URL("../../src/engine/trade_log.py", import.meta.url), "utf-8");
    const block = /COLUMNS = \[([\s\S]*?)\]/.exec(python)?.[1] ?? "";
    const names = [...block.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect(names.length).toBeGreaterThan(10);
    expect([...CSV_COLUMNS]).toEqual(names);
  });

  it("writes a closed trade with 2-decimal numbers, whole shares and a blank unrealised cell", () => {
    const [header, row] = tradesToCsv([closed]).split("\n");
    expect(header).toBe(CSV_COLUMNS.join(","));
    expect(row).toBe("X.NS,2024-01-22,100.00,200,96.00,2024-01-23,96.00,stop,1,-800.00,0.00,-800.00,,-4.00,2.00,0.80,-1.00");
  });

  it("writes an open trade with blank exit and realised cells", () => {
    const row = tradesToCsv([open]).split("\n")[1];
    expect(row).toBe("X.NS,2024-01-22,100.00,200,96.00,,,open,1,,,,2000.00,,2.00,0.80,");
  });

  it("is header-only for no trades, ends with a newline and quotes awkward text", () => {
    expect(tradesToCsv([])).toBe(`${CSV_COLUMNS.join(",")}\n`);
    expect(tradesToCsv([closed]).endsWith("\n")).toBe(true);
    expect(tradesToCsv([{ ...closed, symbol: 'A,"B"' }]).split("\n")[1]?.startsWith('"A,""B""",')).toBe(true);
  });
});

describe("form helpers", () => {
  it("splits symbols on spaces, commas and semicolons and drops repeats", () => {
    expect(parseSymbols(" RELIANCE.NS, TCS.NS;TCS.NS\n infy.ns ")).toEqual(["RELIANCE.NS", "TCS.NS", "infy.ns"]);
    expect(parseSymbols("   ")).toEqual([]);
    expect(joinSymbols(["A", "B"])).toBe("A, B");
  });

  it("starts from the same defaults as the API", () => {
    const py = readFileSync(new URL("../../src/api/models.py", import.meta.url), "utf-8");
    const grab = (name: string) => Number(new RegExp(`${name}: float = Field\\(\\s*(\\d+(?:\\.\\d+)?)`).exec(py)?.[1]);
    expect(DEFAULT_REQUEST.max_position_pct).toBe(grab("max_position_pct"));
    expect(DEFAULT_REQUEST.max_invested_pct).toBe(grab("max_invested_pct"));
    expect(DEFAULT_REQUEST.daily_loss_limit_pct).toBe(grab("daily_loss_limit_pct"));
    expect(DEFAULT_REQUEST.kill_switch_pct).toBe(grab("kill_switch_pct"));
    expect(DEFAULT_REQUEST.risk_per_trade_pct).toBe(grab("risk_per_trade_pct"));
    expect(DEFAULT_REQUEST.slippage_k).toBe(grab("slippage_k"));
    expect(py).toMatch(new RegExp(`slippage: Literal\\["flat", "vol"\\] = Field\\(\\s*"${DEFAULT_REQUEST.slippage}"`));
  });

  it("sends the slippage settings with the run settings, not with the dates", () => {
    const s = settingsOf(DEFAULT_REQUEST) as Record<string, unknown>;
    expect(s.slippage).toBe("flat");
    expect(s.slippage_k).toBe(0.05);
  });
});

describe("out-of-sample form helpers", () => {
  it("parses a list of window sizes: whole numbers of at least 1, in order, without repeats", () => {
    expect(parseIntList("5, 10 20")).toEqual([5, 10, 20]);
    expect(parseIntList("30;50,30")).toEqual([30, 50]);
    expect(parseIntList("five, 0, -3, 2.5, 7")).toEqual([7]);
    expect(parseIntList("")).toEqual([]);
  });

  it("keeps only how-to-run settings: no dates and no MA windows", () => {
    const s = settingsOf(DEFAULT_REQUEST) as Record<string, unknown>;
    for (const gone of ["start", "end", "short", "long"]) expect(s).not.toHaveProperty(gone);
    expect(s.sizing).toBe("risk");
    expect(s.max_positions).toBe(3);
    expect(s.symbols).toEqual(["RELIANCE.NS"]);
  });

  it("defaults to the same windows and grids as the API", () => {
    const py = readFileSync(new URL("../../src/api/models.py", import.meta.url), "utf-8");
    const list = (name: string) => {
      const m = new RegExp(`${name}: list\\[int\\] = Field\\(\\s*\\[([\\d, ]+)\\]`).exec(py)?.[1] ?? "";
      return m.split(",").map((x) => Number(x.trim()));
    };
    expect(DEFAULT_OOS.shorts).toEqual(list("shorts"));
    expect(DEFAULT_OOS.longs).toEqual(list("longs"));
    expect(DEFAULT_OOS.train_end <= DEFAULT_OOS.test_start).toBe(true);
  });
});

describe("typography and glossary", () => {
  it("uses no monospace font anywhere in the interface source", () => {
    const root = new URL("../", import.meta.url);
    const files = readdirSync(new URL("src/", root), { recursive: true }).filter(
      (f) => /\.(tsx?|css)$/.test(f) && !f.endsWith("generated.css"),
    );
    expect(files.length).toBeGreaterThan(10);
    const offenders = files.filter((f) => /font-mono|monospace|ui-monospace/.test(readFileSync(new URL(`src/${f}`, root), "utf-8")));
    expect(offenders).toEqual([]);
    for (const extra of ["tailwind.config.js", "index.html"]) {
      expect(readFileSync(new URL(extra, root), "utf-8")).not.toMatch(/monospace/);
    }
  });

  it("sets tabular figures once on the body and keeps headings in the serif font", () => {
    const css = readFileSync(new URL("../src/styles.css", import.meta.url), "utf-8");
    expect(css).toMatch(/body \{[^}]*tabular-nums/);
    expect(css).toMatch(/h1, h2, h3 \{[^}]*font-serif/);
  });

  it("has a one-sentence explanation for each of the four terms", () => {
    expect(Object.keys(GLOSSARY).sort()).toEqual(["exposure", "maxDrawdown", "rMultiple", "sharpe"]);
    for (const text of Object.values(GLOSSARY)) {
      expect(text.length).toBeGreaterThan(20);
      expect(text.length).toBeLessThan(170);
      expect(text).not.toContain("\n");
      expect(text.endsWith(".")).toBe(true);
    }
  });
});

describe("round 2 formatting", () => {
  it("writes whole rupees in Indian grouping for the equity axis", () => {
    expect(moneyWhole(99900)).toBe("₹99,900");
    expect(moneyWhole(101000)).toBe("₹1,01,000");
    expect(moneyWhole(1250000)).toBe("₹12,50,000");
    expect(moneyWhole(-0.2)).toBe("₹0");
  });

  it("states the gap to buy-and-hold in points, with the sign and the colour", () => {
    expect(pointsVsBuyHold(-0.0265, -0.0615)).toEqual({ text: "+3.50 pts vs buy-and-hold", tone: "gain" });
    expect(pointsVsBuyHold(-0.053, 0.0672)).toEqual({ text: "-12.02 pts vs buy-and-hold", tone: "loss" });
    expect(pointsVsBuyHold(0.05, 0.05)).toEqual({ text: "0.00 pts vs buy-and-hold", tone: "flat" });
    expect(pointsVsBuyHold(0.01368, -0.03).text).toBe("+4.37 pts vs buy-and-hold");
  });

  it("writes the last-run line with a zero-padded time and one decimal of seconds", () => {
    expect(lastRunText(new Date(2024, 0, 5, 9, 7), 1234)).toBe("Last run: 09:07 · 1.2 s");
    expect(lastRunText(new Date(2024, 0, 5, 14, 30), 40.4)).toBe("Last run: 14:30 · 40 ms");
  });
});

describe("plural", () => {
  it("says 1 symbol, 4 symbols, 0 symbols, and handles irregular words", () => {
    expect(plural(1, "symbol")).toBe("1 symbol");
    expect(plural(4, "symbol")).toBe("4 symbols");
    expect(plural(0, "symbol")).toBe("0 symbols");
    expect(plural(1, "trading day")).toBe("1 trading day");
    expect(plural(246, "trading day")).toBe("246 trading days");
    expect(plural(2, "entry", "entries")).toBe("2 entries");
  });
});

describe("demo note", () => {
  it("words what the demo holds from what the API reports", () => {
    const four = ["A", "B", "C", "D"];
    expect(demoNote({ symbols: four, first_date: "2023-01-02", last_date: "2024-12-31" })).toBe("Demo: stored data for 4 NSE stocks, 2023–2024");
    expect(demoNote({ symbols: ["A"], first_date: "2024-01-01", last_date: "2024-12-31" })).toBe("Demo: stored data for 1 NSE stock, 2024");
    expect(demoNote({ symbols: four, first_date: null, last_date: null })).toBe("Demo: stored data for 4 NSE stocks");
  });
});
