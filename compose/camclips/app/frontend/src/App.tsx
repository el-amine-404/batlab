import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Clapperboard, Clock3, Loader2, LogOut, RotateCw, WifiOff } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { Logo } from "@/components/Logo";
import { CameraPicker, DayPicker } from "@/components/maker/Pickers";
import { Previews, TimeControls } from "@/components/maker/TimeControls";
import { Timeline } from "@/components/maker/Timeline";
import { JobCard, Player, VideoList } from "@/components/Videos";
import { Button } from "@/components/ui/button";
import { api, type Clip, errorText, type Job } from "@/lib/api";
import { signOut, useMe } from "@/lib/auth";
import { keys } from "@/lib/queries";
import { addSeconds, at, clockText, datePart, length, secondsBetween, wallMs } from "@/lib/time";
import { cn } from "@/lib/utils";

const CAMERA_KEY = "camclips:camera";

function Step({ n, title, aside, children }: { n: number; title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-3">
      <div className="flex items-center gap-2.5">
        <span className="flex size-6 items-center justify-center rounded-full bg-sky-400/15 text-xs font-semibold text-sky-300 tabular-nums">{n}</span>
        <h2 className="font-semibold tracking-tight">{title}</h2>
        {aside && <div className="ml-auto text-xs text-muted-foreground">{aside}</div>}
      </div>
      {children}
    </section>
  );
}

/** Morocco's time now, by the server's clock, moving on between its answers. */
function useServerNow(serverNow: string | undefined, fetchedAt: number): string | undefined {
  const [tick, setTick] = useState(Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setTick(Date.now()), 5000);
    return () => window.clearInterval(timer);
  }, []);
  if (!serverNow) return undefined;
  return addSeconds(serverNow, Math.max(0, Math.round((tick - fetchedAt) / 1000)));
}

export function App() {
  const me = useMe();
  const client = useQueryClient();
  const overview = useQuery({ queryKey: keys.overview, queryFn: api.overview, refetchInterval: 60_000 });
  const clips = useQuery({ queryKey: keys.clips, queryFn: api.clips });
  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const jobs = useQuery({
    queryKey: keys.jobs,
    queryFn: api.jobs,
    refetchInterval: (query) => (query.state.data?.some((j) => j.state === "queued" || j.state === "running") ? 1000 : 15_000),
  });
  const [playing, setPlaying] = useState<Clip | null>(null);
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);

  const data = overview.data;
  const now = useServerNow(data?.now, overview.dataUpdatedAt);
  const newest = now ? addSeconds(now, -30) : undefined;

  // ---- the choice ----
  const [camera, setCamera] = useState<string>(() => localStorage.getItem(CAMERA_KEY) ?? "");
  const [date, setDate] = useState<string>("");
  const [start, setStart] = useState<number>(-1);
  const [span, setSpan] = useState(60);
  const cameras = data?.cameras ?? [];
  const chosen = cameras.find((c) => c.id === camera) ?? cameras[0];

  useEffect(() => {
    if (!data) return;
    if (!date) setDate(data.today);
    if (start < 0) {
      // The minute before the newest recording, by default: what just happened.
      const newestSeconds = secondsBetween(`${data.today}T00:00:00`, data.newest);
      setStart(Math.max(0, Math.floor((newestSeconds - span) / 60) * 60));
    }
  }, [data, date, start, span]);

  useEffect(() => {
    if (chosen) localStorage.setItem(CAMERA_KEY, chosen.id);
  }, [chosen]);

  const day = useQuery({
    queryKey: keys.day(chosen?.id ?? "", date),
    queryFn: () => api.day(chosen!.id, date),
    enabled: Boolean(chosen && date),
    refetchInterval: date === data?.today ? 60_000 : false,
  });
  const dayLength = day.data?.length ?? 86400;
  const startWall = date && start >= 0 ? at(date, start) : "";
  const endWall = startWall ? addSeconds(startWall, span) : "";
  const limit = newest && date ? secondsBetween(`${date}T00:00:00`, newest) : dayLength;

  const setStartClamped = (seconds: number) => setStart(Math.max(0, Math.min(dayLength - 1, Math.round(seconds))));

  // ---- what is wrong with it, said before asking ----
  const check = useMemo(() => {
    if (!data || !startWall || !newest) return { block: "Loading…", warn: null as string | null };
    const max = data.max_minutes * 60;
    if (span <= 0) return { block: "The end is before the start.", warn: null };
    if (span < 2) return { block: "A video is at least 2 seconds long.", warn: null };
    if (span > max) return { block: `A video is at most ${data.max_minutes} minutes long.`, warn: null };
    if (wallMs(startWall) > wallMs(newest)) return { block: "That time hasn't been recorded yet.", warn: null };
    if (wallMs(endWall) > wallMs(newest)) {
      return { block: `It ends after ${newest.slice(11)}, the newest moment the DVR has. Shorten it, or wait.`, warn: null };
    }
    if (chosen?.earliest && wallMs(endWall) <= wallMs(chosen.earliest)) {
      return { block: `The DVR no longer has this: its oldest recording is from ${chosen.earliest.replace("T", " at ").slice(0, -3)}.`, warn: null };
    }
    const spans = day.data?.spans;
    if (spans && datePart(endWall) === date) {
      const covered = spans.reduce((sum, s) => sum + Math.max(0, Math.min(s.end, start + span) - Math.max(s.start, start)), 0);
      if (covered < 1) return { block: "Nothing was recorded then (the camera or the DVR was off).", warn: null };
      if (covered < span - 2) return { block: null, warn: `${length(span - covered)} of it wasn't recorded: the video skips that part.` };
    }
    return { block: null, warn: null };
  }, [data, startWall, endWall, newest, span, chosen, day.data, date, start]);

  // ---- asking ----
  const make = useMutation({
    mutationFn: (choice: { camera: string; start: string; end: string }) => api.make(choice.camera, choice.start, choice.end),
    onSuccess: (job) => {
      states.current.set(job.id, job.state);
      void client.invalidateQueries({ queryKey: keys.jobs });
      window.setTimeout(() => document.getElementById("jobs")?.scrollIntoView({ behavior: "smooth", block: "start" }), 150);
    },
    onError: (error) => toast.error(errorText(error, "Couldn't start the video.")),
  });
  const ask = () => chosen && make.mutate({ camera: chosen.id, start: startWall, end: endWall });

  // A video that finishes while the page is open: the list gets it, and a word says so.
  const states = useRef<Map<string, Job["state"]>>(new Map());
  useEffect(() => {
    for (const job of jobs.data ?? []) {
      const before = states.current.get(job.id);
      if (before && before !== job.state) {
        if (job.state === "done") {
          void client.invalidateQueries({ queryKey: keys.clips });
          toast.success("Your video is ready.");
        } else if (job.state === "failed") {
          toast.error("The video couldn't be made.");
        }
      }
      states.current.set(job.id, job.state);
    }
  }, [jobs.data, client]);

  const shownJobs = (jobs.data ?? []).filter((j) => !hidden.has(j.id) && (j.state === "queued" || j.state === "running" || Date.now() / 1000 - (j.finished_at ?? 0) < 1800));
  const nameOf = (id: string) => cameras.find((c) => c.id === id)?.name ?? id;
  const retry = (job: Job) => {
    setHidden((h) => new Set(h).add(job.id));
    make.mutate({ camera: job.camera, start: job.start, end: job.end });
  };
  const playClip = (clipId: string) => {
    const found = clips.data?.find((c) => c.id === clipId);
    if (found) setPlaying(found);
    else void clips.refetch().then((r) => setPlaying(r.data?.find((c) => c.id === clipId) ?? null));
  };

  return (
    <div className="min-h-dvh pb-28 lg:pb-10">
      <div className="backdrop" aria-hidden />
      <header className="sticky top-0 z-30 border-b border-white/5 bg-background/70 pt-[env(safe-area-inset-top)] backdrop-blur-xl">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4">
          <Logo className="size-8" />
          <span className="font-semibold tracking-tight">camclips</span>
          {data && (
            <span className={cn("ml-1 flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[0.7rem]",
                                data.dvr.ok ? "border-teal-400/30 text-teal-200" : "border-destructive/40 text-destructive")}>
              <span className={cn("size-1.5 rounded-full", data.dvr.ok ? "bg-teal-300" : "bg-destructive")} />
              DVR {data.dvr.ok ? "online" : "offline"}
            </span>
          )}
          <div className="ml-auto flex items-center gap-1">
            {now && <span className="hidden items-center gap-1.5 text-xs text-muted-foreground tabular-nums sm:flex"><Clock3 className="size-3.5" />{now.slice(11, 16)}</span>}
            <Button variant="ghost" size="sm" onClick={() => void signOut()} title={`Signed in as ${me.name}`}>
              <LogOut /> <span className="hidden sm:inline">Sign out</span>
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 pt-5">
        {!online && (
          <div className="mb-4 flex items-center gap-2 rounded-xl border border-warning/40 bg-warning/10 px-3 py-2.5 text-sm" role="status">
            <WifiOff className="size-4 shrink-0 text-warning" /> Your phone is offline. camclips works on the home Wi-Fi.
          </div>
        )}
        {data && !data.dvr.ok && (
          <div className="mb-4 flex items-start gap-3 rounded-xl border border-destructive/40 bg-destructive/10 px-3 py-2.5 text-sm" role="alert">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" />
            <span className="flex-1">{data.dvr.problem}</span>
            <Button size="sm" variant="secondary" onClick={() => void overview.refetch()} disabled={overview.isFetching}><RotateCw /> Retry</Button>
          </div>
        )}
        {data && data.dvr.in_step === false && (
          <div className="mb-4 flex items-start gap-3 rounded-xl border border-border bg-secondary/50 px-3 py-2.5 text-xs text-muted-foreground" role="status">
            <Clock3 className="mt-0.5 size-4 shrink-0" />
            The DVR's clock is on {data.dvr.clock}, Morocco on {data.dvr.home}{data.dvr.syncing ? ": camclips is setting it" : ""}. Times here are Morocco's either way.
          </div>
        )}

        {overview.isPending && (
          <div className="flex items-center justify-center gap-2 py-32 text-sm text-muted-foreground" role="status">
            <Loader2 className="size-4 animate-spin" /> Asking the DVR what it has…
          </div>
        )}
        {overview.error && !data && (
          <div className="flex flex-col items-center gap-3 py-24 text-center" role="alert">
            <AlertTriangle className="size-6 text-destructive" />
            <p className="max-w-sm text-sm text-muted-foreground">{errorText(overview.error, "Couldn't load camclips.")}</p>
            <Button variant="secondary" onClick={() => void overview.refetch()}><RotateCw /> Try again</Button>
          </div>
        )}

        {data && chosen && (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_24rem] lg:items-start">
            <div className="flex min-w-0 flex-col gap-6 rounded-2xl border border-white/10 bg-card p-4 shadow-2xl shadow-black/30 sm:p-6 lg:backdrop-blur-xl">
              <div>
                <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">Make a video</h1>
                <p className="mt-1 text-sm text-muted-foreground">From the DVR's recordings. Times are Morocco's.</p>
              </div>
              <Step n={1} title="Camera">
                <CameraPicker cameras={cameras} value={chosen.id} onChange={setCamera} />
              </Step>
              <Step n={2} title="Day" aside={chosen.earliest ? `kept since ${chosen.earliest.slice(0, 10)}` : undefined}>
                <DayPicker today={data.today} earliest={chosen.earliest?.slice(0, 10) ?? null} value={date} onChange={setDate} />
              </Step>
              <Step n={3} title="Time" aside={day.isFetching && !day.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}>
                {day.error ? (
                  <div className="flex items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm" role="alert">
                    <span>{errorText(day.error, "Couldn't read that day from the DVR.")}</span>
                    <Button size="sm" variant="secondary" onClick={() => void day.refetch()}><RotateCw /> Retry</Button>
                  </div>
                ) : (
                  <Timeline dayLength={dayLength} spans={day.data?.spans ?? []} start={start} end={start + span}
                            limit={limit} loading={day.isPending} onPick={(s) => setStartClamped(Math.round(s / 10) * 10)} />
                )}
                <TimeControls start={start} end={start + span} maxSeconds={data.max_minutes * 60}
                              onStart={setStartClamped} onLength={(l) => setSpan(Math.max(0, Math.round(l)))} />
              </Step>
              <Step n={4} title="Check it" aside="tap to enlarge">
                <Previews camera={chosen.id} start={startWall} end={endWall ? addSeconds(endWall, -1) : startWall}
                          disabled={Boolean(check.block)} />
              </Step>

              <div className="fixed inset-x-0 bottom-0 z-20 border-t border-white/10 bg-background/85 px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] backdrop-blur-xl lg:static lg:border-0 lg:bg-transparent lg:p-0 lg:backdrop-blur-none">
                <div className="mx-auto flex max-w-6xl flex-col gap-2">
                  {(check.block || check.warn) && (
                    <p className={cn("text-center text-xs lg:text-left lg:text-sm", check.block ? "text-destructive" : "text-warning")} role="status">
                      {check.block ?? check.warn}
                    </p>
                  )}
                  <Button size="lg" className="w-full text-base" disabled={Boolean(check.block) || make.isPending} onClick={ask}>
                    {make.isPending ? <Loader2 className="animate-spin" /> : <Clapperboard />}
                    {check.block ? "Make video" : `Make a ${length(span)} video · ${clockText(start)}`}
                  </Button>
                </div>
              </div>
            </div>

            <aside className="flex min-w-0 flex-col gap-6 lg:sticky lg:top-20">
              {shownJobs.length > 0 && (
                <div id="jobs" className="flex scroll-mt-20 flex-col gap-3">
                  {shownJobs.map((job) => (
                    <JobCard key={job.id} job={job} cameraName={nameOf(job.camera)} onRetry={retry} onPlay={playClip}
                             onDismiss={(j) => setHidden((h) => new Set(h).add(j.id))} />
                  ))}
                </div>
              )}
              <VideoList clips={clips.data ?? []} loading={clips.isPending} error={clips.error} retry={() => void clips.refetch()}
                         keepDays={data.keep_days} onPlay={setPlaying} />
              <p className="text-center text-[0.7rem] text-muted-foreground/70">
                camclips {data.version} · {data.encoder ?? "…"}
              </p>
            </aside>
          </div>
        )}
      </main>
      <Player clip={playing} onClose={() => setPlaying(null)} />
    </div>
  );
}
