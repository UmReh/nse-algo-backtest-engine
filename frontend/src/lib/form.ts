// Form defaults (the same as the API's) and small input helpers. No calculations.

import type { BacktestRequest } from "./types";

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
  offline: true,
};

/** "reliance.ns, TCS.NS  infy.ns" -> ["reliance.ns", "TCS.NS", "infy.ns"] (split, trimmed, no repeats) */
export function parseSymbols(text: string): string[] {
  return [...new Set(text.split(/[\s,;]+/).filter((s) => s.length > 0))];
}

export const joinSymbols = (symbols: string[]): string => symbols.join(", ");
