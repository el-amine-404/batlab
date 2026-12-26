import { X } from "lucide-react";
import { lazy, Suspense, useMemo, useRef, useState } from "react";

import { Problem, Skeleton } from "@/components/ui";
import { Seg } from "@/components/ViewPicker";
import type { Places, Spots } from "@/lib/api";
import { fmt, useData, type Palette } from "@/lib/hooks";
import type { Kind, MapHandle } from "@/components/StreetMap";

// The map library is big: it loads only with this card.
const StreetMap = lazy(() => import("@/components/StreetMap"));

export function MapCard({ p, dark }: { p: Palette; dark: boolean }) {
  const places = useData<Places>("/places", 300_000);
  const spots = useData<Spots>("/places/spots", 300_000);
  const [kind, setKind] = useState<Kind>("all");
  const [approx, setApprox] = useState(true);
  const [selected, setSelected] = useState<number | null>(null);
  const map = useRef<MapHandle>(null);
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
          <div className="map-wrap">
            {spots.data ? (
              <Suspense fallback={<Skeleton height={580} />}>
                <StreetMap ref={map} spots={spots.data.spots} towns={spots.data.towns} kind={kind} approx={approx} dark={dark} p={p} onSelect={setSelected} />
              </Suspense>
            ) : <Skeleton height={580} />}
          </div>
          <div className="side">
            {spot ? (
              <>
                <div className="head" style={{ margin: 0 }}>
                  <b style={{ fontSize: 17 }}>{spots.data!.towns[spot[9]] || "This place"}</b>
                  <button onClick={() => setSelected(null)} aria-label="Back to the top places" style={{ width: 40, padding: 0, justifyContent: "center" }}><X size={18} aria-hidden /></button>
                </div>
                <div className="sub">
                  {fmt(spot[2])} photos · {fmt(spot[3])} videos{spot[6] ? (spot[6] === spot[7] ? ` · ${spot[6]}` : ` · ${spot[6]}–${spot[7]}`) : ""}<br />
                  {spot[4] === "exact" ? "Taken right here, within about 10 m." : `Approximate: somewhere within about ${fmt((spot[5] ?? 0) / 1000)} km (the orange circle).`}
                </div>
                <div className="thumbs">
                  {spot[8].map((id) => <img key={id} src={`/api/v1/files/${id}/thumb.jpg`} alt="" loading="lazy" width={180} height={180} />)}
                </div>
                {spot[2] + spot[3] > spot[8].length && <span className="note">The newest {spot[8].length} of {fmt(spot[2] + spot[3])}.</span>}
              </>
            ) : (
              <>
                <b>Top places</b>
                <div className="list" style={{ maxHeight: "none", flex: 1 }}>
                  {top.map((t) => (
                    <button key={t.name} onClick={() => map.current?.flyTo(t.lon, t.lat, 13)} title="Show it on the map">
                      <span>{t.name}</span><b className="n">{fmt(value(t))}</b>
                    </button>
                  ))}
                </div>
                <span className="note">Orange circles are approximate places, as big as their precision. Town names: GeoNames. Map: © OpenStreetMap, from lab2 itself.</span>
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
