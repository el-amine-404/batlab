import { ArrowLeft, Calendar as CalendarIcon, ChevronLeft, ChevronRight, ExternalLink, Ruler } from "lucide-react";
import { useMemo, useRef, useState } from "react";

import { base, Chart } from "@/components/Chart";
import { Problem, Skeleton } from "@/components/ui";
import { Seg, ViewPicker } from "@/components/ViewPicker";
import type { Calendar, Camera, Folders, Format, Timeline } from "@/lib/api";
import { FORMATS, KINDS } from "@/lib/formats";
import { escapeHtml as esc, fmt, gb, size, useDismiss, usePersisted, useData, type Palette } from "@/lib/hooks";

export type Row = { name: string; value: number; colour: string; tip?: string };
export type Cat = "bars" | "donut" | "tiles";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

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

/** The donut with its total in the middle and every name, count and share in a list beside it. */
export function DonutWith({ option, rows, show, label, unit, onPick }: {
  option: Parameters<typeof Chart>[0]["option"]; rows: Row[]; show: (v: number) => string; label: string; unit: string; onPick?: (name: string) => void;
}) {
  const total = rows.reduce((a, r) => a + r.value, 0) || 1;
  return (
    <div className="row" style={{ alignItems: "center", gap: 24 }}>
      <div className="donut" style={{ flex: "0 1 260px", minWidth: 220 }}>
        <Chart option={option} height={260} label={label} onClick={onPick ? (d) => onPick(d.name) : undefined} />
        <div className="mid"><b>{unit === "GB" ? gb(total) : fmt(total)}</b><span>{unit === "GB" ? "GB in all" : unit}</span></div>
      </div>
      <div className="keys" style={{ flex: "1 1 240px" }}>
        {rows.map((r) => (
          <div key={r.name} title={r.tip}>
            <i style={{ background: r.colour }} aria-hidden />
            {onPick ? <button onClick={() => onPick(r.name)}>{r.name}</button> : <span>{r.name}</span>}
            <span className="n">{show(r.value)}</span>
            <span className="n pc">{fmt((100 * r.value) / total, 1)} %</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ---- when ------------------------------------------------------------------------------------------

type Level = { year?: number; month?: number };
const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export function TimelineCard({ p }: { p: Palette }) {
  const { data, error } = useData<Timeline>("/timeline", 300_000);
  const [view, setView] = usePersisted("timeline.view", "columns", ["columns", "line", "area"] as const);
  const [at, setAt] = useState<Level>({});
  // Counts per year, per month of a year and per day of a month, from the days the server sends.
  const count = useMemo(() => {
    const years = new Map<number, [number, number]>(), months = new Map<string, [number, number]>(), days = new Map<string, [number, number]>();
    const add = (m: Map<number | string, [number, number]>, k: number | string, ph: number, vi: number) => {
      const c = m.get(k) ?? [0, 0]; c[0] += ph; c[1] += vi; m.set(k, c);
    };
    for (const [d, ph, vi] of data?.days ?? []) {
      add(years as Map<number | string, [number, number]>, Number(d.slice(0, 4)), ph, vi);
      add(months as Map<number | string, [number, number]>, d.slice(0, 7), ph, vi);
      days.set(d, [ph, vi]);
    }
    return { years, months, days, list: [...years.keys()].sort((x, y) => x - y) };
  }, [data]);
  const level = at.month ? "days" : at.year ? "months" : "years";
  const pad = (n: number) => String(n).padStart(2, "0");
  const series = useMemo(() => {
    const out: { label: string; key: number; photos: (number | null)[]; videos: (number | null)[] } = { label: "", key: 0, photos: [], videos: [] };
    const labels: string[] = [], keys: number[] = [];
    const push = (label: string, key: number, c?: [number, number]) => {
      labels.push(label); keys.push(key);
      out.photos.push(c?.[0] ? c[0] : null); out.videos.push(c?.[1] ? c[1] : null);
    };
    if (level === "years" && count.list.length) {
      for (let y = count.list[0]; y <= count.list[count.list.length - 1]; y++) push(String(y), y, count.years.get(y));
    } else if (level === "months") {
      MONTHS.forEach((m, i) => push(m, i + 1, count.months.get(`${at.year}-${pad(i + 1)}`)));
    } else if (level === "days") {
      const n = new Date(at.year!, at.month!, 0).getDate();
      for (let d = 1; d <= n; d++) push(String(d), d, count.days.get(`${at.year}-${pad(at.month!)}-${pad(d)}`));
    }
    return { labels, keys, photos: out.photos, videos: out.videos };
  }, [count, level, at]);
  const totals = series.photos.map((v, i) => (v ?? 0) + (series.videos[i] ?? 0));
  const option = useMemo(() => {
    if (!series.labels.length) return null;
    const type = view === "columns" ? "bar" : "line";
    const area = view === "area";
    const clickable = level !== "days";
    const where = level === "years" ? "Year" : level === "months" ? `Month of ${at.year}` : `Day of ${MONTH_NAMES[at.month! - 1]} ${at.year}`;
    const name = (i: number) => (level === "years" ? series.labels[i] : level === "months" ? `${MONTH_NAMES[i]} ${at.year}` : `${series.labels[i]} ${MONTH_NAMES[at.month! - 1]} ${at.year}`);
    const common = { type, stack: view === "line" ? undefined : "a", smooth: false, connectNulls: false, showSymbol: type === "line", symbolSize: 7, cursor: clickable ? "pointer" : "default", emphasis: { disabled: true } };
    return {
      ...base(p), grid: { left: 64, right: 16, top: 40, bottom: 52 },
      legend: { top: 0, right: 0, textStyle: { color: p.muted }, icon: "roundRect", itemWidth: 10, itemHeight: 10 },
      tooltip: { ...base(p).tooltip, trigger: "axis", axisPointer: { type: type === "bar" ? "shadow" : "line", shadowStyle: { color: "rgba(128, 128, 128, 0.14)" }, lineStyle: { color: p.muted } },
        formatter: (d: { dataIndex: number; seriesName: string; value: number | null; marker: string }[]) =>
          `<b>${name(d[0].dataIndex)}</b>: ${totals[d[0].dataIndex] ? fmt(totals[d[0].dataIndex]) : "nothing"}` +
          (totals[d[0].dataIndex] ? "<br>" + d.map((x) => `${x.marker}${x.seriesName}: <b>${fmt(x.value ?? 0)}</b>`).join("<br>") : "") +
          (clickable && totals[d[0].dataIndex] ? `<br><span style="color:${p.muted}">Click to see its ${level === "years" ? "months" : "days"}</span>` : "") },
      xAxis: { type: "category", data: series.labels, boundaryGap: true, name: where, nameLocation: "middle", nameGap: 32, nameTextStyle: { color: p.muted, fontSize: 12 },
        axisLine: { lineStyle: { color: p.line } }, axisTick: { show: false }, axisLabel: { color: p.muted, interval: 0, hideOverlap: true } },
      yAxis: { type: "value", minInterval: 1, name: "Photos and videos", nameLocation: "middle", nameGap: 46, nameTextStyle: { color: p.muted, fontSize: 12 },
        splitLine: { lineStyle: { color: p.line } }, axisLabel: { color: p.muted } },
      series: [
        { ...common, name: "Photos", data: series.photos, itemStyle: { color: p.acc }, lineStyle: { color: p.acc, width: 2 }, areaStyle: area ? { color: p.acc, opacity: 0.35 } : undefined, barCategoryGap: "22%" },
        { ...common, name: "Videos", data: series.videos, itemStyle: { color: p.acc2, borderRadius: type === "bar" ? [3, 3, 0, 0] : 0 }, lineStyle: { color: p.acc2, width: 2 }, areaStyle: area ? { color: p.acc2, opacity: 0.35 } : undefined },
        // The total over each bar, from a see-through series so it sits on top of the stack.
        ...(view !== "line" ? [{ type: "bar", stack: "a", silent: true, data: totals.map(() => 0.0001), itemStyle: { color: "transparent" }, tooltip: { show: false },
          label: { show: true, position: "top", color: p.ink, fontSize: 12, fontWeight: 600, formatter: (d: { dataIndex: number }) => (totals[d.dataIndex] ? fmt(totals[d.dataIndex]) : "") } }] : []),
      ],
    };
  }, [series, totals, view, level, at, p]);
  const open = (index: number) => {
    if (!totals[index]) return;
    if (level === "years") setAt({ year: series.keys[index] });
    else if (level === "months") setAt({ year: at.year, month: series.keys[index] });
  };
  // The year or month before or after this one that has photos.
  const step = (dir: -1 | 1) => {
    if (level === "months") {
      const i = count.list.indexOf(at.year!) + dir;
      return count.list[i] !== undefined ? { year: count.list[i] } : null;
    }
    if (level === "days") {
      const keys = [...count.months.keys()].sort();
      const i = keys.indexOf(`${at.year}-${pad(at.month!)}`) + dir;
      return keys[i] ? { year: Number(keys[i].slice(0, 4)), month: Number(keys[i].slice(5, 7)) } : null;
    }
    return null;
  };
  const prev = step(-1), next = step(1);
  const shownTotal = totals.reduce((x, y) => x + y, 0);
  const title = level === "years"
    ? data?.busiest ? `${data.busiest} was the busiest year: ${fmt(data.busiest_count ?? 0)} photos and videos` : "Over the years"
    : `${level === "months" ? at.year : `${MONTH_NAMES[at.month! - 1]} ${at.year}`}: ${fmt(shownTotal)} photos and videos`;
  return (
    <section id="time" className="card" aria-labelledby="timeh">
      <div className="head"><div>
        <h2 id="timeh">{title}</h2>
        <div className="sub">{level === "years" ? "Per year. Click a year to see its months, then a month to see its days." : level === "months" ? "Per month. Click a month to see its days." : "Per day."}
          {level === "years" && data?.undated ? ` ${fmt(data.undated)} have no date and aren't shown.` : ""}</div>
      </div>
        <div className="tools"><ViewPicker views={["columns", "line", "area"] as const} value={view} onChange={setView} /></div>
      </div>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 6, minHeight: 42 }}>
        <nav className="trail" aria-label="Where you are">
          {level === "years" ? <b>All years</b> : <button onClick={() => setAt({})}>All years</button>}
          {at.year && <><span aria-hidden>›</span>{level === "months" ? <b>{at.year}</b> : <button onClick={() => setAt({ year: at.year })}>{at.year}</button>}</>}
          {at.month && <><span aria-hidden>›</span><b>{MONTH_NAMES[at.month - 1]}</b></>}
        </nav>
        {level !== "years" && (
          <div className="stepper" role="group" aria-label={level === "months" ? "Change the year" : "Change the month"}>
            <button disabled={!prev} onClick={() => prev && setAt(prev)} aria-label="Before"><ChevronLeft size={18} /></button>
            <span className="now" style={{ textAlign: "center" }}>{level === "months" ? at.year : `${MONTHS[at.month! - 1]} ${at.year}`}</span>
            <button disabled={!next} onClick={() => next && setAt(next)} aria-label="After"><ChevronRight size={18} /></button>
          </div>
        )}
      </div>
      {error ? <Problem text={error} /> : option ? (
        <Chart option={option} height={360} label="Photos and videos over time" onClick={(d) => open(d.dataIndex)} />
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
        {data && data.year && data.years.length > 0 && <YearStepper years={data.years} year={data.year} onChange={setYear} />}
      </div>
      {error ? <Problem text={error} /> : option ? <Chart option={option} height={150} label={`Photos per day in ${data?.year}`} /> : <Skeleton height={150} />}
    </section>
  );
}

/** ‹ 2026 › with every year in a pop-up grid. Years come newest first. */
function YearStepper({ years, year, onChange }: { years: number[]; year: number; onChange: (y: number) => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useDismiss(ref, open, () => setOpen(false));
  const i = years.indexOf(year);
  return (
    <div className="stepper" ref={ref} role="group" aria-label="Year">
      <button disabled={i >= years.length - 1} onClick={() => onChange(years[i + 1])} aria-label="Year before"><ChevronLeft size={18} /></button>
      <button className="now" aria-expanded={open} onClick={() => setOpen(!open)}><CalendarIcon size={14} aria-hidden style={{ marginRight: 6 }} />{year}</button>
      <button disabled={i <= 0} onClick={() => onChange(years[i - 1])} aria-label="Year after"><ChevronRight size={18} /></button>
      {open && (
        <div className="years" role="listbox" aria-label="Pick a year">
          {[...years].sort((a, b) => a - b).map((y) => <button key={y} role="option" aria-pressed={y === year} aria-selected={y === year} onClick={() => { onChange(y); setOpen(false); }}>{y}</button>)}
        </div>
      )}
    </div>
  );
}

// ---- what --------------------------------------------------------------------------------------------

export function FormatsCard({ p }: { p: Palette }) {
  const { data, error } = useData<Format[]>("/formats", 300_000);
  const [view, setView] = usePersisted("formats.view", "donut", ["donut", "bars", "tiles"] as const);
  const [measure, setMeasure] = usePersisted("formats.measure", "files", ["files", "bytes"] as const);
  const rows = useMemo(() => (data ?? []).map((f, i) => ({ ...f, colour: p.series[i % p.series.length] }))
    .sort((a, b) => (measure === "files" ? b.files - a.files : b.bytes - a.bytes)), [data, measure, p]);
  const show = (v: number) => (measure === "files" ? `${fmt(v)} files` : size(v));
  const option = useMemo(() => rows.length ? categorical(p, rows.map((r) => ({ name: r.format, value: measure === "files" ? r.files : r.bytes, colour: r.colour, tip: FORMATS[r.format]?.name ?? KINDS[r.kind] })), view, show) : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [rows, view, measure, p]);
  const total = rows.reduce((a, r) => a + r.files, 0);
  return (
    <section className="card" aria-labelledby="fmth">
      <div className="head">
        <div><h2 id="fmth">Formats</h2><div className="sub">Every file in the library, {fmt(total)} in all, by kind of file. Sidecars and notes are counted too.</div></div>
        <div className="tools">
          <Seg label="Count" Icon={Ruler} value={measure} onChange={setMeasure} options={[["files", "Files"], ["bytes", "Size"]] as const} />
          <ViewPicker views={["donut", "bars", "tiles"] as const} value={view} onChange={setView} />
        </div>
      </div>
      {error ? <Problem text={error} /> : !option ? <Skeleton height={340} /> : (
        <div className="row" style={{ alignItems: "flex-start" }}>
          <div className={view === "donut" ? "donut" : undefined} style={{ flex: "1 1 320px", alignSelf: view === "donut" ? "center" : undefined }}>
            <Chart option={option} height={catHeight(view, rows.length)} label="Files by format" />
            {view === "donut" && <div className="mid"><b>{measure === "files" ? fmt(total) : size(rows.reduce((a, r) => a + r.bytes, 0))}</b><span>{measure === "files" ? "files" : "in all"}</span></div>}
          </div>
          <div className="fmt-list" style={{ flex: "1.4 1 420px" }}>
            <div className="fmt-head" aria-hidden><span /><span>Format</span><span>What it is</span><span style={{ textAlign: "end" }}>Files</span><span style={{ textAlign: "end" }}>Size</span></div>
            {rows.map((r) => {
              const about = FORMATS[r.format];
              return (
                <div className="fmt-row" key={`${r.format}-${r.kind}`}>
                  <i style={{ background: r.colour }} aria-hidden />
                  <b>{about ? <a href={about.url} target="_blank" rel="noreferrer noopener" title={`About ${about.name}`} style={{ color: "inherit", textDecoration: "none" }}>{r.format} <ExternalLink size={12} aria-label="(opens Wikipedia)" /></a> : r.format}</b>
                  <span className="sub">{about ? about.about : "A file the index keeps track of but doesn't read."} <span className="pill">{KINDS[r.kind] ?? r.kind}</span></span>
                  <span className="n" style={{ textAlign: "end", fontWeight: 600 }}>{fmt(r.files)}</span>
                  <span className="n sub size" style={{ textAlign: "end" }}>{size(r.bytes)}</span>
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
  const [path, setPath] = useState("");
  const { data, error } = useData<Folders>(`/folders?path=${encodeURIComponent(path)}`, 300_000);
  const [view, setView] = usePersisted("folders.view", "bars", ["bars", "donut", "tiles"] as const);
  const [measure, setMeasure] = usePersisted("folders.measure", "files", ["files", "bytes"] as const);
  const value = (x: { files: number; bytes: number }) => (measure === "files" ? x.files : x.bytes);
  const show = (v: number) => (measure === "files" ? `${fmt(v)} files` : size(v));
  const rows: (Row & { path: string | null; deeper: boolean })[] = useMemo(() => (data?.folders ?? [])
    .map((f, i) => ({ name: f.name, path: f.path, deeper: f.deeper, value: value(f), colour: f.path ? p.series[i % (p.series.length - 1)] : p.muted,
      tip: `${fmt(f.files)} files · ${size(f.bytes)}${f.deeper ? " · click to see the folders inside" : " · only files inside"}` }))
    .sort((a, b) => b.value - a.value),
    // eslint-disable-next-line react-hooks/exhaustive-deps
  [data, measure, p]);
  const option = useMemo(() => (rows.length ? categorical(p, rows, view, show, rows.some((r) => r.deeper)) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [rows, view, p]);
  const open = (name: string) => {
    const row = rows.find((r) => r.name === name);
    // Only a folder with folders inside opens: one holding only files has nothing more to show.
    if (row?.path && row.deeper) setPath(row.path);
  };
  const parts = path ? path.split("/") : [];
  return (
    <section className="card" style={{ flex: "999 1 560px" }} aria-labelledby="foldh">
      <div className="head">
        <div><h2 id="foldh">Folders</h2>
          <div className="sub">{path ? "Click a folder to go inside it, as deep as the folders go." : "How the library splits into its themes, the numbered folders at the top. Click one to go inside it, then further down."}</div></div>
        <div className="tools">
          <Seg label="Count" Icon={Ruler} value={measure} onChange={setMeasure} options={[["files", "Files"], ["bytes", "Size"]] as const} />
          <ViewPicker views={["bars", "donut", "tiles"] as const} value={view} onChange={setView} />
        </div>
      </div>
      <nav className="trail" aria-label="Folder" style={{ marginBottom: 10 }}>
        {parts.length ? <button onClick={() => setPath("")}><ArrowLeft size={14} aria-hidden /> All themes</button> : <b>All themes</b>}
        {parts.map((part, i) => (
          <span key={i} style={{ display: "contents" }}><span aria-hidden>/</span>
            {i === parts.length - 1 ? <b>{part}</b> : <button onClick={() => setPath(parts.slice(0, i + 1).join("/"))}>{part}</button>}
          </span>
        ))}
        {data && <span className="sub">· {fmt(data.files)} files · {size(data.bytes)}</span>}
      </nav>
      {error ? <Problem text={error} /> : !option ? <Skeleton height={380} />
        : view === "donut" ? <DonutWith option={option} rows={rows} show={show} label="Files by folder" unit={measure === "files" ? "files" : "GB"} onPick={open} />
        : <Chart option={option} height={catHeight(view, rows.length)} label="Files by folder" onClick={(d) => open(d.name)} />}
    </section>
  );
}

// Each maker's own site: "Specs" searches only there, so the answer is the maker's page for the model.
const MAKER_SITES: Record<string, string> = {
  Apple: "support.apple.com", Samsung: "samsung.com", Nikon: "nikon.com", Canon: "canon.com", Sony: "sony.com", Huawei: "huawei.com",
  Xiaomi: "mi.com", Infinix: "infinixmobility.com", OPPO: "oppo.com", LG: "lg.com", Motorola: "motorola.com", Google: "store.google.com",
  OnePlus: "oneplus.com", Nokia: "nokia.com", TECNO: "tecno-mobile.com", realme: "realme.com", GoPro: "gopro.com", DJI: "dji.com",
  Fujifilm: "fujifilm.com", Olympus: "olympus-imaging.com", Panasonic: "panasonic.com",
};
const px = (wh?: [number, number] | null) => (wh ? `${wh[0]} × ${wh[1]}` : "—");
const mp = (wh?: [number, number] | null) => (wh ? `${fmt((wh[0] * wh[1]) / 1e6, 1)} MP` : "");
const videoName = (wh?: [number, number] | null) => {
  if (!wh) return "";
  const short = Math.min(...wh);
  return short >= 2160 ? "4K" : short >= 1440 ? "1440p" : short >= 1080 ? "Full HD" : short >= 720 ? "HD" : `${short}p`;
};

function specsLink(c: Camera) {
  if (!c.maker) return null;
  const model = c.camera.startsWith(c.maker) ? c.camera.slice(c.maker.length).trim() : c.camera;
  const site = MAKER_SITES[c.maker];
  const q = `${c.maker} ${model} specifications${site ? ` site:${site}` : ""}`;
  return `https://duckduckgo.com/?q=${encodeURIComponent(q)}`;
}

export function CamerasCard({ p }: { p: Palette }) {
  const { data, error } = useData<Camera[]>("/cameras", 300_000);
  const [view, setView] = usePersisted("cameras.view", "table", ["table", "bars", "donut"] as const);
  const rows: Row[] = useMemo(() => (data ?? []).map((c, i) => ({
    name: c.camera, value: c.files, colour: view === "bars" ? (c.camera.startsWith("Other") || c.camera.startsWith("No camera") ? p.muted : p.acc) : p.series[i % p.series.length],
  })), [data, view, p]);
  const option = useMemo(() => (rows.length && view !== "table" ? categorical(p, rows, view, (v) => `${fmt(v)} files`) : null), [rows, view, p]);
  return (
    <section className="card" style={{ flex: "1 1 100%" }} aria-labelledby="camh">
      <div className="head"><div><h2 id="camh">Cameras</h2>
        <div className="sub">What made the photos and videos. Sizes are the biggest the library holds from each, measured from the pictures themselves. Specs opens the maker's own pages for the model (through DuckDuckGo, which then sees the model's name).</div></div>
        <div className="tools"><ViewPicker views={["table", "bars", "donut"] as const} value={view} onChange={setView} /></div></div>
      {error ? <Problem text={error} /> : !data ? <Skeleton height={380} />
        : view === "table" ? (
          <div className="scroll"><table className="stack cams">
            <thead><tr><th scope="col">Camera</th><th scope="col">Used</th><th scope="col" className="num">Photos</th><th scope="col" className="num">Videos</th>
              <th scope="col">Biggest photo</th><th scope="col">Biggest video</th><th scope="col"><span className="visually-hidden">Specs</span></th></tr></thead>
            <tbody>
              {data.map((c) => {
                const link = specsLink(c);
                const extra = c.photos === undefined;
                return (
                  <tr key={c.camera}>
                    <td data-l="Camera" style={{ fontWeight: 600 }}>{c.camera}{c.group ? <span className="sub"> · {c.group} cameras</span> : null}</td>
                    <td data-l="Used" className="sub">{c.from ? (c.from === c.to ? c.from : `${c.from}–${c.to}`) : extra ? "" : "—"}</td>
                    <td data-l="Photos" className="num">{extra ? fmt(c.files) : fmt(c.photos ?? 0)}</td>
                    <td data-l="Videos" className="num">{extra ? "" : fmt(c.videos ?? 0)}</td>
                    <td data-l="Biggest photo">{extra ? "" : <>{px(c.photo_px)} <span className="sub">{mp(c.photo_px)}</span></>}</td>
                    <td data-l="Biggest video">{extra ? "" : <>{px(c.video_px)} <span className="sub">{videoName(c.video_px)}</span></>}</td>
                    <td data-l="Specs">{link && <a className="btn small" href={link} target="_blank" rel="noreferrer noopener" title={`The maker's pages for ${c.camera}`}><ExternalLink size={14} aria-hidden />Specs</a>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table></div>
        ) : view === "donut" ? <DonutWith option={option!} rows={rows} show={(v) => `${fmt(v)}`} label="Files by camera" unit="files" />
        : <Chart option={option!} height={catHeight("bars", rows.length)} label="Files by camera" />}
    </section>
  );
}
