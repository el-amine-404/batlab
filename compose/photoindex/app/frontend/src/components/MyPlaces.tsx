import { Bookmark, Check, Download, ExternalLink, Globe, Lock, MapPin, Pencil, Sparkles, Trash2, Upload, X } from "lucide-react";
import { Suspense, lazy, useEffect, useRef, useState } from "react";

import { Crumbs } from "@/components/Crumbs";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, type Palette } from "@/lib/hooks";

const PinMap = lazy(() => import("@/components/PinMap"));
const PlacesMap = lazy(() => import("@/components/PlacesMap"));

type Place = { id: number; name: string; lat: number; lon: number; error_m: number; used: number; note: string; private: boolean };
type Named = { name: string; about: string; metres: number; url?: string };
type Names = { town: string | null; map: Named[]; online?: { address: string; town: string; osm: Named[]; wikidata: Named[]; problems: string[] } };
type Imported = { added: number; changed: number; same: number; problems: string[]; places: (Place & { what: "new" | "changed" | "same" })[] };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** #/my-places: one's own places (houses, a park, a beach), to find by their name when setting where a photo
 * was taken. Each can be renamed, noted, moved on the map, given a better name from lab2's map, or forgotten;
 * all can be taken away as a file (photo-tools' places.tsv, or JSON) and brought back. */
export function MyPlacesPage({ dark, p }: { dark: boolean; p: Palette }) {
  const [places, setPlaces] = useState<Place[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [q, setQ] = useState("");
  const [importing, setImporting] = useState<{ text: string; preview: Imported } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const load = () => request<Place[]>("/saved-places?q=").then((all) => setPlaces(all.sort((a, b) => a.name.localeCompare(b.name))), (e) => setProblem(said(e)));
  useEffect(() => { void load(); }, []);

  const shown = (places ?? []).filter((x) => !q.trim() || `${x.name} ${x.note}`.toLowerCase().includes(q.trim().toLowerCase()));
  const readFile = async (f: File) => {
    setProblem(null); setNote(null);
    try {
      const text = await f.text();
      setImporting({ text, preview: await post<Imported>("/saved-places/import", { text, dry: true }) });
    } catch (e) { setProblem(said(e)); }
  };
  const confirmImport = async () => {
    if (!importing) return;
    try {
      const done = await post<Imported>("/saved-places/import", { text: importing.text });
      setImporting(null);
      setNote(`${done.added} added, ${done.changed} changed, ${done.same} already the same.`);
      await load();
    } catch (e) { setProblem(said(e)); }
  };

  return (
    <main className="wrap">
      <section className="card my-places" aria-labelledby="my-places-h">
        <Crumbs items={[{ label: "Photos", href: "#/photos" }, { label: "Your places" }]} />
        <div className="my-places-head">
          <div>
            <h1 id="my-places-h"><Bookmark size={20} aria-hidden /> Your places</h1>
            <p className="sub">Houses, a park, a beach: typed by name when saying where a photo was taken. Kept on lab2. A public place&apos;s name
              goes into its photos (step 7); a private one (<Lock size={12} aria-label="the lock" />, a home) gives them only its town and country.</p>
          </div>
          <div className="my-places-tools">
            <a className="btn small" href="/api/v1/saved-places/export?kind=tsv" download="my-places.tsv" title="As photo-tools reads them (places.tsv, with the notes)"><Download size={15} aria-hidden />Export</a>
            <a className="btn small ghost" href="/api/v1/saved-places/export?kind=json" download="my-places.json" title="The same as JSON">JSON</a>
            <button type="button" className="btn small" onClick={() => file.current?.click()} title="From photo-tools' places.tsv, or a file exported here"><Upload size={15} aria-hidden />Import</button>
            <input ref={file} type="file" accept=".tsv,.txt,.json,text/plain,application/json" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void readFile(f); }} />
          </div>
        </div>
        {problem && <Problem text={problem} />}
        {note && <p className="photo-note" role="status"><Check size={14} aria-hidden />{note}<button className="icon-btn" aria-label="Close" onClick={() => setNote(null)}><X size={14} /></button></p>}
        {importing && (
          <div className="add-face my-import" role="region" aria-label="What the file adds">
            <p><b>From the file: {importing.preview.added} new, {importing.preview.changed} changed, {importing.preview.same} already the same.</b>
              <span className="sub"> A place of the same name gets the file&apos;s point and note.</span></p>
            <ul className="my-import-list">
              {importing.preview.places.filter((x) => x.what !== "same").map((x) => <li key={x.name}><span className={`tag ${x.what}`}>{x.what === "new" ? "new" : "changed"}</span> {x.name}
                {x.private && <Lock size={12} aria-label="private" />} <span className="sub">{x.lat.toFixed(5)}, {x.lon.toFixed(5)}</span></li>)}
              {importing.preview.problems.map((x) => <li key={x} className="warn">{x}</li>)}
            </ul>
            <div className="add-face-do">
              <button type="button" className="btn primary small" onClick={confirmImport} disabled={!importing.preview.added && !importing.preview.changed}><Check size={14} aria-hidden />Add them</button>
              <button type="button" className="btn small ghost" onClick={() => setImporting(null)}>Cancel</button>
            </div>
          </div>
        )}
        {!places && !problem && <Skeleton height={240} />}
        {places && places.length > 0 && (
          <div className="my-places-map">
            <Suspense fallback={<span className="pin-map places-map pic-wait" />}>
              <PlacesMap places={shown} dark={dark} p={p} chosen={open} onPick={(id) => {
                setOpen(id);
                window.setTimeout(() => document.getElementById(`my-place-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" }), 80);
              }} />
            </Suspense>
            <p className="sub my-places-key"><span className="dot public" aria-hidden /> Public <span className="dot private" aria-hidden /> Private (a home)
              <span className="my-places-count">{fmt(shown.length)} {shown.length === 1 ? "place" : "places"}{q.trim() ? " found" : ""}; tap one to open it</span></p>
          </div>
        )}
        {places && places.length > 6 && <input className="my-places-q" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search your places" aria-label="Search your places" />}
        {places && places.length === 0 && <p className="empty">No place yet. Save one from a photo&apos;s Place (&ldquo;Save as one of my places&rdquo;), or import photo-tools&apos; places.tsv.</p>}
        {places && (
          <ul className="my-places-list">
            {shown.map((x) => open === x.id
              ? <PlaceEdit key={x.id} place={x} dark={dark} p={p} onDone={(text) => { setOpen(null); if (text) setNote(text); void load(); }} />
              : (
                <li key={x.id} id={`my-place-${x.id}`} className="my-place">
                  {x.private ? <Lock size={18} aria-label="Private" className="my-place-pin private" /> : <MapPin size={18} aria-hidden className="my-place-pin" />}
                  <button type="button" className="my-place-main" onClick={() => setOpen(x.id)} aria-label={`Change ${x.name}`}>
                    <span className="my-place-name">{x.name}</span>
                    {x.note && <span className="my-place-note">{x.note}</span>}
                    <span className="sub n">{x.private ? "Private · " : "Public · "}{x.lat.toFixed(6)}, {x.lon.toFixed(6)}{x.error_m > 15 ? ` · within ${fmt(x.error_m)} m` : ""}{x.used ? ` · used ${fmt(x.used)} ${x.used === 1 ? "time" : "times"}` : ""}</span>
                  </button>
                  <button type="button" className="icon-btn" onClick={() => setOpen(x.id)} aria-label={`Change ${x.name}`} title="Change it"><Pencil size={15} /></button>
                </li>
              ))}
          </ul>
        )}
      </section>
    </main>
  );
}

/** One place open: its name (with names from lab2's map to take), a note, its point on the map. */
function PlaceEdit({ place, dark, p, onDone }: { place: Place; dark: boolean; p: Palette; onDone: (note?: string) => void }) {
  const [name, setName] = useState(place.name);
  const [note, setNote] = useState(place.note);
  const [pin, setPin] = useState({ lat: place.lat, lon: place.lon, error_m: place.error_m });
  const [secret, setSecret] = useState(place.private);
  const [asking, setAsking] = useState(false);
  const [names, setNames] = useState<Names | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { request<Names>(`/saved-places/${place.id}/names`).then(setNames, () => setNames({ town: null, map: [] })); }, [place.id]);
  const town = names?.town?.split(",")[0];
  const save = async () => {
    setBusy(true); setProblem(null);
    try {
      await post(`/saved-places/${place.id}/edit`, { name, note, lat: pin.lat, lon: pin.lon, error_m: pin.error_m, private: secret });
      onDone(`${name} saved.`);
    } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  const forget = async () => {
    if (!window.confirm(`Forget “${place.name}”? Photos already set there keep their place.`)) return;
    await post(`/saved-places/${place.id}/delete`, {});
    onDone(`${place.name} forgotten.`);
  };
  const askOnline = async () => {
    setAsking(true);
    try { setNames(await request<Names>(`/saved-places/${place.id}/names?online=1`)); } catch (e) { setProblem(said(e)); } finally { setAsking(false); }
  };
  const townOnline = names?.online?.town || town;
  const withTown = (n: string) => (townOnline && !n.toLowerCase().includes(townOnline.toLowerCase()) ? `${n} – ${townOnline}` : n);
  const online = names?.online;
  const moved = Math.abs(pin.lat - place.lat) > 1e-7 || Math.abs(pin.lon - place.lon) > 1e-7;
  return (
    <li id={`my-place-${place.id}`} className="my-place open">
      <div className="my-place-form">
        <label className="field"><span>Name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} autoFocus /></label>
        <div className="my-place-names" aria-label="Names from lab2's map">
          <span className="sub"><Sparkles size={13} aria-hidden /> On lab2&apos;s map here:</span>
          {!names && <span className="sub">looking…</span>}
          {names?.map.map((m) => <button key={m.name} type="button" className="fchip" onClick={() => setName(withTown(m.name))} title={`${m.about}, ${m.metres} m away`}>{withTown(m.name)}</button>)}
          {names && names.map.length === 0 && <span className="sub">nothing named within 150 m{names.town ? `; the town is ${names.town}` : ""}.</span>}
        </div>
        {online && (
          <div className="my-place-names" aria-label="Names from OpenStreetMap and Wikipedia">
            <span className="sub"><Globe size={13} aria-hidden /> OpenStreetMap and Wikipedia:</span>
            {[...online.osm, ...online.wikidata].map((m) => <button key={`${m.about}${m.name}`} type="button" className="fchip" onClick={() => setName(withTown(m.name))}
              title={`${m.about}${m.metres ? `, ${m.metres} m away` : ""}`}>{withTown(m.name)}<span className="sub"> · {m.metres ? `${m.metres} m` : m.about}</span></button>)}
            {online.osm.length + online.wikidata.length === 0 && <span className="sub">nothing named there.</span>}
            {online.address && <span className="sub my-place-address">Address: {online.address}</span>}
            {online.problems.map((x) => <span key={x} className="sub warn">{x}</span>)}
          </div>
        )}
        <div className="my-place-ask">
          <button type="button" className="btn small" onClick={askOnline} disabled={asking} title="Sends only this point (no name, no photo) to OpenStreetMap and Wikipedia">
            <Globe size={14} aria-hidden />{asking ? "Asking…" : online ? "Ask again" : "Better names online"}</button>
          <a className="btn small ghost" href={`https://www.google.com/maps/search/?api=1&query=${pin.lat.toFixed(6)},${pin.lon.toFixed(6)}`} target="_blank" rel="noreferrer noopener"
            title="Opens Google Maps in this browser, to look by eye; nothing of Google's is kept"><ExternalLink size={14} aria-hidden />See it on Google Maps</a>
          <span className="sub">Only the point is sent{secret ? " (this is a home: send it only if you are fine with that)" : ""}.</span>
        </div>
        <label className="field"><span>Note <span className="sub">(optional: who lived there, which floor…)</span></span>
          <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} /></label>
        <fieldset className="field my-place-privacy">
          <legend>In the photos</legend>
          <label><input type="radio" name={`privacy-${place.id}`} checked={!secret} onChange={() => setSecret(false)} /> <Globe size={14} aria-hidden /> <b>Public</b>
            <span className="sub">a square, a beach, a park: its name goes into the photos</span></label>
          <label><input type="radio" name={`privacy-${place.id}`} checked={secret} onChange={() => setSecret(true)} /> <Lock size={14} aria-hidden /> <b>Private</b>
            <span className="sub">a home: only the town and the country go into the photos</span></label>
        </fieldset>
        <div className="field"><span>Where <span className="sub">(click the map or drag the pin to move it)</span></span>
          <Suspense fallback={<span className="pin-map pic-wait" />}>
            <PinMap pin={pin} dark={dark} p={p} nearZoom={17} onPick={(lat, lon) => setPin({ ...pin, lat, lon })} />
          </Suspense>
          <span className="sub n">{pin.lat.toFixed(6)}, {pin.lon.toFixed(6)}{moved ? " · moved" : ""}</span>
        </div>
        {problem && <Problem text={problem} />}
        <div className="add-face-do">
          <button type="button" className="btn primary small" onClick={save} disabled={busy || !name.trim()}><Check size={14} aria-hidden />{busy ? "Saving…" : "Save"}</button>
          <button type="button" className="btn small ghost" onClick={() => onDone()}>Cancel</button>
          <button type="button" className="btn small ghost danger" onClick={forget}><Trash2 size={14} aria-hidden />Forget it</button>
        </div>
      </div>
    </li>
  );
}
