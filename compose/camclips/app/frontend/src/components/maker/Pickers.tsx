import { CalendarDays, Check, ImageOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { type Camera, urls } from "@/lib/api";
import { dayParts, daysBetween } from "@/lib/time";
import { cn } from "@/lib/utils";

/** A picture of what a camera sees now, renewed every 15 s while the page shows. */
function LivePicture({ camera }: { camera: string }) {
  const [tick, setTick] = useState(() => Math.floor(Date.now() / 15000));
  const [state, setState] = useState<"loading" | "ok" | "failed">("loading");
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") setTick(Math.floor(Date.now() / 15000));
    }, 15000);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <div className="relative aspect-video overflow-hidden bg-black/40">
      {state === "loading" && <div className="skeleton absolute inset-0" />}
      {state === "failed" && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 text-xs text-muted-foreground">
          <ImageOff className="size-5" /> No picture now
        </div>
      )}
      <img src={urls.live(camera, tick)} alt="" draggable={false}
           className={cn("absolute inset-0 size-full object-cover transition-opacity", state === "ok" ? "opacity-100" : "opacity-0")}
           onLoad={() => setState("ok")} onError={() => setState("failed")} />
    </div>
  );
}

export function CameraPicker({ cameras, value, onChange }: { cameras: Camera[]; value: string; onChange: (id: string) => void }) {
  return (
    <div className="grid grid-cols-2 gap-3" role="radiogroup" aria-label="Camera">
      {cameras.map((camera) => {
        const chosen = camera.id === value;
        return (
          <button key={camera.id} type="button" role="radio" aria-checked={chosen} onClick={() => onChange(camera.id)}
                  className={cn("group relative overflow-hidden rounded-xl border text-left transition focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none",
                                chosen ? "border-sky-400/80 ring-2 ring-sky-400/40" : "border-border opacity-75 hover:opacity-100")}>
            <LivePicture camera={camera.id} />
            <div className="absolute inset-x-0 bottom-0 flex items-center justify-between bg-gradient-to-t from-black/85 to-transparent px-3 pt-6 pb-2">
              <span className="text-sm font-semibold drop-shadow">{camera.name}</span>
              <span className={cn("flex size-6 items-center justify-center rounded-full border transition",
                                  chosen ? "border-sky-300 bg-sky-400 text-sky-950" : "border-white/40 bg-black/30 text-transparent")}>
                <Check className="size-3.5" strokeWidth={3} />
              </span>
            </div>
          </button>
        );
      })}
    </div>
  );
}

/** The days the DVR holds, newest first, as chips that scroll sideways; and a calendar for a far one. */
export function DayPicker({ today, earliest, value, onChange }: {
  today: string;
  earliest: string | null;
  value: string;
  onChange: (date: string) => void;
}) {
  const first = earliest ?? today;
  const days = daysBetween(first, today);
  const strip = useRef<HTMLDivElement>(null);
  const picker = useRef<HTMLInputElement>(null);

  useEffect(() => {
    strip.current?.querySelector<HTMLElement>(`[data-date="${value}"]`)?.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
  }, [value]);

  return (
    <div className="flex items-stretch gap-2">
      <div ref={strip} className="no-scrollbar -mx-1 flex min-w-0 flex-1 snap-x gap-2 overflow-x-auto px-1 py-1">
        {days.map((date, n) => {
          const { weekday, day, month } = dayParts(date);
          const chosen = date === value;
          return (
            <button key={date} type="button" data-date={date} onClick={() => onChange(date)} aria-pressed={chosen}
                    className={cn("flex w-15 shrink-0 snap-start flex-col items-center rounded-xl border py-2 transition focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none",
                                  chosen ? "border-sky-400/70 bg-sky-400/15 text-foreground" : "border-border bg-secondary/60 text-muted-foreground hover:text-foreground")}>
              <span className="text-[0.7rem] font-medium tracking-wide uppercase">{n === 0 ? "Today" : n === 1 ? "Yest." : weekday}</span>
              <span className="text-lg leading-tight font-semibold tabular-nums">{day}</span>
              <span className="text-[0.7rem]">{month}</span>
            </button>
          );
        })}
      </div>
      <button type="button" onClick={() => picker.current?.showPicker?.() ?? picker.current?.click()}
              className="relative flex w-13 shrink-0 flex-col items-center justify-center gap-1 rounded-xl border border-border bg-secondary/60 text-muted-foreground hover:text-foreground"
              aria-label="Pick a date">
        <CalendarDays className="size-5" />
        <span className="text-[0.65rem]">Date</span>
        <input ref={picker} type="date" min={first} max={today} value={value} tabIndex={-1} aria-hidden
               onChange={(e) => e.target.value && onChange(e.target.value)}
               className="pointer-events-none absolute inset-0 opacity-0" />
      </button>
    </div>
  );
}
