import { Download, Image as ImageIcon, LogOut, Thermometer, User } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { base, Chart, echarts } from "@/components/Chart";
import {
  post, type Calendar, type Camera, type Faces, type Fix, type Folder, type Format, type Health, type Job, type Me,
  type Overview, type Places, type Ring, type Timeline,
} from "@/lib/api";
import { escapeHtml as esc, fmt, gb, palette, reduceMotion, useCountUp, useData, useDark, type Palette } from "@/lib/hooks";

function Count({ value, digits = 0, className }: { value: number | undefined; digits?: number; className?: string }) {
  const shown = useCountUp(value);
  return <span className={`n ${className ?? ""}`}>{value === undefined ? "–" : fmt(shown, digits)}</span>;
}

function Skeleton({ height }: { height: number }) {
  return <div className="skeleton" style={{ height }} aria-hidden />;
}

function Problem({ text }: { text: string }) {
  return <div className="empty problem" role="alert">{text}</div>;
}

// ---- the top bar -------------------------------------------------------------------------------

function Header({ me, job, onSignedOut }: { me: Me; job: Job | null; onSignedOut: () => void }) {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !menu.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);
  const signOut = async () => {
    await post("/auth/logout", {}).catch(() => undefined);
    onSignedOut();
  };
  const t = job?.temperature;
  const hot = t != null && t >= 80;
  return (
    <header className="top">
      <div className="wrap bar">
        <div className="logo"><i><ImageIcon size={18} aria-hidden /></i>Photos</div>
        <nav className="sections" aria-label="Sections">
          <a href="#overview">Overview</a><a href="#map">Map</a><a href="#time">Timeline</a><a href="#people">People</a><a href="#health">Health</a>
        </nav>
        {t != null && (
          <span className="chip n" title={hot ? "Work pauses at 85 °C and goes on at 82 °C" : "lab2's processor"}>
            <Thermometer size={16} aria-hidden color={hot ? "var(--bad)" : "var(--good)"} />lab2 {Math.round(t)} °C
          </span>
        )}
        <div className="menu" ref={menu}>
          <button aria-label="Account and sign out" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}
            style={{ width: 44, padding: 0, justifyContent: "center", borderRadius: 99 }}>
            <User size={18} aria-hidden />
          </button>
          {open && (
            <div role="menu">
              <div style={{ padding: "8px 12px 10px" }}><b>{me.name}</b><div className="note">{me.permissions.includes("admin") ? "Admin" : "Can see everything"}</div></div>
              <button role="menuitem" onClick={signOut}><LogOut size={16} aria-hidden />Sign out</button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}

function JobStrip({ job }: { job: Job | null }) {
  if (!job?.running) return null;
  const eta = job.eta ? new Date(job.eta).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : null;
  return (
    <a className="strip" href="#coverage">
      <span style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 600 }}><span className="dot" />Building · {job.label}</span>
      <span className="prog"><span style={{ width: `${job.pct ?? 0}%` }} /></span>
      <span className="n mono" style={{ fontWeight: 600 }}>{fmt(job.pct ?? 0, 1)} %</span>
      <span className="sub">
        {job.paused ? `Paused: ${job.paused}` : eta ? `done about ${eta}` : "working it out"} · shown only while a job runs
      </span>
    </a>
  );
}

// ---- totals ------------------------------------------------------------------------------------

function Totals({ o }: { o: Overview | null }) {
  const photoPct = o && o.files ? (100 * o.photos) / o.files : 0;
  const videoShare = o && o.bytes ? Math.round((100 * o.video_bytes) / o.bytes) : 0;
  const perVideo = o && o.videos ? (o.video_hours * 3600) / o.videos : 0;
  return (
    <section id="overview" className="row" aria-label="Totals">
      <div className="card" style={{ flex: "2 1 460px", display: "flex", flexDirection: "column", gap: 18 }}>
        <div className="head" style={{ margin: 0 }}>
          <span className="sub" style={{ fontSize: 15 }}>In the library</span>
          {o?.first_year && <span className="sub">{o.first_year} to {o.last_year}</span>}
        </div>
        <div><div className="big"><Count value={o?.files} /></div><div className="sub" style={{ marginTop: 6 }}>photos and videos</div></div>
        <div>
          <div style={{ display: "flex", gap: 3, height: 12 }} aria-hidden>
            <span style={{ width: `${photoPct}%`, background: "var(--acc)", borderRadius: 99, transition: "width 1s" }} />
            <span style={{ width: `${100 - photoPct}%`, background: "var(--acc2)", borderRadius: 99, transition: "width 1s" }} />
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "8px 28px", marginTop: 12, fontSize: 15 }}>
            <span><b><Count value={o?.photos} /></b> <span className="sub">photos · {Math.round(photoPct)} %</span></span>
            <span><b><Count value={o?.videos} /></b> <span className="sub">videos · {o ? 100 - Math.round(photoPct) : 0} %</span></span>
          </div>
        </div>
      </div>
      <div style={{ flex: "1 1 300px", display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="card" style={{ flex: 1 }}>
          <div className="sub" style={{ fontSize: 15 }}>Size on disk</div>
          <div style={{ marginTop: 6 }}><Count className="mid" value={o ? o.bytes / 1e9 : undefined} digits={1} /> <b className="sub">GB</b></div>
          <div className="note" style={{ marginTop: 6 }}>Videos are {videoShare} % of it</div>
        </div>
        <div className="card" style={{ flex: 1 }}>
          <div className="sub" style={{ fontSize: 15 }}>Video</div>
          <div style={{ marginTop: 6 }}><Count className="mid" value={o?.video_hours} digits={1} /> <b className="sub">hours</b></div>
          <div className="note" style={{ marginTop: 6 }}>
            {perVideo >= 60 ? `${Math.floor(perVideo / 60)} min ${Math.round(perVideo % 60)} s` : `${Math.round(perVideo)} s`} per video on average
          </div>
        </div>
      </div>
    </section>
  );
}

// ---- completeness ------------------------------------------------------------------------------

const C = 2 * Math.PI * 44;

function RingButton({ r, total, selected, onClick, p }: { r: Ring; total: number; selected: boolean; onClick: () => void; p: Palette }) {
  const pct = total ? (100 * r.count) / total : 0;
  const [drawn, setDrawn] = useState(reduceMotion() ? pct : 0);
  useEffect(() => {
    const frame = requestAnimationFrame(() => requestAnimationFrame(() => setDrawn(pct)));
    return () => cancelAnimationFrame(frame);
  }, [pct]);
  return (
    <button className="ring" aria-pressed={selected} onClick={onClick}>
      <span style={{ position: "relative", display: "block" }}>
        <svg viewBox="0 0 104 104" aria-hidden>
          <circle cx="52" cy="52" r="44" fill="none" stroke={selected ? p.none : p.line} strokeWidth="9" />
          <circle className="arc" cx="52" cy="52" r="44" fill="none" stroke={pct < 50 ? p.acc2 : p.acc} strokeWidth="9"
            strokeLinecap="round" strokeDasharray={`${(C * drawn) / 100} ${C}`} />
        </svg>
        <span className="pct n"><span>{fmt(pct, pct === 100 || pct === 0 ? 0 : 1)}<span style={{ fontSize: 12, color: "var(--muted)" }}>%</span></span></span>
      </span>
      <b>{r.label}</b>
      <small>{r.hint}</small>
    </button>
  );
}

function FixTable({ what }: { what: "gps" | "date" }) {
  const { data, error } = useData<Fix>(`/fix/${what}`);
  if (error) return <Problem text={error} />;
  if (!data) return <Skeleton height={120} />;
  return (
    <>
      <div className="head" style={{ margin: "22px 0 8px" }}>
        <div><h3 style={{ fontSize: 16 }}>To fix, by folder</h3><span className="sub">{fmt(data.folders)} folders</span></div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
          <a className="btn" href={`/api/v1/fix/${what}/export.csv`} download><Download size={16} aria-hidden />Spreadsheet (CSV)</a>
          <a className="btn" href={`/api/v1/fix/${what}/export.json`} download><Download size={16} aria-hidden />For the offline app (JSON)</a>
        </div>
      </div>
      {data.rows.length === 0 ? <div className="empty">Nothing to fix.</div> : (
        <div className="scroll" style={{ maxHeight: 440, overflowY: "auto" }}>
          <table className="stack">
            <thead><tr>
              <th scope="col" style={{ width: "52%" }}>Folder</th><th scope="col" className="num">Files</th>
              <th scope="col" className="num">{what === "gps" ? "No place" : "No date"}</th>
              {what === "gps" && <th scope="col" className="num">Approximate</th>}
            </tr></thead>
            <tbody>
              {data.rows.map((r) => {
                const [theme, ...rest] = r.folder.split("/");
                return (
                  <tr key={r.folder}>
                    <td data-l="Folder" style={{ fontWeight: 500 }}>{theme}{rest.length > 0 && <span className="sub"> / {rest.join(" / ")}</span>}</td>
                    <td data-l="Files" className="num">{fmt(r.files)}</td>
                    <td data-l={what === "gps" ? "No place" : "No date"} className="num"><b>{fmt(r.missing)}</b></td>
                    {what === "gps" && <td data-l="Approximate" className="num">{fmt(r.approximate)}</td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="note" style={{ margin: "8px 0 0" }}>
        The files list every photo and video to fix, grouped by folder. The offline app opens the JSON one; what you fix there goes in the journal and is applied on lab2.
      </p>
    </>
  );
}

function Coverage({ rings, total, p }: { rings: Ring[] | null; total: number; p: Palette }) {
  const [selected, setSelected] = useState("gps");
  if (!rings) return <section className="card"><Skeleton height={180} /></section>;
  const r = rings.find((x) => x.key === selected) ?? rings[0];
  const cols = [p.acc, p.light, p.acc2, p.muted, p.none];
  const parts = r.parts.map((x, i) => ({
    ...x, colour: /none|waiting|never|without/.test(x.key) ? p.none : x.key === "failed" || x.key === "rot" ? "var(--bad)" : cols[i],
  }));
  return (
    <section id="coverage" className="card" aria-labelledby="cov">
      <div className="head"><h2 id="cov">How complete the index is</h2><span className="sub">Pick one to see what is missing and where</span></div>
      <div className="rings">
        {rings.map((x) => <RingButton key={x.key} r={x} total={total} p={p} selected={x.key === r.key} onClick={() => setSelected(x.key)} />)}
      </div>
      <div aria-live="polite" style={{ borderTop: "1px solid var(--line)", marginTop: 18, paddingTop: 18 }}>
        <div className="head" style={{ margin: 0 }}><h3>{r.title}</h3><span className="sub n">{fmt(total)} photos and videos</span></div>
        <p className="sub" style={{ margin: "4px 0 0", maxWidth: "70ch" }}>{r.note}</p>
        <div className="stackbar" aria-hidden>
          {parts.filter((x) => x.count).map((x) => <span key={x.key} title={`${x.label}: ${fmt(x.count)}`} style={{ width: `${x.pct}%`, background: x.colour }} />)}
        </div>
        <div className="legend">
          {parts.map((x) => (
            <div key={x.key}>
              <i style={{ background: x.colour }} />
              <span><b>{x.label}</b><br /><span className="n"><b>{fmt(x.count)}</b> <span className="sub">· {fmt(x.pct, 1)} %</span></span><small>{x.hint}</small></span>
            </div>
          ))}
        </div>
        {r.fix && <FixTable key={r.key} what={r.key as "gps" | "date"} />}
      </div>
    </section>
  );
}

// ---- the map -----------------------------------------------------------------------------------

let world: Promise<void> | null = null;
const loadWorld = () =>
  (world ??= fetch("/world.json").then((r) => r.json()).then((g) => echarts.registerMap("world", g)));

function MapCard({ p }: { p: Palette }) {
  const { data, error } = useData<Places>("/places", 300_000);
  const [ready, setReady] = useState(false);
  const [kind, setKind] = useState<"all" | "photos" | "videos">("all");
  const [approx, setApprox] = useState(true);
  const chart = useRef<echarts.ECharts | null>(null);
  useEffect(() => {
    loadWorld().then(() => setReady(true));
  }, []);
  const value = (x: { photos: number; videos: number }) => (kind === "photos" ? x.photos : kind === "videos" ? x.videos : x.photos + x.videos);
  const option = useMemo(() => {
    if (!ready || !data) return null;
    const pts = data.points.filter((x) => (approx || x.precision === "exact") && value(x) > 0)
      .map((x) => ({ name: x.town, value: [x.lon, x.lat, value(x)], ...x }));
    const top = data.top[0];
    const size = (d: number[]) => Math.min(48, 7 + Math.sqrt(d[2]) * 1.2);
    const tip = base(p).tooltip;
    return {
      ...base(p),
      tooltip: {
        ...tip, trigger: "item",
        formatter: (d: { data?: (typeof pts)[number]; name: string }) => {
          if (!d.data) return esc(d.name);
          const x = d.data;
          const years = x.from ? (x.from === x.to ? ` · ${x.from}` : ` · ${x.from}–${x.to}`) : "";
          const how = x.precision === "exact" ? "Exact places" : `Approximate, about ${fmt((x.error_m ?? 0) / 1000)} km`;
          return `<b>${esc(x.town)}</b><br>${fmt(x.photos)} photos · ${fmt(x.videos)} videos${years}<br><span style="color:${p.muted}">${how}</span>`;
        },
      },
      geo: {
        map: "world", roam: true, center: top ? [top.lon, top.lat] : [0, 30], zoom: top ? 4.2 : 1.2, scaleLimit: { min: 1, max: 60 },
        itemStyle: { areaColor: p.land, borderColor: p.landb, borderWidth: 0.8 },
        emphasis: { itemStyle: { areaColor: p.soft }, label: { show: false } }, label: { show: false }, select: { disabled: true },
      },
      series: [
        { type: "scatter", coordinateSystem: "geo", data: pts.filter((x) => x.precision === "exact"), symbolSize: size,
          itemStyle: { color: p.acc, opacity: 0.85, borderColor: p.card, borderWidth: 1.2 }, emphasis: { scale: 1.3 }, z: 2 },
        { type: "scatter", coordinateSystem: "geo", data: pts.filter((x) => x.precision !== "exact"), symbolSize: (d: number[]) => Math.min(56, 12 + Math.sqrt(d[2]) * 1.3), z: 1,
          itemStyle: { color: "transparent", borderColor: p.acc2, borderWidth: 2, borderType: "dashed" }, emphasis: { scale: 1.2 } },
      ],
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, data, kind, approx, p]);
  const go = (lon: number, lat: number) => chart.current?.setOption({ geo: { center: [lon, lat], zoom: 9 } });
  const top = (data?.top ?? []).filter((t) => value(t) > 0).sort((a, b) => value(b) - value(a));
  return (
    <section id="map" className="card" aria-labelledby="maph">
      <div className="head">
        <div><h2 id="maph">Where they were taken</h2>
          <div className="sub">{data ? `${fmt(data.with_place)} photos and videos with a place, around ${fmt(data.places)} towns.` : " "} Scroll to zoom, drag to move, hover a dot.</div>
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
          <div className="seg" role="group" aria-label="Show">
            {(["all", "photos", "videos"] as const).map((k) => <button key={k} aria-pressed={kind === k} onClick={() => setKind(k)}>{k[0].toUpperCase() + k.slice(1)}</button>)}
          </div>
          <button aria-pressed={approx} onClick={() => setApprox(!approx)}>{approx ? "Approximate shown" : "Approximate hidden"}</button>
        </div>
      </div>
      {error ? <Problem text={error} /> : (
        <div className="row">
          <div style={{ flex: "999 1 560px", height: 460, alignSelf: "flex-start", borderRadius: 16, background: "var(--soft)", overflow: "hidden" }}>
            {option ? <Chart option={option} height={460} label="Map of where the photos and videos were taken" onReady={(c) => (chart.current = c)} /> : <Skeleton height={460} />}
          </div>
          <div style={{ flex: "1 1 260px", maxHeight: 460, display: "flex", flexDirection: "column", gap: 10 }}>
            <b>Top places</b>
            <div className="list" style={{ maxHeight: "none", flex: 1 }}>
              {top.map((t) => (
                <button key={t.name} onClick={() => go(t.lon, t.lat)} title="Show it on the map">
                  <span>{t.name}</span><b className="n">{fmt(value(t))}</b>
                </button>
              ))}
            </div>
            <span className="note">Hollow rings are approximate places. Town names: GeoNames, the nearest town of 15,000 people or more.</span>
          </div>
        </div>
      )}
    </section>
  );
}

// ---- time --------------------------------------------------------------------------------------

function TimelineCard({ p }: { p: Palette }) {
  const { data, error } = useData<Timeline>("/timeline", 300_000);
  const option = useMemo(() => {
    if (!data || !data.months.length) return null;
    const months = data.months;
    const start = Math.max(0, 100 - (100 * 96) / months.length);
    return {
      ...base(p), grid: { left: 44, right: 12, top: 30, bottom: 70 },
      legend: { top: 0, right: 0, textStyle: { color: p.muted }, icon: "roundRect", itemWidth: 10, itemHeight: 10 },
      tooltip: { ...base(p).tooltip, trigger: "axis", axisPointer: { type: "shadow", shadowStyle: { color: p.soft } },
        formatter: (d: { axisValue: string; seriesName: string; value: number; marker: string }[]) =>
          `<b>${new Date(`${d[0].axisValue}-15`).toLocaleDateString("en-GB", { month: "long", year: "numeric" })}</b><br>` +
          d.map((x) => `${x.marker}${x.seriesName}: <b>${fmt(x.value)}</b>`).join("<br>") },
      xAxis: { type: "category", data: months, axisLine: { lineStyle: { color: p.line } }, axisTick: { show: false },
        axisLabel: { color: p.muted, formatter: (v: string) => (v.endsWith("-01") ? v.slice(0, 4) : ""), interval: 0, hideOverlap: true } },
      yAxis: { type: "value", splitLine: { lineStyle: { color: p.line } }, axisLabel: { color: p.muted } },
      dataZoom: [{ type: "inside", start, end: 100 }, { type: "slider", start, end: 100, height: 26, bottom: 10, borderColor: p.line, fillerColor: p.soft,
        handleStyle: { color: p.acc }, textStyle: { color: p.muted }, dataBackground: { lineStyle: { color: p.light }, areaStyle: { color: p.soft } } }],
      series: [
        { name: "Photos", type: "bar", stack: "a", data: data.photos, itemStyle: { color: p.acc }, barCategoryGap: "20%" },
        { name: "Videos", type: "bar", stack: "a", data: data.videos, itemStyle: { color: p.acc2, borderRadius: [3, 3, 0, 0] } },
      ],
    };
  }, [data, p]);
  return (
    <section id="time" className="card" aria-labelledby="timeh">
      <div className="head"><div>
        <h2 id="timeh">{data?.busiest ? `${data.busiest} was the busiest year` : "Over the years"}</h2>
        <div className="sub">Photos and videos per month. Drag the handles below the chart to zoom into a period.{data?.undated ? ` ${fmt(data.undated)} have no date and aren't shown.` : ""}</div>
      </div></div>
      {error ? <Problem text={error} /> : option ? <Chart option={option} height={340} label="Photos and videos per month" /> : <Skeleton height={340} />}
    </section>
  );
}

function CalendarCard({ p }: { p: Palette }) {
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
      calendar: { range: data.year, top: 24, left: 34, right: 8, cellSize: ["auto", "auto"], splitLine: { show: false },
        itemStyle: { borderColor: p.card, borderWidth: 3, color: p.soft }, yearLabel: { show: false }, monthLabel: { color: p.muted, nameMap: "EN" },
        dayLabel: { color: p.muted, firstDay: 1, nameMap: ["S", "M", "T", "W", "T", "F", "S"] } },
      series: { type: "heatmap", coordinateSystem: "calendar", data: data.days, itemStyle: { borderRadius: 3 } },
    };
  }, [data, p]);
  return (
    <section className="card" style={{ flex: "999 1 560px" }} aria-labelledby="calh">
      <div className="head">
        <div><h2 id="calh">Days with photos</h2><div className="sub">Each square is a day; hover it to see how many.{data?.year ? ` ${fmt(data.days.length)} days in ${data.year}.` : ""}</div></div>
        {data && data.years.length > 0 && (
          <label className="sub" style={{ display: "flex", alignItems: "center", gap: 8 }}>Year
            <select value={data.year ?? ""} onChange={(e) => setYear(Number(e.target.value))}
              style={{ font: "inherit", fontSize: 16, minHeight: 44, borderRadius: 10, border: "1px solid var(--line)", background: "var(--card)", color: "var(--ink)", padding: "0 10px" }}>
              {data.years.map((y) => <option key={y}>{y}</option>)}
            </select>
          </label>
        )}
      </div>
      {error ? <Problem text={error} /> : option ? <Chart option={option} height={250} label={`Photos per day in ${data?.year}`} /> : <Skeleton height={250} />}
    </section>
  );
}

// ---- what's in it ------------------------------------------------------------------------------

function FormatsCard({ p }: { p: Palette }) {
  const { data, error } = useData<Format[]>("/formats", 300_000);
  const [measure, setMeasure] = useState<"files" | "bytes">("files");
  const option = useMemo(() => {
    if (!data) return null;
    const top = data.slice(0, 7);
    const rest = data.slice(7);
    const rows = rest.length ? [...top, { format: "Other", files: rest.reduce((a, b) => a + b.files, 0), bytes: rest.reduce((a, b) => a + b.bytes, 0), kind: "" }] : top;
    return {
      ...base(p),
      tooltip: { ...base(p).tooltip, trigger: "item", formatter: (d: { dataIndex: number; percent: number }) =>
        `<b>${esc(rows[d.dataIndex].format)}</b><br>${fmt(rows[d.dataIndex].files)} files · ${gb(rows[d.dataIndex].bytes)} GB<br>${fmt(d.percent, 1)} %` },
      legend: { orient: "vertical", right: 0, top: "middle", textStyle: { color: p.ink }, icon: "roundRect", itemWidth: 10, itemHeight: 10 },
      series: [{ type: "pie", radius: ["52%", "82%"], center: ["34%", "50%"], padAngle: 2, itemStyle: { borderRadius: 6 }, label: { show: false }, emphasis: { scaleSize: 6 },
        data: rows.map((f, i) => ({ name: f.format, value: measure === "files" ? f.files : f.bytes, itemStyle: { color: p.series[i % p.series.length] } })) }],
    };
  }, [data, measure, p]);
  return (
    <section className="card" style={{ flex: "1 1 320px" }} aria-labelledby="fmth">
      <div className="head"><h2 id="fmth">Formats</h2>
        <div className="seg" role="group" aria-label="Measure">
          <button aria-pressed={measure === "files"} onClick={() => setMeasure("files")}>Files</button>
          <button aria-pressed={measure === "bytes"} onClick={() => setMeasure("bytes")}>Size</button>
        </div>
      </div>
      {error ? <Problem text={error} /> : option ? <Chart option={option} height={250} label="Files by format" /> : <Skeleton height={250} />}
    </section>
  );
}

function FoldersCard({ p }: { p: Palette }) {
  const { data, error } = useData<Folder[]>("/folders", 300_000);
  const option = useMemo(() => {
    if (!data) return null;
    return {
      ...base(p),
      tooltip: { ...base(p).tooltip, formatter: (d: { treePathInfo: { name: string }[]; value: number; data: { files?: number } }) =>
        `<b>${esc(d.treePathInfo.slice(1).map((x) => x.name).join(" / ") || "All folders")}</b><br>${gb(d.value)} GB${d.data?.files ? ` · ${fmt(d.data.files)} files` : ""}` },
      series: [{
        type: "treemap", name: "All folders", roam: false, nodeClick: "zoomToNode", top: 4, left: 0, right: 0, bottom: 32,
        breadcrumb: { bottom: 0, itemStyle: { color: p.soft, borderColor: p.line, textStyle: { color: p.ink } } },
        itemStyle: { borderColor: p.card, borderWidth: 3, gapWidth: 3, borderRadius: 8 },
        label: { color: p.onColour, fontWeight: 600, formatter: "{b}" }, upperLabel: { show: true, height: 26, color: p.onColour, fontWeight: 600 },
        levels: [{ itemStyle: { borderWidth: 0, gapWidth: 6 }, upperLabel: { show: false } },
          { itemStyle: { borderWidth: 4, gapWidth: 2, borderRadius: 10 }, upperLabel: { show: true, height: 28, color: p.onColour, fontWeight: 700 } },
          { itemStyle: { borderRadius: 6 } }],
        data: data.map((t, i) => {
          const colour = p.series[i % (p.series.length - 1)];
          return { name: t.name, files: t.files, itemStyle: { color: colour, borderColor: colour },
            children: t.children.map((c) => ({ name: c.name, value: c.bytes, files: c.files })) };
        }),
      }],
    };
  }, [data, p]);
  return (
    <section className="card" style={{ flex: "999 1 560px" }} aria-labelledby="foldh">
      <div className="head"><div><h2 id="foldh">Folders</h2><div className="sub">Themes and their folders, by size. Click a theme to open it.</div></div></div>
      {error ? <Problem text={error} /> : option ? <Chart option={option} height={380} label="Folders by size" /> : <Skeleton height={380} />}
    </section>
  );
}

function CamerasCard({ p }: { p: Palette }) {
  const { data, error } = useData<Camera[]>("/cameras", 300_000);
  const option = useMemo(() => {
    if (!data?.length) return null;
    const rows = [...data].reverse();
    return {
      ...base(p), grid: { left: 0, right: 56, top: 22, bottom: 0 },
      tooltip: { ...base(p).tooltip, trigger: "axis", axisPointer: { type: "none" }, formatter: (d: { name: string; value: number }[]) => `<b>${esc(d[0].name)}</b><br>${fmt(d[0].value)} photos and videos` },
      xAxis: { type: "value", show: false, max: Math.max(...rows.map((c) => c.files)) },
      yAxis: { type: "category", data: rows.map((c) => c.camera), axisLine: { show: false }, axisTick: { show: false },
        axisLabel: { inside: true, verticalAlign: "bottom", align: "left", padding: [0, 0, 14, 0], color: p.ink, fontSize: 14 } },
      series: [{ type: "bar", data: rows.map((c) => c.files), barWidth: 10, itemStyle: { color: p.acc, borderRadius: 5 },
        label: { show: true, position: "right", color: p.muted, formatter: (d: { value: number }) => fmt(d.value) },
        showBackground: true, backgroundStyle: { color: p.soft, borderRadius: 5 } }],
    };
  }, [data, p]);
  return (
    <section className="card" style={{ flex: "1 1 320px" }} aria-labelledby="camh">
      <div className="head"><h2 id="camh">Cameras</h2></div>
      {error ? <Problem text={error} /> : option ? <Chart option={option} height={Math.max(220, (data?.length ?? 0) * 42)} label="Files by camera" /> : <Skeleton height={380} />}
    </section>
  );
}

// ---- people and health -------------------------------------------------------------------------

function People() {
  const { data, error } = useData<Faces>("/faces?limit=48", 300_000);
  return (
    <section id="people" className="card" aria-labelledby="peoh">
      <div className="head"><div>
        <h2 id="peoh">People</h2>
        <div className="sub">{data ? `${fmt(data.total)} faces found so far. ` : ""}The clearest ones are below. Grouping them by person and naming each group, with its family tree id, comes next.</div>
      </div></div>
      {error ? <Problem text={error} /> : !data ? <Skeleton height={200} /> : data.faces.length === 0 ? (
        <div className="empty">No faces yet: they are found after the hashes, in the same run.</div>
      ) : (
        <div className="faces">
          {data.faces.map((f) => <img key={f.id} src={`/api/v1/faces/${f.id}.jpg`} alt={`A face in ${f.folder}`} title={f.folder} loading="lazy" width={192} height={192} />)}
        </div>
      )}
    </section>
  );
}

function HealthCard() {
  const { data, error } = useData<Health>("/health-report");
  const bad = data ? data.rot + data.unstable : 0;
  const tile = (value: number | undefined, label: string, colour?: string) => (
    <div style={{ flex: "1 1 160px" }}><div className="mid" style={{ color: colour }}><Count value={value} /></div><div className="sub">{label}</div></div>
  );
  return (
    <section id="health" className="card" aria-labelledby="hh">
      <div className="head"><div>
        <h2 id="hh">Damage check: {data ? (bad ? `${fmt(bad)} to look at` : "nothing damaged") : "…"}</h2>
        <div className="sub">Disks can silently change a few bytes of an old file. Each night 15 GB is read again and compared with its hash, so the whole library is checked about once a month.</div>
      </div></div>
      {error ? <Problem text={error} /> : (
        <div className="row">
          {tile(data?.checked_30_days, "checked in the last 30 days")}
          {tile(data?.rot, "damaged", data && !data.rot ? "var(--good)" : "var(--bad)")}
          {tile(data?.unstable, "unstable reads")}
          {tile(data?.moved_week, "moved this week, found again")}
          {data && data.unreadable_tags > 0 && tile(data.unreadable_tags, "tags couldn't be read")}
        </div>
      )}
    </section>
  );
}

// ---- the page ----------------------------------------------------------------------------------

export function Dashboard({ me, onSignedOut }: { me: Me; onSignedOut: () => void }) {
  const dark = useDark();
  const p = useMemo(() => palette(dark), [dark]);
  const overview = useData<Overview>("/overview");
  const coverage = useData<Ring[]>("/coverage");
  const job = useData<Job>("/job", 15_000);
  return (
    <>
      <Header me={me} job={job.data} onSignedOut={onSignedOut} />
      <main className="wrap">
        <JobStrip job={job.data} />
        {overview.error && <Problem text={overview.error} />}
        <Totals o={overview.data} />
        <Coverage rings={coverage.data} total={overview.data?.files ?? 0} p={p} />
        <MapCard p={p} />
        <TimelineCard p={p} />
        <div className="row"><CalendarCard p={p} /><FormatsCard p={p} /></div>
        <div className="row"><FoldersCard p={p} /><CamerasCard p={p} /></div>
        <People />
        <HealthCard />
        <p className="note">Numbers are worked out from the index at most once a minute. Place names © GeoNames (CC BY 4.0).</p>
      </main>
    </>
  );
}
