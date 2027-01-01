import "@/styles/where.css";
import { Bookmark, Check, Globe, History, Lock, MapPin, RotateCcw, X } from "lucide-react";
import { Suspense, lazy, useEffect, useRef, useState } from "react";

import type { Done } from "@/components/History";
import { Problem } from "@/components/ui";
import { CopyValue } from "@/components/Actions";
import { Term } from "@/components/Tip";
import { useDetails } from "@/components/Details";
import { ApiError, post, request } from "@/lib/api";
import { fmt, palette, useDark } from "@/lib/hooks";

const PinMap = lazy(() => import("@/components/PinMap"));
const PlaceMap = lazy(() => import("@/components/PlaceMap"));
const LookWhere = lazy(() => import("@/components/LookWhere").then((m) => ({ default: m.LookWhere })));

type At = { lat: number; lon: number; alt: number | null; error_m: number | null; from: "set" | "sidecar" | "file"; how?: string;
  label?: string; at?: string; by?: string; written?: boolean; file: { lat: number; lon: number; error_m: number | null; from: string } | null };
type Gps = { at: At | null; folder: string; sure: string; city: string; country: string; direction: number | null; level: string;
  writes: { tag: string; value: string; means: string }[];
  tags: { file: string; tag: string; value: unknown }[]; folder_missing: number; how: Record<string, string> };
type FolderFile = { id: number; name: string; date: string | null; kind: string; is: Record<string, string>; error_m: number | null };
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
// How sure, as one scale for every photo (the Map, Health and Photos pages have the same): click one to see
// every photo that is so.
const LEVELS = [
  { id: "exact", label: "Exact", hint: "Within 1 km, most often a few metres: the phone's GPS, or a spot put on the map" },
  { id: "1km", label: "About 1 km", hint: "A neighbourhood" },
  { id: "5km", label: "About 5 km", hint: "A town: set from its name" },
  { id: "50km", label: "About 50 km", hint: "A region or a country" },
  { id: "none", label: "No place", hint: "Nothing says where it was taken" },
];
// Who said where it was taken, from the surest to the least: click one to see every photo so.
const SOURCES = [
  { id: "file", label: "The camera", hint: "The phone or camera wrote it into the photo when it was taken" },
  { id: "sidecar", label: "A photo tool", hint: "Written in its .xmp sidecar by the photo tools or Immich" },
  { id: "set", label: "Set here", hint: "Set in photoindex: kept here, and written into the file only in step 7, after you agree the plan" },
];
const compass = (d: number) => ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"][Math.round(d / 45) % 8];

/** Where a photo was taken: the place as known (set here first, then its sidecar, then its own tags), how
 * sure, a map, every GPS tag as stored; and to add or change it, on the map or by a place searched. A place
 * set here is kept by photoindex until written into the file (with the names, after it is agreed). */
export function WherePanel({ fileId, onClose, onSaved }: { fileId: number; onClose: () => void; onSaved: (text: string) => void }) {
  const [gps, setGps] = useState<Gps | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [tags, setTags] = useState(false);
  const dark = useDark();
  const p = palette(dark);
  const det = useDetails(fileId);
  const cone = gps?.direction != null ? { direction: gps.direction, across: det.data?.geometry?.angles?.horizontal ?? 60 } : null;
  const load = () => request<Gps>(`/photos/${fileId}/gps`).then((g) => { setGps(g); if (!g.at) setEditing(true); }, (e) => setProblem(said(e)));
  useEffect(() => { load(); }, [fileId]); // eslint-disable-line react-hooks/exhaustive-deps
  const at = gps?.at;
  const back = async () => {
    try {
      const out = await post<Done>(`/photos/${fileId}/gps/clear`, {});
      onSaved(`${out.what}. History can undo it.`);
    } catch (e) { setProblem(said(e)); }
  };
  return (
    <div className="add-face where" role="region" aria-label="Where the photo was taken"
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <div className="shown-pick-head">
        <b><MapPin size={15} aria-hidden /> Where it was taken</b>
        <button type="button" className="btn small ghost" onClick={onClose}><X size={14} aria-hidden />Close</button>
      </div>
      {!gps && !problem && <div className="where-wait" aria-busy="true"><span className="text-wait" style={{ width: 260, height: 16 }} /><span className="pin-map pic-wait" /></div>}
      {gps && !editing && at && (
        <div className="where-view">
          <div className="where-facts">
            <p className="where-town"><b>{[gps.city, gps.country].filter(Boolean).join(", ") || "A place with no town known here"}</b></p>
            <dl className="where-dl">
              <dt><Term tip="How far north (N) or south (S) of the equator, in degrees: 0 at the equator, 90 at the pole">Latitude</Term></dt>
              <dd className="mono">{Math.abs(at.lat).toFixed(6)}° {at.lat >= 0 ? "N" : "S"}<CopyValue text={at.lat.toFixed(6)} label="the latitude" /></dd>
              <dt><Term tip="How far east (E) or west (W) of Greenwich (London), in degrees: 0 there, 180 on the other side of the Earth">Longitude</Term></dt>
              <dd className="mono">{Math.abs(at.lon).toFixed(6)}° {at.lon >= 0 ? "E" : "W"}<CopyValue text={at.lon.toFixed(6)} label="the longitude" /></dd>
              {at.alt != null && <><dt><Term tip="Height above the sea, as the phone measured it: often 10 to 30 m off">Altitude</Term></dt>
                <dd>{fmt(Math.round(at.alt))} m above the sea</dd></>}
              {gps.direction != null && <><dt><Term tip="Where the camera pointed, in degrees: 0 north, 90 east, 180 south, 270 west">Facing</Term></dt>
                <dd>{compass(gps.direction)} ({Math.round(gps.direction)}°){cone ? <span className="sub"> · the shaded wedge on the map, {Math.round(cone.across)}° wide</span> : null}</dd></>}
              <dt><Term tip="A point is in two numbers, like 48.858370, 2.294481: latitude then longitude, minus for south and west">Both</Term></dt>
              <dd className="mono">{at.lat.toFixed(6)}, {at.lon.toFixed(6)}<CopyValue text={`${at.lat.toFixed(6)}, ${at.lon.toFixed(6)}`} label="both" /></dd>
            </dl>
            <div className="where-scale" role="group" aria-label="How sure the place is">
              <span className="where-scale-name"><Term tip={<>How far off the point may be (the GPSHPositioningError tag). Tap a step to see every photo and video so.<ul className="tip-list">{LEVELS.map((l) => <li key={l.id}><b>{l.label}</b>: {l.hint}</li>)}</ul></>}>How sure</Term></span>
              <span className="scale">
                {LEVELS.map((l) => (
                  <a key={l.id} href={`#/photos?place=${l.id}`} target="_blank" rel="noopener" className={`scale-step${gps.level === l.id ? " on" : ""}`} aria-current={gps.level === l.id ? "true" : undefined}
                    title={`${l.hint}.${gps.level === l.id ? " This photo is so." : ""}\nClick: every photo and video so, in a new tab`}>{gps.level === l.id && <Check size={13} aria-hidden />}{l.label}</a>
                ))}
              </span>
              <span className="sub">{gps.sure}</span>
            </div>
            <div className="where-scale" role="group" aria-label="Where the place comes from">
              <span className="where-scale-name"><Term tip={<>Who said where it was taken. Tap a step to see every photo and video so.<ul className="tip-list">{SOURCES.map((x) => <li key={x.id}><b>{x.label}</b>: {x.hint}</li>)}</ul></>}>Comes from</Term></span>
              <span className="scale">
                {SOURCES.map((x) => (
                  <a key={x.id} href={`#/photos?from=${x.id}`} target="_blank" rel="noopener" className={`scale-step${at.from === x.id ? " on" : ""}`} aria-current={at.from === x.id ? "true" : undefined}
                    title={`${x.hint}.${at.from === x.id ? " This photo's place is so." : ""}\nClick: every photo and video so, in a new tab`}>{at.from === x.id && <Check size={13} aria-hidden />}{x.label}</a>
                ))}
              </span>
              {at.from === "set" && <span className="sub">{gps.how[at.how ?? ""] ?? "set"}{at.label ? `: ${at.label}` : ""}, {at.at?.slice(0, 10)}{at.by ? `, by ${at.by}` : ""}</span>}
            </div>
            {at.from === "set" && (
              <div className="where-writes">
                {at.written ? <p className="note"><Check size={14} aria-hidden /> Written into the file since: the file says the same.</p> : (<>
                  <p className="note"><b>Not in the file yet.</b> photoindex keeps it (the Map, Health and Photos pages count it now, History can undo it).
                    In step 7, after you agree the plan, these tags are written into the file, and nothing else:</p>
                  <table className="gps-tags small">
                    <tbody>{gps.writes.map((w) => <tr key={w.tag}><td className="mono">{w.tag}</td><td className="mono">{w.value}<CopyValue text={String(w.value)} label={w.tag} /></td><td className="sub">{w.means}</td></tr>)}</tbody>
                  </table>
                  <p className="sub">Who set it ({at.by || "someone"}) and when are not written: they stay in photoindex's History.
                    {at.error_m && at.error_m >= 1000 ? ` Approximate is said by GPSHPositioningError = ${fmt(at.error_m)}: the point is the middle of ${at.label || "the place"}, and apps read the number as “within ${fmt(at.error_m / 1000)} km”.` : ""}
                    {at.file ? ` The file itself says ${at.file.lat.toFixed(5)}, ${at.file.lon.toFixed(5)} now.` : " The file itself has no place now."}</p>
                </>)}
              </div>
            )}
            <span className="add-face-do">
              <button className="btn small primary" onClick={() => setEditing(true)} title="Put it elsewhere on the map, or search a place"><MapPin size={16} aria-hidden />Change the place</button>
              {at.from === "set" && <button className="btn small" onClick={back} title="Forget the place set here (History can undo it)"><RotateCcw size={16} aria-hidden />Back to {at.file ? "the file's own" : "no place"}</button>}
            </span>
            <span className="where-more">
              <button className="link-btn" onClick={() => setTags(!tags)} aria-expanded={tags} title="Every GPS tag of the file, as stored">{tags ? "Hide" : "See"} the {gps.tags.length} GPS tags of the file</button>
              <a className="link-btn" href={`https://www.openstreetmap.org/?mlat=${at.lat}&mlon=${at.lon}#map=17/${at.lat}/${at.lon}`} target="_blank" rel="noopener noreferrer"
                title="OpenStreetMap, in a new tab: that site then sees this point"><Globe size={13} aria-hidden /> Open in OpenStreetMap</a>
            </span>
          </div>
          <Suspense fallback={<span className="pin-map pic-wait" />}><PinMap pin={{ lat: at.lat, lon: at.lon, error_m: at.error_m }} dark={dark} p={p} cone={cone} /></Suspense>
          {tags && (
            <table className="gps-tags">
              <thead><tr><th>In</th><th>Tag</th><th>Value</th></tr></thead>
              <tbody>{gps.tags.map((t, i) => <tr key={i}><td>{t.file}</td><td className="mono">{t.tag}</td><td className="mono">{typeof t.value === "object" ? JSON.stringify(t.value) : String(t.value)}<CopyValue text={typeof t.value === "object" ? JSON.stringify(t.value) : String(t.value)} label={t.tag} /></td></tr>)}
                {gps.tags.length === 0 && <tr><td colSpan={3} className="sub">{at.from === "set" ? "No GPS tag in the file: the place is only set here." : "No GPS tag could be read from the file just now."}</td></tr>}</tbody>
            </table>
          )}
        </div>
      )}
      {gps && editing && <WhereEdit fileId={fileId} gps={gps} dark={dark} p={p} onCancel={() => (gps.at ? setEditing(false) : onClose())} onSaved={onSaved} />}
      {gps && <div className="where-foot"><PlaceHistory fileId={fileId} /></div>}
      {problem && <Problem text={problem} />}
    </div>
  );
}

type Step = { at: string; by: string; what: "camera" | "set" | "cleared" | "undone"; lat: number | null; lon: number | null; error_m: number | null; how: string; label: string };
const STEP = { camera: "What the file said", set: "Set", cleared: "Back to the file's own", undone: "Undone: back to" };

/** Every place the photo was at, oldest first, kept for good (the History keeps only its last 2,000 changes). */
function PlaceHistory({ fileId }: { fileId: number }) {
  const [open, setOpen] = useState(false);
  const [steps, setSteps] = useState<Step[] | null>(null);
  useEffect(() => { setSteps(null); if (open) request<{ history: Step[] }>(`/photos/${fileId}/place-history`).then((r) => setSteps(r.history), () => setSteps([])); }, [fileId, open]);
  return (
    <div className="where-history">
      <button type="button" className="link-btn" onClick={() => setOpen(!open)} aria-expanded={open}><History size={13} aria-hidden /> {open ? "Hide" : "See"} every place it was at</button>
      {open && steps === null && <span className="text-wait" style={{ width: 240, height: 40 }} />}
      {open && steps?.length === 0 && <p className="sub">Never changed here: it is where the file says.</p>}
      {open && steps && steps.length > 0 && (
        <ol className="where-steps">
          {[...steps].reverse().map((x, i) => (
            <li key={i} className={i === 0 ? "now" : undefined}>
              <span className="sub mono">{x.at.slice(0, 16).replace("T", " ")}</span>
              <span><b>{STEP[x.what]}</b>{x.lat == null ? " no place" : ` ${x.label ? `${x.label} · ` : ""}${x.lat.toFixed(5)}, ${x.lon?.toFixed(5)}`}
                {x.error_m != null && x.error_m >= 100 ? <span className="sub"> (within {fmt(x.error_m)} m)</span> : null}
                {x.by ? <span className="sub"> · {x.by}</span> : null}{i === 0 ? <span className="sub"> · now</span> : null}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export type Naming = { on: boolean; name: string; private: boolean; kind?: string; details?: Record<string, string>; note?: string; kindLabel?: string };

/** Under the place chosen, when it is no place of one's own yet: give the spot a name and keep it as one, at
 * once with the photos. On when a name came with it (a spot of the photos' found by its folder, a place
 * searched); left off for a bare point on the map until a name is typed. */
export function NameIt({ label, saved, value, onChange }: { label: string; saved: number | null; value: Naming; onChange: (n: Naming) => void }) {
  const seeded = useRef("");
  useEffect(() => {
    if (saved !== null || label === seeded.current) return;
    seeded.current = label;
    onChange({ ...value, on: !!label.trim(), name: label.trim() });
  }, [label, saved]); // eslint-disable-line react-hooks/exhaustive-deps
  if (saved !== null) return <p className="sub where-named"><Bookmark size={13} aria-hidden /> One of your places: its photos are counted at it on the Places page.</p>;
  return (
    <div className="where-name-it" role="group" aria-label="Name this spot">
      <label className="where-name-on"><input type="checkbox" checked={value.on} onChange={(e) => onChange({ ...value, on: e.target.checked })} />
        <b>Name this spot and keep it as one of my places</b></label>
      {value.on && (
        <span className="where-name-row">
          <input value={value.name} onChange={(e) => onChange({ ...value, name: e.target.value })} placeholder="Its name: Cap …, Home in …" maxLength={80} aria-label="Its name" />
          <label className="found-check" title="A home: only its town and country go into the photos"><input type="checkbox" checked={value.private}
            onChange={(e) => onChange({ ...value, private: e.target.checked })} /><Lock size={13} aria-hidden />Private</label>
        </span>
      )}
      {value.on && value.kind && (
        <p className="sub where-name-kind">
          <span>Kind: <b>{value.kindLabel || value.kind}</b></span>
          <button type="button" className="link-btn" onClick={() => onChange({ ...value, kind: undefined, details: undefined, kindLabel: undefined })}>Leave it out</button>
        </p>
      )}
      {value.on && value.note !== undefined && (
        <label className="where-name-note"><span className="sub">Its note (yours to change)</span>
          <textarea value={value.note} onChange={(e) => onChange({ ...value, note: e.target.value })} maxLength={300} rows={3} /></label>
      )}
      <span className="sub">{value.on ? "Found by its name next time, and on the Places page with its photos; photos taken within 60 m of it later are at it too." : "Not kept as a place: only these photos get the point."}</span>
    </div>
  );
}

/** The place of one's own to set: the one picked, else the one named here (made now; one of the same name is
 * used as it is). */
export async function placeFor(pin: { lat: number; lon: number; error_m: number }, saved: number | null, naming: Naming): Promise<number | null> {
  if (saved !== null || !naming.on || !naming.name.trim()) return saved;
  const made = await post<{ id: number }>("/saved-places", { name: naming.name.trim(), lat: pin.lat, lon: pin.lon, error_m: Math.min(pin.error_m, 50), private: naming.private, or_use: true, radius_m: 60,
    ...(naming.kind ? { kind: naming.kind, details: naming.details ?? {} } : {}), ...(naming.note ? { note: naming.note } : {}) });
  return made.id;
}

function WhereEdit({ fileId, gps, dark, p, onCancel, onSaved }: {
  fileId: number; gps: Gps; dark: boolean; p: ReturnType<typeof palette>; onCancel: () => void; onSaved: (text: string) => void;
}) {
  const [pin, setPin] = useState(gps.at ? { lat: gps.at.lat, lon: gps.at.lon, error_m: gps.at.error_m ?? 10 } : null);
  const [label, setLabel] = useState("");
  const [how, setHow] = useState<"map" | "place">("map");
  // The folder's other photos: those with no place can go along (picked), those with one show where.
  const [mates, setMates] = useState<FolderFile[] | null>(null);
  const [along, setAlong] = useState<Set<number>>(new Set());
  useEffect(() => {
    if (!gps.folder_missing) { setMates([]); return; }
    request<{ files: FolderFile[] }>(`/library/files?folder=${encodeURIComponent(gps.folder)}&deep=false&sort=name&limit=500`)
      .then((r) => setMates(r.files.filter((f) => f.id !== fileId)), () => setMates([]));
  }, [fileId, gps.folder, gps.folder_missing]);
  const loose = (mates ?? []).filter((f) => f.is.place === "none");
  const folder = along.size > 0;
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [savedId, setSavedId] = useState<number | null>(null);
  const [naming, setNaming] = useState<Naming>({ on: false, name: "", private: false });
  // Chosen among the look-alikes: its name, kind, note and Save are in its card, not below.
  const [looked, setLooked] = useState(false);
  const saveLabel = busy ? "Saving…" : folder ? `Save for ${fmt(along.size + 1)} photos` : "Save";
  const save = async () => {
    if (!pin) return;
    setBusy(true); setProblem(null);
    try {
      const place = await placeFor(pin, savedId, naming);
      const named = place !== savedId ? naming.name.trim() : label;
      const out = await request<Done>(`/photos/${fileId}/gps`, { method: "PUT", body: JSON.stringify({ lat: pin.lat, lon: pin.lon, error_m: pin.error_m, how: place !== savedId ? "place" : how, label: named, folder, also: [...along], saved: place }) });
      if (place !== null) post(`/saved-places/${place}/used`, {}).catch(() => undefined);
      onSaved(`${out.what}${place !== savedId ? `, kept as one of your places` : ""}. History can undo it.`);
    } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  return (
    <div className="where-edit">
      <Suspense fallback={null}>
        <LookWhere fileId={fileId} pin={pin} active={looked} onChoose={(c) => {
          setLooked(true);
          setPin({ lat: c.lat, lon: c.lon, error_m: 10 }); setLabel(c.name); setHow("place"); setSavedId(null);
          setNaming((n) => ({ on: true, name: c.name, private: n.private, kind: c.kind || undefined, details: c.kind ? c.details : undefined, note: c.note, kindLabel: c.kindLabel || undefined }));
          const free = new Set(loose.map((f) => f.id));
          setAlong(new Set(c.visit.filter((id) => free.has(id))));
        }} confirm={
          <div className="look-confirm" role="group" aria-label="Check it, then save">
            <NameIt label={label} saved={savedId} value={naming} onChange={setNaming} />
            <p className="sub">{along.size ? `With ${fmt(along.size)} other ${along.size === 1 ? "photo" : "photos"} of the same visit (ticked below, under The same place for others of this folder). ` : ""}
              The pin is put there: the map below shows it.</p>
            {problem && <Problem text={problem} />}
            <span className="add-face-do">
              <button type="button" className="btn primary small" onClick={save} disabled={!pin || busy || (naming.on && !naming.name.trim())}><Check size={14} aria-hidden />{saveLabel}</button>
              <button type="button" className="btn small ghost" onClick={() => { setLooked(false); setNaming({ on: false, name: "", private: false }); setLabel(""); }} disabled={busy}>Not this one</button>
            </span>
          </div>
        } />
      </Suspense>
      <PlaceChooser pin={pin} label={label} saved={savedId} dark={dark} p={p} onPin={(next, l, h, id) => { setLooked(false); setPin(next); setLabel(l); setHow(h); setSavedId(id); }} onProblem={setProblem} folder={gps.folder} />
      {pin && !looked && <NameIt label={label} saved={savedId} value={naming} onChange={setNaming} />}
      {gps.folder_missing > 0 && (
        <div className="where-mates">
          <div className="where-mates-head">
            <b>The same place for others of this folder?</b>
            <span className="sub">{fmt(along.size)} of the {fmt(loose.length)} with no place picked</span>
            {loose.length > 0 && along.size < loose.length && <button type="button" className="btn small" onClick={() => setAlong(new Set(loose.map((f) => f.id)))}>Pick all ({fmt(loose.length)})</button>}
            {along.size > 0 && <button type="button" className="btn small ghost" onClick={() => setAlong(new Set())}>Clear selection</button>}
          </div>
          <p className="sub">Tick the ones taken at the same place. Those with a place already show it and are not changed.</p>
          {mates === null ? <span className="text-wait" style={{ width: 300, height: 60 }} /> : (
            <ul className="mates">
              {mates.map((f) => {
                const free = f.is.place === "none";
                const on = along.has(f.id);
                return (
                  <li key={f.id} className={`mate${on ? " on" : ""}${free ? "" : " placed"}`}>
                    <label title={`${f.name}${f.date ? `, ${f.date}` : ""}${free ? (on ? "\nWill get this place" : "\nNo place: tick to give it this one") : `\nHas a place already (${LEVELS.find((l) => l.id === f.is.place)?.label}): not changed`}`}>
                      <img src={`/api/v1/files/${f.id}/thumb.jpg`} alt="" loading="lazy" width={84} height={84} />
                      {free ? <input type="checkbox" checked={on} onChange={() => { const n = new Set(along); if (on) n.delete(f.id); else n.add(f.id); setAlong(n); }} aria-label={`Also ${f.name}`} />
                        : <span className="mate-has"><MapPin size={12} aria-hidden />{LEVELS.find((l) => l.id === f.is.place)?.label}</span>}
                      <span className="mate-name">{f.date ?? f.name}</span>
                    </label>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
      <p className="note">Kept by photoindex at once (the Map, Health and Photos pages count it; History can undo it). Nothing is written into the file now:
        in step 7, after you agree the plan, the point and how sure (GPSHPositioningError, in metres) are written into each file, and not who set it.</p>
      {problem && !looked && <Problem text={problem} />}
      <div className="where-save-bar">
        <span className="sub">{pin ? `${label || `${pin.lat.toFixed(5)}, ${pin.lon.toFixed(5)}`}${naming.on && naming.name.trim() ? (naming.name.trim() === label ? ", kept as one of your places" : `, kept as ${naming.name.trim()}`) : ""}` : "Nothing chosen yet: find the place above, or click the map."}</span>
        <span className="add-face-do">
          <button className="btn primary small" onClick={save} disabled={!pin || busy}><Check size={14} aria-hidden />{saveLabel}</button>
          <button className="btn small ghost" onClick={onCancel} disabled={busy}>Cancel</button>
        </span>
      </div>
    </div>
  );
}

export type PinAt = { lat: number; lon: number; error_m: number };
/** Where, picked, on the shared map (PlaceMap): search (your places, the map on lab2, Wikipedia and
 * OpenStreetMap), a pasted link or coordinates, a tap on the map, one of your places or a photo's spot; how
 * exact, as named choices. */
export function PlaceChooser({ pin, label, saved = null, dark, p, onPin, folder = "" }: {
  pin: PinAt | null; label: string; saved?: number | null; dark: boolean; p: ReturnType<typeof palette>; folder?: string;
  onPin: (pin: PinAt, label: string, how: "map" | "place", savedId: number | null) => void; onProblem?: (text: string | null) => void;
}) {
  const value = pin ? { ...pin, label, saved } : null;
  return (
    <>
      <p className="sub">Search a place (Eiffel Tower Paris, one of yours, a map link or coordinates), or tap the map and press Put the place here; drag the pin to move it.
        lab2 is searched as you type; <b>Search the internet</b> sends only the words typed to Wikipedia and OpenStreetMap.</p>
      <Suspense fallback={<span className="pin-map pic-wait" />}>
        <PlaceMap dark={dark} p={p} folder={folder} value={value} height={380}
          onChange={(c) => onPin({ lat: c.lat, lon: c.lon, error_m: c.error_m }, c.label, c.saved !== null || c.label ? "place" : "map", c.saved)} />
      </Suspense>
    </>
  );
}
