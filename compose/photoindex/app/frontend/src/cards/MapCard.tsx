import "@/styles/mapcard.css";
import { Clapperboard, ImageOff, X } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";

import { Problem, Skeleton } from "@/components/ui";
import { Seg } from "@/components/ViewPicker";
import type { Places, Spots } from "@/lib/api";
import { request } from "@/lib/api";
import { fmt, useData, type Palette } from "@/lib/hooks";
import { CopyPath, useCopyRoot } from "@/components/Actions";
import type { Kind, MapHandle } from "@/components/StreetMap";

type SpotFile = { id: number; kind: "photo" | "video"; name: string; path: string; date: string | null };

/** A small picture that says so when it can't be had, and tries once more a few seconds later. */
export function Thumb({ file, root }: { file: SpotFile; root: string }) {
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
    </figure>
  );
}

/** Every photo and video of one spot, 24 at a time. */
function SpotFiles({ lon, lat, level, kind }: { lon: number; lat: number; level: string; kind: string }) {
  const [files, setFiles] = useState<SpotFile[]>([]);
  const [total, setTotal] = useState(0);
  const [busy, setBusy] = useState(false);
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
      <div className="thumbs">{files.map((f) => <Thumb key={f.id} file={f} root={root} />)}</div>
      {files.length < total && <button onClick={() => load(files.length)} disabled={busy}>Show {fmt(Math.min(24, total - files.length))} more of {fmt(total - files.length)}</button>}
    </>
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
