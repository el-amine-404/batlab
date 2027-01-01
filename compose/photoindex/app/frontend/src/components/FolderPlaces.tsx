/** Fill the gaps, Folders: the folders where no photo has a place, each with what is known of where it was
 * (folderplaces.py), the likely ones first. One press sets the whole folder (one change in the History, Undo in
 * the toast); another of your places can be picked instead, or the folder skipped. Your homes' years make the
 * guesses for the photos taken at home, which carry no GPS: they are asked for at the top. */
import "@/styles/folderplaces.css";
import { Check, ChevronDown, FolderOpen, Home, Images, Map as MapIcon, MapPin, Play, SkipForward, Undo2 } from "lucide-react";
import { Suspense, lazy, useEffect, useState } from "react";

import { FolderWork } from "@/components/FolderWork";
import { PhotoView } from "@/components/LazyPhotoView";
import { PlacePick, type Mine } from "@/components/PlacePick";
import { Toast, type Toasted } from "@/components/Toast";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, useData, type Palette } from "@/lib/hooks";

const PinMap = lazy(() => import("@/components/PinMap"));

type Level = "likely" | "check" | "none" | "skipped";
type Suggestion = { how: "saved" | "others" | "town" | "home" | "day"; level: "likely" | "check"; label: string; lat: number; lon: number;
  error_m: number; saved: number | null; why: string; near_saved?: string | null };
type Card = { folder: string; files: number; photos: number; videos: number; first: string | null; last: string | null; sample: number[];
  level: Level; skipped: boolean; suggestions: Suggestion[] };
type HomeRow = { id: number; name: string; details: Record<string, unknown> };
type Answer = { counts: Record<Level, { folders: number; files: number }>; homes: HomeRow[]; total: number; offset: number; folders: Card[] };

const LEVELS: { key: Level; title: string; about: string }[] = [
  { key: "likely", title: "Very likely", about: "A place of yours in the folder's name, the folders beside it taken within 1 km, or the town it is named after. Tried on the folders whose place is known: right 9 times in 10." },
  { key: "check", title: "Look first", about: "Guesses: the folders beside it spread over a town, your home in those years, or photos taken the same day elsewhere. Open a few photos before setting." },
  { key: "none", title: "No clue yet", about: "Nothing says where: pick one of your places, or leave them. Your homes' years (above) give many of them a guess." },
  { key: "skipped", title: "Skipped", about: "Folders you skipped: shown here, last." },
];
const HOW: Record<Suggestion["how"], string> = { saved: "Your place", others: "The folders beside it", town: "Its town", home: "Your home then", day: "The same day" };
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const day = (d: string) => { const [y, m, dd] = d.split("-").map(Number); return `${dd} ${MONTHS[m - 1]} ${y}`; };
const when = (c: Card) => (!c.first ? "no date" : c.first === c.last ? day(c.first) : c.first.slice(0, 4) === c.last?.slice(0, 4) ? `${day(c.first)} to ${day(c.last!)}` : `${c.first.slice(0, 4)} to ${c.last!.slice(0, 4)}`);
const sure = (m: number) => (m < 1000 ? `within ${fmt(Math.round(m))} m` : `about ${fmt(Math.round(m / 1000))} km`);

export function FolderPlaces({ dark, p }: { dark: boolean; p: Palette }) {
  const [level, setLevel] = useState<Level>("likely");
  const [rows, setRows] = useState<Card[]>([]);
  const [head, setHead] = useState<Answer | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState<Toasted | null>(null);
  const [done, setDone] = useState<Record<string, string>>({});
  const mine = useData<Mine[]>("/saved-places?q=", 300_000);
  const load = (lv: Level, offset: number) => {
    setLoading(true);
    request<Answer>(`/places/folders?level=${lv}&offset=${offset}&limit=20`).then((r) => {
      setHead(r); setRows((old) => (offset ? [...old, ...r.folders] : r.folders)); setProblem(null);
    }, (e) => setProblem(said(e))).finally(() => setLoading(false));
  };
  useEffect(() => { setRows([]); setDone({}); load(level, 0); }, [level]); // eslint-disable-line react-hooks/exhaustive-deps
  const again = () => { setDone({}); load(level, 0); mine.reload(); };

  const counts = head?.counts;
  return (
    <>
      {head && head.homes.length > 0 && <HomeYears homes={head.homes} onSaved={(t) => { setToast({ text: t }); again(); }} />}
      <section className="card folder-places">
        <div className="fp-levels" role="tablist" aria-label="How sure">
          {LEVELS.filter((l) => l.key !== "skipped" || (counts?.skipped.folders ?? 0) > 0).map((l) => (
            <button key={l.key} type="button" role="tab" aria-selected={level === l.key} className={`fchip fp-level${level === l.key ? " on" : ""}`} onClick={() => setLevel(l.key)}>
              <i className={`fp-dot fp-${l.key}`} aria-hidden />{l.title}{counts && <span className="n">{fmt(counts[l.key].folders)}</span>}</button>
          ))}
        </div>
        <p className="sub fp-about">{LEVELS.find((l) => l.key === level)!.about}
          {counts && <> {fmt(counts[level].files)} photos and videos in {fmt(counts[level].folders)} folders.</>}</p>
        {problem && <Problem text={problem} />}
        {!rows.length && loading ? <Skeleton height={420} /> : !rows.length ? <div className="empty">None left here.</div> : (
          <ul className="fp-list">
            {rows.map((c) => (
              <FolderCard key={c.folder} c={c} mine={mine.data ?? []} dark={dark} p={p} doneText={done[c.folder]}
                onSet={(t, change, partial) => { if (!partial) setDone((d) => ({ ...d, [c.folder]: t })); setToast({ text: t, change }); }}
                onSkip={() => { setRows((r) => r.filter((x) => x.folder !== c.folder)); setToast({ text: `Skipped ${c.folder.split("/").pop()}: it is under Skipped now.` }); }}
                onProblem={setProblem} />
            ))}
          </ul>
        )}
        {head && rows.length < head.total && (
          <button type="button" className="btn ghost fp-more" disabled={loading} onClick={() => load(level, rows.length)}>
            <ChevronDown size={15} aria-hidden />{loading ? "Loading…" : `Show ${fmt(Math.min(20, head.total - rows.length))} more of ${fmt(head.total)}`}</button>
        )}
      </section>
      <Toast toast={toast} above={false} onClose={() => setToast(null)} onUndone={again} />
    </>
  );
}

function FolderCard({ c, mine, dark, p, doneText, onSet, onSkip, onProblem }: {
  c: Card; mine: Mine[]; dark: boolean; p: Palette; doneText?: string;
  onSet: (text: string, change: number | null, partial?: boolean) => void; onSkip: () => void; onProblem: (t: string | null) => void;
}) {
  const [pick, setPick] = useState(0);
  const [other, setOther] = useState(false);
  const [join, setJoin] = useState<number | "">("");
  const [map, setMap] = useState(false);
  const [busy, setBusy] = useState(false);
  const [viewing, setViewing] = useState<number | null>(null);
  // Working through it: every file by event, picked, set to a place chosen on the map.
  const [work, setWork] = useState(false);
  const parts = c.folder.split("/");
  const s = c.suggestions[pick];
  const n = c.files;
  const words = `${fmt(n)} ${n === 1 ? "file" : c.videos === 0 ? "photos" : c.photos === 0 ? "videos" : "files"}`;
  const at = s ?? (mine[0] ? { lat: mine[0].lat, lon: mine[0].lon } : { lat: 0, lon: 0 });
  const set = async (body: Record<string, unknown>, label: string) => {
    setBusy(true); onProblem(null);
    try {
      const r = await post<{ change: number | null; files: number }>("/places/folders/set", { folder: c.folder, ...body });
      onSet(`Set ${fmt(r.files)} of ${parts[parts.length - 1]} to ${label}.`, r.change);
    } catch (e) { onProblem(said(e)); } finally { setBusy(false); }
  };
  const setSuggestion = () => s && void set({ lat: s.lat, lon: s.lon, error_m: s.error_m, label: s.label, saved: s.saved, how: s.how }, s.label || "that point");
  const setMine = () => {
    const m = mine.find((x) => x.id === join);
    if (m) void set({ lat: m.lat, lon: m.lon, error_m: 10, label: m.name, saved: m.id }, m.name);
  };
  const skip = async () => {
    setBusy(true);
    try { await post("/places/folders/skip", { folder: c.folder, back: c.skipped }); onSkip(); } catch (e) { onProblem(said(e)); } finally { setBusy(false); }
  };
  if (doneText) return <li className="fp-card fp-done" role="status"><Check size={16} aria-hidden /> {doneText}</li>;
  return (
    <li className="fp-card">
      <div className="fp-head">
        <a className="fp-name" href={`#/photos?folder=${encodeURIComponent(c.folder)}&deep=false`} target="_blank" rel="noopener" title="Open the folder in Photos (new tab)">
          <FolderOpen size={15} aria-hidden /><span><b>{parts[parts.length - 1]}</b>{parts.length > 1 && <span className="sub"> {parts.slice(0, -1).join(" / ")}</span>}</span></a>
        <span className="sub fp-n">{words} · {when(c)}</span>
      </div>
      {work && <FolderWork folder={c.folder} guesses={c.suggestions} dark={dark} p={p} onClose={() => setWork(false)}
        onSet={(text, change, left) => { if (left) onSet(text, change, true); else onSet(text, change); }} />}
      {!work && <>
      <ul className="fp-thumbs" aria-label="Some of its photos">
        {c.sample.map((id) => (
          <li key={id}><button type="button" onClick={() => setViewing(id)} aria-label="Open this photo">
            <img src={`/api/v1/files/${id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={88} height={88} /></button></li>
        ))}
        {c.videos > 0 && c.photos === 0 && <li className="fp-video" aria-hidden><Play size={12} /></li>}
      </ul>
      {s ? (
        <div className={`fp-guess fp-${s.level}`}>
          <p className="fp-guess-head"><MapPin size={15} aria-hidden /><b>{s.label || `${s.lat.toFixed(5)}, ${s.lon.toFixed(5)}`}</b>
            <span className="fp-how">{HOW[s.how]}</span><span className="sub">{sure(s.error_m)}</span></p>
          <p className="sub fp-why">{s.why}{s.near_saved ? ` Your place ${s.near_saved} is in it: pick it below if they were taken there.` : ""}</p>
          {c.suggestions.length > 1 && (
            <p className="fp-others" role="radiogroup" aria-label="Other guesses">
              <span className="sub">Other guesses:</span>
              {c.suggestions.map((x, i) => (
                <button key={i} type="button" role="radio" aria-checked={i === pick} className={`fchip${i === pick ? " on" : ""}`} onClick={() => setPick(i)}>
                  {x.how === "home" ? <Home size={13} aria-hidden /> : <MapPin size={13} aria-hidden />}{x.label || HOW[x.how]}</button>
              ))}
            </p>
          )}
        </div>
      ) : <p className="sub fp-why">Nothing says where these were taken.</p>}
      {map && s && (
        <Suspense fallback={<span className="pin-map pic-wait" />}>
          <PinMap pin={{ lat: s.lat, lon: s.lon, error_m: s.error_m }} dark={dark} p={p} label={`Where ${parts[parts.length - 1]} would be`} />
        </Suspense>
      )}
      {other && (
        <div className="fp-other">
          <PlacePick places={mine} lat={at.lat} lon={at.lon} value={join === "" ? null : { id: join }} onChange={(x) => setJoin(x && "id" in x ? x.id : "")} allowNew={false} />
          <button type="button" className="btn small primary" disabled={busy || join === ""} onClick={setMine}><Check size={14} aria-hidden />
            {join === "" ? "Pick one of your places" : `Set ${words} to ${mine.find((m) => m.id === join)?.name ?? "it"}`}</button>
        </div>
      )}
      <div className="fp-do">
        <button type="button" className="btn primary" onClick={() => setWork(true)}><Images size={15} aria-hidden />See all {fmt(n)} and pick</button>
        {s && <button type="button" className="btn" disabled={busy} onClick={setSuggestion} aria-busy={busy}><Check size={15} aria-hidden />{busy ? "Setting…" : `Set all ${words} to ${s.label || "the guess"}`}</button>}
        {s && <button type="button" className={`btn small${map ? " on" : ""}`} aria-pressed={map} onClick={() => setMap(!map)}><MapIcon size={14} aria-hidden />Map</button>}
        <button type="button" className={`btn small${other ? " on" : ""}`} aria-expanded={other} onClick={() => setOther(!other)}><MapPin size={14} aria-hidden />{s ? "Another place" : "Pick a place"}</button>
        <button type="button" className="btn small ghost" disabled={busy} onClick={() => void skip()}>
          {c.skipped ? <><Undo2 size={14} aria-hidden />Back with the others</> : <><SkipForward size={14} aria-hidden />Skip</>}</button>
      </div>
      </>}
      {viewing !== null && <PhotoView fileId={viewing} list={c.sample.map((file_id) => ({ file_id }))} onClose={() => setViewing(null)} />}
    </li>
  );
}

/** Your homes with no years yet: the years lived there make the guesses for the photos taken at home. */
function HomeYears({ homes, onSaved }: { homes: HomeRow[]; onSaved: (text: string) => void }) {
  const [open, setOpen] = useState(true);
  return (
    <section className="card fp-homes" aria-labelledby="fp-homes">
      <button type="button" className="fp-homes-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <Home size={18} aria-hidden /><span><b id="fp-homes">Which years did you live in each home?</b>
          <span className="sub"> Photos taken at home carry no GPS: with the years, each folder of life at home from then gets its home as a guess.</span></span>
        <ChevronDown size={16} aria-hidden className={open ? "fp-up" : undefined} /></button>
      {open && <ul className="fp-homes-list">{homes.map((h) => <HomeRowEdit key={h.id} h={h} onSaved={onSaved} />)}</ul>}
    </section>
  );
}

function HomeRowEdit({ h, onSaved }: { h: HomeRow; onSaved: (text: string) => void }) {
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const now = new Date().getFullYear();
  const ok = /^\d{4}$/.test(since) && (!until || (/^\d{4}$/.test(until) && Number(until) >= Number(since))) && Number(since) >= 1900 && Number(since) <= now;
  const save = async () => {
    setBusy(true); setProblem(null);
    try {
      await post(`/saved-places/${h.id}/edit`, { kind: "home", details: { ...h.details, since, ...(until ? { until } : {}) } });
      onSaved(`${h.name}: ${since} to ${until || "now"}.`);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  return (
    <li className="fp-home">
      <b className="fp-home-name">{h.name}</b>
      <label>From <input inputMode="numeric" maxLength={4} placeholder="year" value={since} onChange={(e) => setSince(e.target.value.replace(/\D/g, ""))} /></label>
      <label>Until <input inputMode="numeric" maxLength={4} placeholder="now" value={until} onChange={(e) => setUntil(e.target.value.replace(/\D/g, ""))} /></label>
      <button type="button" className="btn small primary" disabled={busy || !ok} onClick={() => void save()}><Check size={14} aria-hidden />Save</button>
      {problem && <span className="danger-text sub">{problem}</span>}
    </li>
  );
}
