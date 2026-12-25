/** The panel where the parts to save are set: dragged on the timeline, or typed here. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus, X } from "lucide-react";
import { type CSSProperties, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { api, errorText, type SaveQuality } from "@/lib/api";
import { type CameraFormat, SAVED_AS, videoMb } from "@/lib/formats";
import { keys } from "@/lib/queries";
import { fromMs } from "@/lib/time";
import { DAY, type Edge, MAX_PART, useView, type View } from "@/lib/view";

import { Choices, dayText, Icon, lengthText, NAMED_NOTE, Seg, sizeText, Switch, timeText } from "./parts";
import { colourOf } from "./Timeline";

const UNITS = [3600, 60, 1] as const;
const UNIT_NAMES = { 3600: "hours", 60: "minutes", 1: "seconds" };
const pad = (n: number) => String(n).padStart(2, "0");
const digits = (seconds: number) => UNITS.map((u) => pad(Math.floor(seconds / u) % (u === 3600 ? 24 : 60)));

/** Hours, minutes, seconds: digits only. Typed, or moved with the arrows or the wheel. */
function TimeBox({ label, seconds, onCommit, onNudge }: {
  label: string;
  seconds: number;
  onCommit: (seconds: number) => void;
  onNudge: (by: number) => void;
}) {
  const [typed, setTyped] = useState<string[] | null>(null);
  const box = useRef<HTMLSpanElement>(null);
  const inputs = () => [...box.current!.querySelectorAll("input")];
  const shown = typed ?? digits(seconds);
  const commit = (values = typed) => {
    if (!values) return;
    setTyped(null);
    onCommit(values.reduce((sum, v, n) => sum + Math.min(Number(v) || 0, n ? 59 : 23) * UNITS[n], 0));
  };
  const nudge = (n: number, by: number) => {
    commit();
    onNudge(by * UNITS[n]);
    requestAnimationFrame(() => inputs()[n]?.select());
  };
  const latest = useRef(nudge);
  latest.current = nudge;
  useEffect(() => {
    // React's own wheel handlers can't stop the page from scrolling.
    const element = box.current!;
    const wheel = (event: WheelEvent) => {
      const n = inputs().indexOf(event.target as HTMLInputElement);
      if (n < 0 || document.activeElement !== event.target) return;
      event.preventDefault();
      latest.current(n, event.deltaY < 0 ? 1 : -1);
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, []);
  return (
    <label>
      {label}
      <span className="tf" ref={box} onBlur={(e) => !box.current!.contains(e.relatedTarget) && commit()}>
        {UNITS.map((unit, n) => (
          <span key={unit}>
            {n > 0 && ":"}
            <input inputMode="numeric" maxLength={2} autoComplete="off" aria-label={`${label}, ${UNIT_NAMES[unit]}`} value={shown[n]}
                   onFocus={(e) => e.target.select()}
                   onChange={(e) => {
                     const value = e.target.value.replace(/\D/g, "").slice(0, 2);
                     const values = shown.map((v, k) => (k === n ? value : v));
                     setTyped(values);
                     if (value.length < 2) return;
                     if (n < 2) inputs()[n + 1].focus();
                     else {
                       commit(values);
                       requestAnimationFrame(() => inputs()[n]?.select());
                     }
                   }}
                   onKeyDown={(e) => {
                     if (e.key === "Enter") commit();
                     if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
                     e.preventDefault();
                     nudge(n, e.key === "ArrowUp" ? 1 : -1);
                   }} />
          </span>
        ))}
      </span>
    </label>
  );
}

function PartCard({ view, index }: { view: View; index: number }) {
  const part = useView(view, (s) => s.parts[index]);
  const open = useView(view, (s) => s.part === index);
  if (!part) return null;
  const { a, b } = part;
  const say = (error: string) => view.changePart(index, { error });
  const typed = (edge: Edge, seconds: number) => {
    const ms = seconds * 1000;
    if (edge === "n") {
      if (ms < 1000) return say("The length must be at least 1 second.");
      view.setEdge(index, "n", ms);
      if (ms > MAX_PART) say("A part is at most 4 hours.");
      return;
    }
    let to = Math.floor(a / DAY) * DAY + ms;
    if (edge === "b" && to <= a) {
      // Past midnight, or a mistake.
      if (a - to <= DAY / 2) return say("The end must be after the start.");
      to += DAY;
    }
    const long = edge === "b" && to - a > MAX_PART;
    view.setEdge(index, edge, to);
    if (long) say("A part is at most 4 hours.");
  };
  const needle = () => Math.floor(view.state.t / 1000) * 1000;
  const choose = () => {
    if (open) return;
    view.set({ part: index });
    view.jump(a);
  };
  return (
    <div className={`clip${open ? " on" : ""}`} style={{ "--k": colourOf(part) } as CSSProperties}>
      <div className="t">
        <button type="button" className="tt" aria-expanded={open} onClick={choose}>
          <em>{index + 1}</em><span>{open ? dayText(a) : `${timeText(a)}, ${lengthText(b - a)}`}</span>
        </button>
        <button type="button" className="ic" aria-label={`Remove part ${index + 1}`} onClick={() => view.removePart(index)}><Icon of={X} /></button>
      </div>
      {open && (
        <>
          <Seg label="Camera" names={[...view.cameras.map((c) => c.name), "Both"]} value={part.cam} onChange={(cam) => view.changePart(index, { cam })} />
          <div className="tms">
            <TimeBox label="Start" seconds={(a % DAY) / 1000} onCommit={(s) => typed("a", s)} onNudge={(s) => view.setEdge(index, "a", view.state.parts[index].a + s * 1000)} />
            <TimeBox label="End" seconds={(b % DAY) / 1000} onCommit={(s) => typed("b", s)} onNudge={(s) => view.setEdge(index, "b", view.state.parts[index].b + s * 1000)} />
            <TimeBox label="Length" seconds={(b - a) / 1000} onCommit={(s) => typed("n", s)} onNudge={(s) => view.setEdge(index, "b", view.state.parts[index].b + s * 1000)} />
          </div>
          {part.error && <p className="err" role="alert">{part.error}</p>}
          <div className="m">
            <button type="button" onClick={() => view.setEdge(index, "a", needle())}>Start at red line</button>
            <button type="button" onClick={() => (needle() <= a ? say("The red line is before the start.") : view.setEdge(index, "b", needle()))}>End at red line</button>
          </div>
        </>
      )}
    </div>
  );
}

const ABOUT: Record<SaveQuality, string> = {
  original: "H.265, exactly as the DVR recorded it. Less compatible: some older devices can't open it.",
  full: "H.264, opens on almost anything. Converted, so a bigger file.",
  hd: "1920 x 1080, H.264. Opens on almost anything.",
  sd: "640 x 360, H.264. Smallest file.",
};

export function SaveVideo({ view, formats, onSaved }: { view: View; formats: CameraFormat[]; onSaved: () => void }) {
  const client = useQueryClient();
  const parts = useView(view, (s) => s.parts);
  const join = useView(view, (s) => s.join);
  const quality = useView(view, (s) => s.saveQuality);
  const named = useView(view, (s) => s.named);
  const videos = view.videos();
  // Each camera has its own size.
  const size = [...new Set((videos.length ? videos.map((v) => v.cam) : view.visible()).map((c) => formats[c].size))].join(" and ");
  const save = useMutation({
    mutationFn: async () => {
      for (const video of videos) {
        await api.save(view.cameras[video.cam].id, video.parts.map((p) => ({ start: fromMs(p.a), end: fromMs(p.b) })), quality, named);
      }
    },
    onSuccess: () => {
      view.set({ parts: [], part: -1, join: false, saving: false });
      onSaved();
    },
    onError: (error) => toast.error(errorText(error, "Couldn't save the video.")),
    onSettled: () => void client.invalidateQueries({ queryKey: keys.jobs }),
  });
  return (
    <section className="box">
      <div className="dh"><h2>Save video</h2><button type="button" className="ic" aria-label="Close" onClick={() => view.set({ saving: false })}><Icon of={X} /></button></div>
      <p className="sub">Drag the ends of a coloured bar under the timeline, or type the time.</p>
      {parts.map((p, n) => <PartCard key={p.id} view={view} index={n} />)}
      <button type="button" className="add" onClick={() => view.addPart()}><Icon of={Plus} />Add a part at the red line</button>
      {parts.length > 1 && <Switch label="Join the parts into one video" on={join} onChange={(on) => view.set({ join: on })} />}
      <Choices explained name="sq" label="Quality" value={quality}
               onChange={(value) => { localStorage.setItem("camclips:save", value); view.set({ saveQuality: value as SaveQuality }); }}
               choices={(Object.keys(ABOUT) as SaveQuality[]).map((value) => ({
                 value, name: SAVED_AS[value], about: `${value === "original" || value === "full" ? `${size}, ` : ""}${ABOUT[value]}`,
                 size: `about ${sizeText(videos.reduce((sum, v) => sum + videoMb(value, view.cameras[v.cam].id, v.length), 0))}`,
               }))} />
      <Switch label="Add date, time and camera name" on={named} onChange={(on) => view.set({ named: on })} />
      <p className="sub">{NAMED_NOTE(named)}</p>
      <button type="button" className="go" disabled={!videos.length || save.isPending} onClick={() => save.mutate()}>
        {save.isPending && <Loader2 className="i animate-spin" />}{videos.length > 1 ? `Save ${videos.length} videos` : "Save video"}
      </button>
    </section>
  );
}
