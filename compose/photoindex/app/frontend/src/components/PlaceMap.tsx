import "@/styles/placemap.css";
/** The one map of every page (lab2's own map, MapLibre), with what is known of places on it:
 * - a search: your places, the spots your photos are at, lab2's map round a town (as you type, on lab2), and
 *   Wikipedia and OpenStreetMap when asked (only the words typed are sent);
 * - layers to show or hide: your photos (grouped when far out; by years and kind), your places with their
 *   circles, your homes, the known places near the middle of the view, the satellite;
 * - a tap shows, never changes: the point's card, with its coordinates and Copy, and what can be done there;
 * - choosing (value and onChange given): the place chosen is a pin (dragged, or "Put the place here" on a card, or
 *   a search's answer, or one of your places), with how exact it is as named choices, its circle drawn.
 * Nothing is fetched from another server except the satellite's squares (through lab2) and a search online. */
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, LayerSpecification, MapLayerMouseEvent, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { Bookmark, BoxSelect, Globe, Home, Image as ImageIcon, Landmark, Layers, Map as MapIcon, MapPin, Pointer } from "lucide-react";
import { useEffect, useImperativeHandle, useMemo, useRef, useState, type ReactNode, type Ref } from "react";

import { baseStyle, useMapLayer } from "@/components/StreetMap";
import { post, request, type Spot, type Spots } from "@/lib/api";
import { said } from "@/components/FoundPlaces";
import { fmt, type Palette } from "@/lib/hooks";
import { foldCredits, showPoint, type PointAction } from "@/lib/mapPoint";
import { NearPanel, PlaceSearch, far, type Found } from "@/components/PlaceFinder";

maplibregl.setWorkerUrl(workerUrl);

/** A place chosen: its point, how exact (metres), its name, and the place of yours it is (or null). */
export type Chosen = { lat: number; lon: number; error_m: number; label: string; saved: number | null };
/** How exact a place is, in words: the circle drawn round the point, and the GPS error written. */
export const EXACTNESS = [
  { m: 10, label: "Exact", hint: "the spot itself, about 10 m" },
  { m: 50, label: "Building", hint: "the building or the square, about 50 m" },
  { m: 250, label: "Street", hint: "the street or the block, about 250 m" },
  { m: 1000, label: "Neighbourhood", hint: "the neighbourhood, about 1 km" },
  { m: 5000, label: "Town", hint: "the town, about 5 km" },
] as const;
export const exactness = (m: number) => EXACTNESS.reduce((a, b) => (Math.abs(Math.log(b.m / m)) < Math.abs(Math.log(a.m / m)) ? b : a));

export type SavedPlace = { id: number; name: string; lat: number; lon: number; error_m: number; radius_m: number | null; kind: string; used: number; private?: boolean;
  details?: Record<string, string> };
type Known = { key: string; name: string; about: string; lat: number; lon: number; source: string; metres?: number };
type Near = { found: (Known & { url?: string })[]; problem: string; online: boolean };

type Shown = { photos: boolean; approx: boolean; places: boolean; homes: boolean; known: boolean };
const SHOWN_KEY = "photos:map-shown";
const SHOWN: Shown = { photos: true, approx: false, places: true, homes: true, known: false };
const readShown = (): Shown => { try { return { ...SHOWN, ...JSON.parse(localStorage.getItem(SHOWN_KEY) ?? "{}") }; } catch { return SHOWN; } };

// Read once a page: every map shares them (the photos' spots are kept by lab2 an hour).
let spotsOnce: Promise<Spots> | null = null;
const loadSpots = () => (spotsOnce ??= request<Spots>("/places/spots").catch((e) => { spotsOnce = null; throw e; }));
let savedOnce: Promise<SavedPlace[]> | null = null;
export const loadSaved = (again = false) => { if (again) savedOnce = null; return (savedOnce ??= request<SavedPlace[]>("/saved-places").catch((e) => { savedOnce = null; throw e; })); };

// The known places (lab2's map, Wikipedia): apart from your places (acc2) and homes (good).
const KNOWN = "#8b5cf6";
// The ring of a circle picked (Pick circles): apart from every other colour of the map, on the map and the satellite.
const PICKED = "#facc15";
// A place found by the search or what is near: apart from your places (acc2), homes (good) and known ones (purple).
const FOUND = "#f43f5e";
const NONE = { type: "FeatureCollection" as const, features: [] };
function ring(lat: number, lon: number, r: number) {
  const out: [number, number][] = [];
  for (let i = 0; i <= 64; i++) {
    const a = (i / 64) * 2 * Math.PI;
    out.push([lon + (r * Math.sin(a)) / (111320 * Math.cos((lat * Math.PI) / 180)), lat + (r * Math.cos(a)) / 110540]);
  }
  return out;
}
const zoomFor = (m: number) => (m < 30 ? 17.5 : m < 120 ? 16.5 : m < 600 ? 14.5 : m < 2500 ? 12.5 : 10.5);
const radiusOf = (s: SavedPlace) => Math.max(s.radius_m ?? s.error_m ?? 30, 15);

function photosOf(spots: Spot[], from: number, to: number, kind: "all" | "photos" | "videos", exact: boolean, picked?: Set<number>) {
  const features = [];
  for (let i = 0; i < spots.length; i++) {
    const s = spots[i];
    const n = kind === "photos" ? s[2] : kind === "videos" ? s[3] : s[2] + s[3];
    if (!n || (s[4] === "exact") !== exact) continue;
    if (s[6] != null && s[7] != null && (s[7] < from || s[6] > to)) continue;
    features.push({ type: "Feature" as const, properties: { i, n, err: s[5] ?? 0, p: picked?.has(i) ? 1 : 0 }, geometry: { type: "Point" as const, coordinates: [s[0], s[1]] } });
  }
  return { type: "FeatureCollection" as const, features };
}
function placesOf(saved: SavedPlace[], shown: Shown) {
  const keep = saved.filter((s) => (s.kind === "home" ? shown.homes : shown.places));
  return {
    points: { type: "FeatureCollection" as const, features: keep.map((s) => ({ type: "Feature" as const, properties: { id: s.id, name: s.name, home: s.kind === "home" ? 1 : 0 },
      geometry: { type: "Point" as const, coordinates: [s.lon, s.lat] } })) },
    areas: { type: "FeatureCollection" as const, features: keep.map((s) => ({ type: "Feature" as const, properties: { id: s.id, home: s.kind === "home" ? 1 : 0 },
      geometry: { type: "Polygon" as const, coordinates: [ring(s.lat, s.lon, radiusOf(s))] } })) },
  };
}
const knownOf = (found: Known[]) => ({ type: "FeatureCollection" as const,
  features: found.map((f, i) => ({ type: "Feature" as const, properties: { i, name: f.name }, geometry: { type: "Point" as const, coordinates: [f.lon, f.lat] } })) });
const sureOf = (v: Chosen | null | undefined) => (v ? { type: "FeatureCollection" as const,
  features: [{ type: "Feature" as const, properties: {}, geometry: { type: "Polygon" as const, coordinates: [ring(v.lat, v.lon, Math.max(v.error_m, 8))] } }] } : NONE);

const nearbyM = (lat1: number, lon1: number, lat2: number, lon2: number) => {
  const p1 = (lat1 * Math.PI) / 180, p2 = (lat2 * Math.PI) / 180;
  const a = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin((((lon2 - lon1) * Math.PI) / 180) / 2) ** 2;
  return 2 * 6371000 * Math.asin(Math.min(1, Math.sqrt(a)));
};
/** How wide a place found is, in metres: an outline's half diagonal, a street's block, a neighbourhood, a point. */
function widthOf(f: Found) {
  const pts = f.shape?.parts.flat() ?? [];
  if (f.shape?.type === "area" && pts.length > 2) {
    const lons = pts.map((q) => q[0]), lats = pts.map((q) => q[1]);
    return Math.max(15, Math.min(5000, nearbyM(Math.min(...lats), Math.min(...lons), Math.max(...lats), Math.max(...lons)) / 2));
  }
  if (f.shape?.type === "lines") return 250;
  return ["neighbourhood", "suburb", "quarter", "village", "locality"].includes(f.kind ?? "") ? 1000 : 25;
}
const foundOf = (f: Found) => ({ type: "FeatureCollection" as const, features: [
  ...(f.shape ? [{ type: "Feature" as const, properties: {}, geometry: f.shape.type === "area"
    ? { type: "Polygon" as const, coordinates: f.shape.parts } : { type: "MultiLineString" as const, coordinates: f.shape.parts } }] : []),
  { type: "Feature" as const, properties: {}, geometry: { type: "Point" as const, coordinates: [f.lon, f.lat] } }] });
const nearOf = (found: Found[]) => ({ type: "FeatureCollection" as const,
  features: found.map((f, i) => ({ type: "Feature" as const, properties: { i, name: f.named === false ? "" : f.name }, geometry: { type: "Point" as const, coordinates: [f.lon, f.lat] } })) });

function style(dark: boolean, p: Palette, layer: "map" | "satellite"): StyleSpecification {
  const edge = dark || layer === "satellite" ? "#000" : "#fff";
  const text = dark || layer === "satellite" ? "#fff" : p.ink;
  const layers: LayerSpecification[] = [
    { id: "approx", type: "circle", source: "approx",
      paint: { "circle-color": p.muted, "circle-opacity": 0.12, "circle-stroke-color": ["case", ["==", ["get", "p"], 1], PICKED, p.muted],
        "circle-stroke-width": ["case", ["==", ["get", "p"], 1], 3, 1.5], "circle-stroke-opacity": 0.8, "circle-pitch-alignment": "map",
        "circle-radius": ["interpolate", ["exponential", 2], ["zoom"], 0, ["*", ["get", "err"], 1 / (78271.5 * 0.83)], 22, ["*", ["get", "err"], 2 ** 22 / (78271.5 * 0.83)]] } },
    { id: "area-fill", type: "fill", source: "areas", paint: { "fill-color": ["case", ["==", ["get", "home"], 1], p.good, p.acc2], "fill-opacity": 0.1 } },
    { id: "area-line", type: "line", source: "areas", paint: { "line-color": ["case", ["==", ["get", "home"], 1], p.good, p.acc2], "line-width": 1.5, "line-dasharray": [2, 1.5] } },
    { id: "cluster", type: "circle", source: "photos", filter: ["has", "point_count"],
      paint: { "circle-color": p.acc, "circle-opacity": 0.9, "circle-stroke-color": ["case", [">", ["get", "pk"], 0], PICKED, edge],
        "circle-stroke-width": ["case", [">", ["get", "pk"], 0], 3.5, 1.5],
        "circle-radius": ["interpolate", ["linear"], ["get", "n"], 2, 12, 50, 17, 500, 23, 5000, 30] } },
    { id: "cluster-n", type: "symbol", source: "photos", filter: ["has", "point_count"],
      layout: { "text-field": ["number-format", ["get", "n"], { locale: "en" }], "text-font": ["Noto Sans Medium"], "text-size": 11, "text-allow-overlap": true },
      paint: { "text-color": "#fff" } },
    { id: "photo", type: "circle", source: "photos", filter: ["!", ["has", "point_count"]],
      paint: { "circle-color": p.acc, "circle-stroke-color": ["case", ["==", ["get", "p"], 1], PICKED, edge], "circle-stroke-width": ["case", ["==", ["get", "p"], 1], 3.5, 1.5],
        "circle-radius": ["interpolate", ["linear"], ["get", "n"], 1, 8, 10, 10, 100, 13, 1000, 18] } },
    // How many files each circle is, at every zoom (a group says the sum).
    { id: "photo-n", type: "symbol", source: "photos", filter: ["!", ["has", "point_count"]],
      layout: { "text-field": ["number-format", ["get", "n"], { locale: "en" }], "text-font": ["Noto Sans Medium"], "text-size": 10, "text-allow-overlap": true },
      paint: { "text-color": "#fff" } },
    { id: "approx-n", type: "symbol", source: "approx",
      layout: { "text-field": ["number-format", ["get", "n"], { locale: "en" }], "text-font": ["Noto Sans Medium"], "text-size": 11 },
      paint: { "text-color": text, "text-halo-color": edge, "text-halo-width": 1.4 } },
    { id: "known", type: "circle", source: "known", paint: { "circle-radius": 6, "circle-color": KNOWN, "circle-stroke-color": edge, "circle-stroke-width": 1.5 } },
    { id: "known-name", type: "symbol", source: "known", minzoom: 14,
      layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Medium"], "text-size": 11, "text-offset": [0, 1.1], "text-anchor": "top", "text-max-width": 9 },
      paint: { "text-color": text, "text-halo-color": edge, "text-halo-width": 1.2 } },
    { id: "place", type: "circle", source: "points",
      paint: { "circle-radius": 7, "circle-color": ["case", ["==", ["get", "home"], 1], p.good, p.acc2], "circle-stroke-color": edge, "circle-stroke-width": 2 } },
    { id: "place-name", type: "symbol", source: "points", minzoom: 12,
      layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Medium"], "text-size": 12, "text-offset": [0, 1.1], "text-anchor": "top", "text-max-width": 10 },
      paint: { "text-color": text, "text-halo-color": edge, "text-halo-width": 1.4 } },
    // A place found (a search, what is near): its outline or its street drawn, its point ringed.
    { id: "found-fill", type: "fill", source: "found", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": FOUND, "fill-opacity": 0.18 } },
    { id: "found-line", type: "line", source: "found", filter: ["!=", ["geometry-type"], "Point"], paint: { "line-color": FOUND, "line-width": 3.5, "line-opacity": 0.9 } },
    { id: "found-dot", type: "circle", source: "found", filter: ["==", ["geometry-type"], "Point"],
      paint: { "circle-radius": 8, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": FOUND, "circle-stroke-width": 3 } },
    { id: "near-dot", type: "circle", source: "near", paint: { "circle-radius": 6, "circle-color": FOUND, "circle-stroke-color": edge, "circle-stroke-width": 1.5 } },
    { id: "near-name", type: "symbol", source: "near", minzoom: 15,
      layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Medium"], "text-size": 11, "text-offset": [0, 1], "text-anchor": "top", "text-max-width": 9 },
      paint: { "text-color": text, "text-halo-color": edge, "text-halo-width": 1.3 } },
    { id: "sure-fill", type: "fill", source: "sure", paint: { "fill-color": p.acc, "fill-opacity": 0.16 } },
    { id: "sure-line", type: "line", source: "sure", paint: { "line-color": p.acc, "line-width": 2 } },
  ];
  return baseStyle(dark, {
    sources: {
      photos: { type: "geojson", data: NONE, cluster: true, clusterRadius: 40, clusterMaxZoom: 16, clusterProperties: { n: ["+", ["get", "n"]], pk: ["+", ["get", "p"]] } },
      found: { type: "geojson", data: NONE }, near: { type: "geojson", data: NONE },
      approx: { type: "geojson", data: NONE }, areas: { type: "geojson", data: NONE }, points: { type: "geojson", data: NONE }, known: { type: "geojson", data: NONE }, sure: { type: "geojson", data: NONE },
    },
    layers,
  }, layer);
}

export type PlaceMapProps = {
  dark: boolean; p: Palette;
  /** Choosing: the place chosen (null: none yet), and what a choice does. Without onChange the map only shows. */
  value?: Chosen | null; onChange?: (c: Chosen) => void;
  /** Where to look first, when nothing is chosen: a point and a zoom, or the points to fit. */
  around?: { lat: number; lon: number; zoom?: number } | null; fit?: { lat: number; lon: number }[];
  /** The photos' folder (it may name the town, for the search). */
  folder?: string;
  /** A spot of photos pressed "See them": its place in the spots (the page opens them). */
  onSpot?: (index: number) => void;
  /** The photos' spots, when the page reads them itself (read again after a change); else read once here. */
  spots?: Spots | null;
  /** To move the view from the page: to a point, or to take in some points. */
  ref?: Ref<PlaceMapHandle>;
  /** More to do at a point tapped (the Map page: photos here…). */
  actions?: (lat: number, lon: number) => PointAction[];
  /** Tall, in pixels (the page's own size when 0: position it). */
  height?: number;
  label?: string;
  /** Pick circles (the Map page): the spots picked (their place in the spots), a tap or a group flips them, a box adds. */
  pick?: { picked: Set<number>; flip: (is: number[]) => void; add: (is: number[]) => void; onDone: () => void; note?: string } | null;
  /** More buttons in the bar, after the search. */
  tools?: ReactNode;
};

export type PlaceMapHandle = { flyTo: (lat: number, lon: number, zoom?: number) => void; fit: (points: { lat: number; lon: number }[]) => void };

export default function PlaceMap({ dark, p, value, onChange, around, fit, folder = "", onSpot, actions, height = 420, label, spots: given, ref, pick, tools }: PlaceMapProps) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const marker = useRef<maplibregl.Marker | null>(null);
  const [layer, setLayer] = useMapLayer();
  const [shown, setShownState] = useState<Shown>(readShown);
  const setShown = (s: Shown) => { setShownState(s); try { localStorage.setItem(SHOWN_KEY, JSON.stringify(s)); } catch { /* this map only */ } };
  const [read, setRead] = useState<Spots | null>(null);
  const spots = given ?? read;
  const [saved, setSaved] = useState<SavedPlace[]>([]);
  const [known, setKnown] = useState<Known[]>([]);
  const [knownNote, setKnownNote] = useState("");
  const [years, setYears] = useState<[number, number] | null>(null);
  const [kind, setKind] = useState<"all" | "photos" | "videos">("all");
  const [panel, setPanel] = useState(false);
  const [ready, setReady] = useState(false);
  // "Save a place here": the point, its name and how wide, in a small form over the map.
  const [saving, setSaving] = useState<{ lat: number; lon: number; name?: string; wide?: number } | null>(null);
  // What is near a point (its panel), and what it found (dots on the map).
  const [nearAt, setNearAt] = useState<{ lat: number; lon: number } | null>(null);
  const [nearFound, setNearFound] = useState<Found[]>([]);
  // Pick circles: by taps, or a box drawn (the map then pans with two fingers or the buttons only).
  const [boxing, setBoxing] = useState(false);
  const [drawn, setDrawn] = useState<{ x: number; y: number; w: number; h: number } | null>(null);
  const live = useRef({ value, onChange, onSpot, actions, spots, saved, known, pick, boxing, nearFound, showFound: (_f: Found) => {} });
  live.current = { value, onChange, onSpot, actions, spots, saved, known, pick, boxing, nearFound, showFound: (f: Found) => showFound(f) };

  useEffect(() => { if (given === undefined) loadSpots().then(setRead, () => setRead({ spots: [], towns: [] })); loadSaved().then(setSaved, () => setSaved([])); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useImperativeHandle(ref, () => ({
    flyTo: (lat, lon, zoom = 13) => map.current?.flyTo({ center: [lon, lat], zoom, speed: 1.6, essential: true }),
    fit: (points) => {
      if (!map.current || !points.length) return;
      const lats = points.map((x) => x.lat), lons = points.map((x) => x.lon);
      map.current.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 50, maxZoom: 16, speed: 1.6, essential: true });
    },
  }), []);
  const span = useMemo(() => {
    const ys = (spots?.spots ?? []).flatMap((s) => (s[6] != null && s[7] != null ? [s[6], s[7]] : []));
    return ys.length ? [Math.min(...ys), Math.max(...ys)] as [number, number] : null;
  }, [spots]);
  const [from, to] = years ?? span ?? [0, 9999];

  // The map, made once; its data through the effects below, so the view stays where it is.
  useEffect(() => {
    if (!box.current) return;
    const start = value ?? around ?? null;
    const made = new maplibregl.Map({
      container: box.current, style: style(dark, p, layer), attributionControl: { compact: true },
      center: start ? [start.lon, start.lat] : [0, 25], zoom: value ? zoomFor(value.error_m) : around?.zoom ?? (around ? 14 : 1.5),
      maxZoom: 19, dragRotate: false, pitchWithRotate: false, fadeDuration: 0,
    });
    made.touchZoomRotate.disableRotation();
    made.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    made.addControl(new maplibregl.FullscreenControl(), "top-right");
    made.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    if (!value && !around && fit && fit.length) {
      const lats = fit.map((x) => x.lat), lons = fit.map((x) => x.lon);
      made.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 48, maxZoom: 17, duration: 0 });
    }
    const choose = (c: Chosen) => live.current.onChange?.(c);
    const here = (lat: number, lon: number): PointAction[] => [
      ...(live.current.onChange ? [{ label: live.current.value ? "Move the place here" : "Put the place here", primary: true,
        run: () => choose({ lat, lon, error_m: live.current.value?.error_m ?? 10, label: "", saved: null }) }] : []),
      ...(live.current.actions?.(lat, lon) ?? []),
      { label: "Save a place here", run: () => setSaving({ lat, lon }) },
      { label: "What is near here", run: () => setNearAt({ lat, lon }) },
    ];
    // A tap off the photos and places: the point's card (its coordinates, Copy, and what this map can do there).
    foldCredits(made);
    // Picking: a circle's or a group's spots flipped (the indices of the spots under them).
    const leaves = async (f: maplibregl.MapGeoJSONFeature): Promise<number[]> => {
      if (!f.properties.cluster) return [Number(f.properties.i)];
      const all = await (made.getSource("photos") as GeoJSONSource).getClusterLeaves(f.properties.cluster_id as number, Infinity, 0);
      return all.map((x) => Number(x.properties?.i));
    };
    const picking = () => !!live.current.pick;
    made.on("click", (e) => {
      if (picking()) return;
      const hit = made.queryRenderedFeatures([[e.point.x - 10, e.point.y - 10], [e.point.x + 10, e.point.y + 10]], { layers: ["cluster", "photo", "approx", "place", "known", "near-dot"].filter((l) => made.getLayer(l)) });
      if (!hit.length) showPoint(made, e.lngLat.lat, e.lngLat.lng, { actions: here(e.lngLat.lat, e.lngLat.lng) });
    });
    made.on("click", "cluster", async (e: MapLayerMouseEvent) => {
      const f = e.features?.[0];
      if (!f) return;
      if (picking()) { live.current.pick?.flip(await leaves(f)); return; }
      const zoom = await (made.getSource("photos") as GeoJSONSource).getClusterExpansionZoom(f.properties.cluster_id as number);
      made.easeTo({ center: (f.geometry as unknown as { coordinates: [number, number] }).coordinates, zoom: zoom + 0.3, duration: 450 });
    });
    made.on("click", "approx", (e: MapLayerMouseEvent) => {
      const f = e.features?.[0];
      if (f && picking()) { if (!made.queryRenderedFeatures(e.point, { layers: ["photo", "cluster"] }).length) live.current.pick?.flip([Number(f.properties.i)]); return; }
      const s = f ? live.current.spots?.spots[Number(f.properties.i)] : undefined;
      if (!s) return;
      const n = Number(f!.properties.n);
      showPoint(made, s[1], s[0], { title: `${fmt(n)} ${n === 1 ? "file" : "files"} somewhere here`, about: `Approximate: within about ${fmt(Math.round((s[5] ?? 0) / 100) / 10)} km · ${live.current.spots?.towns[s[9]] ?? ""}`,
        actions: live.current.onSpot ? [{ label: n === 1 ? "See it" : `See the ${fmt(n)}`, primary: true, run: () => live.current.onSpot?.(Number(f!.properties.i)) }] : [] });
    });
    made.on("click", "photo", (e: MapLayerMouseEvent) => {
      const f = e.features?.[0];
      if (f && picking()) { live.current.pick?.flip([Number(f.properties.i)]); return; }
      const s = f ? live.current.spots?.spots[Number(f.properties.i)] : undefined;
      if (!s) return;
      const n = Number(f!.properties.n);
      const yrs = s[6] ? (s[6] === s[7] ? ` · ${s[6]}` : ` · ${s[6]}–${s[7]}`) : "";
      const town = live.current.spots?.towns[s[9]] ?? "";
      showPoint(made, s[1], s[0], { title: `${fmt(n)} ${n === 1 ? "file" : "files"} here${yrs}`, about: town,
        actions: [
          ...(live.current.onSpot ? [{ label: n === 1 ? "See it" : `See the ${fmt(n)}`, primary: !live.current.onChange, run: () => live.current.onSpot?.(Number(f!.properties.i)) }] : []),
          ...(live.current.onChange ? [{ label: "Use this spot", primary: true, run: () => choose({ lat: s[1], lon: s[0], error_m: 25, label: "", saved: null }) }] : []),
          { label: "What is near here", run: () => setNearAt({ lat: s[1], lon: s[0] }) },
        ] });
    });
    made.on("click", "place", (e: MapLayerMouseEvent) => {
      const f = e.features?.[0];
      if (picking()) return;
      const s = f ? live.current.saved.find((x) => x.id === Number(f.properties.id)) : undefined;
      if (!s) return;
      showPoint(made, s.lat, s.lon, { title: s.name, about: `${s.kind === "home" ? "Your home" : "Your place"} · within ${fmt(radiusOf(s))} m${s.used ? ` · ${fmt(s.used)} files set to it` : ""}`,
        actions: [
          ...(live.current.onChange ? [{ label: `Use ${s.name}`, primary: true, run: () => choose({ lat: s.lat, lon: s.lon, error_m: radiusOf(s), label: s.name, saved: s.id }) }] : []),
          { label: "Open it", run: () => { window.location.hash = `#/my-places?place=${s.id}`; } },
        ] });
    });
    made.on("click", "known", (e: MapLayerMouseEvent) => {
      const f = e.features?.[0];
      if (picking()) return;
      const k = f ? live.current.known[Number(f.properties.i)] : undefined;
      if (!k) return;
      showPoint(made, k.lat, k.lon, { title: k.name, about: k.about,
        actions: live.current.onChange ? [{ label: `Use ${k.name}`, primary: true, run: () => choose({ lat: k.lat, lon: k.lon, error_m: 50, label: k.name, saved: null }) }] : [] });
    });
    made.on("click", "near-dot", (e: MapLayerMouseEvent) => {
      const f = e.features?.[0];
      const n = f ? live.current.nearFound[Number(f.properties.i)] : undefined;
      if (n && !picking()) live.current.showFound(n);
    });
    for (const id of ["cluster", "photo", "approx", "place", "known", "near-dot"]) {
      made.on("mouseenter", id, () => { made.getCanvas().style.cursor = "pointer"; });
      made.on("mouseleave", id, () => { made.getCanvas().style.cursor = ""; });
    }
    made.on("load", () => setReady(true));
    map.current = made;
    return () => { made.remove(); map.current = null; marker.current = null; setReady(false); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A new ground (dark, satellite): the style again, then the data again.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    const m = map.current;
    if (!m) return;
    setReady(false);
    m.setStyle(style(dark, p, layer));
    m.once("styledata", () => setReady(true));
  }, [dark, p, layer]); // eslint-disable-line react-hooks/exhaustive-deps

  // Nothing to look at given: the view takes in the 40 spots with the most files, once.
  const framed = useRef(false);
  useEffect(() => {
    const m = map.current;
    if (!m || framed.current || !spots?.spots.length) return;
    framed.current = true;
    if (value || around || fit?.length) return;
    const top = spots.spots.filter((x) => x[4] === "exact").sort((a, b) => b[2] + b[3] - a[2] - a[3]).slice(0, 40);
    if (!top.length) return;
    const lats = top.map((x) => x[1]), lons = top.map((x) => x[0]);
    m.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 40, maxZoom: 14, duration: 0 });
  }, [spots]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (id: string, data: unknown) => (map.current?.getSource(id) as GeoJSONSource | undefined)?.setData(data as never);
  useEffect(() => { if (ready) set("photos", shown.photos && spots ? photosOf(spots.spots, from, to, kind, true, pick?.picked) : NONE); }, [ready, spots, shown.photos, from, to, kind, pick?.picked]);
  useEffect(() => { if (ready) set("approx", shown.approx && spots ? photosOf(spots.spots, from, to, kind, false, pick?.picked) : NONE); }, [ready, spots, shown.approx, from, to, kind, pick?.picked]);
  // Drawing a box, the map doesn't pan with one finger or the mouse (two fingers and the buttons still move it).
  const picking = !!pick;
  useEffect(() => { if (!picking) setBoxing(false); }, [picking]);
  useEffect(() => {
    const m = map.current;
    if (!m || !picking || !boxing) return;
    m.dragPan.disable();
    const stage = m.getCanvasContainer();
    const canvas = m.getCanvas();
    canvas.style.cursor = "crosshair"; canvas.style.touchAction = "none";
    // Draw a box: one finger, a pen or the mouse draws it, and every circle in it is picked; two fingers cancel it.
    const fingers = new Set<number>();
    let from: { x: number; y: number } | null = null, till: { x: number; y: number } | null = null;
    const at = (e: PointerEvent) => { const r = stage.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
    const down = (e: PointerEvent) => {
      fingers.add(e.pointerId);
      if (fingers.size > 1 || (e.pointerType === "mouse" && e.button !== 0)) { from = till = null; setDrawn(null); return; }
      from = till = at(e);
      try { stage.setPointerCapture(e.pointerId); } catch { /* not captured: still drawn while over the map */ }
    };
    const move = (e: PointerEvent) => {
      if (!from || fingers.size > 1) return;
      till = at(e);
      setDrawn({ x: Math.min(from.x, till.x), y: Math.min(from.y, till.y), w: Math.abs(till.x - from.x), h: Math.abs(till.y - from.y) });
    };
    const up = async (e: PointerEvent) => {
      fingers.delete(e.pointerId);
      const a = from, b = till;
      from = till = null; setDrawn(null);
      if (!a || !b || e.type === "pointercancel" || Math.abs(a.x - b.x) + Math.abs(a.y - b.y) < 8) return;
      const hit = m.queryRenderedFeatures([[Math.min(a.x, b.x), Math.min(a.y, b.y)], [Math.max(a.x, b.x), Math.max(a.y, b.y)]],
        { layers: ["photo", "cluster", "approx"].filter((l) => m.getLayer(l)) });
      const is = new Set<number>();
      for (const f of hit) {
        if (!f.properties.cluster) { is.add(Number(f.properties.i)); continue; }
        const all = await (m.getSource("photos") as GeoJSONSource).getClusterLeaves(f.properties.cluster_id as number, Infinity, 0);
        all.forEach((x) => is.add(Number(x.properties?.i)));
      }
      if (is.size) live.current.pick?.add([...is]);
    };
    const upped = (e: PointerEvent) => void up(e);
    stage.addEventListener("pointerdown", down); stage.addEventListener("pointermove", move);
    stage.addEventListener("pointerup", upped); stage.addEventListener("pointercancel", upped);
    return () => {
      stage.removeEventListener("pointerdown", down); stage.removeEventListener("pointermove", move);
      stage.removeEventListener("pointerup", upped); stage.removeEventListener("pointercancel", upped);
      m.dragPan.enable(); canvas.style.cursor = ""; canvas.style.touchAction = ""; setDrawn(null);
    };
  }, [picking, boxing, ready]);
  useEffect(() => { if (ready) { const x = placesOf(saved, shown); set("points", x.points); set("areas", x.areas); } }, [ready, saved, shown.places, shown.homes]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (ready) set("known", shown.known ? knownOf(known) : NONE); }, [ready, known, shown.known]);
  useEffect(() => { if (ready) set("sure", sureOf(value)); }, [ready, value?.lat, value?.lon, value?.error_m]); // eslint-disable-line react-hooks/exhaustive-deps

  // The known places round the middle of the view, when shown and near enough (asked again after a move).
  useEffect(() => {
    const m = map.current;
    if (!m || !shown.known) return;
    let timer = 0;
    const ask = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        if (m.getZoom() < 14) { setKnown([]); setKnownNote("Zoom in to see the known places"); return; }
        const c = m.getCenter();
        request<Near>(`/places/near?lat=${c.lat.toFixed(5)}&lon=${c.lng.toFixed(5)}&radius=1200`)
          .then((r) => { setKnown(r.found); setKnownNote(r.found.length ? "" : "No known place near the middle"); }, () => setKnownNote("The known places couldn't be read"));
      }, 400);
    };
    ask();
    m.on("moveend", ask);
    return () => { window.clearTimeout(timer); m.off("moveend", ask); };
  }, [shown.known, ready]);

  // The pin of the place chosen: dragged to move; the view goes to it when it is off the view.
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    if (!value) { marker.current?.remove(); marker.current = null; return; }
    if (!marker.current) {
      marker.current = new maplibregl.Marker({ color: p.acc, draggable: !!onChange }).setLngLat([value.lon, value.lat]).addTo(m);
      marker.current.on("dragend", () => {
        const at = marker.current!.getLngLat();
        live.current.onChange?.({ lat: at.lat, lon: at.lng, error_m: live.current.value?.error_m ?? 10, label: "", saved: null });
      });
    } else marker.current.setLngLat([value.lon, value.lat]);
    // Off the view, far too wide a view, or its circle wider than the view: to the pin, the circle in view.
    const b = m.getBounds();
    const across = Math.min(b.getNorth() - b.getSouth(), (b.getEast() - b.getWest()) * Math.cos((value.lat * Math.PI) / 180)) * 111320;
    if (!b.contains([value.lon, value.lat]) || m.getZoom() < zoomFor(value.error_m) - 3 || 2.2 * value.error_m > across)
      m.easeTo({ center: [value.lon, value.lat], zoom: 2.2 * value.error_m > across ? zoomFor(value.error_m) : Math.max(m.getZoom(), zoomFor(value.error_m)), duration: 500 });
  }, [value?.lat, value?.lon, value?.error_m]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (ready) set("near", nearAt ? nearOf(nearFound) : NONE); if (ready && !nearAt) set("found", NONE); }, [ready, nearFound, nearAt]); // eslint-disable-line react-hooks/exhaustive-deps
  // The map's middle and how far its view reaches (half its diagonal), for the search to look there.
  const view = () => {
    const m = map.current;
    if (!m) return null;
    const c = m.getCenter(), b = m.getBounds();
    return { lat: c.lat, lon: c.lng, radius: nearbyM(b.getNorth(), b.getWest(), b.getSouth(), b.getEast()) / 2 };
  };
  // A place found: its outline or street drawn, the view round it, its card (use it, save it, what is near).
  const showFound = (f: Found, as: { label?: string; why?: string; from?: string } = {}) => {
    const m = map.current;
    if (!m) return;
    set("found", foundOf(f));
    const pts = f.shape ? f.shape.parts.flat() : [];
    if (pts.length > 1) {
      const lons = pts.map((q) => q[0]), lats = pts.map((q) => q[1]);
      m.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 70, maxZoom: 18, speed: 1.6, essential: true });
    } else m.flyTo({ center: [f.lon, f.lat], zoom: Math.max(m.getZoom(), 17), speed: 1.6, essential: true });
    const wide = widthOf(f);
    const label = as.label || (f.named === false ? "" : f.name);
    const facts = (f.facts ?? []).filter((x) => ["Address", "Phone", "Website", "Opening hours"].includes(x.label)).map((x) => `${x.label}: ${x.value}`);
    showPoint(m, f.lat, f.lon, {
      title: as.label && as.label !== f.name ? `${as.label}?` : f.name,
      about: [as.label && as.label !== f.name ? `On the map: ${f.name}` : "", f.about, as.why || f.why, f.metres != null && f.metres > 0 ? `${far(f.metres)} from ${as.from ?? "the middle of the map"}` : "", ...facts].filter(Boolean).join(" · "),
      actions: [
        ...(onChange ? [{ label: label ? `Use ${label}` : "Use this place", primary: true, run: () => onChange({ lat: f.lat, lon: f.lon, error_m: wide, label, saved: null }) }] : []),
        { label: label ? `Save “${label}” as a place` : "Save a place here", primary: !onChange, run: () => setSaving({ lat: f.lat, lon: f.lon, name: label, wide: exactness(wide).m }) },
        { label: "What is near here", run: () => setNearAt({ lat: f.lat, lon: f.lon }) },
        ...(f.url ? [{ label: f.source === "map" ? "Open in OpenStreetMap" : "Open its page", run: () => { window.open(f.url, "_blank", "noopener,noreferrer"); } }] : []),
      ],
    });
  };
  const flyTo = (lat: number, lon: number, m = 50) => map.current?.flyTo({ center: [lon, lat], zoom: zoomFor(m), speed: 1.6, essential: true });
  const picked = (c: Chosen) => {
    if (onChange) onChange(c);
    else if (map.current) { flyTo(c.lat, c.lon, c.error_m); showPoint(map.current, c.lat, c.lon, { title: c.label || undefined, actions: actions?.(c.lat, c.lon) ?? [] }); }
  };

  return (
    <div className="pm">
      <div className="pm-bar">
        <PlaceSearch folder={folder} view={view} onPick={picked} onShow={showFound} satellite={layer === "satellite"}
          onTown={(t) => map.current?.flyTo({ center: [t.lon, t.lat], zoom: 13, speed: 1.6, essential: true })} onNear={setNearAt} />
        {tools}
        <button type="button" className={`btn small${panel ? " on" : ""}`} aria-expanded={panel} onClick={() => setPanel(!panel)}><Layers size={15} aria-hidden />Show</button>
      </div>
      {panel && (
        <div className="pm-panel" role="group" aria-label="What the map shows">
          <div className="pm-toggles">
            {([["photos", "Your photos", ImageIcon], ["approx", "Approximate ones", ImageIcon], ["places", "Your places", Bookmark], ["homes", "Your homes", Home], ["known", "Known places", Landmark]] as const).map(([k, l, Icon]) => (
              <label key={k} className={`pm-toggle${shown[k] ? " on" : ""}`}><input type="checkbox" checked={shown[k]} onChange={(e) => setShown({ ...shown, [k]: e.target.checked })} />
                <Icon size={15} aria-hidden />{l}</label>
            ))}
            <span className="seg" role="radiogroup" aria-label="The ground">
              {([["map", "Map", MapIcon], ["satellite", "Satellite", Globe]] as const).map(([k, l, Icon]) => (
                <button key={k} type="button" role="radio" aria-checked={layer === k} className={layer === k ? "on" : ""} onClick={() => setLayer(k)}><Icon size={14} aria-hidden />{l}</button>))}
            </span>
          </div>
          {shown.photos && span && (
            <div className="pm-filters">
              <label>From <select value={from} onChange={(e) => setYears([Number(e.target.value), Math.max(Number(e.target.value), to)])}>
                {Array.from({ length: span[1] - span[0] + 1 }, (_, i) => span[0] + i).map((y) => <option key={y}>{y}</option>)}</select></label>
              <label>to <select value={to} onChange={(e) => setYears([Math.min(from, Number(e.target.value)), Number(e.target.value)])}>
                {Array.from({ length: span[1] - span[0] + 1 }, (_, i) => span[0] + i).map((y) => <option key={y}>{y}</option>)}</select></label>
              <span className="seg" role="radiogroup" aria-label="Which files">
                {([["all", "All"], ["photos", "Photos"], ["videos", "Videos"]] as const).map(([k, l]) => (
                  <button key={k} type="button" role="radio" aria-checked={kind === k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>{l}</button>))}
              </span>
              {years && <button type="button" className="btn small ghost" onClick={() => setYears(null)}>Every year</button>}
            </div>
          )}
          {shown.known && knownNote && <p className="sub pm-note">{knownNote}</p>}
          <p className="sub pm-note"><span className="pm-key k-photo" /> your photos <span className="pm-key k-approx" /> approximate (as wide as unsure) <span className="pm-key k-place" /> your places <span className="pm-key k-home" /> your homes
            <span className="pm-key k-known" /> known places · a tap shows a point and its coordinates, it changes nothing</p>
        </div>
      )}
      {pick && (
        <div className="pm-pickbar" role="group" aria-label="Pick circles">
          <span className="seg" role="radiogroup" aria-label="How to pick">
            <button type="button" role="radio" aria-checked={!boxing} className={!boxing ? "on" : ""} onClick={() => setBoxing(false)}><Pointer size={14} aria-hidden />Tap circles</button>
            <button type="button" role="radio" aria-checked={boxing} className={boxing ? "on" : ""} onClick={() => setBoxing(true)}><BoxSelect size={14} aria-hidden />Draw a box</button>
          </span>
          <span className="sub">{boxing ? "Drag round the circles to pick them all. Two fingers or + and − still move the map." : "A tap picks a circle or a group, a second tap unpicks it. The map still moves."}</span>
          {pick.note && <span className="pm-picked" aria-live="polite">{pick.note}</span>}
          <button type="button" className="btn small ghost" onClick={pick.onDone}>Done</button>
        </div>
      )}
      {nearAt && <NearPanel at={nearAt} satellite={layer === "satellite"} onShow={(f) => showFound(f, { from: "the point looked round" })} onFound={setNearFound}
        onClose={() => { setNearAt(null); setNearFound([]); map.current?.getContainer().querySelector<HTMLButtonElement>(".maplibregl-popup-close-button")?.click(); }} />}
      <div className="pm-stage">
        <div ref={box} className="pm-map" style={height ? { height } : undefined} role="region"
          aria-label={label ?? (pick ? "Map: tap circles to pick them, or draw a box round them" : onChange ? "Map: tap a point, a photo or a place to see it, then choose; drag the pin to move it" : "Map: tap a point, a photo or a place to see it")} />
        {drawn && <div className="pm-box" style={{ left: drawn.x, top: drawn.y, width: drawn.w, height: drawn.h }} aria-hidden />}
      </div>
      {saving && <SaveHere key={`${saving.lat},${saving.lon}`} at={saving} name={saving.name} wide={saving.wide} onClose={() => setSaving(null)} onSaved={(place) => {
        setSaving(null);
        loadSaved(true).then(setSaved, () => undefined);
        if (onChange) onChange({ lat: place.lat, lon: place.lon, error_m: place.radius_m ?? 10, label: place.name, saved: place.id });
      }} />}
      {onChange && value && <Exactness value={value} onChange={onChange} />}
    </div>
  );
}

/** A new place of yours at a point: its name and how wide it is (the circle photos in it count as there). */
function SaveHere({ at, name: named = "", wide: width = 50, onClose, onSaved }: { at: { lat: number; lon: number }; name?: string; wide?: number; onClose: () => void;
  onSaved: (p: SavedPlace) => void }) {
  const [name, setName] = useState(named);
  const [wide, setWide] = useState(width);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const save = async () => {
    setBusy(true); setProblem("");
    try {
      const made = await post<{ id: number; name: string; existing?: boolean }>("/saved-places", { name: name.trim(), lat: at.lat, lon: at.lon, error_m: wide, radius_m: wide, only_new: true });
      onSaved({ id: made.id, name: made.name, lat: at.lat, lon: at.lon, error_m: wide, radius_m: wide, kind: "", used: 0 });
    } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  return (
    <form className="pm-save" onSubmit={(e) => { e.preventDefault(); if (name.trim()) void save(); }} aria-label="Save a place here">
      <b>A new place at <span className="mono">{at.lat.toFixed(5)}, {at.lon.toFixed(5)}</span></b>
      <label className="pm-save-name">Its name<input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoFocus placeholder="Grandma's house, Testel beach…" /></label>
      <span className="seg seg-wrap" role="radiogroup" aria-label="How wide">
        {EXACTNESS.map((x) => <button key={x.m} type="button" role="radio" aria-checked={wide === x.m} className={wide === x.m ? "on" : ""} title={x.hint} onClick={() => setWide(x.m)}>{x.label}</button>)}
      </span>
      {problem && <p className="note" role="alert">{problem}</p>}
      <span className="pm-save-do">
        <button type="submit" className="btn small primary" disabled={busy || !name.trim()}>{busy ? "Saving…" : "Save the place"}</button>
        <button type="button" className="btn small ghost" onClick={onClose} disabled={busy}>Cancel</button>
        <span className="sub">Its kind, note and photos: on the Places page.</span>
      </span>
    </form>
  );
}

/** How exact the place chosen is, as named choices; the circle on the map follows. */
export function Exactness({ value, onChange }: { value: Chosen; onChange: (c: Chosen) => void }) {
  const now = exactness(value.error_m);
  return (
    <div className="pm-exact">
      <span className="pm-at"><MapPin size={14} aria-hidden /><b>{value.label || "A point of the map"}</b><span className="mono sub">{value.lat.toFixed(5)}, {value.lon.toFixed(5)}</span></span>
      <span className="seg seg-wrap" role="radiogroup" aria-label="How exact">
        {EXACTNESS.map((x) => (
          <button key={x.m} type="button" role="radio" aria-checked={now.m === x.m} className={now.m === x.m ? "on" : ""} title={x.hint}
            onClick={() => onChange({ ...value, error_m: x.m })}>{x.label}</button>
        ))}
      </span>
      <span className="sub">{now.hint}</span>
    </div>
  );
}
