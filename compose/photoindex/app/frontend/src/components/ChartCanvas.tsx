import { BarChart, HeatmapChart, LineChart, PieChart, ScatterChart, TreemapChart } from "echarts/charts";
import {
  CalendarComponent, DataZoomComponent, GeoComponent, GridComponent, LegendComponent, MarkAreaComponent, MarkLineComponent,
  TooltipComponent, VisualMapComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

import type { ChartProps } from "@/components/Chart";

// Only what the page draws: a third of the whole library.
echarts.use([BarChart, HeatmapChart, LineChart, PieChart, ScatterChart, TreemapChart, CalendarComponent, DataZoomComponent,
  GeoComponent, GridComponent, LegendComponent, MarkAreaComponent, MarkLineComponent, TooltipComponent, VisualMapComponent,
  CanvasRenderer]);

/** An ECharts chart in a div: drawn again when its option changes, resized with its box. */
export default function ChartCanvas({ option, height, label, onClick, onReady, merge = false, onZoom }: ChartProps) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const click = useRef(onClick);
  click.current = onClick;
  const zoom = useRef(onZoom);
  zoom.current = onZoom;

  useEffect(() => {
    if (!box.current) return;
    const made = echarts.init(box.current, null, { renderer: "canvas" });
    chart.current = made;
    made.on("click", (params) => click.current?.(params));
    made.on("datazoom", () => {
      const z = (made.getOption() as { dataZoom?: { start: number; end: number }[] }).dataZoom?.[0];
      if (z) zoom.current?.(z.start, z.end);
    });
    onReady?.(made);
    // The observer says the size once when it starts: the chart was just made at that size.
    let first = true;
    const observer = new ResizeObserver(() => { if (first) { first = false; return; } made.resize(); });
    observer.observe(box.current);
    return () => {
      observer.disconnect();
      made.dispose();
      chart.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The page draws again often (lab2's heat, the job): the chart only when what it shows changed.
  const drawn = useRef("");
  useEffect(() => {
    if (!chart.current || !option) return;
    let same = "";
    try { same = JSON.stringify(option, (_k, v) => (typeof v === "function" ? String(v) : v)); } catch { same = ""; }
    if (same && same === drawn.current) return;
    drawn.current = same;
    if (merge) chart.current.setOption(option, { notMerge: false, replaceMerge: ["series"] });
    else chart.current.setOption(option, true);
  }, [option, merge]);

  return <div ref={box} className="chart" style={{ height }} role="img" aria-label={label} />;
}

