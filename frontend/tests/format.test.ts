import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  CSV_COLUMNS,
  money,
  percent,
  plainNumber,
  shortDate,
  signedPercent,
  tradesToCsv,
} from "../src/lib/format";
import { DEFAULT_REQUEST, joinSymbols, parseSymbols } from "../src/lib/form";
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
  });
});
