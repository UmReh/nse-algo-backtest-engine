import { CandlestickSeries, createChart, createSeriesMarkers, type IChartApi, type Time } from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { LEGEND_HINT, axisLabel, legendText, markersOn, toCandles, toMarkers } from "../lib/chart";
import type { SymbolChart } from "../lib/types";

export function PriceChart({ symbol, chart }: { symbol: string; chart: SymbolChart }) {
  const box = useRef<HTMLDivElement>(null);
  const api = useRef<IChartApi | null>(null);
  const [legend, setLegend] = useState(LEGEND_HINT);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const instance = createChart(el, {
      autoSize: true, // the size comes from the container (CSS), so the chart always fills its card
      // attributionLogo stays on: the TradingView licence requires the attribution
      layout: { background: { color: "#fdfbf6" }, textColor: "#5b6760", fontFamily: "Inter, system-ui, sans-serif", attributionLogo: true },
      localization: { dateFormat: "d MMM yyyy" },
      grid: { vertLines: { color: "#efe8d6" }, horzLines: { color: "#efe8d6" } },
      // room above and below the candles, so BUY / EXIT / STOP labels do not sit on top of them
      rightPriceScale: { borderColor: "#e2d8bf", scaleMargins: { top: 0.14, bottom: 0.14 } },
      timeScale: { borderColor: "#e2d8bf", rightOffset: 2, tickMarkFormatter: (time: unknown, kind: number) => axisLabel(time, kind) },
    });
    api.current = instance;
    const series = instance.addSeries(CandlestickSeries, {
      upColor: "#1f6b46", downColor: "#9b3d2e", borderVisible: false, wickUpColor: "#1f6b46", wickDownColor: "#9b3d2e",
    });
    series.setData(toCandles(chart.price));
    createSeriesMarkers(series, toMarkers(chart.markers));
    // Fit every candle on load and for every new run. Once more after the first layout, so a late
    // scrollbar or font load cannot leave the view half-fitted. Zoom and pan stay free afterwards.
    instance.timeScale().fitContent();
    const frame = requestAnimationFrame(() => instance.timeScale().fitContent());
    instance.subscribeCrosshairMove((param) => {
      const candle = param.seriesData.get(series) as
        | { open: number; high: number; low: number; close: number }
        | undefined;
      const day = typeof param.time === "string" ? param.time : undefined;
      setLegend(legendText(candle, day ? markersOn(chart.markers, day) : []));
    });
    return () => {
      cancelAnimationFrame(frame);
      api.current = null;
      instance.remove();
    };
  }, [chart]);

  return (
    <section className="card" aria-label={`Price chart ${symbol}`}>
      <div className="mb-1 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <h2 className="text-xl">{symbol}</h2>
        <div className="flex items-center gap-3">
          <span className="whitespace-nowrap text-xs text-ink-500">{chart.markers.length} trade marker(s)</span>
          <button
            type="button"
            onClick={() => api.current?.timeScale().fitContent()}
            className="shrink-0 whitespace-nowrap rounded-lg border border-forest-600 px-2.5 py-1 text-xs font-medium text-forest-700 hover:bg-forest-50"
          >
            Reset zoom
          </button>
        </div>
      </div>
      <div className="mb-2 min-h-8 text-xs leading-4 text-ink-700 sm:min-h-4">{legend}</div>
      <div ref={box} className="h-64 w-full sm:h-80" />
      <p className="mt-2 text-right text-[11px] text-ink-500">
        <a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer" className="underline decoration-ivory-300 underline-offset-2 hover:text-forest-700">
          Charts by TradingView
        </a>
      </p>
    </section>
  );
}

export type { Time };
