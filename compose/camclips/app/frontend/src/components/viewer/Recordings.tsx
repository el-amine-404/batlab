/** The videos saved: being made, watched, downloaded, shared, deleted. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Download, Link, Play, RotateCw, Trash2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { api, type Clip, errorText, type Job, urls } from "@/lib/api";
import { toClipboard } from "@/lib/clipboard";
import { SAVED_AS } from "@/lib/formats";
import { keys } from "@/lib/queries";
import { wallMs } from "@/lib/time";

import { dayText, Icon, lengthText, Modal, sizeText, timeText } from "./parts";

export const running = (job: Job) => job.state === "queued" || job.state === "running";

export function useJobs() {
  return useQuery({
    queryKey: keys.jobs, queryFn: api.jobs,
    refetchInterval: (query) => (query.state.data?.some(running) ? 1000 : 15_000),
  });
}

/** H.265: Safari and most phones play it, Firefox and some computers don't. */
const PLAYS_ORIGINAL = document.createElement("video").canPlayType('video/mp4; codecs="hvc1.1.6.L153.B0"') !== "";

const when = (wall: string) => `${dayText(wallMs(wall))}, ${timeText(wallMs(wall))}`;

function Delete({ onDelete }: { onDelete: () => void }) {
  const [sure, setSure] = useState(false);
  useEffect(() => {
    if (!sure) return;
    const timer = window.setTimeout(() => setSure(false), 3000);
    return () => window.clearTimeout(timer);
  }, [sure]);
  return sure ? <button type="button" className="sure" onClick={onDelete}>Delete?</button>
              : <button type="button" className="ic" aria-label="Delete" data-tip="Delete now" onClick={() => setSure(true)}><Icon of={Trash2} /></button>;
}

function stepText(job: Job): string {
  if (job.state === "queued") return job.ahead === 1 ? "Waiting for the video before it" : `Waiting for ${job.ahead} videos before it`;
  const share = job.progress === null ? "" : `, ${Math.round(job.progress * 100)}%`;
  const names: Record<string, string> = {
    finding: "Looking for it on the DVR", downloading: "Copying from the DVR", preparing: "Preparing it",
    encoding: job.quality === "original" ? "Cutting it" : "Converting it", finishing: "Finishing",
  };
  return `${names[job.step] ?? "Starting"}${share}`;
}

function Progress({ job }: { job: Job }) {
  return (
    <>
      <p role="status">{stepText(job)}</p>
      <div className={`pg${job.state === "running" && job.progress === null ? " indeterminate" : ""}`}><i style={{ width: `${(job.progress ?? 0) * 100}%` }} /></div>
    </>
  );
}

function JobRow({ job, onHide }: { job: Job; onHide: () => void }) {
  const client = useQueryClient();
  const cancel = useMutation({ mutationFn: () => api.cancel(job.id), onSettled: () => void client.invalidateQueries({ queryKey: keys.jobs }) });
  return (
    <div className="rr">
      <div className="ph" />
      <div>
        <b>{job.camera_name}, {when(job.start)}</b>
        <p>{lengthText(job.length * 1000)}, {SAVED_AS[job.quality]}</p>
        {running(job) ? <Progress job={job} /> : <p className="bad" role="alert">{job.error}</p>}
      </div>
      <div className="x">
        {running(job) ? <button type="button" className="ic" aria-label="Stop" data-tip="Stop making it" disabled={cancel.isPending} onClick={() => cancel.mutate()}><Icon of={X} /></button>
                      : <button type="button" className="ic" aria-label="Hide" data-tip="Hide" onClick={onHide}><Icon of={X} /></button>}
      </div>
    </div>
  );
}

function ClipRow({ clip, converting, onWatch, onGone }: { clip: Clip; converting: Job | undefined; onWatch: () => void; onGone: () => void }) {
  const client = useQueryClient();
  const [copied, setCopied] = useState(false);
  const refresh = () => void client.invalidateQueries({ queryKey: keys.clips });
  const remove = useMutation({
    mutationFn: () => api.remove(clip.id),
    onSuccess: onGone,
    onError: (error) => toast.error(errorText(error, "Couldn't delete it.")),
    onSettled: refresh,
  });
  const share = useMutation({
    mutationFn: async () => {
      const link = new URL((await api.share(clip.id)).path, window.location.origin).toString();
      return toClipboard(link).then(() => null, () => link);
    },
    onSuccess: (refused) => {
      refresh();
      // Some browsers only copy in the very moment of the click.
      if (refused) return void window.prompt("Copy this link:", refused);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
      toast.success("Link copied. It opens without an account.");
    },
    onError: (error) => toast.error(errorText(error, "Couldn't copy the link.")),
  });
  const left = Math.max(1, Math.ceil((clip.expires_at - Date.now() / 1000) / 86400));
  return (
    <div className="rr">
      <img src={urls.picture(clip.id)} alt="" loading="lazy" />
      <div>
        <b>{clip.camera_name}, {when(clip.start)}</b>
        <p>{lengthText(clip.duration * 1000)}, {SAVED_AS[clip.quality]}, {sizeText(clip.size / 1e6)}{clip.shared && ", shared"}</p>
        <p>Deleted in {left === 1 ? "1 day" : `${left} days`}. {clip.downloads === 0 ? "Not downloaded yet" : `Downloaded ${clip.downloads === 1 ? "once" : `${clip.downloads} times`}`}.</p>
        {converting && <Progress job={converting} />}
      </div>
      <div className="x">
        <button type="button" className="ic" aria-label="Watch" data-tip="Watch here" onClick={onWatch}><Icon of={Play} /></button>
        <a className="ic" aria-label="Download" data-tip="Download" href={urls.download(clip.id)} download onClick={() => window.setTimeout(refresh, 1500)}><Icon of={Download} /></a>
        <button type="button" className="ic" aria-label="Copy link" data-tip="Copy a link to share" disabled={share.isPending} onClick={() => share.mutate()}><Icon of={copied ? Check : Link} /></button>
        <Delete onDelete={() => remove.mutate()} />
      </div>
    </div>
  );
}

function Watch({ clip, job, onConvert }: { clip: Clip; job: Job | undefined; onConvert: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [refused, setRefused] = useState(false);
  const original = clip.codec === "h264" || (PLAYS_ORIGINAL && !refused);
  const asked = useRef(false);
  const ready = original || clip.watchable;
  useEffect(() => {
    box.current?.scrollIntoView({ block: "nearest" });
  }, []);
  useEffect(() => {
    if (ready || asked.current) return;
    asked.current = true;
    onConvert();
  }, [ready, onConvert]);
  return (
    <div ref={box} className="recv">
      {ready ? (
        <video key={String(original)} controls autoPlay playsInline src={urls.video(clip.id, !original)} poster={urls.picture(clip.id)}
               onError={() => original && clip.codec !== "h264" && setRefused(true)} />
      ) : (
        <div className="wait">
          <p>This browser can't play the original (H.265). A copy it can play is being made. Download still gives the original.</p>
          {job && <Progress job={job} />}
        </div>
      )}
    </div>
  );
}

export function Recordings({ keepDays, onClose }: { keepDays: number; onClose: () => void }) {
  const client = useQueryClient();
  const clips = useQuery({ queryKey: keys.clips, queryFn: api.clips });
  const jobs = useJobs();
  const [watching, setWatching] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const convert = useMutation({
    mutationFn: (id: string) => api.convert(id),
    onError: (error) => toast.error(errorText(error, "Couldn't convert it.")),
    onSettled: () => void client.invalidateQueries({ queryKey: keys.jobs }),
  });
  const all = jobs.data ?? [];
  const shown = all.filter((j) => !j.for_watching && !hidden.has(j.id) && (running(j) || j.state === "failed"));
  const clip = clips.data?.find((c) => c.id === watching);
  const converting = (id: string) => all.find((j) => j.for_watching === id && running(j));
  return (
    <Modal title="Recordings" className="rec" onClose={onClose}>
      <p className="sub">Kept {keepDays} days, then deleted. A shared link opens without an account, on your Wi-Fi or through Tailscale.</p>
      {clip && <Watch key={clip.id} clip={clip} job={converting(clip.id)} onConvert={() => convert.mutate(clip.id)} />}
      {shown.map((job) => <JobRow key={job.id} job={job} onHide={() => setHidden((h) => new Set(h).add(job.id))} />)}
      {clips.data?.map((c) => (
        <ClipRow key={c.id} clip={c} converting={c.id === watching ? undefined : converting(c.id)} onWatch={() => setWatching(c.id)}
                 onGone={() => watching === c.id && setWatching(null)} />
      ))}
      {clips.isPending && <p className="sub" role="status">Loading</p>}
      {clips.error && !clips.data && (
        <p className="bad" role="alert">{errorText(clips.error, "Couldn't load the recordings.")} <button type="button" onClick={() => void clips.refetch()}><Icon of={RotateCw} />Try again</button></p>
      )}
      {clips.data?.length === 0 && shown.length === 0 && <p className="sub">Nothing saved yet. Use Save video under the picture.</p>}
    </Modal>
  );
}
