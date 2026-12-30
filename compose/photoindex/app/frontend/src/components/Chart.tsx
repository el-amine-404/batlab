import type * as echarts from "echarts/core";
import { lazy, Suspense } from "react";

import { reduceMotion, type Palette } from "@/lib/hooks";

// The drawing (ECharts, 250 KB) is fetched when the first chart is shown, not with the page.
const ChartCanvas = lazy(() => import("@/components/ChartCanvas"));

export type ChartProps = {
  option: echarts.EChartsCoreOption | null; height: number; label: string;
  onClick?: (params: echarts.ECElementEvent) => void; onReady?: (chart: echarts.ECharts) => void;
  /** Merge a new option into the chart (keeps zoom and animates) instead of drawing it again. */
  merge?: boolean;
  /** The data zoom's start and end, in % of the data, when it changes. */
  onZoom?: (start: number, end: number) => void;
};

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

/** An ECharts chart in a div: drawn again when its option changes, resized with its box. Its box is kept while
 * the drawing loads, so nothing moves. */
export function Chart(props: ChartProps) {
  return (
    <Suspense fallback={<div className="chart" style={{ height: props.height }} role="img" aria-label={props.label} />}>
      <ChartCanvas {...props} />
    </Suspense>
  );
}
