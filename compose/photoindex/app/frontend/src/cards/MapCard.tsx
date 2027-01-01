import "@/styles/mapcard.css";
import { ArrowUp, Clapperboard, Copy, ImageOff, MapPin, X } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";

import { Problem, Skeleton } from "@/components/ui";
import { Seg } from "@/components/ViewPicker";
import type { Places, Spot, Spots } from "@/lib/api";
import { PlacePick, type Mine, type Picked } from "@/components/PlacePick";
import { Toast, type Toasted } from "@/components/Toast";
import { ApiError, post, request } from "@/lib/api";
import { fmt, useData, type Palette } from "@/lib/hooks";
import { CopyPath, copyText, useCopyRoot } from "@/components/Actions";
import { PhotoView } from "@/components/LazyPhotoView";
import type { Kind, MapHandle } from "@/components/StreetMap";

type SpotFile = { id: number; kind: "photo" | "video"; name: string; path: string; date: string | null };

/** A small picture that says so when it can't be had, and tries once more a few seconds later. */
export function Thumb({ file, root, picked, onPick, onOpen }: { file: SpotFile; root: string; picked?: boolean; onPick?: () => void; onOpen?: () => void }) {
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
        : onOpen ? <button type="button" className="thumb-open" onClick={onOpen} aria-label={`Open ${file.name}`}>
          <img src={src} alt="" loading="lazy" decoding="async" onLoad={() => setState("ok")} onError={failed} /></button>
        : <img src={src} alt={file.name} loading="lazy" decoding="async" onLoad={() => setState("ok")} onError={failed} />}
      {file.kind === "video" && <span className="kind" aria-label="Video"><Clapperboard size={12} aria-hidden /></span>}
      <span className="copy-on"><CopyPath path={file.path} root={root} /></span>
      {onPick && <input type="checkbox" className="thumb-pick" checked={!!picked} onChange={onPick} aria-label={`${file.name}: taken at this place`} />}
    </figure>
  );
}

/** Every photo and video of one spot, 24 at a time. */
function SpotFiles({ lon, lat, level, kind, onSet }: { lon: number; lat: number; level: string; kind: string; onSet: (t: Toasted) => void }) {
  const [files, setFiles] = useState<SpotFile[]>([]);
  const [total, setTotal] = useState(0);
  const [busy, setBusy] = useState(false);
  const [joining, setJoining] = useState(false);
  const [off, setOff] = useState<Set<number>>(new Set());
  const flip = (id: number) => { const n = new Set(off); if (n.has(id)) n.delete(id); else n.add(id); setOff(n); };
  const root = useCopyRoot();
  const [viewing, setViewing] = useState<number | null>(null);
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
      <div className="thumbs">{files.map((f) => <Thumb key={f.id} file={f} root={root} picked={!off.has(f.id)} onPick={joining ? () => flip(f.id) : undefined}
        onOpen={() => setViewing(f.id)} />)}</div>
      {viewing !== null && <PhotoView fileId={viewing} list={files.map((f) => ({ file_id: f.id }))} onClose={() => setViewing(null)} onChanged={() => void load(0)} />}
      {files.length < total && <button onClick={() => load(files.length)} disabled={busy}>Show {fmt(Math.min(24, total - files.length))} more of {fmt(total - files.length)}</button>}
      {!joining ? (
        <button type="button" className="btn small" onClick={() => setJoining(true)} title="Set these photos to one of your places, or to a new one: each then has its point, exactly"><MapPin size={14} aria-hidden />Set them to a place…</button>
      ) : (
        <SpotToPlace lon={lon} lat={lat} level={level} kind={kind} total={total} off={off} onClose={() => { setJoining(false); setOff(new Set()); }} onSet={onSet} />
      )}
    </>
  );
}

/** The photos of a spot (all but the unticked) set to one of one's places, or to a new one made here at the
 * spot: each then has the place's point, exactly (the History can undo it). Done, the map is read again. */
function SpotToPlace({ lon, lat, level, kind, total, off, onClose, onSet }: {
  lon: number; lat: number; level: string; kind: string; total: number; off: Set<number>; onClose: () => void; onSet: (t: Toasted) => void;
}) {
  const mine = useData<Mine[]>("/saved-places?q=", 60_000).data ?? [];
  const [to, setTo] = useState<Picked>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const count = total - off.size;
  const ready = to !== null && ("id" in to || to.new.trim() !== "") && count > 0;
  const go = async () => {
    if (!to) return;
    setBusy(true); setProblem(null);
    try {
      const ids: number[] = [];
      for (let offset = 0; offset < total; offset += 200) {
        const r = await request<{ files: SpotFile[] }>(`/places/spot?lon=${lon}&lat=${lat}&precision=${level}&kind=${kind}&offset=${offset}&limit=200`);
        ids.push(...r.files.map((f) => f.id).filter((i) => !off.has(i)));
      }
      const place = "new" in to ? (await post<{ id: number }>("/saved-places", { name: to.new.trim(), lat, lon, error_m: 10, or_use: true })).id : to.id;
      const r = await post<{ name: string; photos: number; change?: number | null }>(`/places/${place}/assign`, { ids });
      onSet({ text: `${fmt(r.photos)} ${r.photos === 1 ? "photo" : "photos"} set to ${r.name}.`, change: r.change });
    } catch (e) { setProblem(e instanceof ApiError ? e.message : "Something went wrong."); setBusy(false); }
  };
  return (
    <div className="spot-to-place" role="group" aria-label="Set these photos to a place">
      <b>Set {fmt(count)} {count === 1 ? "photo" : "photos"} to a place</b>
      <span className="sub">Untick above the ones taken elsewhere. Each then has the place&apos;s point; its GPS tags are not removed, and what it had stays in its history of places.</span>
      <PlacePick places={mine} lat={lat} lon={lon} value={to} onChange={setTo} />
      {problem && <Problem text={problem} />}
      <span className="spot-to-place-do">
        <button type="button" className="btn small primary" disabled={busy || !ready} onClick={() => void go()}>
          {busy ? "Setting…" : to && "id" in to ? `Set ${fmt(count)} to ${mine.find((m) => m.id === to.id)?.name ?? "it"}` : to ? `Keep the new place, set ${fmt(count)}` : "Pick a place first"}</button>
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
  // The spot itself, not its place in the list: the list is read again (after a set, every 5 minutes).
  const [spot, setSelected] = useState<Spot | null>(null);
  const [toast, setToast] = useState<Toasted | null>(null);
  const [copied, setCopied] = useState(false);
  const side = useRef<HTMLDivElement>(null);
  const again = () => { spots.reload(); places.reload(); };
  // On a phone the photos are under the map: a spot chosen, they come into view (and Back to the map goes up).
  const choose = (s: Spot | null) => {
    setSelected(s); setCopied(false);
    if (s && window.matchMedia("(max-width: 900px)").matches) window.setTimeout(() => side.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
  };
  const toMap = () => box.current?.scrollIntoView({ behavior: "smooth", block: "center" });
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
  const error = places.error ?? spots.error;
  return (
    <section id="map" className="card" aria-labelledby="maph">
      <div className="head">
        <div><h2 id="maph">Where they were taken</h2>
          <div className="sub">{places.data ? `${fmt(places.data.with_place)} photos and videos with a place, around ${fmt(places.data.places)} towns. ` : ""}Pinch or scroll to zoom down to the street; tap a circle to see its photos, anywhere else to see and copy that point.</div>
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
                <StreetMap ref={map} spots={spots.data.spots} towns={spots.data.towns} kind={kind} approx={approx} dark={dark} p={p} onSelect={(i) => choose(spots.data?.spots[i] ?? null)} />
              </Suspense>
            ) : <Skeleton height={580} />}
          </div>
          <div className="side" ref={side}>
            {spot ? (
              <>
                <div className="head" style={{ margin: 0 }}>
                  <b style={{ fontSize: "var(--text-base)" }}>{spots.data!.towns[spot[9]] || "This place"}</b>
                  <button onClick={() => choose(null)} aria-label="Back to the top places" style={{ width: 40, padding: 0, justifyContent: "center" }}><X size={18} aria-hidden /></button>
                </div>
                <p className="spot-at">
                  <span className="mono">{spot[1].toFixed(6)}, {spot[0].toFixed(6)}</span>
                  <button type="button" className="btn small ghost" onClick={() => copyText(`${spot[1].toFixed(6)}, ${spot[0].toFixed(6)}`).then(() => setCopied(true), () => undefined)}
                    title="Copy the coordinates (latitude, longitude)"><Copy size={14} aria-hidden />{copied ? "Copied ✓" : "Copy"}</button>
                  <button type="button" className="btn small ghost spot-to-map" onClick={toMap}><ArrowUp size={14} aria-hidden />Back to the map</button>
                </p>
                <div className="sub">
                  {fmt(spot[2])} photos · {fmt(spot[3])} videos{spot[6] ? (spot[6] === spot[7] ? ` · ${spot[6]}` : ` · ${spot[6]}–${spot[7]}`) : ""}<br />
                  {spot[4] === "exact" ? "Taken right here, within about 10 m. Tap a photo to open it." : `Approximate: somewhere within about ${fmt((spot[5] ?? 0) / 1000)} km (the orange circle). Tap a photo to open it.`}
                </div>
                <SpotFiles key={`${spot[0]},${spot[1]},${spot[4]}`} lon={spot[0]} lat={spot[1]} level={spot[4]} kind={kind} onSet={(t) => { choose(null); setToast(t); again(); }} />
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
      <Toast toast={toast} above={false} onClose={() => setToast(null)} onUndone={again} />
    </section>
  );
}
