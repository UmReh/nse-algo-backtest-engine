// Pure mappers from the API's chart rows to what the chart library expects, plus the hover text.
// Nothing is calculated here: rows are reshaped and labelled, never altered.

import { plainNumber } from "./format";
import type { ChartMarker, PriceBar } from "./types";

export const MARKER_COLORS = {
  entry: "#1f6b46", // deep green
  signal: "#2c3a33", // dark ink: the strategy's own exit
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
  if (m.side === "BUY") return `BUY ${m.quantity}`;
  return m.reason === "stop" ? "STOP" : "EXIT";
}

export const toMarkers = (markers: ChartMarker[]): MarkerSpec[] =>
  markers.map((m) => ({
    time: m.date,
    position: m.side === "BUY" ? "belowBar" : "aboveBar",
    color: MARKER_COLORS[m.reason],
    shape: m.side === "BUY" ? "arrowUp" : "arrowDown",
    text: markerText(m),
  }));

export const markersOn = (markers: ChartMarker[], date: string): ChartMarker[] =>
  markers.filter((m) => m.date === date);

/** "BUY 100 @ 102.00 (entry)" / "SELL 100 @ 96.00 (stop)" */
export const describeMarker = (m: ChartMarker): string =>
  `${m.side} ${m.quantity} @ ${plainNumber(m.price)} (${m.reason})`;

export const LEGEND_HINT = "Hover a candle for the exact values. Arrows mark the trades.";

export function legendText(
  candle: { open: number; high: number; low: number; close: number } | undefined,
  markers: ChartMarker[],
): string {
  if (!candle) return LEGEND_HINT;
  const ohlc = `O ${plainNumber(candle.open)}  H ${plainNumber(candle.high)}  L ${plainNumber(candle.low)}  C ${plainNumber(candle.close)}`;
  return markers.length === 0 ? ohlc : `${ohlc}  ·  ${markers.map(describeMarker).join(", ")}`;
}
