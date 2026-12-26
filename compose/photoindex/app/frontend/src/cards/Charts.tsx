import { ArrowLeft, ExternalLink } from "lucide-react";
import { useMemo, useRef, useState } from "react";

import { base, Chart } from "@/components/Chart";
import { Problem, Skeleton } from "@/components/ui";
import { Seg, ViewPicker } from "@/components/ViewPicker";
import type { Calendar, Camera, Folder, Format, Timeline } from "@/lib/api";
import { FORMATS, KINDS } from "@/lib/formats";
import { escapeHtml as esc, fmt, gb, usePersisted, useData, type Palette } from "@/lib/hooks";

type Row = { name: string; value: number; colour: string; tip?: string };
type Cat = "bars" | "donut" | "tiles";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** One list of named numbers as bars, a donut or tiles, labelled on the chart itself. */
function categorical(p: Palette, rows: Row[], view: Cat, show: (v: number) => string, clickable = false) {
  const b = base(p);
  const total = rows.reduce((a, r) => a + r.value, 0) || 1;
  const tip = (r: Row) => `<b>${esc(r.name)}</b><br>${show(r.value)} · ${fmt((100 * r.value) / total, 1)} %${r.tip ? `<br><span style="color:${p.muted}">${esc(r.tip)}</span>` : ""}${clickable ? `<br><span style="color:${p.muted}">Click to open</span>` : ""}`;
  const cursor = clickable ? "pointer" : "default";
  const byName = (d: { name: string }) => tip(rows.find((r) => r.name === d.name) ?? rows[0]);
  if (view === "donut") {
    return {
      ...b, tooltip: { ...b.tooltip, trigger: "item", formatter: byName },
      series: [{
        type: "pie", radius: ["42%", "68%"], center: ["50%", "50%"], padAngle: 1.5, minAngle: 2, cursor, avoidLabelOverlap: true,
        itemStyle: { borderRadius: 6 }, emphasis: { scaleSize: 6 },
        label: { color: p.ink, fontSize: 13, lineHeight: 17, formatter: (d: { name: string; percent: number }) => (d.percent >= 1.5 ? `${d.name}\n{m|${fmt(d.percent, 1)} %}` : ""), rich: { m: { color: p.muted, fontSize: 12 } } },
        labelLine: { length: 10, length2: 10, lineStyle: { color: p.muted } },
        data: rows.map((r) => ({ name: r.name, value: r.value, itemStyle: { color: r.colour } })),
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

const catHeight = (view: Cat, rows: number) => (view === "bars" ? Math.max(160, rows * 46 + 24) : 340);

// ---- when ------------------------------------------------------------------------------------------

export function TimelineCard({ p }: { p: Palette }) {
  const { data, error } = useData<Timeline>("/timeline", 300_000);
  const [view, setView] = usePersisted("timeline.view", "columns", ["columns", "line", "area"] as const);
  const [grain, setGrain] = usePersisted("timeline.grain", "months", ["months", "years"] as const);
  const [zoom, setZoom] = useState<[number, number] | null>(null);
  const timer = useRef(0);
  const series = useMemo(() => {
    if (!data?.months.length) return null;
    if (grain === "months") return { labels: data.months, photos: data.photos, videos: data.videos };
    const years: string[] = [], photos: number[] = [], videos: number[] = [];
    data.months.forEach((m, i) => {
      const y = m.slice(0, 4);
      if (years[years.length - 1] !== y) { years.push(y); photos.push(0); videos.push(0); }
      photos[photos.length - 1] += data.photos[i];
      videos[videos.length - 1] += data.videos[i];
    });
    return { labels: years, photos, videos };
  }, [data, grain]);
  const [start, end] = zoom ?? (grain === "months" && series ? [Math.max(0, 100 - (100 * 60) / series.labels.length), 100] : [0, 100]);
  const visible = series ? (series.labels.length * (end - start)) / 100 : 0;
  const option = useMemo(() => {
    if (!series) return null;
    const close = visible <= 40;
    const totals = series.photos.map((v, i) => v + series.videos[i]);
    const month = (v: string) => MONTHS[Number(v.slice(5, 7)) - 1];
    const type = view === "columns" ? "bar" : "line";
    const area = view === "area";
    const common = { type, stack: view === "line" ? undefined : "a", smooth: true, showSymbol: close && type === "line", cursor: grain === "years" ? "pointer" : "default", emphasis: { disabled: true } };
    return {
      ...base(p), grid: { left: 48, right: 16, top: 34, bottom: 72 },
      legend: { top: 0, right: 0, textStyle: { color: p.muted }, icon: "roundRect", itemWidth: 10, itemHeight: 10 },
      tooltip: { ...base(p).tooltip, trigger: "axis", axisPointer: { type: type === "bar" ? "shadow" : "line", shadowStyle: { color: "rgba(128, 128, 128, 0.14)" }, lineStyle: { color: p.muted } },
        formatter: (d: { axisValue: string; dataIndex: number; seriesName: string; value: number; marker: string }[]) => {
          const label = grain === "months" ? `${month(d[0].axisValue)} ${d[0].axisValue.slice(0, 4)}` : d[0].axisValue;
          return `<b>${label}</b>: ${fmt(totals[d[0].dataIndex])}<br>` + d.map((x) => `${x.marker}${x.seriesName}: <b>${fmt(x.value)}</b>`).join("<br>") +
            (grain === "years" ? `<br><span style="color:${p.muted}">Click to see its months</span>` : "");
        } },
      xAxis: { type: "category", data: series.labels, boundaryGap: type === "bar", axisLine: { lineStyle: { color: p.line } }, axisTick: { show: false },
        axisLabel: grain === "years" ? { color: p.muted, hideOverlap: true }
          : close ? { color: p.muted, interval: 0, hideOverlap: true, lineHeight: 16, formatter: (v: string) => (v.endsWith("-01") || visible <= 14 ? `${month(v)}\n{y|${v.slice(0, 4)}}` : month(v)), rich: { y: { color: p.ink, fontWeight: 600 } } }
          : { color: p.muted, interval: 0, hideOverlap: true, formatter: (v: string) => (v.endsWith("-01") ? v.slice(0, 4) : "") } },
      yAxis: { type: "value", splitLine: { lineStyle: { color: p.line } }, axisLabel: { color: p.muted } },
      dataZoom: [{ type: "inside", start, end, zoomOnMouseWheel: "shift", moveOnMouseWheel: false },
        { type: "slider", start, end, height: 26, bottom: 10, borderColor: p.line, fillerColor: p.soft, handleStyle: { color: p.acc },
          textStyle: { color: p.muted }, dataBackground: { lineStyle: { color: p.light }, areaStyle: { color: p.soft } },
          labelFormatter: (_: number, v: string) => (grain === "months" ? `${month(v)} ${v.slice(0, 4)}` : v) }],
      series: [
        { ...common, name: "Photos", data: series.photos, itemStyle: { color: p.acc }, lineStyle: { color: p.acc, width: 2 }, areaStyle: area ? { color: p.acc, opacity: 0.35 } : undefined, barCategoryGap: "18%" },
        { ...common, name: "Videos", data: series.videos, itemStyle: { color: p.acc2, borderRadius: type === "bar" ? [3, 3, 0, 0] : 0 }, lineStyle: { color: p.acc2, width: 2 }, areaStyle: area ? { color: p.acc2, opacity: 0.35 } : undefined,
          label: { show: close && view !== "line", position: "top", color: p.ink, fontSize: 12, formatter: (d: { dataIndex: number }) => (totals[d.dataIndex] ? fmt(totals[d.dataIndex]) : "") } },
      ],
    };
  }, [series, view, grain, start, end, visible, p]);
  const changeGrain = (g: "months" | "years") => { setZoom(null); setGrain(g); };
  const openYear = (index: number) => {
    if (grain !== "years" || !data || !series) return;
    const year = series.labels[index];
    const first = data.months.findIndex((m) => m.startsWith(year));
    const last = data.months.length - 1 - [...data.months].reverse().findIndex((m) => m.startsWith(year));
    setGrain("months");
    setZoom([(100 * first) / data.months.length, (100 * (last + 1)) / data.months.length]);
  };
  return (
    <section id="time" className="card" aria-labelledby="timeh">
      <div className="head"><div>
        <h2 id="timeh">{data?.busiest ? `${data.busiest} was the busiest year: ${fmt(data.busiest_count ?? 0)} photos and videos` : "Over the years"}</h2>
        <div className="sub">{grain === "months" ? "Per month. Drag the handles under the chart, or Shift and scroll, to zoom in: months and counts show as you get closer." : "Per year. Click a year to see its months."}{data?.undated ? ` ${fmt(data.undated)} have no date and aren't shown.` : ""}</div>
      </div>
        <div className="tools">
          <Seg label="Group by" value={grain} onChange={changeGrain} options={[["months", "Months"], ["years", "Years"]] as const} />
          <ViewPicker views={["columns", "line", "area"] as const} value={view} onChange={setView} />
        </div>
      </div>
      {error ? <Problem text={error} /> : option ? (
        <Chart option={option} height={360} merge label="Photos and videos over time" onClick={(d) => openYear(d.dataIndex)}
          onZoom={(s, e) => { window.clearTimeout(timer.current); timer.current = window.setTimeout(() => setZoom([s, e]), 120); }} />
      ) : <Skeleton height={360} />}
    </section>
  );
}

export function CalendarCard({ p }: { p: Palette }) {
  const [year, setYear] = useState<number | null>(null);
  const { data, error } = useData<Calendar>(year ? `/calendar?year=${year}` : "/calendar", 300_000);
  const option = useMemo(() => {
    if (!data?.year) return null;
    const counts = data.days.map((d) => d[1]).sort((a, b) => a - b);
    const high = Math.max(5, counts[Math.floor(counts.length * 0.95)] ?? 5);
    return {
      ...base(p),
      tooltip: { ...base(p).tooltip, formatter: (d: { data: [string, number] }) =>
        `<b>${new Date(`${d.data[0]}T12:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "long" })}</b><br>${fmt(d.data[1])} photos and videos` },
      visualMap: { show: false, min: 0, max: high, inRange: { color: p.heat } },
      calendar: { range: data.year, top: 20, left: 26, right: 4, bottom: 2, cellSize: ["auto", 15], splitLine: { show: false },
        itemStyle: { borderColor: p.card, borderWidth: 2.5, color: p.soft }, yearLabel: { show: false },
        monthLabel: { color: p.muted, nameMap: "EN", fontSize: 11 }, dayLabel: { color: p.muted, firstDay: 1, fontSize: 10, nameMap: ["", "M", "", "W", "", "F", ""] } },
      series: { type: "heatmap", coordinateSystem: "calendar", data: data.days, itemStyle: { borderRadius: 3 }, cursor: "default" },
    };
  }, [data, p]);
  const busiest = data?.days.reduce<[string, number] | null>((a, d) => (!a || d[1] > a[1] ? d : a), null);
  return (
    <section className="card" aria-labelledby="calh">
      <div className="head">
        <div><h2 id="calh">Days with photos</h2>
          <div className="sub">{data?.year ? `${fmt(data.days.length)} days in ${data.year}` : ""}{busiest ? `; the busiest was ${new Date(`${busiest[0]}T12:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long" })}, with ${fmt(busiest[1])}.` : ""}</div></div>
        {data && data.years.length > 0 && (
          <label className="sub" style={{ display: "flex", alignItems: "center", gap: 8 }}>Year
            <select value={data.year ?? ""} onChange={(e) => setYear(Number(e.target.value))}
              style={{ font: "inherit", fontSize: 16, minHeight: 40, borderRadius: 10, border: "1px solid var(--line)", background: "var(--card)", color: "var(--ink)", padding: "0 10px" }}>
              {data.years.map((y) => <option key={y}>{y}</option>)}
            </select>
          </label>
        )}
      </div>
      {error ? <Problem text={error} /> : option ? <Chart option={option} height={150} label={`Photos per day in ${data?.year}`} /> : <Skeleton height={150} />}
    </section>
  );
}

// ---- what --------------------------------------------------------------------------------------------

export function FormatsCard({ p }: { p: Palette }) {
  const { data, error } = useData<Format[]>("/formats", 300_000);
  const [view, setView] = usePersisted("formats.view", "donut", ["donut", "bars", "tiles"] as const);
  const [measure, setMeasure] = usePersisted("formats.measure", "files", ["files", "bytes"] as const);
  const rows = useMemo(() => (data ?? []).map((f, i) => ({ ...f, colour: p.series[i % p.series.length] }))
    .sort((a, b) => (measure === "files" ? b.files - a.files : b.bytes - a.bytes)), [data, measure, p]);
  const show = (v: number) => (measure === "files" ? `${fmt(v)} files` : `${gb(v)} GB`);
  const option = useMemo(() => rows.length ? categorical(p, rows.map((r) => ({ name: r.format, value: measure === "files" ? r.files : r.bytes, colour: r.colour, tip: FORMATS[r.format]?.name ?? KINDS[r.kind] })), view, show) : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [rows, view, measure, p]);
  const total = rows.reduce((a, r) => a + r.files, 0);
  return (
    <section className="card" aria-labelledby="fmth">
      <div className="head">
        <div><h2 id="fmth">Formats</h2><div className="sub">Every file in the library, {fmt(total)} in all, by kind of file. Sidecars and notes are counted too.</div></div>
        <div className="tools">
          <Seg label="Measure" value={measure} onChange={setMeasure} options={[["files", "Files"], ["bytes", "Size"]] as const} />
          <ViewPicker views={["donut", "bars", "tiles"] as const} value={view} onChange={setView} />
        </div>
      </div>
      {error ? <Problem text={error} /> : !option ? <Skeleton height={340} /> : (
        <div className="row" style={{ alignItems: "flex-start" }}>
          <div style={{ flex: "1 1 360px" }}><Chart option={option} height={catHeight(view, rows.length)} label="Files by format" /></div>
          <div className="fmt-list" style={{ flex: "1.4 1 420px" }}>
            {rows.map((r) => {
              const about = FORMATS[r.format];
              return (
                <div className="fmt-row" key={`${r.format}-${r.kind}`}>
                  <i style={{ background: r.colour }} aria-hidden />
                  <b>{about ? <a href={about.url} target="_blank" rel="noreferrer noopener" title={`About ${about.name}`} style={{ color: "inherit", textDecoration: "none" }}>{r.format} <ExternalLink size={12} aria-label="(opens Wikipedia)" /></a> : r.format}</b>
                  <span className="sub">{about ? about.about : "A file the index keeps track of but doesn't read."} <span className="pill">{KINDS[r.kind] ?? r.kind}</span></span>
                  <span className="n" style={{ textAlign: "end", fontWeight: 600 }}>{fmt(r.files)}</span>
                  <span className="n sub size" style={{ textAlign: "end", minWidth: 64 }}>{gb(r.bytes)} GB</span>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}

export function FoldersCard({ p }: { p: Palette }) {
  const { data, error } = useData<Folder[]>("/folders", 300_000);
  const [view, setView] = usePersisted("folders.view", "bars", ["bars", "donut", "tiles"] as const);
  const [measure, setMeasure] = usePersisted("folders.measure", "files", ["files", "bytes"] as const);
  const [theme, setTheme] = useState<string | null>(null);
  const value = (x: { files: number; bytes: number }) => (measure === "files" ? x.files : x.bytes);
  const show = (v: number) => (measure === "files" ? `${fmt(v)} files` : `${gb(v)} GB`);
  const open = data?.find((t) => t.name === theme) ?? null;
  const rows: Row[] = useMemo(() => {
    if (!data) return [];
    const colourOf = new Map(data.map((t, i) => [t.name, p.series[i % (p.series.length - 1)]]));
    if (open) return [...open.children].sort((a, b) => value(b) - value(a)).map((c) => ({ name: c.name, value: value(c), colour: colourOf.get(open.name)!, tip: `${fmt(c.files)} files · ${gb(c.bytes)} GB` }));
    return [...data].sort((a, b) => value(b) - value(a)).map((t) => ({ name: t.name, value: value(t), colour: colourOf.get(t.name)!, tip: `${t.children.length} folders · ${fmt(t.files)} files · ${gb(t.bytes)} GB` }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, open, measure, p]);
  const option = useMemo(() => (rows.length ? categorical(p, rows, view, show, !open) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [rows, view, p, open]);
  const click = (name: string) => {
    if (!open && data?.some((t) => t.name === name)) setTheme(name);
  };
  return (
    <section className="card" style={{ flex: "999 1 560px" }} aria-labelledby="foldh">
      <div className="head">
        <div><h2 id="foldh">Folders</h2>
          <div className="sub">{open ? `The folders inside ${open.name}.` : "How the library splits into its themes, the numbered folders at the top. Click one to see the folders inside it."}</div></div>
        <div className="tools">
          <Seg label="Measure" value={measure} onChange={setMeasure} options={[["files", "Files"], ["bytes", "Size"]] as const} />
          <ViewPicker views={["bars", "donut", "tiles"] as const} value={view} onChange={setView} />
        </div>
      </div>
      {open && (
        <div className="crumb" style={{ marginBottom: 10 }}>
          <button onClick={() => setTheme(null)}><ArrowLeft size={16} aria-hidden />All themes</button><span>/</span><b style={{ color: "var(--ink)" }}>{open.name}</b>
          <span>· {fmt(open.files)} files · {gb(open.bytes)} GB</span>
        </div>
      )}
      {error ? <Problem text={error} /> : option ? <Chart option={option} height={catHeight(view, rows.length)} label="Files by folder" onClick={(d) => click(d.name)} /> : <Skeleton height={380} />}
    </section>
  );
}

export function CamerasCard({ p }: { p: Palette }) {
  const { data, error } = useData<Camera[]>("/cameras", 300_000);
  const [view, setView] = usePersisted("cameras.view", "bars", ["bars", "donut"] as const);
  const rows: Row[] = useMemo(() => (data ?? []).map((c, i) => ({
    name: c.camera, value: c.files, colour: view === "bars" ? (c.camera.startsWith("Other") || c.camera.startsWith("No camera") ? p.muted : p.acc) : p.series[i % p.series.length],
  })), [data, view, p]);
  const option = useMemo(() => (rows.length ? categorical(p, rows, view, (v) => `${fmt(v)} files`) : null), [rows, view, p]);
  return (
    <section className="card" style={{ flex: "1 1 340px" }} aria-labelledby="camh">
      <div className="head"><h2 id="camh">Cameras</h2><ViewPicker views={["bars", "donut"] as const} value={view} onChange={setView} /></div>
      {error ? <Problem text={error} /> : option ? <Chart option={option} height={catHeight(view, rows.length)} label="Files by camera" /> : <Skeleton height={380} />}
    </section>
  );
}
