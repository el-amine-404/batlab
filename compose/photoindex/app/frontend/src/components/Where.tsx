import { Check, Globe, MapPin, RotateCcw, Search, X } from "lucide-react";
import { Suspense, lazy, useEffect, useState } from "react";

import type { Done } from "@/components/History";
import { Problem } from "@/components/ui";
import { Term } from "@/components/Tip";
import { useDetails } from "@/components/Details";
import { ApiError, post, request } from "@/lib/api";
import { fmt, palette, useDark } from "@/lib/hooks";

const PinMap = lazy(() => import("@/components/PinMap"));

type At = { lat: number; lon: number; alt: number | null; error_m: number | null; from: "set" | "sidecar" | "file"; how?: string;
  label?: string; at?: string; by?: string; written?: boolean; file: { lat: number; lon: number; error_m: number | null; from: string } | null };
type Gps = { at: At | null; folder: string; sure: string; city: string; country: string; direction: number | null; level: string;
  writes: { tag: string; value: string; means: string }[];
  tags: { file: string; tag: string; value: unknown }[]; folder_missing: number; how: Record<string, string> };
type FolderFile = { id: number; name: string; date: string | null; kind: string; is: Record<string, string>; error_m: number | null };
type Found = { key: string; name: string; about: string; lat: number; lon: number; source: string };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
// How sure, as GPSHPositioningError has it: metres.
const SURE = [
  { m: 10, label: "The exact spot" }, { m: 100, label: "This street" }, { m: 1000, label: "This neighbourhood (about 1 km)" },
  { m: 5000, label: "This town (about 5 km)" }, { m: 50000, label: "This region (about 50 km)" },
];
const byZoom = (z: number) => (z >= 17 ? 10 : z >= 15 ? 100 : z >= 13 ? 1000 : z >= 10 ? 5000 : 50000);
// A place searched: how sure its point is, by what it is.
const byKind = (about: string) => (/\b(region|province|state|county|department|country|governorate)\b/i.test(about) ? 50000
  : /\b(city|town|village|municipality|commune|capital|suburb|district|arrondissement)\b/i.test(about) ? 5000 : 100);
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
              <dd className="mono">{Math.abs(at.lat).toFixed(6)}° {at.lat >= 0 ? "N" : "S"}</dd>
              <dt><Term tip="How far east (E) or west (W) of Greenwich (London), in degrees: 0 there, 180 on the other side of the Earth">Longitude</Term></dt>
              <dd className="mono">{Math.abs(at.lon).toFixed(6)}° {at.lon >= 0 ? "E" : "W"}</dd>
              {at.alt != null && <><dt><Term tip="Height above the sea, as the phone measured it: often 10 to 30 m off">Altitude</Term></dt>
                <dd>{fmt(Math.round(at.alt))} m above the sea</dd></>}
              {gps.direction != null && <><dt><Term tip="Where the camera pointed, in degrees: 0 north, 90 east, 180 south, 270 west">Facing</Term></dt>
                <dd>{compass(gps.direction)} ({Math.round(gps.direction)}°){cone ? <span className="sub"> · the shaded wedge on the map, {Math.round(cone.across)}° wide</span> : null}</dd></>}
              <dt><Term tip="A point is in two numbers, like 48.858370, 2.294481: latitude then longitude, minus for south and west">Both</Term></dt>
              <dd className="mono">{at.lat.toFixed(6)}, {at.lon.toFixed(6)}</dd>
            </dl>
            <div className="where-scale" role="group" aria-label="How sure the place is">
              <span className="where-scale-name"><Term tip={<>How far off the point may be (the GPSHPositioningError tag). Tap a step to see every photo and video so.<ul className="tip-list">{LEVELS.map((l) => <li key={l.id}><b>{l.label}</b>: {l.hint}</li>)}</ul></>}>How sure</Term></span>
              <span className="scale">
                {LEVELS.map((l) => (
                  <a key={l.id} href={`#/photos?place=${l.id}`} className={`scale-step${gps.level === l.id ? " on" : ""}`} aria-current={gps.level === l.id ? "true" : undefined}
                    title={`${l.hint}.${gps.level === l.id ? " This photo is so." : ""}\nClick: every photo and video so`}>{gps.level === l.id && <Check size={13} aria-hidden />}{l.label}</a>
                ))}
              </span>
              <span className="sub">{gps.sure}</span>
            </div>
            <div className="where-scale" role="group" aria-label="Where the place comes from">
              <span className="where-scale-name"><Term tip={<>Who said where it was taken. Tap a step to see every photo and video so.<ul className="tip-list">{SOURCES.map((x) => <li key={x.id}><b>{x.label}</b>: {x.hint}</li>)}</ul></>}>Comes from</Term></span>
              <span className="scale">
                {SOURCES.map((x) => (
                  <a key={x.id} href={`#/photos?from=${x.id}`} className={`scale-step${at.from === x.id ? " on" : ""}`} aria-current={at.from === x.id ? "true" : undefined}
                    title={`${x.hint}.${at.from === x.id ? " This photo's place is so." : ""}\nClick: every photo and video so`}>{at.from === x.id && <Check size={13} aria-hidden />}{x.label}</a>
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
                    <tbody>{gps.writes.map((w) => <tr key={w.tag}><td className="mono">{w.tag}</td><td className="mono">{w.value}</td><td className="sub">{w.means}</td></tr>)}</tbody>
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
              <tbody>{gps.tags.map((t, i) => <tr key={i}><td>{t.file}</td><td className="mono">{t.tag}</td><td className="mono">{typeof t.value === "object" ? JSON.stringify(t.value) : String(t.value)}</td></tr>)}
                {gps.tags.length === 0 && <tr><td colSpan={3} className="sub">{at.from === "set" ? "No GPS tag in the file: the place is only set here." : "No GPS tag could be read from the file just now."}</td></tr>}</tbody>
            </table>
          )}
        </div>
      )}
      {gps && editing && <WhereEdit fileId={fileId} gps={gps} dark={dark} p={p} onCancel={() => (gps.at ? setEditing(false) : onClose())} onSaved={onSaved} />}
      {problem && <Problem text={problem} />}
    </div>
  );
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
  const [text, setText] = useState("");
  const [found, setFound] = useState<Found[] | null | "asking">(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const search = async () => {
    if (!text.trim()) return;
    setFound("asking"); setProblem(null);
    try { setFound((await request<{ found: Found[] }>(`/shown/lookup?q=${encodeURIComponent(text.trim())}`)).found); }
    catch (e) { setProblem(said(e)); setFound(null); }
  };
  const save = async () => {
    if (!pin) return;
    setBusy(true); setProblem(null);
    try {
      const out = await request<Done>(`/photos/${fileId}/gps`, { method: "PUT", body: JSON.stringify({ lat: pin.lat, lon: pin.lon, error_m: pin.error_m, how, label, folder, also: [...along] }) });
      onSaved(`${out.what}. History can undo it.`);
    } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  return (
    <div className="where-edit">
      <p className="sub">Click the map where it was taken (or drag the pin), or search the place or town. Search known places asks Wikipedia and OpenStreetMap with only the words typed.</p>
      <div className="where-search">
        <label className="tree-search-box"><Search size={15} aria-hidden />
          <input value={text} onChange={(e) => setText(e.target.value)} maxLength={120} placeholder="A place or town: Montmartre, Essaouira…" autoComplete="off"
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); search(); } }} /></label>
        <button type="button" className="btn small" onClick={search} disabled={found === "asking" || !text.trim()}><Globe size={14} aria-hidden />{found === "asking" ? "Searching…" : "Search known places"}</button>
      </div>
      {found === "asking" && <ul className="known-list" aria-busy="true">{[0, 1, 2].map((i) => <li key={i} className="known small"><span className="text-wait" style={{ width: 220, height: 14 }} /></li>)}</ul>}
      {Array.isArray(found) && (
        <ul className="known-list">
          {found.length === 0 && <li className="name-list-head">Nothing known by that name. Check the spelling, or click the map.</li>}
          {found.slice(0, 6).map((f) => (
            <li key={f.key} className="known small">
              <span className="known-text"><b>{f.name}</b><span className="sub">{f.about}</span></span>
              <button type="button" className="btn small" onClick={() => { setPin({ lat: f.lat, lon: f.lon, error_m: byKind(f.about) }); setLabel(f.name); setHow("place"); setFound(null); }}>Here</button>
            </li>
          ))}
        </ul>
      )}
      <Suspense fallback={<span className="pin-map pic-wait" />}>
        <PinMap pin={pin} dark={dark} p={p} onPick={(lat, lon, zoom) => { setPin({ lat, lon, error_m: byZoom(zoom) }); setHow("map"); setLabel(""); }} />
      </Suspense>
      {pin && (
        <div className="where-sure">
          <span className="mono">{pin.lat.toFixed(6)}, {pin.lon.toFixed(6)}</span>
          <label className="sub">How sure
            <select value={pin.error_m} onChange={(e) => setPin({ ...pin, error_m: Number(e.target.value) })}>
              {SURE.map((s) => <option key={s.m} value={s.m}>{s.label}</option>)}
              {!SURE.some((s) => s.m === pin.error_m) && <option value={pin.error_m}>Within {fmt(pin.error_m)} m</option>}
            </select></label>
          {label && <span className="sub">{label}</span>}
        </div>
      )}
      {gps.folder_missing > 0 && (
        <div className="where-mates">
          <div className="where-mates-head">
            <b>The same place for others of this folder?</b>
            <span className="sub">{fmt(along.size)} of the {fmt(loose.length)} with no place picked</span>
            <button type="button" className="btn small" onClick={() => setAlong(new Set(loose.map((f) => f.id)))} disabled={!loose.length}>Pick all {fmt(loose.length)}</button>
            <button type="button" className="btn small ghost" onClick={() => setAlong(new Set())} disabled={!along.size}>Pick none</button>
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
      {problem && <Problem text={problem} />}
      <span className="add-face-do">
        <button className="btn primary small" onClick={save} disabled={!pin || busy}><Check size={14} aria-hidden />{busy ? "Saving…" : folder ? `Save for ${fmt(along.size + 1)} photos` : "Save"}</button>
        <button className="btn small ghost" onClick={onCancel} disabled={busy}>Cancel</button>
      </span>
    </div>
  );
}
