import type { BacktestRequest, BacktestResponse, Trade } from "../src/lib/types";
import { DEFAULT_REQUEST } from "../src/lib/form";

const stopped: Trade = {
  symbol: "A", entry_date: "2024-01-22", entry_price: 100, quantity: 200, stop_price: 96,
  exit_date: "2024-01-23", exit_price: 96, exit_reason: "stop", holding_days: 1, gross_pnl: -800,
  commissions: 0, net_pnl: -800, unrealised_pnl: null, return_pct: -4, planned_risk_pct: 2,
  actual_risk_pct: 0.8, r_multiple: -1,
};
const still_open: Trade = {
  ...stopped, symbol: "B", exit_date: null, exit_price: null, exit_reason: "open", gross_pnl: null,
  commissions: null, net_pnl: null, unrealised_pnl: 2000, return_pct: null, r_multiple: null,
};

export const request: BacktestRequest = { ...DEFAULT_REQUEST, symbols: ["A", "B"], end: "2024-03-01" };

export const sample: BacktestResponse = {
  config: request,
  symbols: ["A", "B"],
  dates: 5,
  metrics: {
    final_equity: 101368, total_return: 0.01368, max_drawdown: 0.0153, sharpe: 1.25, win_rate: 0.5,
    num_trades: 2, pct_bars_invested: 0.6, avg_equity_invested: 0.052,
  },
  per_symbol: [
    { symbol: "A", trades: 1, win_rate: 0, net_pnl: -800, commissions: 0, stop_exits: 1, exposure: 0.2, buy_and_hold: 0.08, open_shares: 0, unrealised_pnl: 0 },
    { symbol: "B", trades: 1, win_rate: 1, net_pnl: 768, commissions: 0, stop_exits: 0, exposure: 0.4, buy_and_hold: -0.14, open_shares: 10, unrealised_pnl: 2000 },
  ],
  equal_weight_buy_and_hold: -0.03,
  stop_exits: 1,
  risk: {
    daily_limit_days: ["2024-01-23"], daily_limit_blocked: 1, position_cap_blocked: 2,
    invested_cap_limited: 3, cancelled_entries: 1, killed: false, kill_reason: "",
  },
  trades: [stopped, still_open],
  equity_curve: [
    { date: "2024-01-01", equity: 100000 }, { date: "2024-01-02", equity: 100300 },
    { date: "2024-01-03", equity: 101184 }, { date: "2024-01-04", equity: 101176 },
    { date: "2024-01-05", equity: 101368 },
  ],
  chart: {
    equity: [
      { date: "2024-01-01", value: 100000 }, { date: "2024-01-02", value: 100300 },
      { date: "2024-01-03", value: 101184 }, { date: "2024-01-04", value: 101176 },
      { date: "2024-01-05", value: 101368 },
    ],
    drawdown: [
      { date: "2024-01-01", value: 0 }, { date: "2024-01-02", value: 0 }, { date: "2024-01-03", value: 0 },
      { date: "2024-01-04", value: 0.0000791 }, { date: "2024-01-05", value: 0 },
    ],
    symbols: {
      A: {
        price: [
          { date: "2024-01-22", open: 100, high: 101, low: 99.5, close: 100 },
          { date: "2024-01-23", open: 99, high: 100, low: 95, close: 96 },
        ],
        markers: [
          { date: "2024-01-22", price: 100, side: "BUY", quantity: 200, reason: "entry" },
          { date: "2024-01-23", price: 96, side: "SELL", quantity: 200, reason: "stop" },
        ],
      },
      B: {
        price: [{ date: "2024-01-22", open: 50, high: 51, low: 49, close: 50 }],
        markers: [{ date: "2024-01-22", price: 50, side: "BUY", quantity: 10, reason: "entry" }],
      },
    },
  },
  warnings: {
    A: [
      { date: "2024-01-07", kind: "big_move", severity: "warning", message: "close moved more than 20% in one day" },
      { date: "2024-01-14", kind: "gap", severity: "warning", message: "more than 5 calendar days since previous bar" },
    ],
    B: [],
  },
  downloaded: { A: 12 },
};
