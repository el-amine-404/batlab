import { ChevronDown, Circle, CircleCheck, LoaderCircle, Thermometer } from "lucide-react";
import { useCallback, useMemo, useRef, useState } from "react";

import { base, Chart } from "@/components/Chart";
import type { Heat, Job } from "@/lib/api";
import { ago, clock, fmt, gb, useDismiss, type Palette } from "@/lib/hooks";

/** The temperature in the top bar; a click shows the last 12 hours and when work pauses. */
export function HeatChip({ heat, job, p }: { heat: Heat | null; job: Job | null; p: Palette }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpen(false), []);
  useDismiss(box, open, close);
  const t = job?.temperature ?? heat?.now;
  const option = useMemo(() => {
    if (!heat || !open) return null;
    const points = heat.samples.filter((s) => s[1] != null).map((s) => [s[0], s[1]]);
    const spans: [{ xAxis: string }, { xAxis: string }][] = [];
    let start: string | null = null;
    heat.samples.forEach(([at, , paused], i) => {
      if (paused && !start) start = at;
      if (start && (!paused || i === heat.samples.length - 1)) {
        spans.push([{ xAxis: start }, { xAxis: at }]);
        start = null;
      }
    });
    const values = points.map((x) => x[1] as number);
    return {
      ...base(p), grid: { left: 34, right: 70, top: 12, bottom: 24 },
      tooltip: { ...base(p).tooltip, trigger: "axis", formatter: (d: { value: [string, number] }[]) => `${clock(d[0].value[0])}: <b>${fmt(d[0].value[1])} °C</b>` },
      xAxis: { type: "time", axisLine: { lineStyle: { color: p.line } }, axisLabel: { color: p.muted, formatter: "{HH}:{mm}", hideOverlap: true }, splitLine: { show: false } },
      yAxis: { type: "value", min: Math.floor(Math.min(heat.resume_at - 10, ...values) / 5) * 5, max: Math.ceil(Math.max(heat.pause_at + 3, ...values) / 5) * 5,
        splitLine: { lineStyle: { color: p.line } }, axisLabel: { color: p.muted } },
      series: [{
        type: "line", data: points, showSymbol: false, smooth: true, lineStyle: { color: p.acc, width: 2 },
        areaStyle: { color: p.acc, opacity: 0.08 },
        markLine: { symbol: "none", silent: true, label: { color: p.muted, formatter: "{b}", position: "end" },
          data: [{ name: `pause ${heat.pause_at}°`, yAxis: heat.pause_at, lineStyle: { color: "#EF4444", type: "dashed" } },
            { name: `go on ${heat.resume_at}°`, yAxis: heat.resume_at, lineStyle: { color: p.good, type: "dashed" } }] },
        markArea: { silent: true, itemStyle: { color: p.acc2, opacity: 0.18 }, data: spans },
      }],
    };
  }, [heat, open, p]);
  if (t == null) return null;
  const hot = heat ? t > heat.resume_at : t >= 80;
  let status = "Nothing is running now.";
  if (job?.running && job.paused) status = `Work is paused until lab2 cools to ${heat?.resume_at ?? "?"} °C${job.paused_since ? `: for ${ago(job.paused_since)} now` : ""}.`;
  else if (job?.running) status = `Work goes on. It pauses above ${heat?.pause_at ?? "?"} °C and starts again below ${heat?.resume_at ?? "?"} °C.`;
  return (
    <div className="menu" ref={box}>
      <button className="chip btn-chip n" aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen(!open)}
        title="lab2's temperature: click for the last hours">
        <Thermometer size={16} aria-hidden color={hot ? "var(--bad)" : "var(--good)"} />lab2 {Math.round(t)} °C
      </button>
      {open && (
        <div className="pop" role="dialog" aria-label="lab2's temperature">
          <div className="head" style={{ marginBottom: 8 }}>
            <b>lab2's processor</b><span className="mid n" style={{ fontSize: 30, color: hot ? "var(--bad)" : undefined }}>{fmt(t)} °C</span>
          </div>
          <p className="sub" style={{ margin: "0 0 10px" }}>{status}</p>
          {option && heat!.samples.length > 1 ? <Chart option={option} height={180} label="lab2's temperature over the last hours" />
            : <div className="empty" style={{ minHeight: 100 }}>The history starts now: one reading every 30 s.</div>}
          <p className="note" style={{ margin: "8px 0 0" }}>The last 12 hours, every 30 s; orange is where work waited. Kept in memory, so it starts again when photoindex restarts.</p>
        </div>
      )}
    </div>
  );
}

function pausedFor(since: string | null | undefined) {
  if (!since) return "Paused";
  const minutes = Math.round((Date.now() - new Date(since).getTime()) / 60000);
  return minutes < 1 ? "Paused just now" : `Paused for ${ago(since)}`;
}

function speed(job: Job) {
  if (!job.rate) return null;
  if (job.unit === "bytes") return `${fmt(job.rate / 1e6, 1)} MB/s`;
  const perMinute = job.rate * 60;
  return perMinute >= 10 ? `${fmt(perMinute)} files a minute` : `${fmt(perMinute, 1)} files a minute`;
}

/** The running build: its step, how far, how fast, and why it waits. A click shows every step. */
export function JobStrip({ job, heat }: { job: Job | null; heat: Heat | null }) {
  const [open, setOpen] = useState(false);
  const [about, setAbout] = useState<string | null>(null);
  if (!job?.running) return null;
  const whole = job.overall;
  const counts = whole
    ? whole.unit === "bytes" ? `${gb(whole.done)} of ${gb(whole.total)} GB` : `${fmt(whole.done)} of ${fmt(whole.total)} photos and videos`
    : job.total ? `${fmt(job.done ?? 0)} of ${fmt(job.total)}` : null;
  const now = job.temperature;
  const resume = heat?.resume_at;
  const state = !job.paused ? "working" : now != null && resume != null && now <= resume ? "starting" : "cooling";
  const badge = { working: "Working", cooling: "Cooling down", starting: "Starting again" }[state];
  const detail = state === "working"
    ? [speed(job), job.eta ? `done about ${clock(job.eta)}` : "working out how long"].filter(Boolean).join(" · ")
    : state === "cooling"
      ? `${pausedFor(job.paused_since)} to let lab2 cool: ${now != null ? `${Math.round(now)} °C now, ` : ""}work goes on below ${resume ?? "?"} °C`
      : `lab2 has cooled to ${Math.round(now ?? 0)} °C: work goes on within 30 s`;
  return (
    <section className="job" aria-label="The build now running">
      <button aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className={`badge ${state}`}><span className={`pulse ${state === "working" ? "" : "paused"}`} aria-hidden />{badge}</span>
        <span style={{ fontWeight: 600 }}>{job.label} <span className="sub" style={{ fontWeight: 400 }}>· step {job.step} of {job.steps_total}</span></span>
        <span className="prog"><span style={{ width: `${job.pct ?? 0}%`, background: state === "working" ? undefined : "var(--acc2)" }} /></span>
        <span><b className="n mono">{fmt(job.pct ?? 0, 1)} %</b>{counts && <span className="sub"> · {counts}</span>}</span>
        <span className="sub" style={{ flexBasis: "100%" }}>{detail}</span>
        <ChevronDown size={18} aria-hidden style={{ position: "absolute", right: 16, top: 16, transform: open ? "rotate(180deg)" : undefined, transition: "transform .2s", color: "var(--muted)" }} />
      </button>
      {open && (
        <>
          <div className="facts">
            {job.total ? <span>This run: <b>{fmt(job.done ?? 0)} of {fmt(job.total)}</b> {job.unit === "bytes" ? "files" : "left at its start"}</span> : null}
            {speed(job) && <span><b>{speed(job)}</b> over the last 15 min</span>}
            {job.started && <span>Started at <b>{clock(job.started)}</b></span>}
            {job.paused_minutes != null && job.paused_minutes > 0 && <span>Waited for heat <b>{fmt(job.paused_minutes)} min</b> in the last 12 h</span>}
          </div>
          <ol className="steps" style={{ listStyle: "none", padding: 0 }}>
            {job.steps?.map((s, i) => (
              <li key={s.key} className="step" data-state={s.state} title={s.about} tabIndex={0}
                onMouseEnter={() => setAbout(s.key)} onFocus={() => setAbout(s.key)} onMouseLeave={() => setAbout(null)}>
                {s.state === "done" ? <CircleCheck size={16} color="var(--good)" aria-hidden />
                  : s.state === "now" ? <LoaderCircle size={16} color="var(--acc)" className={job.paused ? "" : "spin"} aria-hidden />
                  : <Circle size={16} aria-hidden />}
                <span><b style={{ fontWeight: 600 }}>{i + 1}. {s.label}</b><br /><span className="note">{s.state === "done" ? "Done" : s.state === "now" ? (job.paused ? "Waiting for heat" : "Now") : "Next"}</span></span>
              </li>
            ))}
          </ol>
          {(() => {
            const shown = job.steps?.find((s) => s.key === about) ?? job.steps?.find((s) => s.state === "now");
            return shown?.about ? <p className="note" style={{ margin: "8px 2px 0" }}><b>{shown.label}:</b> {shown.about}</p> : null;
          })()}
        </>
      )}
    </section>
  );
}
