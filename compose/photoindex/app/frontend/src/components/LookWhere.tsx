import "@/styles/lookwhere.css";
import { Check, ExternalLink, Globe, Images, Landmark, ScanSearch } from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";

import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt } from "@/lib/hooks";
import { catalogue, type KindSpec } from "@/lib/placeKinds";

type Pic = { title: string; page: string; picture: string | null; score: number; metres: number };
type Wiki = { title: string; url: string; about: string; qid: string; metres: number };
/** A name it may have, with what it is and the note it would get (about that place only). */
type Choice = { name: string; source: "map" | "wikipedia"; place_kind: string; what: string; about: string; metres: number; lat: number; lon: number; wikipedia: Wiki | null; note: string };
type Spot = { lat: number; lon: number; score: number; alike: number; pictures: Pic[]; choices: Choice[] };
type Result = { centre: { lat: number; lon: number; said: string }; public: number; reach_m: number; visit: number[]; places: Spot[]; problems: string[] };
type Job = { state: "none" | "working" | "done" | "failed"; step?: string; done?: number; of?: number; result?: Result; problem?: string };
type Engine = { name: string; how: "form" | "drop"; action?: string; field?: string; fields?: Record<string, string>; page?: string };
/** What was chosen: the place's name, point, kind and note, and the photos of the same visit (to take along). */
export type Chosen = { name: string; lat: number; lon: number; kind: string; details: Record<string, string>; note: string; visit: number[]; kindLabel: string };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const POLL_MS = 1500;

/** What is this place? Two ways, each only when pressed: its look compared with the public photos taken round its
 * town (Wikimedia Commons, on lab2: only the town's point is sent), and the web's image search (the photo is sent,
 * without its tags). Choosing a place found fills the name, the point, the kind and a note. */
export function LookWhere({ fileId, pin, onChoose, active, confirm }: {
  fileId: number; pin: { lat: number; lon: number } | null; onChoose: (c: Chosen) => void;
  /** false once another way chose the place (the search, the map): no card is shown chosen then. */
  active: boolean;
  /** Shown in the chosen card: its name, kind and note to check, and Save, where the choice is made. */
  confirm: React.ReactNode;
}) {
  const [job, setJob] = useState<Job>({ state: "none" });
  const [problem, setProblem] = useState<string | null>(null);
  const [kinds, setKinds] = useState<KindSpec[]>([]);
  const [chosen, setChosen] = useState<number | null>(null);
  const timer = useRef<number | null>(null);
  useEffect(() => { catalogue().then((c) => setKinds(c.kinds), () => setKinds([])); }, []);
  useEffect(() => { if (!active) setChosen(null); }, [active]);
  const poll = () => {
    request<Job>(`/photos/${fileId}/look-where`).then((j) => {
      setJob(j);
      if (j.state === "working") timer.current = window.setTimeout(poll, POLL_MS);
    }, (e) => setProblem(said(e)));
  };
  useEffect(() => { setJob({ state: "none" }); setChosen(null); poll(); return () => { if (timer.current) window.clearTimeout(timer.current); }; }, [fileId]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = async (round?: { lat: number; lon: number }) => {
    setProblem(null); setChosen(null);
    try {
      setJob(await post<Job>(`/photos/${fileId}/look-where`, round ?? {}));
      timer.current = window.setTimeout(poll, POLL_MS);
    } catch (e) { setProblem(said(e)); }
  };
  const result = job.state === "done" ? job.result : undefined;
  const choose = (i: number, c: Choice) => {
    // Named by Wikipedia only (no map name of it): a landmark, to change if it is not.
    const kind = c.place_kind || (c.source === "wikipedia" ? "landmark" : "");
    const what = c.what || (c.source === "wikipedia" ? "other" : "");
    setChosen(i);
    onChoose({ kindLabel: kindLabel(kinds, kind, what), name: c.name, lat: c.lat, lon: c.lon, kind, details: kind ? { what, map_name: c.source === "map" ? c.name : "" } : {},
      note: c.note, visit: result?.visit ?? [] });
  };
  return (
    <section className="look-where" aria-label="What is this place?">
      <div className="look-head">
        <b><Landmark size={15} aria-hidden /> What is this place?</b>
        <span className="sub">Two ways to find it, each only when you press it.</span>
      </div>
      <div className="look-ways">
        <div className="look-way">
          <button type="button" className="btn small primary" onClick={() => start()} disabled={job.state === "working"}>
            <Images size={14} aria-hidden />{job.state === "working" ? "Comparing…" : result ? "Compare again" : "Compare with the public photos of its town"}</button>
          <span className="sub">On lab2: its look against every public photo taken round its town (Wikimedia Commons). Only the town&apos;s point is sent, never this photo.</span>
        </div>
        <ByImage fileId={fileId} />
      </div>
      {job.state === "working" && (
        <div className="look-progress" role="status" aria-live="polite">
          <span>{job.step}</span>
          {job.of ? <progress max={job.of} value={job.done ?? 0} /> : <progress />}
          <span className="sub">The first photo of a town fetches its public photos (a few minutes); the next ones take seconds.</span>
        </div>
      )}
      {job.state === "failed" && (
        <div className="look-failed">
          <Problem text={job.problem ?? "It didn't work."} />
          {pin && <button type="button" className="btn small" onClick={() => start(pin)}>Look round the pin instead</button>}
        </div>
      )}
      {problem && <Problem text={problem} />}
      {result && (
        <div className="look-result">
          <p className="sub">Compared with {fmt(result.public)} public photos round {result.centre.said}{result.visit.length ? `, with the ${result.visit.length} other ${result.visit.length === 1 ? "photo" : "photos"} of the same visit (taken within 10 minutes)` : ""}.
            {pin && <> <button type="button" className="link-btn" onClick={() => start(pin)}>Look round the pin instead</button></>}</p>
          {result.reach_m > 0 && result.reach_m < 5000 && <p className="note">There are so many public photos round there that the 500 kept reach only {fmt(Math.round(result.reach_m / 100) / 10)} km from {result.centre.said.split(",")[0]}&apos;s middle.
            If it was taken further out, put the pin near where it was (on the map below), then Look round the pin.</p>}
          {result.places.length > 0 && <p className="note">The public photos that look most like it, with where they were taken. Look alike is not proof: compare them with your photo, and choose one only if you recognise the place.</p>}
          {result.places.length === 0 && <p className="note">None of them looks like it. A home, a café or a street seldom has a public photo: the web&apos;s image search, or the map, then.</p>}
          <ol className="look-spots">
            {result.places.map((spot, i) => <SpotCard key={`${spot.lat},${spot.lon}`} spot={spot} kinds={kinds} chosen={chosen === i} onChoose={(c) => choose(i, c)} confirm={chosen === i ? confirm : null} />)}
          </ol>
          {result.problems.map((p) => <p key={p} className="note">{p}</p>)}
        </div>
      )}
    </section>
  );
}

/** What a kind of place is called (Castle or fort), from the catalogue of kinds. */
function kindLabel(kinds: KindSpec[], kind: string, what: string) {
  const spec = kinds.find((k) => k.key === kind);
  const whatLabel = spec?.fields.find((f) => f.key === "what")?.choices.find((c) => c.value === what)?.label;
  return (what !== "other" && whatLabel) || spec?.label || "";  // "Something else" says less than "Landmark"
}

/** A note as read: its text, and its links as links (Wikipedia, the public photo it was found by). */
function NoteText({ note }: { note: string }) {
  const parts = note.split(/(https:\/\/\S+)/);
  return <>{parts.map((x, i) => (/^https:\/\//.test(x)
    ? <a key={i} href={x} target="_blank" rel="noopener noreferrer"><ExternalLink size={12} aria-hidden /> {x.includes("wikipedia.org") ? "the article" : "the public photo"}</a>
    : <Fragment key={i}>{x}</Fragment>))}</>;
}

/** One place the photo looks like: how alike, its public photos (each opens on Commons), the names it may have
 * (each with what it is and what is known of it), and It's this one; chosen, the box to check and save is in it. */
function SpotCard({ spot, kinds, chosen, onChoose, confirm }: { spot: Spot; kinds: KindSpec[]; chosen: boolean; onChoose: (c: Choice) => void; confirm: React.ReactNode }) {
  const [pick, setPick] = useState(0);
  const c = spot.choices[pick];
  const what = (x: Choice) => kindLabel(kinds, x.place_kind, x.what) || (x.source === "wikipedia" ? "Wikipedia article" : x.about);
  const box = useRef<HTMLLIElement>(null);
  useEffect(() => { if (chosen) box.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [chosen]);
  return (
    <li ref={box} className={`look-spot${chosen ? " chosen" : ""}`}>
      <div className="look-spot-head">
        <b>{Math.round(spot.score * 100)}% alike</b>
        <span className="sub">{spot.pictures.length} similar public {spot.pictures.length === 1 ? "photo" : "photos"} taken here</span>
        <a className="link-btn" href={`https://www.openstreetmap.org/?mlat=${spot.lat}&mlon=${spot.lon}#map=18/${spot.lat}/${spot.lon}`} target="_blank" rel="noopener noreferrer"
          title="OpenStreetMap, in a new tab: that site then sees this point"><Globe size={12} aria-hidden /> On the map</a>
      </div>
      <ul className="look-pics">
        {spot.pictures.map((p) => (
          <li key={p.page}><a href={p.page} target="_blank" rel="noopener noreferrer" title={`${p.title}\n${Math.round(p.score * 100)}% alike${p.metres ? `, taken ${p.metres} m from the first` : ""}\nOpens on Wikimedia Commons`}>
            {p.picture ? <img src={p.picture} alt={p.title} loading="lazy" width={120} height={90} /> : <span className="look-pic-none" />}
            <span className="look-pic-score">{Math.round(p.score * 100)}%</span></a></li>
        ))}
      </ul>
      {spot.choices.length > 0 ? (<>
        <div className="look-names" role="radiogroup" aria-label="Its name">
          <span className="look-names-label">Its name:</span>
          {spot.choices.map((x, i) => (
            <label key={x.name} className={`look-name${pick === i ? " on" : ""}`}>
              <input type="radio" name={`look-${spot.lat},${spot.lon}`} checked={pick === i} onChange={() => { setPick(i); if (chosen) onChoose(x); }} />
              <span>{x.name}</span><span className="sub">{what(x)} · {fmt(x.metres)} m</span></label>
          ))}
        </div>
        {c && <p className="look-about">{c.wikipedia ? <NoteText note={c.note} /> : <span className="sub">No article about {c.name} on Wikipedia: its note will link the public photo it was found by.</span>}</p>}
      </>) : <p className="sub">Nothing named there on lab2&apos;s map or Wikipedia: name it yourself once chosen.</p>}
      {chosen ? confirm : (
        <button type="button" className="btn small" onClick={() => onChoose(c ?? { name: "", source: "map", place_kind: "", what: "", about: "", metres: 0, lat: spot.lat, lon: spot.lon, wikipedia: null, note: "" })}>
          <Check size={14} aria-hidden />It&apos;s this one</button>
      )}
    </li>
  );
}

/** The web's image search: one's own browser sends the photo (1600 px, no tags) to each engine's own upload form,
 * one engine a click, in a new tab, as if it were dropped on that site's page. photoindex sends it nowhere. */
function ByImage({ fileId }: { fileId: number }) {
  const [engines, setEngines] = useState<Engine[]>([]);
  const [photo, setPhoto] = useState<File | null>(null);
  const [sent, setSent] = useState<string[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    setPhoto(null); setSent([]);
    request<Engine[]>("/by-image/engines").then(setEngines, () => setEngines([]));
    let gone = false;
    fetch(`/api/v1/photos/${fileId}/for-search.jpg`, { credentials: "same-origin" }).then((r) => (r.ok ? r.blob() : Promise.reject(new Error(String(r.status))))).then((blob) => {
      if (!gone) setPhoto(new File([blob], `photo-${fileId}.jpg`, { type: "image/jpeg" }));
    }, () => { if (!gone) setProblem("The photo couldn't be made ready to send just now."); });
    return () => { gone = true; };
  }, [fileId]);
  // Done at once in the click (no wait), so the browser lets it open its tab.
  const send = (e: Engine) => {
    if (!photo) return;
    setSent((s) => [...new Set([...s, e.name])]);
    if (e.how === "drop") {  // saved here, the site opened beside: dropped there by hand
      const a = document.createElement("a");
      a.href = URL.createObjectURL(photo); a.download = photo.name;
      document.body.append(a); a.click(); a.remove();
      window.setTimeout(() => URL.revokeObjectURL(a.href), 60_000);
      window.open(e.page, "_blank", "noopener,noreferrer");
      return;
    }
    const form = document.createElement("form");
    form.method = "POST"; form.action = e.action ?? ""; form.target = "_blank"; form.enctype = "multipart/form-data"; form.rel = "noopener noreferrer";
    const add = (name: string, value: string) => { const i = document.createElement("input"); i.type = "hidden"; i.name = name; i.value = value; form.append(i); };
    Object.entries(e.fields ?? {}).forEach(([k, v]) => add(k, v));
    const input = document.createElement("input");
    input.type = "file"; input.name = e.field ?? "image";
    try { const dt = new DataTransfer(); dt.items.add(photo); input.files = dt.files; } catch { setProblem("This browser can't hand the photo over: use Yandex or Bing, which save it to drop in."); return; }
    form.append(input);
    form.style.display = "none";
    document.body.append(form); form.submit(); form.remove();
  };
  return (
    <div className="look-way">
      <span className="look-engine-row">
        {engines.map((e) => <button key={e.name} type="button" className="btn small" onClick={() => send(e)} disabled={!photo}
          title={e.how === "form" ? `Sends this photo (no GPS, camera or date) to ${e.name}, in a new tab` : `Saves this photo (no GPS, camera or date) and opens ${e.name}: drop it there`}>
          {sent.includes(e.name) ? <Check size={13} aria-hidden /> : <ScanSearch size={13} aria-hidden />}{e.name}</button>)}
      </span>
      <span className="sub">Search the web by image, from your browser, one site a click, in a new tab: Google Lens and TinEye get this photo at once;
        for Yandex and Bing it is saved (Downloads) and their page opened, to drop it in. Always without its tags (no GPS, camera or date). Then type the name it gives in the search below.</span>
      {sent.length > 0 && <span className="sub" role="status">Sent to {sent.join(", ")}: {sent.length === 1 ? "that site has" : "those sites have"} this photo now.</span>}
      {problem && <Problem text={problem} />}
    </div>
  );
}
