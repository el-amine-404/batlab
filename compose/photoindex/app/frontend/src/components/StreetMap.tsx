import "@/styles/streetmap.css";
/** The street map (MapLibre): lab2's own map files, from Protomaps' OpenStreetMap build
 * (compose/photoindex/maps.sh): the world down to towns, and street level in the countries
 * with photos. Nothing is fetched from outside, so no other server sees where you look. */
import { layers, namedFlavor } from "@protomaps/basemaps";
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, LayerSpecification, MapLayerMouseEvent, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";

import { request, type Spot } from "@/lib/api";
import { escapeHtml as esc, fmt, type Palette } from "@/lib/hooks";
import { tapToLook } from "@/lib/mapPoint";

// MapLibre 6 runs its worker as a module of its own: Vite bundles it, MapLibre is told where it is.
maplibregl.setWorkerUrl(workerUrl);

type Outline = { type: "FeatureCollection"; features: Border[] };
type Border = { type: "Feature"; properties: { name: string; level: "city" | "region" }; bbox: [number, number, number, number]; geometry: unknown };
const NO_OUTLINE: Outline = { type: "FeatureCollection", features: [] };

export type MapHandle = {
  flyTo: (lon: number, lat: number, zoom?: number) => void;
  /** Flies to where a place's photos are: every spot of that town in view, not the town's own centre point. */
  showPlace: (town: string) => boolean;
};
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

/** lab2's own map (the world, and street level where there are photos), for other maps of the page. */
/** Which ground the maps show: lab2's own map, or the satellite pictures (asked by lab2 of Esri: satellite.py). */
export type Layer = "map" | "satellite";
const LAYER_KEY = "photos:map-layer";
const LAYER_EVENT = "photos:map-layer";

/** The ground chosen on this device (lab2's own map until Satellite is picked), the same on every map. */
export function useMapLayer(): [Layer, (layer: Layer) => void] {
  const read = (): Layer => (localStorage.getItem(LAYER_KEY) === "satellite" ? "satellite" : "map");
  const [layer, setLayer] = useState<Layer>(read);
  useEffect(() => {
    const changed = () => setLayer(read());
    window.addEventListener(LAYER_EVENT, changed);
    window.addEventListener("storage", changed);
    return () => { window.removeEventListener(LAYER_EVENT, changed); window.removeEventListener("storage", changed); };
  }, []);
  const choose = (next: Layer) => {
    try { localStorage.setItem(LAYER_KEY, next); } catch { /* private mode: this map only */ }
    setLayer(next);
    window.dispatchEvent(new Event(LAYER_EVENT));
  };
  return [layer, choose];
}

/** Two buttons on the map: Map (lab2's own) and Satellite. */
export class LayerControl implements maplibregl.IControl {
  private box: HTMLDivElement | null = null;
  constructor(private get: () => Layer, private set: (layer: Layer) => void) {}
  onAdd() {
    const box = document.createElement("div");
    box.className = "maplibregl-ctrl maplibregl-ctrl-group layer-ctrl";
    box.setAttribute("role", "radiogroup");
    box.setAttribute("aria-label", "The ground shown");
    for (const [value, label, tip] of [["map", "Map", "lab2's own map (nothing asked elsewhere)"],
      ["satellite", "Satellite", "Satellite pictures from Esri, asked by lab2: Esri learns which squares of the Earth are looked at, nothing else"]] as const) {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = label; b.title = tip; b.dataset.layer = value; b.setAttribute("role", "radio");
      b.addEventListener("click", (e) => { e.stopPropagation(); this.set(value); });
      box.appendChild(b);
    }
    this.box = box;
    this.update();
    return box;
  }
  update() {
    this.box?.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.layer === this.get())));
  }
  onRemove() { this.box?.remove(); this.box = null; }
}

const OSM = '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap</a> · <a href="https://protomaps.com" target="_blank" rel="noreferrer">Protomaps</a>';

/** The ground of every map: lab2's own (world, and the detail of Morocco), or the satellite pictures with the
 * map's names, roads' names and borders over them. */
function ground(dark: boolean, layer: Layer): Pick<StyleSpecification, "sources" | "layers" | "glyphs" | "sprite"> {
  const origin = window.location.origin;
  const sat = layer === "satellite";
  const flavor = namedFlavor(sat || dark ? "dark" : "light");
  const world = layers("world", flavor, { lang: "en" });
  const detail = layers("detail", flavor, { lang: "en" }).filter((l) => l.type !== "background").map((l) => ({ ...l, id: `detail-${l.id}` }));
  const over = (l: LayerSpecification) => l.type === "symbol" || (l.type === "line" && /boundar/.test(l.id));
  return {
    glyphs: `${origin}/api/v1/map/assets/fonts/{fontstack}/{range}.pbf`,
    sprite: `${origin}/api/v1/map/assets/sprites/v4/${sat || dark ? "dark" : "light"}`,
    sources: {
      world: { type: "vector", url: `${origin}/api/v1/tiles/world.json`, attribution: OSM },
      detail: { type: "vector", url: `${origin}/api/v1/tiles/detail.json` },
      ...(sat ? { sat: { type: "raster" as const, tiles: [`${origin}/api/v1/satellite/{z}/{x}/{y}.jpg`], tileSize: 256, maxzoom: 19,
        attribution: "Imagery © Esri, Maxar, Earthstar Geographics, and the GIS User Community" } } : {}),
    },
    layers: sat
      ? [{ id: "sat-bg", type: "background", paint: { "background-color": "#0b0d10" } }, { id: "sat", type: "raster", source: "sat", paint: { "raster-fade-duration": 0 } },
        ...world.filter(over), ...detail.filter(over)]
      : [...world, ...detail],
  };
}

export function baseStyle(dark: boolean, extra: { sources: StyleSpecification["sources"]; layers: LayerSpecification[] }, layer: Layer = "map"): StyleSpecification {
  const g = ground(dark, layer);
  return { version: 8, ...g, sources: { ...g.sources, ...extra.sources }, layers: [...g.layers, ...extra.layers] };
}

function style(dark: boolean, p: Palette, data: Collection, outline: Outline, layer: Layer): StyleSpecification {
  // The town's border dashed, like a map site shows it, and its region's faint behind it.
  const borders: LayerSpecification[] = [
    { id: "region-line", type: "line", source: "outline", filter: ["==", ["get", "level"], "region"],
      paint: { "line-color": p.muted, "line-width": 1.5, "line-opacity": 0.7, "line-dasharray": [3, 2] } },
    { id: "city-fill", type: "fill", source: "outline", filter: ["==", ["get", "level"], "city"],
      paint: { "fill-color": p.acc, "fill-opacity": 0.06 } },
    { id: "city-line", type: "line", source: "outline", filter: ["==", ["get", "level"], "city"],
      layout: { "line-join": "round" }, paint: { "line-color": p.acc, "line-width": 2.5, "line-dasharray": [2, 1.5] } },
  ];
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
  return baseStyle(dark, {
    sources: {
      outline: { type: "geojson", data: outline as never,
        attribution: 'Borders: <a href="https://www.geoboundaries.org" target="_blank" rel="noreferrer">geoBoundaries</a>' },
      spots: { type: "geojson", data, cluster: true, clusterRadius: 42, clusterMaxZoom: 16, clusterProperties: { n: ["+", ["get", "n"]] } },
    },
    layers: [...borders, ...spots],
  }, layer);
}

export default function StreetMap({ spots, towns, kind, approx, dark, p, onSelect, ref }: {
  spots: Spot[]; towns: string[]; kind: Kind; approx: boolean; dark: boolean; p: Palette;
  onSelect: (index: number) => void; ref?: Ref<MapHandle>;
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const data = useRef<Collection>(collection(spots, kind, approx));
  const outline = useRef<Outline>(NO_OUTLINE);
  const props = useRef({ spots, towns, kind, onSelect });
  props.current = { spots, towns, kind, onSelect };
  const [layer, setLayer] = useMapLayer();
  const layerNow = useRef(layer);
  layerNow.current = layer;
  const control = useRef<LayerControl | null>(null);

  useImperativeHandle(ref, () => ({
    // The zoom out and in that shows where the place is; tiles are kept by the browser, so it stays light.
    // No maxDuration: MapLibre jumps without any animation when a flight would last longer than it.
    flyTo: (lon, lat, zoom = 13) => map.current?.flyTo({ center: [lon, lat], zoom, speed: 1.6, curve: 1.42, essential: true }),
    showPlace: (town) => {
      const m = map.current;
      const index = towns.indexOf(town);
      const here = spots.filter((s) => s[9] === index);
      if (!m || !here.length) return false;
      // The places that hold most of its photos: a stray photo far out doesn't widen the view to the whole region.
      const sorted = [...here].sort((a, b) => b[2] + b[3] - (a[2] + a[3]));
      const total = sorted.reduce((n, s) => n + s[2] + s[3], 0);
      const kept: Spot[] = [];
      let seen = 0;
      for (const s of sorted) { kept.push(s); seen += s[2] + s[3]; if (seen >= total * 0.95 && kept.length >= 3) break; }
      const lons = kept.map((s) => s[0]), lats = kept.map((s) => s[1]);
      const fly = (box: [number, number, number, number]) => m.fitBounds([[box[0], box[1]], [box[2], box[3]]],
        { padding: 50, maxZoom: 16, speed: 1.6, curve: 1.42, essential: true });
      const own: [number, number, number, number] = [Math.min(...lons), Math.min(...lats), Math.max(...lons), Math.max(...lats)];
      // The border of the town around the place with the most photos; without one, the photos' own extent.
      request<{ city: Border | null; region: Border | null }>(`/borders?lat=${sorted[0][1]}&lon=${sorted[0][0]}`)
        .then((b) => {
          outline.current = { type: "FeatureCollection", features: [b.region, b.city].filter((x): x is Border => !!x) };
          (m.getSource("outline") as GeoJSONSource | undefined)?.setData(outline.current as never);
          fly(b.city?.bbox ?? own);
        })
        .catch(() => fly(own));
      return true;
    },
  }), [spots, towns]);

  useEffect(() => {
    if (!box.current) return;
    const exact = spots.filter((s) => s[4] === "exact");
    const all = exact.length ? exact : spots;
    const made = new maplibregl.Map({
      container: box.current, style: style(dark, p, data.current, outline.current, layerNow.current), attributionControl: { compact: true },
      center: [0, 30], zoom: 1.5, maxZoom: 19, dragRotate: false, pitchWithRotate: false,
      // No cross-fade of labels: during a zoom the old and new counts were drawn on top of each other.
      fadeDuration: 0, maxTileCacheSize: 600, refreshExpiredTiles: false,
    });
    map.current = made;
    made.touchZoomRotate.disableRotation();
    made.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    made.addControl(new maplibregl.FullscreenControl(), "top-right");
    control.current = new LayerControl(() => layerNow.current, setLayer);
    made.addControl(control.current, "top-left");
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
    // A tap off the circles shows the point and its coordinates, to copy.
    tapToLook(made, ["cluster", "spot"]);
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
    map.current?.setStyle(style(dark, p, data.current, outline.current, layer));
    control.current?.update();
  }, [dark, p, layer]); // eslint-disable-line react-hooks/exhaustive-deps

  return <div ref={box} style={{ position: "absolute", inset: 0 }} role="region" aria-label="Street map of where the photos and videos were taken" />;
}
