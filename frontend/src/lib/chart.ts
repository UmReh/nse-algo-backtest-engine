// Pure mappers from the API's chart rows to what the chart library expects, plus the hover text.
// Nothing is calculated here: rows are reshaped and labelled, never altered.

import { plainNumber } from "./format";
import type { ChartMarker, PriceBar } from "./types";

export const MARKER_COLORS = {
  entry: "#1f6b46", // deep green
  signal: "#8a948e", // grey: the strategy's own exit, quieter than a stop
  stop: "#9b3d2e", // red: a stop-loss exit
} as const;

export interface Candle {
  time: string; // YYYY-MM-DD, the day format lightweight-charts uses for daily data
  open: number;
  high: number;
  low: number;
  close: number;
}

export interface MarkerSpec {
  time: string;
  position: "aboveBar" | "belowBar";
  color: string;
  shape: "arrowUp" | "arrowDown";
  text: string;
}

export const toCandles = (price: PriceBar[]): Candle[] =>
  price.map((p) => ({ time: p.date, open: p.open, high: p.high, low: p.low, close: p.close }));

/** What is written on the chart next to the arrow. */
export function markerText(m: ChartMarker): string {
  if (m.side === "BUY") return `BUY ×${m.quantity}`;
  return m.reason === "stop" ? "STOP" : "EXIT";
}

/** Buys hang below the bar, exits stand above it: the library keeps the label clear of its own candle. */
export const toMarkers = (markers: ChartMarker[]): MarkerSpec[] =>
  markers.map((m) => ({
    time: m.date,
    position: m.side === "BUY" ? "belowBar" : "aboveBar",
    color: MARKER_COLORS[m.reason],
    shape: m.side === "BUY" ? "arrowUp" : "arrowDown",
    text: markerText(m),
  }));

/** Round, evenly spaced axis ticks that cover [min, max]: step 1, 2 or 5 times a power of ten. */
export function niceTicks(min: number, max: number, count = 5): number[] {
  const span = max - min;
  if (!(span > 0)) return [min];
  const raw = span / (count - 1);
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((k) => k * power).find((x) => x >= raw) ?? raw;
  const first = Math.floor(min / step) * step;
  const out: number[] = [];
  for (let t = first; t < max + step; t += step) out.push(Math.round(t * 1e6) / 1e6);
  return out;
}

export const markersOn = (markers: ChartMarker[], date: string): ChartMarker[] =>
  markers.filter((m) => m.date === date);

/** "BUY 100 @ 102.00 (entry)" / "SELL 100 @ 96.00 (stop)" */
export const describeMarker = (m: ChartMarker): string =>
  `${m.side} ${m.quantity} @ ${plainNumber(m.price)} (${m.reason})`;

const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/**
 * Label for the chart's time axis, in the same style as the rest of the panel. `kind` is the library's
 * tick type: 0 year, 1 month, 2 day of month. Daily data arrives as "2024-03-05" or {year, month, day}.
 */
export function axisLabel(time: unknown, kind: number): string {
  let y: number, m: number, d: number;
  if (typeof time === "string") [y, m, d] = time.split("-").map(Number) as [number, number, number];
  else if (time && typeof time === "object" && "year" in time) ({ year: y, month: m, day: d } = time as { year: number; month: number; day: number });
  else return "";
  const month = MONTH_NAMES[m - 1] ?? "";
  return kind === 0 ? String(y) : kind === 1 ? month : `${d} ${month}`;
}

export const LEGEND_HINT = "Hover a candle for the exact values. Arrows mark the trades.";

export function legendText(
  candle: { open: number; high: number; low: number; close: number } | undefined,
  markers: ChartMarker[],
): string {
  if (!candle) return LEGEND_HINT;
  const ohlc = `O ${plainNumber(candle.open)}  H ${plainNumber(candle.high)}  L ${plainNumber(candle.low)}  C ${plainNumber(candle.close)}`;
  return markers.length === 0 ? ohlc : `${ohlc}  ·  ${markers.map(describeMarker).join(", ")}`;
}
