import { CandlestickSeries, createChart, createSeriesMarkers, type Time } from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { LEGEND_HINT, legendText, markersOn, toCandles, toMarkers } from "../lib/chart";
import type { SymbolChart } from "../lib/types";

export function PriceChart({ symbol, chart }: { symbol: string; chart: SymbolChart }) {
  const box = useRef<HTMLDivElement>(null);
  const [legend, setLegend] = useState(LEGEND_HINT);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const instance = createChart(el, {
      autoSize: true,
      height: 320,
      layout: { background: { color: "#fdfbf6" }, textColor: "#5b6760", fontFamily: "Inter, system-ui, sans-serif" },
      grid: { vertLines: { color: "#efe8d6" }, horzLines: { color: "#efe8d6" } },
      rightPriceScale: { borderColor: "#e2d8bf" },
      timeScale: { borderColor: "#e2d8bf" },
    });
    const series = instance.addSeries(CandlestickSeries, {
      upColor: "#1f6b46", downColor: "#9b3d2e", borderVisible: false, wickUpColor: "#1f6b46", wickDownColor: "#9b3d2e",
    });
    series.setData(toCandles(chart.price));
    createSeriesMarkers(series, toMarkers(chart.markers));
    instance.timeScale().fitContent();
    instance.subscribeCrosshairMove((param) => {
      const candle = param.seriesData.get(series) as
        | { open: number; high: number; low: number; close: number }
        | undefined;
      const day = typeof param.time === "string" ? param.time : undefined;
      setLegend(legendText(candle, day ? markersOn(chart.markers, day) : []));
    });
    return () => instance.remove();
  }, [chart]);

  return (
    <section className="card" aria-label={`Price chart ${symbol}`}>
      <div className="mb-1 flex items-baseline justify-between gap-3">
        <h2 className="text-xl">{symbol}</h2>
        <span className="text-xs text-ink-500">{chart.markers.length} trade marker(s)</span>
      </div>
      <div className="mb-2 min-h-5 font-mono text-xs text-ink-700">{legend}</div>
      <div ref={box} style={{ width: "100%", height: 320 }} />
    </section>
  );
}

export type { Time };
