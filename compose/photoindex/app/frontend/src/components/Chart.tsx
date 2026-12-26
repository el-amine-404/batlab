import { BarChart, HeatmapChart, LineChart, PieChart, ScatterChart, TreemapChart } from "echarts/charts";
import {
  CalendarComponent, DataZoomComponent, GeoComponent, GridComponent, LegendComponent, MarkAreaComponent, MarkLineComponent,
  TooltipComponent, VisualMapComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

import { reduceMotion, type Palette } from "@/lib/hooks";

// Only what the page draws: a third of the whole library.
echarts.use([BarChart, HeatmapChart, LineChart, PieChart, ScatterChart, TreemapChart, CalendarComponent, DataZoomComponent,
  GeoComponent, GridComponent, LegendComponent, MarkAreaComponent, MarkLineComponent, TooltipComponent, VisualMapComponent,
  CanvasRenderer]);

/** The look every chart shares: the page's font and colours, a soft tooltip, no motion with Reduce Motion. */
export function base(p: Palette) {
  return {
    animation: !reduceMotion(),
    animationDuration: 900,
    textStyle: { fontFamily: "Geist Variable, system-ui, sans-serif", color: p.muted },
    tooltip: {
      backgroundColor: p.card, borderColor: p.line, textStyle: { color: p.ink, fontFamily: "Geist Variable, system-ui, sans-serif" },
      extraCssText: "border-radius:12px;box-shadow:0 8px 24px rgba(0,0,0,.18)",
    },
  };
}

/** An ECharts chart in a div: drawn again when its option changes, resized with its box. */
export function Chart({ option, height, label, onClick, onReady, merge = false, onZoom }: {
  option: echarts.EChartsCoreOption | null; height: number; label: string;
  onClick?: (params: echarts.ECElementEvent) => void; onReady?: (chart: echarts.ECharts) => void;
  /** Merge a new option into the chart (keeps zoom and animates) instead of drawing it again. */
  merge?: boolean;
  /** The data zoom's start and end, in % of the data, when it changes. */
  onZoom?: (start: number, end: number) => void;
}) {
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
    const observer = new ResizeObserver(() => made.resize());
    observer.observe(box.current);
    return () => {
      observer.disconnect();
      made.dispose();
      chart.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!chart.current || !option) return;
    if (merge) chart.current.setOption(option, { notMerge: false, replaceMerge: ["series"] });
    else chart.current.setOption(option, true);
  }, [option, merge]);

  return <div ref={box} className="chart" style={{ height }} role="img" aria-label={label} />;
}

export { echarts };
