import "@/styles/videofaces.css";
import { Check, ImageOff, ScanFace, UserMinus } from "lucide-react";
import { useEffect, useRef, useState, type ComponentType } from "react";

import { faceSrc } from "@/components/TreeBits";
import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt } from "@/lib/hooks";

export type Guess = { key: string; name: string; score: number; from_video?: boolean };
type Learnt = { photos: number; videos: number };
/** One person in a video: the faces alike enough in different frames (or named to one person). */
type Row = { faces: number[]; cover: number; at: number[]; key: string; name: string; stranger: boolean; like: Guess[] };
export type Who = { key?: string; gramps?: string; name: string };
type Done = { key: string; change: number | null; what: string };
export type PickerProps = { like: Guess[]; who: Who | null; setWho: (w: Who | null) => void };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const faces = (n: number) => (n === 1 ? "1 face" : `${fmt(n)} faces`);
const seen = (at: number[]) => (at.length === 1 ? `at ${clock(at[0])}` : `in ${fmt(at.length)} frames, from ${clock(at[0])}`);
const MATES = 12;

/** In the viewer, for a video: the faces found in its frames, one per person, each cut from its frame; a tap says
 * who it is (all its faces at once), with the people named in the photos it is most like, and how alike. */
export function VideoFaces({ fileId, Picker, keyOf, onSaved }: {
  fileId: number; Picker: ComponentType<PickerProps>; keyOf: (who: Who) => Promise<string | undefined>; onSaved: (text: string) => void;
}) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [learnt, setLearnt] = useState<Learnt | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [shown, setShown] = useState(12);
  const load = () => request<{ people: Row[]; learnt?: Learnt }>(`/videos/${fileId}/faces`)
    .then((d) => { setRows(d.people); setLearnt(d.learnt ?? null); }, () => setRows([]));
  useEffect(() => { setRows(null); setOpen(null); void load(); }, [fileId]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!rows?.length) return null;
  const row = open !== null ? rows.find((r) => r.cover === open) : undefined;
  const unnamed = rows.filter((r) => !r.key && !r.stranger).length;
  return (
    <div className="video-faces" role="region" aria-label="Faces in this video">
      <p className="video-faces-head"><ScanFace size={15} aria-hidden /> <b>Faces in it</b>
        <span className="sub">{rows.length === 1 ? "1 person" : `${fmt(rows.length)} people`} seen in its frames{unnamed ? `, ${fmt(unnamed)} not named: tap one to say who it is` : ""}</span></p>
      <ul className="video-faces-list">
        {rows.slice(0, shown).map((r) => (
          <li key={r.cover}>
            <button type="button" className={`video-face${open === r.cover ? " on" : ""}`} aria-expanded={open === r.cover}
              onClick={() => setOpen(open === r.cover ? null : r.cover)} title={`${faces(r.faces.length)}, ${seen(r.at)}`}>
              <img src={faceSrc(r.cover)} alt="" width={72} height={72} loading="lazy" />
              <b>{r.name || (r.stranger ? "Not family" : "Not named")}</b>
              <span className="sub">{r.at.length === 1 ? clock(r.at[0]) : `${fmt(r.at.length)} frames`}</span>
              {!r.key && !r.stranger && r.like[0] && <span className="sub video-face-guess">maybe {r.like[0].name} {Math.round(r.like[0].score * 100)}%</span>}
            </button>
          </li>
        ))}
      </ul>
      {rows.length > shown && <button type="button" className="btn small ghost" onClick={() => setShown(shown + 24)}>{fmt(rows.length - shown)} more seen in it</button>}
      {row && <RowPanel key={row.cover} fileId={fileId} row={row} learnt={learnt} Picker={Picker} keyOf={keyOf} onCancel={() => setOpen(null)}
        onSaved={(text) => { setOpen(null); void load(); onSaved(text); }} />}
    </div>
  );
}

function RowPanel({ fileId, row, learnt, Picker, keyOf, onCancel, onSaved }: {
  fileId: number; row: Row; learnt: Learnt | null; Picker: ComponentType<PickerProps>; keyOf: (who: Who) => Promise<string | undefined>;
  onCancel: () => void; onSaved: (text: string) => void;
}) {
  const [who, setWho] = useState<Who | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const here = useRef<HTMLDivElement>(null);
  useEffect(() => { here.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, []);
  const n = row.faces.length;
  const act = async (body: () => Promise<Record<string, unknown>>) => {
    setBusy(true); setProblem(null);
    try {
      const out = await post<Done>(`/videos/${fileId}/faces`, { faces: row.faces, ...(await body()) });
      onSaved(`${out.what || "Done"}. History can undo it.`);
    } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  const save = () => act(async () => {
    if (!who) throw new Error();
    const key = await keyOf(who);
    return key ? { person: key } : { name: who.name };
  });
  return (
    <div ref={here} className="add-face video-face-panel" role="region" aria-label="This person in the video">
      <div className="video-face-mates" aria-label={`Their ${faces(n)} in the video`}>
        {row.faces.slice(0, MATES).map((f) => <img key={f} src={faceSrc(f)} alt="" width={64} height={64} loading="lazy" />)}
        {n > MATES && <span className="sub">+{fmt(n - MATES)} more</span>}
      </div>
      <p className="sub">{row.name ? `${row.name}: ${faces(n)}, ${seen(row.at)}. Someone else? Say who.`
        : `${faces(n)} alike, ${seen(row.at)}. Check the faces are one person, then say who it is: all ${n === 1 ? "of it" : n === 2 ? "both" : `${n}`} are named.`}
        {!row.key && row.like.length > 0 && ` Below, the people named in your photos${learnt?.videos ? " and videos" : ""} it is most like, and how alike: a guess, check by eye.`}
        {!row.key && row.like.some((l) => l.from_video) && " “Like a video”: most like their face named in another video."}</p>
      {learnt && <p className="sub video-face-learnt">Guessed from {fmt(learnt.photos)} faces named in photos
        {learnt.videos ? ` and ${fmt(learnt.videos)} in videos` : ""}. Each video named here helps with the others.</p>}
      <Picker like={row.like} who={who} setWho={setWho} />
      {problem && <Problem text={problem} />}
      <div className="add-face-do">
        <button type="button" className="btn primary small" onClick={() => void save()} disabled={!who || busy}>
          <Check size={14} aria-hidden />{busy ? "Saving…" : who ? `It is ${who.name}${n > 1 ? ` (${faces(n)})` : ""}` : "Pick who it is"}</button>
        {!row.stranger && <button type="button" className="btn small" disabled={busy} onClick={() => void act(async () => ({ not_family: true }))}
          title="Someone not of the family, in the background: kept as faces, not among the faces to name"><UserMinus size={14} aria-hidden />Not family</button>}
        <button type="button" className="btn small" disabled={busy} onClick={() => void act(async () => ({ not_a_face: true }))}
          title="Not a face, or no one who was there: a poster, someone on TV, an animal"><ImageOff size={14} aria-hidden />Not a person here</button>
        <button type="button" className="btn small ghost" disabled={busy} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}
