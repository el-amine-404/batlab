import { Check, Globe, MapPin, RotateCcw, Search, X } from "lucide-react";
import { Suspense, lazy, useEffect, useState } from "react";

import type { Done } from "@/components/History";
import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, palette, useDark } from "@/lib/hooks";

const PinMap = lazy(() => import("@/components/PinMap"));

type At = { lat: number; lon: number; alt: number | null; error_m: number | null; from: "set" | "sidecar" | "file"; how?: string;
  label?: string; at?: string; by?: string; written?: boolean; file: { lat: number; lon: number; error_m: number | null; from: string } | null };
type Gps = { at: At | null; sure: string; city: string; country: string; direction: number | null;
  tags: { file: string; tag: string; value: unknown }[]; folder_missing: number; how: Record<string, string> };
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
const FROM: Record<string, string> = {
  file: "From the photo's own tags (the phone or camera)",
  sidecar: "From its sidecar (.xmp), written by a photo tool",
  set: "Set here",
};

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
            <p><b>{[gps.city, gps.country].filter(Boolean).join(", ") || "A place with no town known here"}</b></p>
            <p className="mono">{at.lat.toFixed(6)}, {at.lon.toFixed(6)}{at.alt != null ? ` · ${fmt(Math.round(at.alt))} m high` : ""}</p>
            <p>{gps.sure}</p>
            <p className="sub">{FROM[at.from]}{at.from === "set" ? `${at.how ? `, ${gps.how[at.how] ?? at.how}` : ""}${at.label ? ` (${at.label})` : ""}, ${at.at?.slice(0, 10)}${at.by ? ` by ${at.by}` : ""}.` : "."}</p>
            {at.from === "set" && <p className="note">{at.written ? "Written into the file since." : "Kept by photoindex: written into the file later, with the names, once that is agreed."}
              {at.file ? ` The file itself says ${at.file.lat.toFixed(5)}, ${at.file.lon.toFixed(5)}.` : " The file itself says nowhere."}</p>}
            {gps.direction != null && <p className="sub">The camera faced {Math.round(gps.direction)}° from north.</p>}
            <span className="add-face-do">
              <button className="btn small" onClick={() => setEditing(true)}><MapPin size={14} aria-hidden />Change it</button>
              {at.from === "set" && <button className="btn small" onClick={back}><RotateCcw size={14} aria-hidden />Back to {at.file ? "the file's own" : "no place"}</button>}
              <button className="btn small ghost" onClick={() => setTags(!tags)} aria-expanded={tags}>{tags ? "Hide" : "Every"} GPS tag ({gps.tags.length})</button>
              <a className="btn small ghost" href={`https://www.openstreetmap.org/?mlat=${at.lat}&mlon=${at.lon}#map=17/${at.lat}/${at.lon}`} target="_blank" rel="noopener noreferrer"
                title="OpenStreetMap, in a new tab: that site then sees this point"><Globe size={14} aria-hidden />Open in OpenStreetMap</a>
            </span>
          </div>
          <Suspense fallback={<span className="pin-map pic-wait" />}><PinMap pin={{ lat: at.lat, lon: at.lon, error_m: at.error_m }} dark={dark} p={p} /></Suspense>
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
  const [folder, setFolder] = useState(false);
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
      const out = await request<Done>(`/photos/${fileId}/gps`, { method: "PUT", body: JSON.stringify({ lat: pin.lat, lon: pin.lon, error_m: pin.error_m, how, label, folder }) });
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
        <label className="where-folder"><input type="checkbox" checked={folder} onChange={(e) => setFolder(e.target.checked)} />
          Also the {fmt(gps.folder_missing)} other {gps.folder_missing === 1 ? "photo or video" : "photos and videos"} of this folder with no place</label>
      )}
      <p className="note">Kept by photoindex (the Map and Health pages count it at once; History can undo it), and written into the file later, with the names, once that is agreed. How sure is saved as GPSHPositioningError, the standard tag.</p>
      {problem && <Problem text={problem} />}
      <span className="add-face-do">
        <button className="btn primary small" onClick={save} disabled={!pin || busy}><Check size={14} aria-hidden />{busy ? "Saving…" : folder ? `Save for ${fmt(gps.folder_missing + 1)}` : "Save"}</button>
        <button className="btn small ghost" onClick={onCancel} disabled={busy}>Cancel</button>
      </span>
    </div>
  );
}
