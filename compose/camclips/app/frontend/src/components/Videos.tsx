import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, Circle, Clock, Download, Film, Link2, Loader2, Play, RotateCw, Trash2, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api, type Clip, errorText, type Job, urls } from "@/lib/api";
import { toClipboard } from "@/lib/clipboard";
import { keys } from "@/lib/queries";
import { length } from "@/lib/time";
import { cn, formatBytes, timeAgo, timeLeft } from "@/lib/utils";

const STEP_NAMES: Record<string, string> = {
  finding: "Finding the recording",
  downloading: "Downloading from the DVR",
  preparing: "Preparing it",
  encoding: "Making it play on any phone",
  finishing: "Finishing",
};

function Bar({ value }: { value: number | null }) {
  return (
    <div className={cn("mt-2 h-1.5 overflow-hidden rounded-full bg-white/10", value === null && "indeterminate")}>
      {value !== null && <div className="h-full rounded-full bg-gradient-to-r from-sky-400 to-teal-300 transition-[width] duration-500"
                              style={{ width: `${Math.round(value * 100)}%` }} />}
    </div>
  );
}

export function JobCard({ job, cameraName, onRetry, onDismiss, onPlay }: {
  job: Job;
  cameraName: string;
  onRetry: (job: Job) => void;
  onDismiss: (job: Job) => void;
  onPlay: (clipId: string) => void;
}) {
  const client = useQueryClient();
  const cancel = useMutation({
    mutationFn: () => api.cancel(job.id),
    onSuccess: () => void client.invalidateQueries({ queryKey: keys.jobs }),
    onError: (error) => toast.error(errorText(error, "Couldn't stop it.")),
  });
  const current = job.steps.indexOf(job.step);
  const active = job.state === "queued" || job.state === "running";
  const title = `${cameraName}, ${job.start.slice(11)} → ${job.end.slice(11)}`;

  return (
    <section aria-live="polite"
             className={cn("rounded-2xl border p-4 shadow-xl shadow-black/30 backdrop-blur",
                           job.state === "failed" ? "border-destructive/40 bg-destructive/5" : job.state === "done" ? "border-teal-400/40 bg-teal-400/5" : "border-sky-400/30 bg-card")}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
            {job.state === "done" ? "Your video is ready" : job.state === "failed" ? "The video couldn't be made" : job.state === "cancelled" ? "Stopped" : "Making your video"}
          </p>
          <p className="truncate font-semibold tabular-nums">{title} <span className="font-normal text-muted-foreground">· {job.start.slice(0, 10)}</span></p>
        </div>
        {active ? (
          <Button variant="ghost" size="sm" onClick={() => cancel.mutate()} disabled={cancel.isPending}><X /> Stop</Button>
        ) : (
          <Button variant="ghost" size="icon-sm" aria-label="Hide" onClick={() => onDismiss(job)}><X /></Button>
        )}
      </div>

      {job.state === "queued" && (
        <p className="mt-3 flex items-center gap-2 text-sm text-muted-foreground"><Clock className="size-4" />
          Waiting for {job.ahead === 1 ? "the video before it" : `${job.ahead} videos before it`}.</p>
      )}

      {job.state === "running" && (
        <ol className="mt-3 flex flex-col gap-2.5">
          {job.steps.map((step, n) => {
            const done = n < current;
            const now = n === current;
            return (
              <li key={step} className={cn("text-sm", !done && !now && "text-muted-foreground/60")}>
                <div className="flex items-center gap-2.5">
                  {done ? <Check className="size-4 text-teal-300" /> : now ? <Loader2 className="size-4 animate-spin text-sky-300" /> : <Circle className="size-4" />}
                  <span className={cn(now && "font-medium")}>{STEP_NAMES[step] ?? step}</span>
                  {now && job.progress !== null && <span className="ml-auto text-xs tabular-nums text-muted-foreground">{Math.round(job.progress * 100)}%</span>}
                </div>
                {now && (
                  <div className="pl-6.5">
                    <Bar value={job.progress} />
                    {step === "downloading" && job.bytes_total > 0 && (
                      <p className="mt-1 text-xs text-muted-foreground tabular-nums">{formatBytes(job.bytes_done)} of {formatBytes(job.bytes_total)}</p>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}

      {job.state === "failed" && (
        <div className="mt-3 flex flex-col gap-3">
          <p className="flex gap-2 text-sm" role="alert"><AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" /> {job.error ?? job.detail}</p>
          <div><Button variant="secondary" size="sm" onClick={() => onRetry(job)}><RotateCw /> Try again</Button></div>
        </div>
      )}

      {job.state === "done" && job.clip_id && (
        <div className="mt-3 flex flex-col gap-3">
          {job.detail !== "Ready." && <p className="text-sm text-warning">{job.detail}</p>}
          <div className="grid grid-cols-2 gap-2">
            <Button size="lg" asChild>
              <a href={urls.download(job.clip_id)} download><Download /> Download</a>
            </Button>
            <Button size="lg" variant="secondary" onClick={() => onPlay(job.clip_id!)}><Play /> Watch</Button>
          </div>
        </div>
      )}
    </section>
  );
}

export function Player({ clip, onClose }: { clip: Clip | null; onClose: () => void }) {
  return (
    <Dialog open={clip !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-4xl">
        {clip && (
          <>
            <DialogHeader>
              <DialogTitle className="truncate">{clip.file_name}</DialogTitle>
              <DialogDescription>{clip.camera_name} · {length(clip.duration)} · {formatBytes(clip.size)}</DialogDescription>
            </DialogHeader>
            <DialogBody className="p-2">
              <video src={urls.play(clip.id)} poster={urls.picture(clip.id)} controls autoPlay playsInline preload="metadata"
                     className="aspect-video w-full rounded-md bg-black" />
            </DialogBody>
            <DialogFooter>
              <Button asChild><a href={urls.download(clip.id)} download><Download /> Download</a></Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function ClipRow({ clip, onPlay }: { clip: Clip; onPlay: (clip: Clip) => void }) {
  const client = useQueryClient();
  const [asking, setAsking] = useState(false);
  const [broken, setBroken] = useState(false);
  const remove = useMutation({
    mutationFn: () => api.remove(clip.id),
    onSuccess: () => {
      setAsking(false);
      toast.success("Video removed.");
      void client.invalidateQueries({ queryKey: keys.clips });
    },
    onError: (error) => toast.error(errorText(error, "Couldn't remove it.")),
  });
  const copy = async () => {
    try {
      await toClipboard(new URL(urls.download(clip.id), window.location.href).toString());
      toast.success("Link copied. It opens for someone signed in to camclips.");
    } catch {
      toast.error("Couldn't copy the link here.");
    }
  };

  return (
    <li className="overflow-hidden rounded-xl border border-border bg-card">
      <div className="flex gap-3 p-2.5">
        <button type="button" onClick={() => onPlay(clip)} aria-label={`Watch ${clip.file_name}`}
                className="group relative aspect-video w-32 shrink-0 overflow-hidden rounded-lg bg-black/50 sm:w-36">
          {!broken && <img src={urls.picture(clip.id)} alt="" loading="lazy" className="size-full object-cover" onError={() => setBroken(true)} />}
          <span className="absolute inset-0 flex items-center justify-center bg-black/20 transition group-hover:bg-black/40">
            <span className="flex size-9 items-center justify-center rounded-full bg-white/90 text-black"><Play className="ml-0.5 size-4 fill-current" /></span>
          </span>
          <span className="absolute right-1 bottom-1 rounded bg-black/70 px-1 text-[0.65rem] tabular-nums">{length(clip.duration)}</span>
        </button>
        <div className="flex min-w-0 flex-1 flex-col justify-between gap-1">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold tabular-nums">{clip.file_name.replace(/\.mp4$/, "")}</p>
            <p className="truncate text-xs text-muted-foreground">{clip.camera_name} · {formatBytes(clip.size)} · {clip.height}p</p>
            <p className="truncate text-xs text-muted-foreground">Made {timeAgo(clip.created_at)} · removed in {timeLeft(clip.expires_at)}</p>
          </div>
          <div className="flex items-center gap-1">
            <Button size="sm" asChild><a href={urls.download(clip.id)} download><Download /> Download</a></Button>
            <Button size="icon-sm" variant="ghost" aria-label="Copy the link" title="Copy the link" onClick={copy}><Link2 /></Button>
            <Button size="icon-sm" variant="ghost" aria-label="Remove" title="Remove" onClick={() => setAsking(true)}><Trash2 /></Button>
          </div>
        </div>
      </div>
      <Dialog open={asking} onOpenChange={setAsking}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>Remove this video?</DialogTitle>
            <DialogDescription>{clip.file_name} goes for good. The recording stays on the DVR: you can make it again.</DialogDescription>
          </DialogHeader>
          <DialogFooter className="justify-end">
            <Button variant="secondary" onClick={() => setAsking(false)}>Keep it</Button>
            <Button className="from-red-500 to-rose-500 shadow-red-950/40 hover:from-red-400 hover:to-rose-400" disabled={remove.isPending}
                    onClick={() => remove.mutate()}>
              {remove.isPending ? <Loader2 className="animate-spin" /> : <Trash2 />} Remove
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </li>
  );
}

export function VideoList({ clips, loading, error, retry, keepDays, onPlay }: {
  clips: Clip[];
  loading: boolean;
  error: unknown;
  retry: () => void;
  keepDays: number;
  onPlay: (clip: Clip) => void;
}) {
  return (
    <section className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between">
        <h2 className="text-lg font-semibold tracking-tight">Your videos</h2>
        <span className="text-xs text-muted-foreground">kept {keepDays} days</span>
      </div>
      {loading && [0, 1].map((n) => <div key={n} className="skeleton h-24 rounded-xl" />)}
      {!loading && error !== null && (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/5 p-3 text-sm" role="alert">
          <span>{errorText(error, "Couldn't load the videos.")}</span>
          <Button size="sm" variant="secondary" onClick={retry}><RotateCw /> Retry</Button>
        </div>
      )}
      {!loading && error === null && clips.length === 0 && (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border px-6 py-10 text-center">
          <Film className="size-6 text-muted-foreground" />
          <p className="text-sm font-medium">No videos yet</p>
          <p className="max-w-xs text-xs text-muted-foreground">Pick a camera, a day and a time, then make a video: it shows up here, ready to download.</p>
        </div>
      )}
      {clips.length > 0 && <ul className="flex flex-col gap-2.5">{clips.map((c) => <ClipRow key={c.id} clip={c} onPlay={onPlay} />)}</ul>}
    </section>
  );
}
