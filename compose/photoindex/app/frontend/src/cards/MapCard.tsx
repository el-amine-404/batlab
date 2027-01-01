import "@/styles/mapcard.css";
import { ArrowUp, Clapperboard, Copy, ImageOff, MapPin, MousePointerClick, X } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";

import { Problem, Skeleton } from "@/components/ui";
import type { Places, Spot, Spots } from "@/lib/api";
import { PlacePick, type Mine, type Picked } from "@/components/PlacePick";
import { Toast, type Toasted } from "@/components/Toast";
import { ApiError, post } from "@/lib/api";
import { fmt, useData, type Palette } from "@/lib/hooks";
import { CopyPath, copyText, useCopyRoot } from "@/components/Actions";
import { PhotoView } from "@/components/LazyPhotoView";
import type { PlaceMapHandle } from "@/components/PlaceMap";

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

/** A spot of the map as lab2 keys it: its point (rounded as the spots are) and how exact. */
type At = [number, number, string];
const atOf = (s: Spot): At => [s[0], s[1], s[4]];

/** Every photo and video of some spots (one tapped, or the circles picked), 24 at a time, newest first. */
function SpotFiles({ at, total: counted, onSet, joinAtOnce = false }: { at: At[]; total: number; onSet: (t: Toasted) => void; joinAtOnce?: boolean }) {
  const [files, setFiles] = useState<SpotFile[]>([]);
  const [total, setTotal] = useState(counted);
  const [busy, setBusy] = useState(false);
  const [joining, setJoining] = useState(joinAtOnce);
  const [off, setOff] = useState<Set<number>>(new Set());
  const [problem, setProblem] = useState<string | null>(null);
  const flip = (id: number) => { const n = new Set(off); if (n.has(id)) n.delete(id); else n.add(id); setOff(n); };
  const root = useCopyRoot();
  const [viewing, setViewing] = useState<number | null>(null);
  const key = JSON.stringify(at);
  const load = async (offset: number) => {
    setBusy(true); setProblem(null);
    try {
      const r = await post<{ total: number; files: SpotFile[] }>("/places/spots/files", { spots: at, offset, limit: 24 });
      setTotal(r.total);
      setFiles((old) => (offset ? [...old, ...r.files] : r.files));
    } catch (e) { setProblem(e instanceof ApiError ? e.message : "The files couldn't be read."); } finally { setBusy(false); }
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { setFiles([]); setOff(new Set()); if (at.length) void load(0); }, [key]);
  return (
    <>
      {problem && <Problem text={problem} />}
      <div className="thumbs">{files.map((f) => <Thumb key={f.id} file={f} root={root} picked={!off.has(f.id)} onPick={joining ? () => flip(f.id) : undefined}
        onOpen={() => setViewing(f.id)} />)}</div>
      {viewing !== null && <PhotoView fileId={viewing} list={files.map((f) => ({ file_id: f.id }))} onClose={() => setViewing(null)} onChanged={() => void load(0)} />}
      {files.length < total && <button onClick={() => load(files.length)} disabled={busy}>Show {fmt(Math.min(24, total - files.length))} more of {fmt(total - files.length)}</button>}
      {!joining ? (
        <button type="button" className="btn small" onClick={() => setJoining(true)} title="Set these photos to one of your places, or to a new one: each then has its point, exactly"><MapPin size={14} aria-hidden />Set them to a place…</button>
      ) : (
        <SpotToPlace at={at} total={total} off={off} onClose={() => { setJoining(false); setOff(new Set()); }} onSet={onSet} closable={!joinAtOnce} />
      )}
    </>
  );
}

/** The photos of some spots (all but the unticked) set to one of one's places, or to a new one made at the
 * first spot: each then has the place's point, exactly (the History can undo it). Done, the map is read again. */
function SpotToPlace({ at, total, off, onClose, onSet, closable = true }: {
  at: At[]; total: number; off: Set<number>; onClose: () => void; onSet: (t: Toasted) => void; closable?: boolean;
}) {
  const mine = useData<Mine[]>("/saved-places?q=", 60_000).data ?? [];
  const [to, setTo] = useState<Picked>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const count = total - off.size;
  const lat = at.reduce((x, a) => x + a[1], 0) / Math.max(at.length, 1), lon = at.reduce((x, a) => x + a[0], 0) / Math.max(at.length, 1);
  const tooMany = count > MOST_PICKED;
  const ready = to !== null && ("id" in to || to.new.trim() !== "") && count > 0 && !tooMany;
  const go = async () => {
    if (!to) return;
    setBusy(true); setProblem(null);
    try {
      const r0 = await post<{ ids: number[] }>("/places/spots/files", { spots: at, limit: 1, ids: true });
      const ids = r0.ids.filter((i) => !off.has(i));
      const place = "new" in to ? (await post<{ id: number }>("/saved-places", { name: to.new.trim(), lat, lon, error_m: 10, or_use: true })).id : to.id;
      const r = await post<{ name: string; photos: number; change?: number | null }>(`/places/${place}/assign`, { ids });
      onSet({ text: `${fmt(r.photos)} ${r.photos === 1 ? "file" : "files"} set to ${r.name}.`, change: r.change });
      setBusy(false); setTo(null);
    } catch (e) { setProblem(e instanceof ApiError ? e.message : "Something went wrong."); setBusy(false); }
  };
  return (
    <div className="spot-to-place" role="group" aria-label="Set these files to a place">
      <b>Set {fmt(count)} {count === 1 ? "file" : "files"} to a place</b>
      <span className="sub">Untick above the ones taken elsewhere. Each then has the place&apos;s point; its GPS tags are not removed, and what it had stays in its history of places.</span>
      {tooMany && <Problem text={`At most ${fmt(MOST_PICKED)} files at once: unpick some circles.`} />}
      <PlacePick places={mine} lat={lat} lon={lon} value={to} onChange={setTo} />
      {problem && <Problem text={problem} />}
      <span className="spot-to-place-do">
        <button type="button" className="btn small primary" disabled={busy || !ready} onClick={() => void go()}>
          {busy ? "Setting…" : to && "id" in to ? `Set ${fmt(count)} to ${mine.find((m) => m.id === to.id)?.name ?? "it"}` : to ? `Keep the new place, set ${fmt(count)}` : "Pick a place first"}</button>
        {closable && <button type="button" className="btn small ghost" onClick={onClose} disabled={busy}>Cancel</button>}
      </span>
    </div>
  );
}

/** Pick circles: the circles picked, their files, and all of them set to a place at once. */
function PickedPanel({ picked, onUnpick, onDone, onSet }: { picked: Spot[]; onUnpick: () => void; onDone: () => void; onSet: (t: Toasted) => void }) {
  const files = picked.reduce((n, s) => n + s[2] + s[3], 0);
  return (
    <>
      <div className="picked-head">
        <b aria-live="polite">{picked.length ? `${fmt(files)} ${files === 1 ? "file" : "files"} picked, at ${fmt(picked.length)} ${picked.length === 1 ? "spot" : "spots"}` : "Pick circles"}</b>
        <button onClick={onDone} aria-label="Stop picking circles"><X size={18} aria-hidden /></button>
      </div>
      {!picked.length ? (
        <p className="sub">Tap the circles of the map to pick them (a group picks every circle in it), or choose Draw a box and drag round them. Their files then show here, to set them all to one place.</p>
      ) : (
        <>
          <span className="picked-do">
            <button type="button" className="btn small ghost" onClick={onUnpick}>Unpick all</button>
            {picked.length > MOST_SPOTS && <span className="note">At most {fmt(MOST_SPOTS)} spots at once: unpick some, or zoom in and pick fewer.</span>}
          </span>
          {picked.length <= MOST_SPOTS && <SpotFiles at={picked.map(atOf)} total={files} onSet={onSet} joinAtOnce />}
        </>
      )}
    </>
  );
}
const MOST_SPOTS = 2000, MOST_PICKED = 5000;

// The map library is big: it loads only with this card.
const PlaceMap = lazy(() => import("@/components/PlaceMap"));

export function MapCard({ p, dark }: { p: Palette; dark: boolean }) {
  const places = useData<Places>("/places", 300_000);
  const spots = useData<Spots>("/places/spots", 300_000);
  // Pick circles: the spots picked, by their point and how exact (the spots are read again after a set).
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const keyOf = (s: Spot) => `${s[0]},${s[1]},${s[4]}`;
  const all = spots.data?.spots;
  const pickedIdx = useMemo(() => new Set((all ?? []).flatMap((s, i) => (picked.has(keyOf(s)) ? [i] : []))), [all, picked]);
  const pickedSpots = useMemo(() => (all ?? []).filter((s) => picked.has(keyOf(s))), [all, picked]);
  const pickedFiles = pickedSpots.reduce((n, s) => n + s[2] + s[3], 0);
  const pick = useMemo(() => (picking ? {
    picked: pickedIdx,
    flip: (is: number[]) => setPicked((old) => {
      const ks = is.flatMap((i) => (all?.[i] ? [keyOf(all[i])] : []));
      const n = new Set(old);
      if (ks.every((k) => n.has(k))) ks.forEach((k) => n.delete(k)); else ks.forEach((k) => n.add(k));
      return n;
    }),
    add: (is: number[]) => setPicked((old) => { const n = new Set(old); is.forEach((i) => { if (all?.[i]) n.add(keyOf(all[i])); }); return n; }),
    onDone: () => stopPicking(),
    note: pickedSpots.length ? `${fmt(pickedFiles)} ${pickedFiles === 1 ? "file" : "files"} picked` : "",
  } : null), [picking, pickedIdx, all, pickedSpots]); // eslint-disable-line react-hooks/exhaustive-deps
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
  const startPicking = () => { setPicking(true); setSelected(null); setPicked(new Set()); };
  const stopPicking = () => { setPicking(false); setPicked(new Set()); };
  const toMap = () => box.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  const map = useRef<PlaceMapHandle>(null);
  // The map's code (1 MB) and its drawing start only when the card comes near the screen, or when the page opens on it.
  const box = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(() => location.hash === "#map");
  useEffect(() => {
    if (near || !box.current) return;
    const watch = new IntersectionObserver((seen) => { if (seen.some((e) => e.isIntersecting)) setNear(true); }, { rootMargin: "800px 0px" });
    watch.observe(box.current);
    return () => watch.disconnect();
  }, [near]);
  const value = (x: { photos: number; videos: number }) => x.photos + x.videos;
  const top = useMemo(() => (places.data?.top ?? []).filter((t) => value(t) > 0).sort((a, b) => value(b) - value(a)),
    [places.data]);
  const error = places.error ?? spots.error;
  return (
    <section id="map" className="card" aria-labelledby="maph">
      <div className="head">
        <div><h2 id="maph">Where they were taken</h2>
          <div className="sub">{places.data ? `${fmt(places.data.with_place)} photos and videos with a place, around ${fmt(places.data.places)} towns. ` : ""}Search a place, or tap a circle to see its photos, anywhere else to see and copy that point. Show chooses the layers, the years and the ground.</div>
        </div>
      </div>
      {error ? <Problem text={error} /> : (
        <div className="row">
          <div className="map-wrap" ref={box}>
            {spots.data && near ? (
              <Suspense fallback={<Skeleton height={580} />}>
                <PlaceMap ref={map} spots={spots.data} dark={dark} p={p} height={0} onSpot={(i) => choose(spots.data?.spots[i] ?? null)}
                  pick={pick} tools={!picking && <button type="button" className="btn small" onClick={startPicking}
                    title="Pick several circles, then set all their files to one place"><MousePointerClick size={15} aria-hidden />Pick circles</button>} />
              </Suspense>
            ) : <Skeleton height={580} />}
          </div>
          <div className="side" ref={side}>
            {picking ? (
              <PickedPanel picked={pickedSpots} onUnpick={() => setPicked(new Set())} onDone={stopPicking}
                onSet={(t) => { setPicked(new Set()); setToast(t); again(); }} />
            ) : spot ? (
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
                <SpotFiles at={[atOf(spot)]} total={spot[2] + spot[3]} onSet={(t) => { choose(null); setToast(t); again(); }} />
              </>
            ) : (
              <>
                <b>Top places</b>
                <div className="list" style={{ maxHeight: "none", flex: 1 }}>
                  {top.map((t) => (
                    <button key={t.name} onClick={() => map.current?.flyTo(t.lat, t.lon, 13)} title="Show it on the map">
                      <span>{t.name}</span><b className="n">{fmt(value(t))}</b>
                    </button>
                  ))}
                </div>
                <span className="note">Approximate places (shown from Show) are circles as big as their precision. The map is stored on lab2 and nothing is asked of any other server, so where your photos were taken never leaves home. Town names: GeoNames. Map: © OpenStreetMap, Protomaps.</span>
              </>
            )}
          </div>
        </div>
      )}
      <Toast toast={toast} above={false} onClose={() => setToast(null)} onUndone={again} />
    </section>
  );
}
