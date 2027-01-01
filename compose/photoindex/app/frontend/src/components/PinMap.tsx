/** One place on lab2's own map: where a photo was taken, a circle as wide as how sure it is, the photos' points
 * round it, and, when it can be changed, the pin moved on purpose only: dragged, or "Move the pin here" pressed on
 * the card a tap opens. A tap alone changes nothing: it shows the point, its coordinates and Copy (lib/mapPoint).
 * Nothing is asked of another server. */
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef } from "react";

import { LayerControl, baseStyle, useMapLayer, type Layer } from "@/components/StreetMap";
import type { Palette } from "@/lib/hooks";
import { showPoint, tapToLook } from "@/lib/mapPoint";

maplibregl.setWorkerUrl(workerUrl);

export type Pin = { lat: number; lon: number; error_m: number | null };
/** Where the camera looked: its direction (degrees from north) and how wide it saw (degrees across). */
export type Cone = { direction: number; across: number };

const NONE = { type: "FeatureCollection" as const, features: [] };
/** The camera's view as a wedge from the point, CONE_M long. */
const CONE_M = 60;
function wedge(pin: Pin, cone: Cone) {
  const ring: [number, number][] = [[pin.lon, pin.lat]];
  const half = Math.min(cone.across, 170) / 2;
  for (let i = 0; i <= 24; i++) {
    const a = ((cone.direction - half + (i / 24) * 2 * half) * Math.PI) / 180;
    ring.push([pin.lon + (CONE_M * Math.sin(a)) / (111320 * Math.cos((pin.lat * Math.PI) / 180)), pin.lat + (CONE_M * Math.cos(a)) / 110540]);
  }
  ring.push([pin.lon, pin.lat]);
  return { type: "FeatureCollection" as const, features: [{ type: "Feature" as const, properties: {}, geometry: { type: "Polygon" as const, coordinates: [ring] } }] };
}

/** A circle of so many metres round a point, as a polygon (64 corners). */
function circle(pin: Pin) {
  const r = Math.max(pin.error_m ?? 0, 0);
  const ring: [number, number][] = [];
  for (let i = 0; i <= 64; i++) {
    const a = (i / 64) * 2 * Math.PI;
    ring.push([pin.lon + (r * Math.sin(a)) / (111320 * Math.cos((pin.lat * Math.PI) / 180)), pin.lat + (r * Math.cos(a)) / 110540]);
  }
  return { type: "FeatureCollection" as const, features: r >= 15 ? [{ type: "Feature" as const, properties: {}, geometry: { type: "Polygon" as const, coordinates: [ring] } }] : [] };
}

/** How near to show a place known within so many metres. */
const zoomFor = (m: number | null) => (!m || m < 50 ? 17 : m < 300 ? 16 : m < 1500 ? 14 : m < 6000 ? 12 : m < 60000 ? 9 : 6);

type Dots = [number, number][];
/** Points with photos: the place's own (where their files say) and those near it set to no place. */
export type Spot = { lat: number; lon: number; n: number; kind: "own" | "near" };
const spotsOf = (list: Spot[] | undefined) => ({ type: "FeatureCollection" as const,
  features: (list ?? []).map((s, i) => ({ type: "Feature" as const, properties: { i, n: s.n, own: s.kind === "own" ? 1 : 0 }, geometry: { type: "Point" as const, coordinates: [s.lon, s.lat] } })) });
const dotsOf = (dots: Dots | undefined) => ({ type: "FeatureCollection" as const,
  features: (dots ?? []).map(([lat, lon]) => ({ type: "Feature" as const, properties: {}, geometry: { type: "Point" as const, coordinates: [lon, lat] } })) });

function style(dark: boolean, p: Palette, pin: Pin | null, cone: Cone | null | undefined, layer: Layer, dots?: Dots, spots?: Spot[]): StyleSpecification {
  const edge = dark ? "#000" : "#fff";
  return baseStyle(dark, {
    sources: { sure: { type: "geojson", data: pin ? circle(pin) : NONE }, cone: { type: "geojson", data: pin && cone ? wedge(pin, cone) : NONE },
      dots: { type: "geojson", data: dotsOf(dots) }, spots: { type: "geojson", data: spotsOf(spots) } },
    layers: [
      { id: "dots", type: "circle", source: "dots", paint: { "circle-radius": 5, "circle-color": p.acc2, "circle-opacity": 0.8, "circle-stroke-color": edge, "circle-stroke-width": 1 } },
      { id: "spots", type: "circle", source: "spots",
        paint: { "circle-radius": ["min", ["+", 8, ["/", ["get", "n"], 3]], 18], "circle-color": ["case", ["==", ["get", "own"], 1], p.good, p.acc2],
          "circle-opacity": ["case", ["==", ["get", "own"], 1], 0.55, 0.95], "circle-stroke-color": edge, "circle-stroke-width": 1.5 } },
      { id: "spots-n", type: "symbol", source: "spots", filter: [">", ["get", "n"], 1],
        layout: { "text-field": ["number-format", ["get", "n"], { locale: "en" }], "text-font": ["Noto Sans Medium"], "text-size": 11, "text-allow-overlap": true },
        paint: { "text-color": p.ink, "text-halo-color": edge, "text-halo-width": 1 } },
      { id: "cone-fill", type: "fill", source: "cone", paint: { "fill-color": p.acc, "fill-opacity": 0.22 } },
      { id: "cone-line", type: "line", source: "cone", paint: { "line-color": p.acc, "line-width": 1.5, "line-opacity": 0.8 } },
      { id: "sure-fill", type: "fill", source: "sure", paint: { "fill-color": p.acc2, "fill-opacity": 0.14 } },
      { id: "sure-line", type: "line", source: "sure", paint: { "line-color": p.acc2, "line-width": 1.5, "line-dasharray": [2, 1.5] } },
    ],
  }, layer);
}

export default function PinMap({ pin, dark, p, onPick, nearZoom, cone, around, dots, spots, onSpot, label }: {
  pin: Pin | null; dark: boolean; p: Palette; onPick?: (lat: number, lon: number, zoom: number) => void; nearZoom?: number; cone?: Cone | null;
  dots?: Dots; // the photos' own points, beside the pin (a spot found in them)
  spots?: Spot[]; onSpot?: (i: number) => void; // points with photos, and what a press on "See its photos" does
  label?: string;
  around?: { lat: number; lon: number; zoom: number }; // where to look while there is no pin yet
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const marker = useRef<maplibregl.Marker | null>(null);
  const pick = useRef(onPick);
  pick.current = onPick;
  const props = useRef({ pin, spots, onSpot });
  props.current = { pin, spots, onSpot };
  const [layer, setLayer] = useMapLayer();
  const layerNow = useRef(layer);
  layerNow.current = layer;
  const control = useRef<LayerControl | null>(null);

  useEffect(() => {
    if (!box.current) return;
    const made = new maplibregl.Map({
      container: box.current, style: style(dark, p, pin, cone, layerNow.current, dots, spots), attributionControl: { compact: true },
      center: pin ? [pin.lon, pin.lat] : around ? [around.lon, around.lat] : [2, 30], zoom: pin ? (nearZoom ?? zoomFor(pin.error_m)) : around?.zoom ?? 1.5, maxZoom: 19,
      dragRotate: false, pitchWithRotate: false, fadeDuration: 0,
    });
    made.touchZoomRotate.disableRotation();
    made.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    made.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    control.current = new LayerControl(() => layerNow.current, setLayer);
    made.addControl(control.current, "top-left");
    // A tap shows; the pin moves only by its drag or by "Move the pin here" on the card.
    const moveHere = () => (pick.current ? [{ label: props.current.pin ? "Move the pin here" : "Put it here", primary: !props.current.pin,
      run: (lat: number, lon: number) => pick.current?.(lat, lon, made.getZoom()) }] : []);
    tapToLook(made, ["dots", "spots"], () => ({ actions: moveHere() }));
    made.on("click", "dots", (e) => {
      const f = e.features?.[0];
      if (!f) return;
      const [lon, lat] = (f.geometry as unknown as { coordinates: [number, number] }).coordinates;
      showPoint(made, lat, lon, { title: "Where a photo says it was taken", actions: moveHere() });
    });
    made.on("click", "spots", (e) => {
      const f = e.features?.[0];
      const s = f ? props.current.spots?.[Number(f.properties?.i)] : undefined;
      if (!f || !s) return;
      const i = Number(f.properties?.i);
      const see = props.current.onSpot ? [{ label: s.n === 1 ? "See the photo" : `See its ${s.n} photos`, primary: true, run: () => props.current.onSpot?.(i) }] : [];
      showPoint(made, s.lat, s.lon, { title: s.kind === "own" ? `${s.n === 1 ? "1 of its photos" : `${s.n} of its photos`}, where their files say` : `${s.n === 1 ? "1 photo" : `${s.n} photos`} near it, set to no place`,
        actions: [...see, ...moveHere()] });
    });
    for (const id of ["dots", "spots"]) {
      made.on("mouseenter", id, () => { made.getCanvas().style.cursor = "pointer"; });
      made.on("mouseleave", id, () => { made.getCanvas().style.cursor = ""; });
    }
    map.current = made;
    return () => { made.remove(); map.current = null; marker.current = null; };
    // Made once; the pin moves through the effect below, so the view stays where it is.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const put = () => {
      (m.getSource("sure") as GeoJSONSource | undefined)?.setData(pin ? circle(pin) : NONE);
      (m.getSource("cone") as GeoJSONSource | undefined)?.setData(pin && cone ? wedge(pin, cone) : NONE);
      (m.getSource("spots") as GeoJSONSource | undefined)?.setData(spotsOf(props.current.spots));
    };
    if (m.isStyleLoaded()) put(); else m.once("load", put);
    if (!pin) { marker.current?.remove(); marker.current = null; return; }
    if (!marker.current) {
      marker.current = new maplibregl.Marker({ color: p.acc, draggable: !!onPick }).setLngLat([pin.lon, pin.lat]).addTo(m);
      marker.current.on("dragend", () => { const at = marker.current!.getLngLat(); pick.current?.(at.lat, at.lng, m.getZoom()); });
    } else {
      marker.current.setLngLat([pin.lon, pin.lat]);
    }
    // Off the view, or the view far wider than the pin's spot (the whole world, before a place was chosen): to the pin.
    if (!m.getBounds().contains([pin.lon, pin.lat]) || m.getZoom() < zoomFor(pin.error_m) - 3) m.easeTo({ center: [pin.lon, pin.lat], zoom: Math.max(m.getZoom(), zoomFor(pin.error_m)), duration: 400 });
  }, [pin?.lat, pin?.lon, pin?.error_m, cone?.direction, cone?.across, spots]); // eslint-disable-line react-hooks/exhaustive-deps

  // The photos' points come after the map: once, the view takes in those within 1.5 km of the pin (a photo put
  // far away stays on the map, out of the first view, so the place is never lost in a wide one).
  const fitted = useRef(false);
  useEffect(() => {
    const m = map.current;
    if (!m || fitted.current || !spots?.length) return;
    fitted.current = true;
    const from = pin ?? spots[0];
    const m1 = (a: { lat: number; lon: number }) => Math.hypot((a.lat - from.lat) * 111320, (a.lon - from.lon) * 111320 * Math.cos((from.lat * Math.PI) / 180));
    const near = spots.filter((s) => m1(s) < 1500);
    if (!near.length) return;
    const lats = [from.lat, ...near.map((s) => s.lat)], lons = [from.lon, ...near.map((s) => s.lon)];
    m.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 36, maxZoom: 18, duration: 0 });
  }, [spots]); // eslint-disable-line react-hooks/exhaustive-deps

  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    map.current?.setStyle(style(dark, p, pin, cone, layer, dots, spots));
    control.current?.update();
  }, [dark, p, layer]); // eslint-disable-line react-hooks/exhaustive-deps

  return <div ref={box} className="pin-map" role="region" aria-label={label ?? (onPick ? "Map: tap a point to see it; drag the pin, or Move the pin here, to change it" : "Map of where it was taken")} />;
}
