import { describe, expect, it } from "vitest";
import {
  LEGEND_HINT, MARKER_COLORS, describeMarker, legendText, markerText, markersOn, toCandles, toMarkers,
} from "../src/lib/chart";
import type { ChartMarker } from "../src/lib/types";

const buy: ChartMarker = { date: "2024-01-22", price: 100, side: "BUY", quantity: 200, reason: "entry" };
const stop: ChartMarker = { date: "2024-01-23", price: 95.952, side: "SELL", quantity: 200, reason: "stop" };
const exit: ChartMarker = { date: "2024-02-01", price: 108, side: "SELL", quantity: 200, reason: "signal" };

describe("chart mappers", () => {
  it("turns price rows into candles keyed by day, without changing a value", () => {
    const rows = [{ date: "2024-01-22", open: 100, high: 101, low: 99.5, close: 100.25 }];
    expect(toCandles(rows)).toEqual([{ time: "2024-01-22", open: 100, high: 101, low: 99.5, close: 100.25 }]);
    expect(toCandles([])).toEqual([]);
  });

  it("puts buys below the bar as green up-arrows and sells above it as down-arrows", () => {
    const [b] = toMarkers([buy]);
    expect(b).toEqual({ time: "2024-01-22", position: "belowBar", shape: "arrowUp", color: MARKER_COLORS.entry, text: "BUY 200" });
    const [s] = toMarkers([stop]);
    expect(s).toMatchObject({ position: "aboveBar", shape: "arrowDown", color: MARKER_COLORS.stop, text: "STOP" });
  });

  it("tells a stop-loss exit apart from the strategy's own exit by colour and text", () => {
    expect(markerText(stop)).toBe("STOP");
    expect(markerText(exit)).toBe("EXIT");
    expect(MARKER_COLORS.stop).not.toBe(MARKER_COLORS.signal);
    expect(toMarkers([exit])[0]?.color).toBe(MARKER_COLORS.signal);
  });

  it("keeps the order of the markers it is given", () => {
    expect(toMarkers([buy, stop, exit]).map((m) => m.time)).toEqual(["2024-01-22", "2024-01-23", "2024-02-01"]);
  });

  it("finds the trades on one date", () => {
    expect(markersOn([buy, stop, exit], "2024-01-23")).toEqual([stop]);
    expect(markersOn([buy, stop], "2030-01-01")).toEqual([]);
  });
});

describe("hover legend", () => {
  const candle = { open: 99, high: 100, low: 95, close: 96 };

  it("describes a trade in words with the exact fill price", () => {
    expect(describeMarker(buy)).toBe("BUY 200 @ 100.00 (entry)");
    expect(describeMarker(stop)).toBe("SELL 200 @ 95.95 (stop)");
  });

  it("shows a hint until there is a candle under the cursor", () => {
    expect(legendText(undefined, [])).toBe(LEGEND_HINT);
    expect(legendText(undefined, [buy])).toBe(LEGEND_HINT);
  });

  it("shows exact open, high, low and close, plus any trade on that date", () => {
    expect(legendText(candle, [])).toBe("O 99.00  H 100.00  L 95.00  C 96.00");
    expect(legendText(candle, [stop])).toBe("O 99.00  H 100.00  L 95.00  C 96.00  ·  SELL 200 @ 95.95 (stop)");
    expect(legendText(candle, [buy, exit])).toContain("BUY 200 @ 100.00 (entry), SELL 200 @ 108.00 (signal)");
  });
});
