import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Cctv, Columns2, Info, Keyboard as KeyboardIcon, ListVideo, Loader2, Radio, RotateCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useHotkeys } from "react-hotkeys-hook";
import { toast } from "sonner";

import { Calendar, Details, Keyboard, SavePhoto } from "@/components/viewer/Dialogs";
import { Controls, TimelineHead } from "@/components/viewer/Controls";
import { Btn, Icon, Tips } from "@/components/viewer/parts";
import { Recordings, running, useJobs } from "@/components/viewer/Recordings";
import { SaveVideo } from "@/components/viewer/SaveVideo";
import { Stage } from "@/components/viewer/Stage";
import { Timeline } from "@/components/viewer/Timeline";
import { api, errorText, type Overview } from "@/lib/api";
import { formatOf } from "@/lib/formats";
import { keys } from "@/lib/queries";
import { wallMs } from "@/lib/time";
import { SPEEDS, useView, View } from "@/lib/view";
import { calm } from "@/lib/zoom";
import "@/viewer.css";

type Window = "calendar" | "photo" | "recordings" | "details" | "keyboard";
/** Full screen: the controls go when the mouse has rested this long. */
const REST = 2500;

/** The keyboard, when no window is open. What is typed in a box stays there: the library sees to it. */
function useKeys(view: View, open: (window: Window) => void): void {
  const second = () => Math.floor(view.state.t / 1000) * 1000;
  const step = (event: KeyboardEvent, way: number) => view.jump(second() + way * (event.shiftKey ? 60_000 : 1000));
  const edge = (which: "a" | "b") => view.state.parts[view.state.part] && view.setEdge(view.state.part, which, second());
  const does: Record<string, (event: KeyboardEvent) => unknown> = {
    " ": () => view.toggle(),
    arrowleft: (event) => step(event, -1), arrowright: (event) => step(event, 1),
    s: () => view.setQuality(0), h: () => view.setQuality(1), u: () => view.setQuality(2),
    l: () => view.goLive(), z: () => view.zoomTo(1),
    "+": () => view.scaleSpan(0.8, calm), "=": () => view.scaleSpan(0.8, calm), "-": () => view.scaleSpan(1.25, calm),
    c: () => view.addPart(), i: () => edge("a"), o: () => edge("b"),
    b: () => view.show(view.state.two ? view.state.cam : 2), f: () => view.setFull(!view.state.full),
    p: () => open("photo"), r: () => open("recordings"), "?": () => open("keyboard"),
  };
  SPEEDS.forEach((speed, n) => {
    does[String(n + 1)] = () => !view.state.live && view.state.quality === 0 && view.setSpeed(speed);
  });
  useHotkeys("*", (event) => {
    const act = does[event.key.toLowerCase()];
    if (!act) return;
    event.preventDefault();
    act(event);
  }, {
    // By what the key writes, not where it is: "?" and the digits need Shift on some keyboards (French).
    useKey: true, ignoreModifiers: true,
    ignoreEventWhen: (event) => event.ctrlKey || event.metaKey || event.altKey || document.querySelector("dialog[open]") !== null
      // Space on a focused button presses it.
      || (event.key === " " && (event.target as Element).closest?.("button") !== null),
  });
}

/** Whether the controls are away: in full screen, playing, with the mouse at rest. */
function useIdle(view: View): boolean {
  const [idle, setIdle] = useState(false);
  const full = useView(view, (s) => s.full);
  useEffect(() => {
    if (!full) return setIdle(false);
    let timer = 0;
    const wake = () => {
      setIdle(false);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        if (view.state.playing && !document.querySelector(".menu, dialog[open]")) setIdle(true);
      }, REST);
    };
    const names = ["pointermove", "pointerdown", "keydown"] as const;
    for (const name of names) window.addEventListener(name, wake);
    const left = () => !document.fullscreenElement && view.setFull(false);
    document.addEventListener("fullscreenchange", left);
    wake();
    return () => {
      window.clearTimeout(timer);
      for (const name of names) window.removeEventListener(name, wake);
      document.removeEventListener("fullscreenchange", left);
    };
  }, [view, full]);
  return idle;
}

function Header({ view, busy, onOpen }: { view: View; busy: number; onOpen: (window: Window) => void }) {
  const chosen = useView(view, (s) => (s.two ? 2 : s.cam));
  const live = useView(view, (s) => s.live);
  return (
    <header>
      <div className="seg cams" role="group" aria-label="Camera">
        {view.cameras.map((c, n) => <Btn key={c.id} on={chosen === n} onClick={() => view.show(n)}><Icon of={Cctv} />{c.name}</Btn>)}
        <Btn tip="Both cameras, side by side" on={chosen === 2} onClick={() => view.show(2)}><Icon of={Columns2} />Both</Btn>
      </div>
      <Btn className="live" tip="See the camera now" on={live} onClick={() => (live ? view.toggle() : view.goLive())}><Icon of={Radio} />Live</Btn>
      <span className="sp" />
      <Btn className="recb" aria-label="Recordings" tip="The videos you saved: watch, download, share" onClick={() => onOpen("recordings")}>
        <Icon of={ListVideo} /><span className="rt">Recordings</span>{busy > 0 && <span className="recn">{busy}</span>}
      </Btn>
      <Btn className="ic" tip="Details: DVR, cameras, what you see now" aria-label="Details" onClick={() => onOpen("details")}><Icon of={Info} /></Btn>
      <Btn className="ic wd" tip="Keyboard shortcuts" onClick={() => onOpen("keyboard")}><Icon of={KeyboardIcon} /></Btn>
    </header>
  );
}

function Viewer({ overview, fetchedAt }: { overview: Overview; fetchedAt: number }) {
  const client = useQueryClient();
  const [view, setView] = useState<View | null>(null);
  useEffect(() => {
    // Made and closed with the page (and twice in development, as React does).
    const made = new View(overview.cameras, { now: wallMs(overview.now), at: fetchedAt });
    setView(made);
    return () => made.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const timeline = useQuery({ queryKey: keys.timeline, queryFn: api.timeline, refetchInterval: 30_000 });
  const device = useQuery({ queryKey: keys.device, queryFn: api.device, staleTime: 600_000 });
  const jobs = useJobs();
  useEffect(() => view?.setClock(wallMs(overview.now), fetchedAt), [view, overview.now, fetchedAt]);
  useEffect(() => {
    if (view && timeline.data) view.setTimeline(timeline.data);
  }, [view, timeline.data]);

  // A video that ends while the page is open: the list gets it, and a word says so.
  const states = useRef(new Map<string, string>());
  useEffect(() => {
    for (const job of jobs.data ?? []) {
      const before = states.current.get(job.id);
      states.current.set(job.id, job.state);
      if (!before || before === job.state) continue;
      void client.invalidateQueries({ queryKey: keys.clips });
      if (job.for_watching) continue;
      if (job.state === "done") toast.success("Your video is ready, in Recordings.");
      if (job.state === "failed") toast.error(job.error ?? "The video couldn't be made.");
    }
  }, [jobs.data, client]);

  if (!view) return null;
  return <Page view={view} overview={overview} timeline={timeline} device={device} busy={(jobs.data ?? []).filter(running).length} />;
}

function Page({ view, overview, timeline, device, busy }: {
  view: View;
  overview: Overview;
  timeline: ReturnType<typeof useQuery<Awaited<ReturnType<typeof api.timeline>>>>;
  device: ReturnType<typeof useQuery<Awaited<ReturnType<typeof api.device>>>>;
  busy: number;
}) {
  const [open, setOpen] = useState<Window | null>(null);
  const saving = useView(view, (s) => s.saving);
  const full = useView(view, (s) => s.full);
  const two = useView(view, (s) => s.two);
  const idle = useIdle(view);
  const show = (window: Window) => {
    if (view.state.full && window !== "photo") view.setFull(false);
    setOpen(window);
  };
  useKeys(view, show);
  const formats = view.cameras.map((c) => formatOf(device.data, c.id, c.name));
  const problem = !overview.dvr.ok ? overview.dvr.problem : timeline.error && !timeline.data ? errorText(timeline.error, "The DVR doesn't answer.") : null;
  const client = useQueryClient();
  const tracks = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // On a phone the panel is under the timeline: both come into sight.
    if (saving && window.innerWidth < 900) tracks.current?.scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" });
  }, [saving]);
  const video = () => {
    const { saving: on, parts } = view.state;
    if (on) view.set({ saving: false });
    else if (parts.length) {
      view.setFull(false);
      view.set({ saving: true });
    } else view.addPart();
  };
  return (
    <div className={`app${saving ? " side" : ""}${full ? " fs" : ""}${idle ? " idle" : ""}${two ? " both" : ""}`}>
      <Header view={view} busy={busy} onOpen={show} />
      <Stage view={view} />
      <Controls view={view} formats={formats} off={overview.dvr.off} onDay={() => setOpen("calendar")} onPhoto={() => setOpen("photo")} onVideo={video} />
      <div className={`tl${two ? " two2" : ""}`} ref={tracks}>
        {problem && <p className="bad" role="alert">{problem} <button type="button" onClick={() => { void client.invalidateQueries(); }}><Icon of={RotateCw} />Try again</button></p>}
        <TimelineHead view={view} />
        <Timeline view={view} />
      </div>
      {saving && <aside><SaveVideo view={view} formats={formats} onSaved={() => setOpen("recordings")} /></aside>}
      {open === "calendar" && <Calendar view={view} onClose={() => setOpen(null)} />}
      {open === "photo" && <SavePhoto view={view} formats={formats} onClose={() => setOpen(null)} />}
      {open === "recordings" && <Recordings keepDays={overview.keep_days} onClose={() => setOpen(null)} />}
      {open === "details" && <Details view={view} device={device.data} error={device.error} overview={overview} timeline={timeline.data} onClose={() => setOpen(null)} />}
      {open === "keyboard" && <Keyboard onClose={() => setOpen(null)} />}
      <Tips />
    </div>
  );
}

export function App() {
  const overview = useQuery({ queryKey: keys.overview, queryFn: api.overview, refetchInterval: 60_000 });
  if (overview.data) return <div className="cc"><Viewer overview={overview.data} fetchedAt={overview.dataUpdatedAt} /></div>;
  return (
    <div className="cc first" role="status">
      {overview.error ? (
        <p>{errorText(overview.error, "Couldn't open camclips.")}<button type="button" onClick={() => void overview.refetch()}><Icon of={RotateCw} />Try again</button></p>
      ) : <p><Loader2 className="i animate-spin" />Asking the DVR what it has</p>}
    </div>
  );
}
