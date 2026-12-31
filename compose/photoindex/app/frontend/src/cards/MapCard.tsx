import "@/styles/mapcard.css";
import { Clapperboard, ImageOff, MapPin, X } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";

import { Problem, Skeleton } from "@/components/ui";
import { Seg } from "@/components/ViewPicker";
import type { Places, Spots } from "@/lib/api";
import { ApiError, post, request } from "@/lib/api";
import { fmt, useData, type Palette } from "@/lib/hooks";
import { CopyPath, useCopyRoot } from "@/components/Actions";
import type { Kind, MapHandle } from "@/components/StreetMap";

type SpotFile = { id: number; kind: "photo" | "video"; name: string; path: string; date: string | null };

/** A small picture that says so when it can't be had, and tries once more a few seconds later. */
export function Thumb({ file, root, picked, onPick }: { file: SpotFile; root: string; picked?: boolean; onPick?: () => void }) {
  const [tries, setTries] = useState(0);
  const [state, setState] = useState<"loading" | "ok" | "failed">("loading");
  const src = `/api/v1/files/${file.id}/thumb.jpg${tries ? `?try=${tries}` : ""}`;
  const failed = () => {
    if (tries < 1) window.setTimeout(() => { setTries(tries + 1); setState("loading"); }, 4000);
    else setState("failed");
  };
  return (
    <figure className={`thumb ${state}`} title={`${file.name}${file.date ? ` · ${file.date}` : ""}`}>
      {state === "failed" ? <span className="no-pic"><ImageOff size={18} aria-hidden />Not readable</span>
        : <img src={src} alt={file.name} loading="lazy" decoding="async" onLoad={() => setState("ok")} onError={failed} />}
      {file.kind === "video" && <span className="kind" aria-label="Video"><Clapperboard size={12} aria-hidden /></span>}
      <span className="copy-on"><CopyPath path={file.path} root={root} /></span>
      {onPick && <input type="checkbox" className="thumb-pick" checked={!!picked} onChange={onPick} aria-label={`${file.name}: taken at this place`} />}
    </figure>
  );
}

/** Every photo and video of one spot, 24 at a time. */
function SpotFiles({ lon, lat, level, kind }: { lon: number; lat: number; level: string; kind: string }) {
  const [files, setFiles] = useState<SpotFile[]>([]);
  const [total, setTotal] = useState(0);
  const [busy, setBusy] = useState(false);
  const [joining, setJoining] = useState(false);
  const [off, setOff] = useState<Set<number>>(new Set());
  const flip = (id: number) => { const n = new Set(off); if (n.has(id)) n.delete(id); else n.add(id); setOff(n); };
  const root = useCopyRoot();
  const load = async (offset: number) => {
    setBusy(true);
    try {
      const r = await request<{ total: number; files: SpotFile[] }>(`/places/spot?lon=${lon}&lat=${lat}&precision=${level}&kind=${kind}&offset=${offset}&limit=24`);
      setTotal(r.total);
      setFiles((old) => (offset ? [...old, ...r.files] : r.files));
    } finally { setBusy(false); }
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { setFiles([]); load(0); }, [lon, lat, level, kind]);
  return (
    <>
      <div className="thumbs">{files.map((f) => <Thumb key={f.id} file={f} root={root} picked={!off.has(f.id)} onPick={joining ? () => flip(f.id) : undefined} />)}</div>
      {files.length < total && <button onClick={() => load(files.length)} disabled={busy}>Show {fmt(Math.min(24, total - files.length))} more of {fmt(total - files.length)}</button>}
      {!joining ? (
        <button type="button" className="btn small" onClick={() => setJoining(true)} title="Set these photos to one of your places, or to a new one: each then has its point, exactly"><MapPin size={14} aria-hidden />Set them to a place…</button>
      ) : (
        <SpotToPlace lon={lon} lat={lat} level={level} kind={kind} total={total} off={off} onClose={() => { setJoining(false); setOff(new Set()); }} />
      )}
    </>
  );
}

type Mine = { id: number; name: string; lat: number; lon: number };

/** The photos of a spot (all but the unticked) set to one of one's places, or to a new one made here at the
 * spot: each then has the place's point, exactly (the History can undo it). */
function SpotToPlace({ lon, lat, level, kind, total, off, onClose }: { lon: number; lat: number; level: string; kind: string; total: number; off: Set<number>; onClose: () => void }) {
  const mine = useData<Mine[]>("/saved-places?q=", 60_000).data ?? [];
  const near = useMemo(() => mine.map((m) => ({ ...m, d: Math.hypot((m.lat - lat) * 111320, (m.lon - lon) * 111320 * Math.cos(lat * Math.PI / 180)) })).sort((a, b) => a.d - b.d), [mine, lat, lon]);
  const [to, setTo] = useState<number | "new" | "">("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const go = async () => {
    setBusy(true); setProblem(null);
    try {
      const ids: number[] = [];
      for (let offset = 0; offset < total; offset += 200) {
        const r = await request<{ files: SpotFile[] }>(`/places/spot?lon=${lon}&lat=${lat}&precision=${level}&kind=${kind}&offset=${offset}&limit=200`);
        ids.push(...r.files.map((f) => f.id).filter((i) => !off.has(i)));
      }
      const place = to === "new" ? (await post<{ id: number }>("/saved-places", { name: name.trim(), lat, lon, error_m: 10, or_use: true })).id : Number(to);
      const r = await post<{ name: string; photos: number }>(`/places/${place}/assign`, { ids });
      setSaid(`${fmt(r.photos)} photos set to ${r.name}. History can undo it.`);
    } catch (e) { setProblem(e instanceof ApiError ? e.message : "Something went wrong."); } finally { setBusy(false); }
  };
  if (said) return <p className="note" role="status">{said} <button type="button" className="link-btn" onClick={onClose}>Close</button></p>;
  return (
    <div className="spot-to-place" role="group" aria-label="Set these photos to a place">
      <b>Set {fmt(total - off.size)} photos to a place</b>
      <span className="sub">Untick the ones taken elsewhere. Each then has the place&apos;s point, exactly; what it had stays in its own history of places.</span>
      <select value={to} onChange={(e) => setTo(e.target.value === "new" ? "new" : e.target.value ? Number(e.target.value) : "")} aria-label="Which place">
        <option value="">Pick a place (nearest first)…</option>
        <option value="new">A new place, here…</option>
        {near.map((m) => <option key={m.id} value={m.id}>{m.name} · {m.d < 1000 ? `${fmt(Math.round(m.d))} m` : `${fmt(Math.round(m.d / 1000))} km`}</option>)}
      </select>
      {to === "new" && <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Its name: Home in …, Cap …" maxLength={80} aria-label="The new place's name" />}
      {problem && <Problem text={problem} />}
      <span className="spot-to-place-do">
        <button type="button" className="btn small primary" disabled={busy || to === "" || (to === "new" && !name.trim()) || total - off.size === 0} onClick={() => void go()}>{busy ? "Setting…" : "Set them"}</button>
        <button type="button" className="btn small ghost" onClick={onClose} disabled={busy}>Cancel</button>
      </span>
    </div>
  );
}

// The map library is big: it loads only with this card.
const StreetMap = lazy(() => import("@/components/StreetMap"));

export function MapCard({ p, dark }: { p: Palette; dark: boolean }) {
  const places = useData<Places>("/places", 300_000);
  const spots = useData<Spots>("/places/spots", 300_000);
  const [kind, setKind] = useState<Kind>("all");
  const [approx, setApprox] = useState(true);
  const [selected, setSelected] = useState<number | null>(null);
  const map = useRef<MapHandle>(null);
  // The map's code (1 MB) and its drawing start only when the card comes near the screen, or when the page opens on it.
  const box = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(() => location.hash === "#map");
  useEffect(() => {
    if (near || !box.current) return;
    const watch = new IntersectionObserver((seen) => { if (seen.some((e) => e.isIntersecting)) setNear(true); }, { rootMargin: "800px 0px" });
    watch.observe(box.current);
    return () => watch.disconnect();
  }, [near]);
  const value = (x: { photos: number; videos: number }) => (kind === "photos" ? x.photos : kind === "videos" ? x.videos : x.photos + x.videos);
  const top = useMemo(() => (places.data?.top ?? []).filter((t) => value(t) > 0).sort((a, b) => value(b) - value(a)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [places.data, kind]);
  const spot = selected != null ? spots.data?.spots[selected] : null;
  const error = places.error ?? spots.error;
  return (
    <section id="map" className="card" aria-labelledby="maph">
      <div className="head">
        <div><h2 id="maph">Where they were taken</h2>
          <div className="sub">{places.data ? `${fmt(places.data.with_place)} photos and videos with a place, around ${fmt(places.data.places)} towns. ` : ""}Scroll or pinch to zoom down to the street; click a circle to open it.</div>
        </div>
        <div className="tools">
          <Seg label="Show" value={kind} onChange={setKind} options={[["all", "All"], ["photos", "Photos"], ["videos", "Videos"]] as const} />
          <button aria-pressed={approx} onClick={() => setApprox(!approx)}>{approx ? "Approximate shown" : "Approximate hidden"}</button>
        </div>
      </div>
      {error ? <Problem text={error} /> : (
        <div className="row">
          <div className="map-wrap" ref={box}>
            {spots.data && near ? (
              <Suspense fallback={<Skeleton height={580} />}>
                <StreetMap ref={map} spots={spots.data.spots} towns={spots.data.towns} kind={kind} approx={approx} dark={dark} p={p} onSelect={setSelected} />
              </Suspense>
            ) : <Skeleton height={580} />}
          </div>
          <div className="side">
            {spot ? (
              <>
                <div className="head" style={{ margin: 0 }}>
                  <b style={{ fontSize: "var(--text-base)" }}>{spots.data!.towns[spot[9]] || "This place"}</b>
                  <button onClick={() => setSelected(null)} aria-label="Back to the top places" style={{ width: 40, padding: 0, justifyContent: "center" }}><X size={18} aria-hidden /></button>
                </div>
                <div className="sub">
                  {fmt(spot[2])} photos · {fmt(spot[3])} videos{spot[6] ? (spot[6] === spot[7] ? ` · ${spot[6]}` : ` · ${spot[6]}–${spot[7]}`) : ""}<br />
                  {spot[4] === "exact" ? "Taken right here, within about 10 m." : `Approximate: somewhere within about ${fmt((spot[5] ?? 0) / 1000)} km (the orange circle).`}
                </div>
                <SpotFiles lon={spot[0]} lat={spot[1]} level={spot[4]} kind={kind} />
              </>
            ) : (
              <>
                <b>Top places</b>
                <div className="list" style={{ maxHeight: "none", flex: 1 }}>
                  {top.map((t) => (
                    <button key={t.name} onClick={() => { if (!map.current?.showPlace(t.name)) map.current?.flyTo(t.lon, t.lat, 13); }} title="Show it on the map">
                      <span>{t.name}</span><b className="n">{fmt(value(t))}</b>
                    </button>
                  ))}
                </div>
                <span className="note">Orange circles are approximate places, as big as their precision. The map is stored on lab2 and nothing is asked of any other server, so where your photos were taken never leaves home. Town names: GeoNames. Map: © OpenStreetMap, Protomaps.</span>
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
