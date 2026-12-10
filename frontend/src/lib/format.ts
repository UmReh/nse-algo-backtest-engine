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

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2024-04-05" -> "5 Apr 2024". Written out by hand (not Intl) so every browser says "Sep", never "Sept". */
export function shortDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

const rupeesWhole = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

/** Whole rupees in the Indian grouping, for chart axes: 101000 -> "₹1,01,000". */
export const moneyWhole = (x: number): string => rupeesWhole.format(clean(x, 0));

/**
 * "+3.50 pts vs buy-and-hold": the gap between two returns the engine already gave us, in percentage
 * points. Display only: no new metric, and the engine stays the one place anything is calculated.
 */
export function pointsVsBuyHold(totalReturn: number, buyAndHold: number): { text: string; tone: "gain" | "loss" | "flat" } {
  const pts = clean((totalReturn - buyAndHold) * 100);
  if (pts === 0) return { text: "0.00 pts vs buy-and-hold", tone: "flat" };
  return { text: `${pts > 0 ? "+" : "-"}${Math.abs(pts).toFixed(2)} pts vs buy-and-hold`, tone: pts > 0 ? "gain" : "loss" };
}

/** plural(1, "symbol") -> "1 symbol"; plural(4, "symbol") -> "4 symbols"; plural(1, "day", "days") for irregular words. */
export const plural = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`;

/** "Demo: stored data for 4 NSE stocks, 2023–2024" from what the API says is stored. */
export function demoNote(config: { symbols: string[]; first_date: string | null; last_date: string | null }): string {
  const first = config.first_date?.slice(0, 4);
  const last = config.last_date?.slice(0, 4);
  const years = !first || !last ? "" : first === last ? `, ${first}` : `, ${first}–${last}`;
  return `Demo: stored data for ${plural(config.symbols.length, "NSE stock")}${years}`;
}

/** "Last run: 14:05 · 1.2 s" (the viewer's local time). */
export function lastRunText(at: Date, milliseconds: number): string {
  const hh = String(at.getHours()).padStart(2, "0");
  const mm = String(at.getMinutes()).padStart(2, "0");
  const took = milliseconds < 1000 ? `${Math.round(milliseconds)} ms` : `${(milliseconds / 1000).toFixed(1)} s`;
  return `Last run: ${hh}:${mm} · ${took}`;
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
