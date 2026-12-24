import {
  CandlestickSeries, createChart, HistogramSeries, LineSeries, LineStyle, type IChartApi,
} from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import type { Bar } from "../types/api";

export interface PriceLine { price: number; title: string; kind: "entry" | "stop" | "target" | "level" }

const COLOUR = { entry: "--accent", stop: "--loss", target: "--gain", level: "--label-2" };

function build(node: HTMLDivElement) {
  const css = getComputedStyle(document.documentElement);
  const c = (name: string) => css.getPropertyValue(name).trim();
  const chart: IChartApi = createChart(node, {
    autoSize: true,
    // TradingView's licence asks for the attribution logo to stay on
    layout: { background: { color: c("--bg-content") }, textColor: c("--label-2"), attributionLogo: true },
    grid: { vertLines: { color: c("--separator") }, horzLines: { color: c("--separator") } },
    rightPriceScale: { borderColor: c("--separator") },
    timeScale: { borderColor: c("--separator") },
  });
  const candles = chart.addSeries(CandlestickSeries, {
    upColor: c("--gain"), downColor: c("--loss"), borderVisible: false, wickUpColor: c("--gain"), wickDownColor: c("--loss"),
  });
  const averages = ([["dma20", "--accent"], ["dma50", "--warn"], ["dma200", "--label-2"]] as const).map(
    ([key, colour]) => [key, chart.addSeries(LineSeries, { color: c(colour), lineWidth: 1, priceLineVisible: false, lastValueVisible: false })] as const,
  );
  const volume = chart.addSeries(HistogramSeries, { color: c("--fill"), priceScaleId: "volume", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
  volume.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  return { chart, candles, averages, volume, colour: c };
}

export default function PriceChart({ bars, lines, label }: { bars: Bar[]; lines: PriceLine[]; label: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [theme, setTheme] = useState(0);

  useEffect(() => {
    const repaint = () => setTheme((t) => t + 1);
    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    media?.addEventListener("change", repaint);
    window.addEventListener("themechange", repaint);
    return () => {
      media?.removeEventListener("change", repaint);
      window.removeEventListener("themechange", repaint);
    };
  }, []);

  const series = useRef<ReturnType<typeof build> | null>(null);
  useEffect(() => {
    const made = build(box.current!);
    series.current = made;
    return () => {
      series.current = null;
      made.chart.remove();
    };
  }, [theme]);

  useEffect(() => {
    const s = series.current!;
    s.candles.setData(bars.map((b) => ({ time: b.date, open: b.open ?? b.close, high: b.high ?? b.close, low: b.low ?? b.close, close: b.close })));
    for (const [key, line] of s.averages) line.setData(bars.flatMap((b) => (b[key] == null ? [] : [{ time: b.date, value: b[key]! }])));
    s.volume.setData(bars.map((b) => ({ time: b.date, value: b.volume ?? 0 })));
    s.chart.timeScale().fitContent();
  }, [bars, theme]);

  useEffect(() => {
    const s = series.current!;
    const made = lines.map((l) => s.candles.createPriceLine({ price: l.price, title: l.title, color: s.colour(COLOUR[l.kind]), lineWidth: 1, lineStyle: l.kind === "level" ? LineStyle.Dotted : LineStyle.Dashed, axisLabelVisible: true }));
    return () => {
      // the chart may already be gone on unmount or a theme change
      if (series.current === s) for (const line of made) s.candles.removePriceLine(line);
    };
  }, [lines, theme]);

  return (
    <figure className="m-0">
      <div ref={box} role="img" aria-label={label} className="rounded-panel h-64 w-full overflow-hidden" />
      <figcaption className="text-footnote text-label-2 mt-1">Averages: 20 day blue, 50 day amber, 200 day grey.</figcaption>
    </figure>
  );
}
