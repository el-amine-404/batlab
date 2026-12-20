import { ImageOff, Maximize2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Dialog, DialogBody, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { urls } from "@/lib/api";
import { clockSeconds, clockText, length } from "@/lib/time";
import { cn } from "@/lib/utils";

const LENGTHS = [10, 30, 60, 120, 300, 600, 1800];

function Nudge({ by, onClick }: { by: number; onClick: (by: number) => void }) {
  const text = `${by > 0 ? "+" : "−"}${Math.abs(by) >= 60 ? `${Math.abs(by) / 60}m` : `${Math.abs(by)}s`}`;
  return (
    <button type="button" onClick={() => onClick(by)}
            className="h-11 min-w-11 flex-1 rounded-lg border border-border bg-secondary/70 px-2 text-sm font-medium tabular-nums text-muted-foreground hover:text-foreground active:scale-95">
      {text}
    </button>
  );
}

export function TimeControls({ start, end, maxSeconds, onStart, onLength }: {
  start: number;
  end: number;
  maxSeconds: number;
  onStart: (seconds: number) => void;
  onLength: (seconds: number) => void;
}) {
  const span = end - start;
  const [custom, setCustom] = useState(false);
  const lengths = LENGTHS.filter((l) => l <= maxSeconds);
  const preset = lengths.includes(span) && !custom;

  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Starts at</span>
          <input type="time" step={1} value={clockText(start)} required
                 onChange={(e) => e.target.value && onStart(clockSeconds(e.target.value))}
                 className="h-12 rounded-lg border border-input bg-background/60 px-3 text-lg font-semibold tabular-nums focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none" />
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">Ends at</span>
          <input type="time" step={1} value={clockText(end)} required
                 onChange={(e) => {
                   if (!e.target.value) return;
                   setCustom(true);
                   onLength(clockSeconds(e.target.value) - start);
                 }}
                 className="h-12 rounded-lg border border-input bg-background/60 px-3 text-lg font-semibold tabular-nums focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none" />
        </label>
      </div>
      <div className="flex gap-1.5" aria-label="Move the start">
        <Nudge by={-60} onClick={(by) => onStart(start + by)} />
        <Nudge by={-10} onClick={(by) => onStart(start + by)} />
        <Nudge by={10} onClick={(by) => onStart(start + by)} />
        <Nudge by={60} onClick={(by) => onStart(start + by)} />
      </div>
      <div>
        <span className="text-xs font-medium text-muted-foreground">Length</span>
        <div className="mt-1.5 flex flex-wrap gap-1.5" role="radiogroup" aria-label="Length">
          {lengths.map((l) => (
            <button key={l} type="button" role="radio" aria-checked={preset && span === l}
                    onClick={() => { setCustom(false); onLength(l); }}
                    className={cn("h-10 rounded-full border px-4 text-sm font-medium tabular-nums transition",
                                  preset && span === l ? "border-sky-400/70 bg-sky-400/15 text-foreground" : "border-border bg-secondary/60 text-muted-foreground hover:text-foreground")}>
              {length(l)}
            </button>
          ))}
          <span className={cn("flex h-10 items-center rounded-full border px-4 text-sm tabular-nums",
                              !preset ? "border-sky-400/70 bg-sky-400/15" : "border-dashed border-border text-muted-foreground")}>
            {preset ? "or set the end" : length(Math.max(0, span))}
          </span>
        </div>
      </div>
    </div>
  );
}

function useSettled<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), ms);
    return () => window.clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

/** The picture at a past moment, from the DVR (a couple of seconds to come). */
function Frame({ camera, at, label, disabled }: { camera: string; at: string; label: string; disabled: boolean }) {
  const settled = useSettled(at, 700);
  const [state, setState] = useState<"loading" | "ok" | "failed">("loading");
  const [big, setBig] = useState(false);
  const waiting = settled !== at;
  useEffect(() => setState("loading"), [settled, camera]);
  const src = urls.frame(camera, settled);

  return (
    <figure className="flex min-w-0 flex-col gap-1.5">
      <button type="button" disabled={disabled || state !== "ok"} onClick={() => setBig(true)}
              className="group relative aspect-video overflow-hidden rounded-lg border border-border bg-black/40">
        {!disabled && (state === "loading" || waiting) && <div className="skeleton absolute inset-0" />}
        {!disabled && state === "failed" && !waiting && (
          <span className="absolute inset-0 flex flex-col items-center justify-center gap-1 px-2 text-center text-[0.7rem] text-muted-foreground">
            <ImageOff className="size-4" /> No picture at this moment
          </span>
        )}
        {disabled && <span className="absolute inset-0 flex items-center justify-center text-[0.7rem] text-muted-foreground">—</span>}
        {!disabled && (
          <img key={src} src={src} alt={`${label}, ${at.slice(11)}`} draggable={false}
               className={cn("absolute inset-0 size-full object-cover transition-opacity", state === "ok" && !waiting ? "opacity-100" : "opacity-0")}
               onLoad={() => setState("ok")} onError={() => setState("failed")} />
        )}
        {state === "ok" && !disabled && (
          <span className="absolute top-1.5 right-1.5 rounded-md bg-black/50 p-1 opacity-0 transition group-hover:opacity-100">
            <Maximize2 className="size-3.5" />
          </span>
        )}
      </button>
      <figcaption className="flex justify-between text-xs text-muted-foreground">
        <span>{label}</span><span className="tabular-nums">{at.slice(11)}</span>
      </figcaption>
      <Dialog open={big} onOpenChange={setBig}>
        <DialogContent className="max-w-4xl">
          <DialogHeader><DialogTitle>{label}: {at.replace("T", " at ")}</DialogTitle></DialogHeader>
          <DialogBody className="p-2"><img src={src} alt="" className="w-full rounded-md" /></DialogBody>
        </DialogContent>
      </Dialog>
    </figure>
  );
}

export function Previews({ camera, start, end, disabled }: { camera: string; start: string; end: string; disabled: boolean }) {
  return (
    <div className="grid grid-cols-2 gap-3">
      <Frame camera={camera} at={start} label="First frame" disabled={disabled} />
      <Frame camera={camera} at={end} label="Last frame" disabled={disabled} />
    </div>
  );
}
