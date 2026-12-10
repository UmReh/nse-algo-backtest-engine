// Types mirroring the API's request and response models (src/api/models.py).
// The panel only displays what the API returns: nothing here is computed in the browser.

export type Sizing = "fixed" | "risk";
export type Slippage = "flat" | "vol";

export interface BacktestRequest {
  symbols: string[];
  start: string; // ISO date
  end: string; // ISO date, exclusive
  short: number;
  long: number;
  cash: number;
  sizing: Sizing;
  stops: boolean;
  risk_per_trade_pct: number;
  max_position_pct: number;
  max_positions: number; // 0 = off
  max_invested_pct: number; // 0 = off
  daily_loss_limit_pct: number; // 0 = off
  kill_switch_pct: number;
  slippage: Slippage; // "flat" 0.05%, or "vol": max(0.05%, k x ATR/close)
  slippage_k: number;
  offline: boolean; // true: stored data only
}

/** Everything about how to run, shared by a backtest and an out-of-sample check. */
export type RunSettings = Omit<BacktestRequest, "start" | "end" | "short" | "long">;

export interface OutOfSampleRequest extends RunSettings {
  train_start: string;
  train_end: string; // exclusive
  test_start: string;
  test_end: string; // exclusive
  shorts: number[];
  longs: number[];
}

export interface Metrics {
  final_equity: number;
  total_return: number; // fractions: 0.21 = +21%
  max_drawdown: number;
  sharpe: number;
  win_rate: number;
  num_trades: number;
  pct_bars_invested: number | null;
  avg_equity_invested: number | null;
}

export interface SymbolRow {
  symbol: string;
  trades: number;
  win_rate: number;
  net_pnl: number;
  commissions: number;
  stop_exits: number;
  exposure: number;
  buy_and_hold: number;
  open_shares: number;
  unrealised_pnl: number;
}

export interface RiskEvents {
  daily_limit_days: string[];
  daily_limit_blocked: number;
  position_cap_blocked: number;
  invested_cap_limited: number;
  cancelled_entries: number;
  killed: boolean;
  kill_reason: string;
}

export interface Trade {
  symbol: string;
  entry_date: string;
  entry_price: number;
  quantity: number;
  stop_price: number | null;
  exit_date: string | null;
  exit_price: number | null;
  exit_reason: string; // "stop" | "signal" | "open"
  holding_days: number;
  gross_pnl: number | null;
  commissions: number | null;
  net_pnl: number | null;
  unrealised_pnl: number | null;
  return_pct: number | null;
  planned_risk_pct: number | null;
  actual_risk_pct: number | null;
  r_multiple: number | null;
}

export interface EquityPoint {
  date: string;
  equity: number;
}

export interface DatedValue {
  date: string;
  value: number;
}

export interface PriceBar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
}

export interface ChartMarker {
  date: string;
  price: number; // the actual fill price
  side: "BUY" | "SELL";
  quantity: number;
  reason: "entry" | "stop" | "signal";
}

export interface SymbolChart {
  price: PriceBar[];
  markers: ChartMarker[];
}

export interface ChartData {
  equity: DatedValue[];
  drawdown: DatedValue[]; // fractions below the running peak: 0.05 = 5%
  symbols: Record<string, SymbolChart>;
}

export interface Issue {
  date: string;
  kind: string;
  severity: string; // "error" | "warning"
  message: string;
}

export interface BacktestResponse {
  config: BacktestRequest;
  symbols: string[];
  dates: number;
  metrics: Metrics;
  per_symbol: SymbolRow[];
  equal_weight_buy_and_hold: number;
  stop_exits: number;
  risk: RiskEvents;
  trades: Trade[];
  equity_curve: EquityPoint[];
  slippage_paid: number; // total rupees slippage cost, already inside the fill prices
  chart: ChartData;
  warnings: Record<string, Issue[]>;
  downloaded: Record<string, number>;
}

/** What the deployment says about itself: a public demo has read-only data and no downloads. */
export interface AppConfig {
  demo: boolean;
  symbols: string[];
  first_date: string | null;
  last_date: string | null;
}

export interface SymbolInfo {
  symbol: string;
  rows: number;
  first_date: string;
  last_date: string;
}

export interface DataQuality {
  symbol: string;
  rows: number;
  errors: number;
  warnings: number;
  issues: Issue[];
}

export interface IngestRequest {
  symbols: string[];
  start: string;
  end: string;
}

export interface IngestResponse {
  rows_added: Record<string, number>;
}

export interface GridRow {
  short: number;
  long: number;
  metrics: Metrics;
  buy_and_hold: number;
}

export interface Period {
  start: string;
  end: string;
  short: number;
  long: number;
  metrics: Metrics;
  buy_and_hold: number; // equal-weight buy and hold over the same period
}

export interface OutOfSampleResponse {
  config: OutOfSampleRequest;
  grid: GridRow[]; // ranked on the training period, best first
  best: { short: number; long: number };
  in_sample: Period;
  out_of_sample: Period;
  grid_median_sharpe: number;
  sharpe_drop: number;
  overfit_warning: boolean;
  warnings: string[];
}
