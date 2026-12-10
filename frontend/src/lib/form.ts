// Form defaults (the same as the API's) and small input helpers. No calculations.

import type { BacktestRequest, RunSettings } from "./types";

export const DEFAULT_REQUEST: BacktestRequest = {
  symbols: ["RELIANCE.NS"],
  start: "2024-01-01",
  end: "2025-01-01",
  short: 10,
  long: 30,
  cash: 100000,
  sizing: "risk",
  stops: true,
  risk_per_trade_pct: 2,
  max_position_pct: 20,
  max_positions: 3,
  max_invested_pct: 60,
  daily_loss_limit_pct: 3,
  kill_switch_pct: 20,
  slippage: "flat",
  slippage_k: 0.05,
  offline: true,
};

/** "reliance.ns, TCS.NS  infy.ns" -> ["reliance.ns", "TCS.NS", "infy.ns"] (split, trimmed, no repeats) */
export function parseSymbols(text: string): string[] {
  return [...new Set(text.split(/[\s,;]+/).filter((s) => s.length > 0))];
}

export const joinSymbols = (symbols: string[]): string => symbols.join(", ");

/** The out-of-sample windows and grids (the same defaults as the API). */
export const DEFAULT_OOS = {
  train_start: "2023-01-01",
  train_end: "2024-01-01",
  test_start: "2024-01-01",
  test_end: "2025-01-01",
  shorts: [5, 10, 20],
  longs: [30, 50, 100],
};

/** "5, 10 20" -> [5, 10, 20]: whole numbers of at least 1, in the order given, without repeats. */
export function parseIntList(text: string): number[] {
  const numbers = text
    .split(/[\s,;]+/)
    .filter((s) => /^\d+$/.test(s))
    .map(Number)
    .filter((n) => n >= 1);
  return [...new Set(numbers)];
}

/** The part of the form that says how to run (everything except the dates and the MA windows). */
export function settingsOf(form: BacktestRequest): RunSettings {
  const { start: _start, end: _end, short: _short, long: _long, ...settings } = form;
  return settings;
}
