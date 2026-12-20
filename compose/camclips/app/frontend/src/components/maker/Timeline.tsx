import { type PointerEvent, useEffect, useRef, useState } from "react";

import { clockText } from "@/lib/time";
import { cn } from "@/lib/utils";

type Span = { start: number; end: number };

/**
 * A stretch of a day as a bar: what was recorded (filled), what wasn't
 * (striped), what hasn't happened yet (dim), and the chosen stretch. A tap
 * or a drag puts the start there. Seconds are from the day's midnight.
 */
function Bar({ from, to, spans, start, end, limit, ticks, onPick, label, tall }: {
  from: number;
  to: number;
  spans: Span[];
  start: number;
  end: number;
  limit: number;
  ticks: { at: number; text: string }[];
  onPick: (seconds: number) => void;
  label: string;
  tall?: boolean;
}) {
  const bar = useRef<HTMLDivElement>(null);
  const width = to - from;
  const pct = (s: number) => `${Math.min(100, Math.max(0, ((s - from) / width) * 100))}%`;
  const size = (a: number, b: number) => `${Math.max(0, ((Math.min(b, to) - Math.max(a, from)) / width) * 100)}%`;

  const pick = (event: PointerEvent<HTMLDivElement>) => {
    const box = bar.current?.getBoundingClientRect();
    if (!box) return;
    const ratio = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    onPick(from + ratio * width);
  };

  return (
    <div>
      <div ref={bar} role="slider" aria-label={label} aria-valuemin={from} aria-valuemax={to} aria-valuenow={start}
           aria-valuetext={clockText(start)} tabIndex={0}
           onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); pick(e); }}
           onPointerMove={(e) => { if (e.buttons) pick(e); }}
           onKeyDown={(e) => {
             const step = width / 96;
             if (e.key === "ArrowLeft") { e.preventDefault(); onPick(start - step); }
             if (e.key === "ArrowRight") { e.preventDefault(); onPick(start + step); }
           }}
           className={cn("gap-stripes relative cursor-pointer touch-none overflow-hidden rounded-lg border border-border bg-black/30 select-none focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none",
                         tall ? "h-14" : "h-10")}>
        {spans.filter((s) => s.end > from && s.start < to).map((s) => (
          <div key={s.start} className="absolute inset-y-0 bg-gradient-to-b from-teal-400/45 to-sky-500/35"
               style={{ left: pct(s.start), width: size(s.start, s.end) }} />
        ))}
        {limit < to && <div className="absolute inset-y-0 right-0 bg-background/80" style={{ left: pct(limit) }} />}
        {ticks.map((t) => (
          <div key={t.at} className="absolute inset-y-0 w-px bg-white/10" style={{ left: pct(t.at) }} />
        ))}
        <div className="absolute inset-y-0 rounded-sm bg-white/25 ring-2 ring-white" style={{ left: pct(start), width: `max(3px, ${size(start, end)})` }} />
      </div>
      <div className="relative mt-1 h-4 text-[0.68rem] text-muted-foreground tabular-nums">
        {ticks.map((t, n) => (
          <span key={t.at} className={cn("absolute -translate-x-1/2", n === 0 && "translate-x-0", n === ticks.length - 1 && "-translate-x-full")}
                style={{ left: pct(t.at) }}>{t.text}</span>
        ))}
      </div>
    </div>
  );
}

export function Timeline({ dayLength, spans, start, end, limit, loading, onPick }: {
  dayLength: number;
  spans: Span[];
  start: number;
  end: number;
  limit: number;
  loading: boolean;
  onPick: (seconds: number) => void;
}) {
  const dayTicks = [0, 3, 6, 9, 12, 15, 18, 21, 24].map((h) => ({ at: Math.min(h * 3600, dayLength), text: h === 24 ? "24h" : `${h}h` }));
  // The close-up: an hour around the chosen stretch, or what the stretch needs if longer.
  // It stays put while the stretch is inside it, so a drag doesn't move it under the finger.
  const span = Math.min(dayLength, Math.max(3600, (end - start) * 1.6));
  const place = () => Math.max(0, Math.min(dayLength - span, (start + end) / 2 - span / 2));
  const [from, setFrom] = useState(place);
  useEffect(() => {
    if (start < from || end > from + span) setFrom(place());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [start, end, span, dayLength]);
  const to = Math.min(dayLength, from + span);
  const step = span <= 3600 ? 600 : 1800;
  const zoomTicks = [];
  for (let t = Math.ceil(from / step) * step; t <= to; t += step) zoomTicks.push({ at: t, text: clockText(t, false) });

  if (loading) {
    return (
      <div className="flex flex-col gap-4">
        <div className="skeleton h-10 rounded-lg" />
        <div className="skeleton h-14 rounded-lg" />
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <Bar from={0} to={dayLength} spans={spans} start={start} end={end} limit={limit} ticks={dayTicks} onPick={onPick}
           label="The whole day" />
      <div>
        <p className="mb-1.5 text-xs text-muted-foreground">Close-up, {clockText(from, false)} to {clockText(to, false)}: tap or drag to set the start</p>
        <Bar from={from} to={to} spans={spans} start={start} end={end} limit={limit} ticks={zoomTicks} onPick={onPick}
             label="Close-up" tall />
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span className="flex items-center gap-1.5"><span className="size-3 rounded-sm bg-teal-400/50" /> Recorded</span>
        <span className="flex items-center gap-1.5"><span className="gap-stripes size-3 rounded-sm border border-border" /> Not recorded</span>
        <span className="flex items-center gap-1.5"><span className="size-3 rounded-sm bg-white/30 ring-1 ring-white" /> Your video</span>
      </div>
    </div>
  );
}
