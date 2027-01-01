import "@/styles/found.css";
import { Check, ChevronDown, EyeOff, Globe, Images, Lock, Map as MapIcon, MapPin, Merge, Sparkles } from "lucide-react";
import { Suspense, lazy, useEffect, useState } from "react";

import { PhotoView } from "@/components/LazyPhotoView";
import { PlacePick } from "@/components/PlacePick";
import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, type Palette } from "@/lib/hooks";

const PinMap = lazy(() => import("@/components/PinMap"));

export type Name = { name: string; why: string; kind?: string; join?: number; metres?: number };
export type Group = {
  key: string; lat: number; lon: number; spread_m: number; photos: number; by_hand: number; days: number; town?: string;
  first: string | null; last: string | null; folders: { path: string; photos: number }[]; previews: number[]; names: Name[]; points: [number, number][];
};
export type SavedCount = { id: number; name: string; photos: number; previews: number[]; near: number; near_previews: number[] };
export type Found = { saved: SavedCount[]; groups: Group[]; groups_total: number; in_groups: number; near_total: number; lone: number; spot_m: number; near_m: number };
type Hit = { name: string; about: string; metres: number };
type Online = { address: string; town: string; osm: Hit[]; wikidata: Hit[]; problems: string[] };
type Mine = { id: number; name: string; lat: number; lon: number };

export const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const PAGE = 5;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const day = (d: string) => `${Number(d.slice(8, 10))} ${MONTHS[Number(d.slice(5, 7)) - 1]} ${d.slice(0, 4)}`;

export const photosAt = (at: string, name: string) => `#/photos?at=${encodeURIComponent(at)}&atname=${encodeURIComponent(name)}`;
const metres = (a: { lat: number; lon: number }, b: { lat: number; lon: number }) =>
  Math.hypot((b.lat - a.lat) * 111320, (b.lon - a.lon) * 111320 * Math.cos(((a.lat + b.lat) / 2) * Math.PI / 180));

/** When: one day, days of one month, or years. */
export function when(first: string | null, last: string | null) {
  if (!first) return "";
  if (!last || first === last) return day(first);
  if (first.slice(0, 7) === last.slice(0, 7)) return `${Number(first.slice(8, 10))}–${day(last)}`;
  return first.slice(0, 4) === last.slice(0, 4) ? `${day(first).replace(/ \d{4}$/, "")} – ${day(last)}` : `${first.slice(0, 4)} – ${last.slice(0, 4)}`;
}

/** A few of the photos; a tap opens them all in the card. */
export function Previews({ ids, total, onOpen, open }: { ids: number[]; total: number; onOpen: () => void; open: boolean }) {
  if (!ids.length) return <span className="found-previews none" aria-hidden />;
  const more = total - ids.length;
  return (
    <button type="button" className="found-previews" onClick={onOpen} aria-expanded={open} title={`See the ${fmt(total)} photos here`}>
      {ids.map((id) => <img key={id} src={`/api/v1/files/${id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={64} height={64} />)}
      {more > 0 && <span className="found-more">+{fmt(more)}</span>}
    </button>
  );
}

/** The photos of a spot, each ticked (all of them at first, those not shown too): untick the ones taken
 * elsewhere. onIds: the ticked ids, or null for all of them. */
export function PhotoPick({ at, total: guessed, label, onIds }: { at: string; total: number; label: string; onIds?: (ids: number[] | null) => void }) {
  // How many there are now, as the list is read (the count given may be older: another place set since).
  const [total, setTotal] = useState(guessed);
  const [files, setFiles] = useState<{ id: number; name: string; date: string | null }[]>([]);
  const [all, setAll] = useState<number[]>([]);
  const [off, setOff] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [viewing, setViewing] = useState<number | null>(null);
  const page = (offset: number) => {
    setBusy(true);
    request<{ total: number; files: { id: number; name: string; date: string | null }[] }>(`/library/files?at=${encodeURIComponent(at)}&sort=date&offset=${offset}&limit=48`)
      .then((r) => { setTotal(r.total); setFiles((old) => (offset ? [...old, ...r.files] : r.files)); }, () => undefined).finally(() => setBusy(false));
  };
  useEffect(() => {
    setOff(new Set()); page(0);
    if (onIds) request<{ ids: number[] }>(`/library/files?at=${encodeURIComponent(at)}&limit=0`).then((r) => setAll(r.ids), () => undefined);
  }, [at]); // eslint-disable-line react-hooks/exhaustive-deps
  // Always the ids as shown and ticked: never "all of them" left to the server, whose list may have changed.
  useEffect(() => { onIds?.(all.length ? all.filter((i) => !off.has(i)) : null); }, [off, all]); // eslint-disable-line react-hooks/exhaustive-deps
  const flip = (id: number) => { const n = new Set(off); if (n.has(id)) n.delete(id); else n.add(id); setOff(n); };
  return (
    <div className="found-photos">
      <p className="found-photos-head"><b>{onIds ? `${fmt(total - off.size)} of ${fmt(total)} picked` : `${fmt(total)} photos`}</b>
        <span className="sub">{onIds ? "tap a photo to open it, untick the ones taken elsewhere" : "tap a photo to open it"}</span>
        <a className="link-btn" href={photosAt(at, label)} target="_blank" rel="noopener">Open them in Photos (new tab)</a></p>
      <ul className="found-grid">
        {files.map((f) => (
          <li key={f.id} className={off.has(f.id) ? "off" : undefined}>
            <button type="button" className="found-open" onClick={() => setViewing(f.id)} title={`${f.name}${f.date ? `, ${f.date}` : ""}`} aria-label={`Open ${f.name}`}>
              <img src={`/api/v1/files/${f.id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={96} height={96} /></button>
            {onIds && <label className="found-tick"><input type="checkbox" checked={!off.has(f.id)} onChange={() => flip(f.id)} aria-label={`${f.name}: taken here`} /></label>}
          </li>
        ))}
      </ul>
      {files.length < total && <button type="button" className="btn small ghost" disabled={busy} onClick={() => page(files.length)}>Show {fmt(Math.min(48, total - files.length))} more</button>}
      {viewing !== null && <PhotoView fileId={viewing} list={files.map((f) => ({ file_id: f.id }))} onClose={() => setViewing(null)} />}
    </div>
  );
}

/** Names for a point: those given (folders, lab2's map), then, only when asked, the internet's. */
export function NameChips({ local, lat, lon, chosen, onChoose, onlineUrl }: {
  local: { name: string; why: string; kind?: string }[]; lat: number; lon: number; chosen: string; onChoose: (n: string, kind?: string) => void; onlineUrl?: string;
}) {
  const [online, setOnline] = useState<Online | "asking" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const ask = async () => {
    setOnline("asking"); setProblem(null);
    try {
      const r = await request<{ online: Online }>(onlineUrl ?? `/places/found/online?lat=${lat}&lon=${lon}`);
      setOnline(r.online);
    } catch (e) { setOnline(null); setProblem(said(e)); }
  };
  const hits = online && online !== "asking" ? [...online.osm, ...online.wikidata].filter((h, i, a) => h.name && a.findIndex((x) => x.name === h.name) === i) : [];
  const chip = (n: { name: string; why: string; kind?: string }) => (
    <button key={n.name} type="button" className={`found-name-chip${chosen === n.name ? " on" : ""}`} aria-pressed={chosen === n.name} onClick={() => onChoose(n.name, n.kind)}>
      <span>{n.name}</span><span className="sub">{n.why}</span></button>
  );
  return (
    <div className="found-names-box">
      <p className="found-label">Suggested names <span className="sub">from the folder and lab2&apos;s own map: tap one to use it</span></p>
      <div className="found-names">{local.length ? local.map(chip) : <span className="sub">None from the folder or the map.</span>}</div>
      {online === null && (
        <button type="button" className="btn small ghost found-online" onClick={() => void ask()} title="Asks OpenStreetMap and Wikipedia what is at this point">
          <Globe size={14} aria-hidden />Look it up on the internet</button>
      )}
      {online === null && <span className="sub">Sends only this point to OpenStreetMap and Wikipedia, nothing else.</span>}
      {online === "asking" && <p className="sub">Asking OpenStreetMap and Wikipedia…</p>}
      {online && online !== "asking" && (<>
        <p className="found-label">From the internet <span className="sub">OpenStreetMap and Wikipedia{online.address ? `: ${online.address}` : ""}</span></p>
        <div className="found-names">{hits.length ? hits.map((h) => chip({ name: h.name, why: `${h.about || "a place"}${h.metres ? `, ${fmt(h.metres)} m` : ""}` }))
          : <span className="sub">Nothing named there.</span>}</div>
        {online.problems.length > 0 && <p className="sub">{online.problems.join(" ")}</p>}
      </>)}
      {problem && <Problem text={problem} />}
    </div>
  );
}

/** Places: the spots the photos were taken at that none of your places is near, grouped (a home whose GPS
 * wanders is one), the most photos first. Saved, a spot is one point and its photos are set to it. */
export function FoundPlaces({ data, mine, dark, p, onSaved }: { data: Found | null; mine: Mine[]; dark: boolean; p: Palette; onSaved: (text: string) => void }) {
  const [more, setMore] = useState<Group[]>([]);
  const [asking, setAsking] = useState(false);
  const [open, setOpen] = useState(true);
  useEffect(() => setMore([]), [data]);
  if (!data || data.groups.length === 0) return null;
  const groups = [...data.groups, ...more];
  const next = async () => {
    setAsking(true);
    try { const r = await request<Found>(`/places/found?offset=${groups.length}&limit=${PAGE}`); setMore([...more, ...r.groups]); } catch { /* the button stays */ } finally { setAsking(false); }
  };
  return (
    <section className="found-places" aria-labelledby="found-h">
      <button type="button" className="found-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <Sparkles size={18} aria-hidden />
        <span className="found-head-text"><h2 id="found-h">Spots in your photos with no name yet <span className="n">{fmt(data.groups_total)}</span></h2>
          <span className="sub">{fmt(data.in_groups)} photos, taken where none of your places is. Photos within {data.spot_m} m of each other are one spot.</span></span>
        <ChevronDown size={18} aria-hidden className={`found-chev${open ? " turned" : ""}`} />
      </button>
      {open && (<>
        <ul className="found-list">{groups.map((g) => <FoundCard key={g.key} g={g} mine={mine} dark={dark} p={p} onDone={onSaved} />)}</ul>
        {data.groups_total > groups.length && <button type="button" className="btn small found-next" onClick={() => void next()} disabled={asking} aria-busy={asking}>
          {asking ? "Reading lab2's map…" : `Show ${fmt(Math.min(PAGE, data.groups_total - groups.length))} more of the ${fmt(data.groups_total - groups.length)} left`}</button>}
      </>)}
    </section>
  );
}

function FoundCard({ g, mine, dark, p, onDone }: { g: Group; mine: Mine[]; dark: boolean; p: Palette; onDone: (text: string) => void }) {
  const first = g.names.find((n) => !n.join);
  const [name, setName] = useState(first?.name ?? "");
  const [priv, setPriv] = useState(first?.kind === "home");
  const [point, setPoint] = useState({ lat: g.lat, lon: g.lon });
  const [moved, setMoved] = useState(false);
  const [show, setShow] = useState<"map" | "photos" | null>(null);
  const [ids, setIds] = useState<number[] | null>(null);
  const [join, setJoin] = useState<number | "">(g.names.find((n) => n.join)?.join ?? "");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const count = ids ? ids.length : g.photos;
  const near = mine.map((m) => ({ ...m, d: metres(m, g) })).sort((a, b) => a.d - b.d);
  const act = async (what: () => Promise<string>) => {
    setBusy(true); setProblem(null);
    try { onDone(await what()); } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  const save = () => act(async () => {
    const made = await post<{ name: string; photos: number }>("/places/found/save", { key: g.key, name: name.trim(), private: priv, kind: priv ? "home" : "", ...point, ...(ids ? { ids } : {}) });
    return `Saved ${made.name}; its ${fmt(made.photos)} photos are set to it. History can undo it.`;
  });
  const add = () => act(async () => {
    const r = await post<{ name: string; photos: number }>(`/places/${join}/assign`, { from: `g${g.key}`, ...(ids ? { ids } : {}) });
    return `${fmt(r.photos)} photos set to ${r.name}. History can undo it.`;
  });
  return (
    <li className="found-card">
      <div className="found-top">
        <Previews ids={g.previews} total={g.photos} open={show === "photos"} onOpen={() => setShow(show === "photos" ? null : "photos")} />
        <div className="found-what">
          <p className="found-title"><b>{fmt(g.photos)} photos</b>{g.town ? <span> in {g.town}</span> : null}</p>
          <p className="sub">{[when(g.first, g.last), g.days > 1 ? `${fmt(g.days)} days` : "",
            g.by_hand === g.photos ? "placed by hand" : g.by_hand ? `${fmt(g.by_hand)} placed by hand, the others by the camera` : "the camera's GPS",
            `spread over ${fmt(g.spread_m)} m`].filter(Boolean).join(" · ")}</p>
          <p className="sub found-folder">{g.folders.map((f) => f.path).join(" · ")}</p>
          <div className="found-toggles">
            <button type="button" className={`btn small${show === "map" ? " primary" : ""}`} aria-expanded={show === "map"} onClick={() => setShow(show === "map" ? null : "map")}><MapIcon size={14} aria-hidden />Map</button>
            <button type="button" className={`btn small${show === "photos" ? " primary" : ""}`} aria-expanded={show === "photos"} onClick={() => setShow(show === "photos" ? null : "photos")}><Images size={14} aria-hidden />Photos ({fmt(count)})</button>
          </div>
        </div>
      </div>
      {show === "map" && (
        <div className="found-map">
          <Suspense fallback={<span className="pin-map pic-wait" />}>
            <PinMap pin={{ ...point, error_m: 10 }} dots={g.points} dark={dark} p={p} label="Map: the photos' points, and the place's pin" onPick={(lat, lon) => { setPoint({ lat, lon }); setMoved(true); }} />
          </Suspense>
          <p className="sub found-map-key">The small dots are where each photo says it was taken; the pin is where the place will be.
            A tap shows a point and its coordinates, to copy; it moves nothing. To put the place at the exact spot (the door of the house, the lighthouse),
            drag the pin, or tap the spot and press Move the pin here.</p>
          {moved && <p className="found-moved" role="status"><b>Pin moved {fmt(Math.round(metres({ lat: g.lat, lon: g.lon }, point)))} m</b>
            <span className="sub mono">{point.lat.toFixed(6)}, {point.lon.toFixed(6)}</span>
            <button type="button" className="btn small ghost" onClick={() => { setPoint({ lat: g.lat, lon: g.lon }); setMoved(false); }}>Put it back</button></p>}
        </div>
      )}
      {show === "photos" && <PhotoPick at={`g${g.key}`} total={g.photos} label={name || "this spot"} onIds={setIds} />}
      <div className="found-steps">
        <div className="found-step">
          <p className="found-step-title">Save it as a new place</p>
          <NameChips local={g.names.filter((n) => !n.join)} lat={point.lat} lon={point.lon} chosen={name} onChoose={(n, kind) => { setName(n); if (kind === "home") setPriv(true); }} />
          <div className="found-do">
            <input className="found-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Its name: Home in …, Cap …" maxLength={80} aria-label="The place's name"
              onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) void save(); }} />
            <label className="found-check" title="A home: only its town and country go into the photos"><input type="checkbox" checked={priv} onChange={(e) => setPriv(e.target.checked)} /><Lock size={13} aria-hidden />Private (a home)</label>
            <button type="button" className="btn small primary" disabled={busy || !name.trim() || count === 0} onClick={() => void save()}><Check size={14} aria-hidden />Save, set {fmt(count)} photos to it</button>
          </div>
        </div>
        {near.length > 0 && (
          <div className="found-step">
            <p className="found-step-title">Or add them to one of your places</p>
            <div className="found-do">
              <PlacePick places={mine} lat={g.lat} lon={g.lon} value={join === "" ? null : { id: join }} onChange={(x) => setJoin(x && "id" in x ? x.id : "")} allowNew={false} />
              <button type="button" className="btn small" disabled={busy || join === "" || count === 0} onClick={() => void add()}><Merge size={14} aria-hidden />{join === "" ? "Pick one of your places" : `Set ${fmt(count)} photos to ${mine.find((m) => m.id === join)?.name ?? "it"}`}</button>
            </div>
          </div>
        )}
        <p className="sub found-note"><MapPin size={12} aria-hidden /> Each photo then has the place&apos;s point, exactly. What it had stays in its own history of places, and History can undo it. Written into the files in step 7.</p>
      </div>
      <div className="found-foot">
        <button type="button" className="btn small ghost" disabled={busy} title="A road, a stop on the way: not offered again"
          onClick={() => void act(async () => { await post("/places/found/dismiss", { key: g.key }); return "That spot won't be offered again."; })}><EyeOff size={14} aria-hidden />Not a place: hide it</button>
      </div>
      {problem && <Problem text={problem} />}
    </li>
  );
}
