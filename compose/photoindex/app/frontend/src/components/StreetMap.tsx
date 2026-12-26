/** The street map (MapLibre): lab2's own map files, from Protomaps' OpenStreetMap build
 * (compose/photoindex/maps.sh): the world down to towns, and street level in the countries
 * with photos. Nothing is fetched from outside, so no other server sees where you look. */
import { layers, namedFlavor } from "@protomaps/basemaps";
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, LayerSpecification, MapLayerMouseEvent, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { Protocol } from "pmtiles";
import { useEffect, useImperativeHandle, useRef, type Ref } from "react";

import type { Spot } from "@/lib/api";
import { escapeHtml as esc, fmt, type Palette } from "@/lib/hooks";

// MapLibre 6 runs its worker as a module of its own: Vite bundles it, MapLibre is told where it is.
maplibregl.setWorkerUrl(workerUrl);
maplibregl.addProtocol("pmtiles", new Protocol().tile);

export type MapHandle = { flyTo: (lon: number, lat: number, zoom?: number) => void };
export type Kind = "all" | "photos" | "videos";

type Point = { type: "Point"; coordinates: [number, number] };
type Feature = { type: "Feature"; geometry: Point; properties: { i: number; n: number; exact: number; err: number } };
type Collection = { type: "FeatureCollection"; features: Feature[] };

export function count(s: Spot, kind: Kind) {
  return kind === "photos" ? s[2] : kind === "videos" ? s[3] : s[2] + s[3];
}

function collection(spots: Spot[], kind: Kind, approx: boolean): Collection {
  const features: Collection["features"] = [];
  spots.forEach((s, i) => {
    const n = count(s, kind);
    if (!n || (!approx && s[4] !== "exact")) return;
    features.push({ type: "Feature", geometry: { type: "Point", coordinates: [s[0], s[1]] }, properties: { i, n, exact: s[4] === "exact" ? 1 : 0, err: s[5] ?? 0 } });
  });
  return { type: "FeatureCollection", features };
}

// Metres to pixels: 512-pixel tiles, at about 34° north (cos ≈ 0.83).
const PX_PER_M_Z0 = 1 / (78271.5 * 0.83);

function style(dark: boolean, p: Palette, data: Collection): StyleSpecification {
  const origin = window.location.origin;
  const flavor = namedFlavor(dark ? "dark" : "light");
  const world = layers("world", flavor, { lang: "en" });
  const detail = layers("detail", flavor, { lang: "en" }).filter((l) => l.type !== "background").map((l) => ({ ...l, id: `detail-${l.id}` }));
  const spots: LayerSpecification[] = [
    { id: "spot-area", type: "circle", source: "spots", filter: ["all", ["!", ["has", "point_count"]], ["==", ["get", "exact"], 0]],
      paint: { "circle-color": p.acc2, "circle-opacity": 0.12, "circle-stroke-color": p.acc2, "circle-stroke-width": 1.5, "circle-stroke-opacity": 0.7, "circle-pitch-alignment": "map",
        "circle-radius": ["interpolate", ["exponential", 2], ["zoom"], 0, ["*", ["get", "err"], PX_PER_M_Z0], 22, ["*", ["get", "err"], PX_PER_M_Z0 * 2 ** 22]] } },
    { id: "cluster", type: "circle", source: "spots", filter: ["has", "point_count"],
      paint: { "circle-color": p.acc, "circle-opacity": 0.92, "circle-stroke-color": p.card, "circle-stroke-width": 2,
        "circle-radius": ["interpolate", ["linear"], ["get", "n"], 2, 13, 50, 18, 500, 25, 5000, 34] } },
    { id: "cluster-n", type: "symbol", source: "spots", filter: ["has", "point_count"],
      layout: { "text-field": ["number-format", ["get", "n"], { locale: "en" }], "text-font": ["Noto Sans Medium"], "text-size": 12, "text-allow-overlap": true },
      paint: { "text-color": p.onColour } },
    { id: "spot", type: "circle", source: "spots", filter: ["!", ["has", "point_count"]],
      paint: { "circle-color": ["case", ["==", ["get", "exact"], 1], p.acc, p.acc2], "circle-stroke-color": p.card, "circle-stroke-width": 1.5,
        "circle-radius": ["interpolate", ["linear"], ["get", "n"], 1, 6, 10, 9, 100, 14, 1000, 20] } },
    { id: "spot-n", type: "symbol", source: "spots", filter: ["all", ["!", ["has", "point_count"]], [">", ["get", "n"], 1]],
      layout: { "text-field": ["number-format", ["get", "n"], { locale: "en" }], "text-font": ["Noto Sans Medium"], "text-size": 11, "text-allow-overlap": true },
      paint: { "text-color": p.onColour } },
  ];
  return {
    version: 8,
    glyphs: `${origin}/api/v1/map/assets/fonts/{fontstack}/{range}.pbf`,
    sprite: `${origin}/api/v1/map/assets/sprites/v4/${dark ? "dark" : "light"}`,
    sources: {
      world: { type: "vector", url: `pmtiles://${origin}/api/v1/map/world.pmtiles`,
        attribution: '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap</a> · <a href="https://protomaps.com" target="_blank" rel="noreferrer">Protomaps</a>' },
      detail: { type: "vector", url: `pmtiles://${origin}/api/v1/map/detail.pmtiles` },
      spots: { type: "geojson", data, cluster: true, clusterRadius: 42, clusterMaxZoom: 16, clusterProperties: { n: ["+", ["get", "n"]] } },
    },
    layers: [...world, ...detail, ...spots],
  };
}

export default function StreetMap({ spots, towns, kind, approx, dark, p, onSelect, ref }: {
  spots: Spot[]; towns: string[]; kind: Kind; approx: boolean; dark: boolean; p: Palette;
  onSelect: (index: number) => void; ref?: Ref<MapHandle>;
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const data = useRef<Collection>(collection(spots, kind, approx));
  const props = useRef({ spots, towns, kind, onSelect });
  props.current = { spots, towns, kind, onSelect };

  useImperativeHandle(ref, () => ({
    // A short ease for a place close by; a jump for one far away, which loads only the tiles where it lands
    // (a long flight asks for every tile on the way, and the tiles come over Tailscale).
    flyTo: (lon, lat, zoom = 13) => {
      const m = map.current;
      if (!m) return;
      const here = m.getCenter();
      const far = Math.hypot(here.lng - lon, here.lat - lat) > 0.5 || Math.abs(m.getZoom() - zoom) > 4;
      if (far) m.jumpTo({ center: [lon, lat], zoom });
      else m.easeTo({ center: [lon, lat], zoom, duration: 600 });
    },
  }), []);

  useEffect(() => {
    if (!box.current) return;
    const exact = spots.filter((s) => s[4] === "exact");
    const all = exact.length ? exact : spots;
    const made = new maplibregl.Map({
      container: box.current, style: style(dark, p, data.current), attributionControl: { compact: true },
      center: [0, 30], zoom: 1.5, maxZoom: 19, dragRotate: false, pitchWithRotate: false,
      // No cross-fade of labels: during a zoom the old and new counts were drawn on top of each other.
      fadeDuration: 0, maxTileCacheSize: 600, refreshExpiredTiles: false,
    });
    map.current = made;
    made.touchZoomRotate.disableRotation();
    made.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    made.addControl(new maplibregl.FullscreenControl(), "top-right");
    made.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    if (all.length) {
      const lons = all.map((s) => s[0]), lats = all.map((s) => s[1]);
      made.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 48, maxZoom: 12, duration: 0 });
    }
    const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 14, maxWidth: "280px" });
    const describe = (f: maplibregl.MapGeoJSONFeature) => {
      const pr = f.properties as { i?: number; n: number; point_count?: number };
      if (pr.point_count) return `<b>${fmt(pr.n)}</b> photos and videos around here<br><span style="color:${p.muted}">Click to zoom in</span>`;
      const { spots: list, towns: names } = props.current;
      const s = list[pr.i!];
      const years = s[6] ? (s[6] === s[7] ? ` · ${s[6]}` : ` · ${s[6]}–${s[7]}`) : "";
      const how = s[4] === "exact" ? "" : `<br><span style="color:${p.muted}">Approximate: within about ${fmt((s[5] ?? 0) / 1000)} km</span>`;
      return `<b>${esc(names[s[9]] || "Here")}</b><br>${fmt(s[2])} photos · ${fmt(s[3])} videos${years}${how}`;
    };
    for (const id of ["cluster", "spot"]) {
      made.on("mouseenter", id, () => { made.getCanvas().style.cursor = "pointer"; });
      made.on("mousemove", id, (e: MapLayerMouseEvent) => { if (e.features?.[0]) popup.setLngLat(e.lngLat).setHTML(describe(e.features[0])).addTo(made); });
      made.on("mouseleave", id, () => { made.getCanvas().style.cursor = ""; popup.remove(); });
    }
    made.on("click", "cluster", async (e: MapLayerMouseEvent) => {
      const f = e.features?.[0];
      if (!f) return;
      const zoom = await (made.getSource("spots") as GeoJSONSource).getClusterExpansionZoom(f.properties.cluster_id as number);
      made.easeTo({ center: (f.geometry as unknown as Point).coordinates, zoom: zoom + 0.3, duration: 500 });
    });
    made.on("click", "spot", (e: MapLayerMouseEvent) => {
      const f = e.features?.[0];
      if (!f) return;
      props.current.onSelect(f.properties.i as number);
      made.easeTo({ center: (f.geometry as unknown as Point).coordinates, zoom: Math.max(made.getZoom(), 16), duration: 500 });
    });
    return () => { popup.remove(); made.remove(); map.current = null; };
    // The map is made once; what changes later goes through the effects below, so the view stays where it is.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    data.current = collection(spots, kind, approx);
    (map.current?.getSource("spots") as GeoJSONSource | undefined)?.setData(data.current);
  }, [spots, kind, approx]);

  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    map.current?.setStyle(style(dark, p, data.current));
  }, [dark, p]);

  return <div ref={box} style={{ position: "absolute", inset: 0 }} role="region" aria-label="Street map of where the photos and videos were taken" />;
}
