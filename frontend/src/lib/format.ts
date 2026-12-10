// Display formatting only: no financial calculation happens in the browser.
// (Turning a fraction like 0.053 into the text "5.30%" is presentation, not analysis.)

import type { Trade } from "./types";

const rupees = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** Round to 2 decimals for display and never show "-0.00". */
function clean(x: number, digits = 2): number {
  const r = Number(x.toFixed(digits));
  return Object.is(r, -0) ? 0 : r;
}

const rupeesCompact = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  notation: "compact",
  maximumFractionDigits: 2,
});

/** Short money for chart axes: 100800 -> "₹1.01L" (lakh), so the labels do not eat the plot. */
export const moneyCompact = (x: number): string => rupeesCompact.format(clean(x));

export const money = (x: number): string => rupees.format(clean(x));

export const plainNumber = (x: number, digits = 2): string => clean(x, digits).toFixed(digits);

/** 0.053 -> "5.30%" */
export const percent = (fraction: number, digits = 2): string =>
  `${plainNumber(fraction * 100, digits)}%`;

/** 0.053 -> "+5.30%", -0.0087 -> "-0.87%" */
export const signedPercent = (fraction: number, digits = 2): string => {
  const text = percent(fraction, digits);
  return text.startsWith("-") || text.startsWith("0.00") ? text : `+${text}`;
};

/** "2024-04-05" -> "5 Apr 2024" (UTC, so the viewer's time zone never shifts the day) */
export function shortDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(d);
}

/** The same columns, order and 2-decimal rule as the engine's own trade-log CSV. */
export const CSV_COLUMNS = [
  "symbol", "entry_date", "entry_price", "quantity", "stop_price", "exit_date", "exit_price",
  "exit_reason", "holding_days", "gross_pnl", "commissions", "net_pnl", "unrealised_pnl",
  "return_pct", "planned_risk_pct", "actual_risk_pct", "r_multiple",
] as const;

const WHOLE_NUMBER_COLUMNS = new Set<string>(["quantity", "holding_days"]);

function csvCell(column: string, value: unknown): string {
  if (value === null || value === undefined) return "";
  const text =
    typeof value === "number" && !WHOLE_NUMBER_COLUMNS.has(column) ? plainNumber(value) : String(value);
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function tradesToCsv(trades: Trade[]): string {
  const rows = trades.map((t) =>
    CSV_COLUMNS.map((c) => csvCell(c, (t as unknown as Record<string, unknown>)[c])).join(","),
  );
  return `${[CSV_COLUMNS.join(","), ...rows].join("\n")}\n`;
}
