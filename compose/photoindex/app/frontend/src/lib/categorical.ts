import { base } from "@/components/Chart";
import { escapeHtml as esc, fmt, type Palette } from "@/lib/hooks";

// A list of named numbers as a chart's option: used on the first screen (coverage) and by the chart cards,
// kept apart from them so the first screen doesn't load the cards.

export type Row = { name: string; value: number; colour: string; tip?: string };
export type Cat = "bars" | "donut" | "tiles";

/** One list of named numbers as bars, a donut or tiles, labelled on the chart itself. */
export function categorical(p: Palette, rows: Row[], view: Cat, show: (v: number) => string, clickable = false) {
  const b = base(p);
  const total = rows.reduce((a, r) => a + r.value, 0) || 1;
  const tip = (r: Row) => `<b>${esc(r.name)}</b><br>${show(r.value)} · ${fmt((100 * r.value) / total, 1)} %${r.tip ? `<br><span style="color:${p.muted}">${esc(r.tip)}</span>` : ""}${clickable && !r.tip ? `<br><span style="color:${p.muted}">Click to open</span>` : ""}`;
  const cursor = clickable ? "pointer" : "default";
  const byName = (d: { name: string }) => tip(rows.find((r) => r.name === d.name) ?? rows[0]);
  if (view === "donut") {
    const rest = rows.filter((r) => r.value / total < SMALL);
    const shown = rest.length > 1 ? [...rows.filter((r) => r.value / total >= SMALL), { name: `Other (${rest.length})`, value: rest.reduce((a, r) => a + r.value, 0), colour: p.muted, tip: rest.map((r) => r.name).join(", ") }] : rows;
    const byShown = (d: { name: string }) => tip(shown.find((r) => r.name === d.name) ?? shown[0]);
    return {
      ...b, tooltip: { ...b.tooltip, trigger: "item", formatter: byShown },
      series: [{
        type: "pie", radius: ["58%", "88%"], center: ["50%", "50%"], padAngle: 1.5, minAngle: 3, cursor,
        itemStyle: { borderRadius: 6 }, emphasis: { scaleSize: 5 },
        label: { position: "inside", color: p.onColour, fontWeight: 600, fontSize: 12, formatter: (d: { percent: number }) => (d.percent >= 8 ? `${fmt(d.percent, 0)} %` : "") },
        labelLine: { show: false },
        data: shown.map((r) => ({ name: r.name, value: r.value, itemStyle: { color: r.colour } })),
      }],
    };
  }
  if (view === "tiles") {
    return {
      ...b, tooltip: { ...b.tooltip, formatter: byName },
      series: [{
        type: "treemap", roam: false, nodeClick: false, breadcrumb: { show: false }, left: 0, right: 0, top: 0, bottom: 0, cursor,
        itemStyle: { borderColor: p.card, borderWidth: 3, gapWidth: 3, borderRadius: 8 },
        label: { color: p.onColour, fontWeight: 600, fontSize: 13, formatter: (d: { name: string; value: number }) => `${d.name}\n${show(d.value)}` },
        data: rows.map((r) => ({ name: r.name, value: r.value, itemStyle: { color: r.colour } })),
      }],
    };
  }
  const shown = [...rows].reverse();
  return {
    ...b, grid: { left: 0, right: 84, top: 22, bottom: 0 },
    tooltip: { ...b.tooltip, trigger: "item", formatter: byName },
    xAxis: { type: "value", show: false, max: Math.max(1, ...rows.map((r) => r.value)) },
    yAxis: { type: "category", data: shown.map((r) => r.name), axisLine: { show: false }, axisTick: { show: false },
      axisLabel: { inside: true, verticalAlign: "bottom", align: "left", padding: [0, 0, 12, 0], color: p.ink, fontSize: 14 } },
    series: [{
      type: "bar", barWidth: 10, cursor, showBackground: true, backgroundStyle: { color: p.soft, borderRadius: 5 },
      itemStyle: { borderRadius: 5 },
      label: { show: true, position: "right", color: p.muted, formatter: (d: { value: number }) => show(d.value) },
      data: shown.map((r) => ({ value: r.value, itemStyle: { color: r.colour } })),
    }],
  };
}

const SMALL = 0.025;
export const catHeight = (view: Cat, rows: number) => (view === "bars" ? Math.max(160, rows * 46 + 24) : view === "donut" ? 260 : 340);
