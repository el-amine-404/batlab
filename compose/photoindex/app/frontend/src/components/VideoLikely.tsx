import "@/styles/videolikely.css";
import { Check, Clapperboard, UserX, X } from "lucide-react";
import { useEffect, useState } from "react";

import { PhotoView } from "@/components/LazyPhotoView";
import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt } from "@/lib/hooks";

export type Likely = { key: string; name: string; frames: number; best: number };
type Video = { file_id: number; name: string; frames: number; best: number };
type Answer = { files: number; change: number | null };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const frames = (n: number) => (n === 1 ? "1 frame" : `${fmt(n)} frames`);

/** In the viewer, for a video: who is likely in it (their face in two frames or more, matched with the faces
 * named in the photos), each answered with Yes (in it, in the History) or No (not suggested for it again). */
export function VideoLikelyChips({ fileId, likely, onDone }: { fileId: number; likely: Likely[]; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  if (!likely.length) return null;
  const answer = async (key: string, yes: boolean) => {
    setBusy(true); setProblem(null);
    try { await post<Answer>("/videos/likely", { files: [fileId], person: key, yes }); onDone(); } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  return (
    <div className="video-likely" role="group" aria-label="Likely in this video">
      <span className="sub">Likely in it, from their faces named elsewhere:</span>
      {likely.map((x) => (
        <span key={x.key} className="video-likely-one" title={`Their face in ${frames(x.frames)} of this video (${Math.round(x.best * 100)}% alike at best)`}>
          <a href={`#/people/${x.key}`}>{x.name || "someone not named"}</a><span className="sub">{frames(x.frames)}</span>
          <button type="button" className="btn small" disabled={busy} onClick={() => void answer(x.key, true)} aria-label={`Yes, ${x.name} is in it`}><Check size={14} aria-hidden />In it</button>
          <button type="button" className="btn small" disabled={busy} onClick={() => void answer(x.key, false)} aria-label={`No, ${x.name} is not in it`}><X size={14} aria-hidden />Not</button>
        </span>
      ))}
      {problem && <Problem text={problem} />}
    </div>
  );
}

/** On a person's page: the videos they are likely in, ticked; the ticked ones answered at once (Yes: in them, one
 * change in the History; No: not suggested again). Each opens in the viewer to check. */
export function LikelyVideos({ id, name, onDone }: { id: string; name: string; onDone: (text: string, change: number | null) => void }) {
  const [data, setData] = useState<{ total: number; videos: Video[] } | null>(null);
  const [off, setOff] = useState<Set<number>>(new Set());
  const [shown, setShown] = useState(24);
  // The viewer goes through the list as it was when opened: a video named or answered in it stays in view.
  const [open, setOpen] = useState<{ id: number; list: { file_id: number }[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const load = () => request<{ total: number; videos: Video[] }>(`/people/${id}/likely-videos`).then(setData, () => setData(null));
  // Unticked stays unticked when the list is read again (a video answered in the viewer): ticks go only with the page.
  useEffect(() => { setOff(new Set()); void load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  // In the same place either way: the viewer isn't made again (and keeps its note) when the last video leaves the list.
  const viewer = open ? <PhotoView fileId={open.id} list={open.list} onClose={() => setOpen(null)} onChanged={() => void load()} /> : null;
  if (!data || !data.total) return <>{null}{viewer}</>;
  const first = name.split(" ")[0];
  const ticked = data.videos.filter((v) => !off.has(v.file_id)).map((v) => v.file_id);
  const flip = (f: number) => setOff((was) => { const n = new Set(was); if (n.has(f)) n.delete(f); else n.add(f); return n; });
  const answer = async (yes: boolean) => {
    setBusy(true); setProblem(null);
    try {
      const r = await post<Answer>("/videos/likely", { files: ticked, person: id, yes });
      onDone(yes ? `${name} is in ${r.files === 1 ? "1 more video" : `${fmt(r.files)} more videos`}.` : `${name} is no longer suggested for ${r.files === 1 ? "1 video" : `${fmt(r.files)} videos`}.`, r.change);
      await load();
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  return (<>
    <section className="about" aria-labelledby="likely-h">
      <div className="about-head">
        <b id="likely-h"><Clapperboard size={16} aria-hidden /> Likely in {data.total === 1 ? "1 video" : `${fmt(data.total)} videos`}</b>
      </div>
      <p className="note">{first}&apos;s face, as named in the photos, is found in two frames or more of each. Open one to check; untick the ones {first} isn&apos;t in.</p>
      <ul className="likely-grid">
        {data.videos.slice(0, shown).map((v) => (
          <li key={v.file_id} className={off.has(v.file_id) ? "off" : undefined}>
            <button type="button" className="likely-open" onClick={() => setOpen({ id: v.file_id, list: data.videos.map((x) => ({ file_id: x.file_id })) })} aria-label={`Open ${v.name}`} title={`${v.name} · ${frames(v.frames)}`}>
              <img src={`/api/v1/files/${v.file_id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={112} height={112} />
              <span className="likely-frames">{frames(v.frames)}</span>
            </button>
            <input type="checkbox" checked={!off.has(v.file_id)} onChange={() => flip(v.file_id)} aria-label={`${first} is in ${v.name}`} />
          </li>
        ))}
      </ul>
      {data.videos.length > shown && <button type="button" className="btn small ghost" onClick={() => setShown(shown + 48)}>Show {fmt(Math.min(48, data.videos.length - shown))} more</button>}
      <div className="found-do">
        <button type="button" className="btn small primary" disabled={busy || !ticked.length} onClick={() => void answer(true)}>
          <Check size={14} aria-hidden />{first} is in {ticked.length === 1 ? "this one" : `these ${fmt(ticked.length)}`}</button>
        <button type="button" className="btn small" disabled={busy || !ticked.length} onClick={() => void answer(false)}>
          <UserX size={14} aria-hidden />Not in {ticked.length === 1 ? "this one" : `these ${fmt(ticked.length)}`}</button>
        {data.total > data.videos.length && <span className="sub">The first {fmt(data.videos.length)} of {fmt(data.total)}; the rest come next.</span>}
      </div>
      {problem && <Problem text={problem} />}
    </section>
    {viewer}</>
  );
}
