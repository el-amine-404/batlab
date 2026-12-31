/** One place on lab2's own map: where a photo was taken, a circle as wide as how sure it is, and, when it can
 * be changed, a click (or a drag of the pin) puts it elsewhere. Nothing is asked of another server. */
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef } from "react";

import { LayerControl, baseStyle, useMapLayer, type Layer } from "@/components/StreetMap";
import type { Palette } from "@/lib/hooks";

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
const dotsOf = (dots: Dots | undefined) => ({ type: "FeatureCollection" as const,
  features: (dots ?? []).map(([lat, lon]) => ({ type: "Feature" as const, properties: {}, geometry: { type: "Point" as const, coordinates: [lon, lat] } })) });

function style(dark: boolean, p: Palette, pin: Pin | null, cone: Cone | null | undefined, layer: Layer, dots?: Dots): StyleSpecification {
  return baseStyle(dark, {
    sources: { sure: { type: "geojson", data: pin ? circle(pin) : NONE }, cone: { type: "geojson", data: pin && cone ? wedge(pin, cone) : NONE },
      dots: { type: "geojson", data: dotsOf(dots) } },
    layers: [
      { id: "dots", type: "circle", source: "dots", paint: { "circle-radius": 4, "circle-color": p.acc2, "circle-opacity": 0.75, "circle-stroke-color": dark ? "#000" : "#fff", "circle-stroke-width": 1 } },
      { id: "cone-fill", type: "fill", source: "cone", paint: { "fill-color": p.acc, "fill-opacity": 0.22 } },
      { id: "cone-line", type: "line", source: "cone", paint: { "line-color": p.acc, "line-width": 1.5, "line-opacity": 0.8 } },
      { id: "sure-fill", type: "fill", source: "sure", paint: { "fill-color": p.acc2, "fill-opacity": 0.14 } },
      { id: "sure-line", type: "line", source: "sure", paint: { "line-color": p.acc2, "line-width": 1.5, "line-dasharray": [2, 1.5] } },
    ],
  }, layer);
}

export default function PinMap({ pin, dark, p, onPick, nearZoom, cone, around, dots, label }: {
  pin: Pin | null; dark: boolean; p: Palette; onPick?: (lat: number, lon: number, zoom: number) => void; nearZoom?: number; cone?: Cone | null;
  dots?: Dots; // the photos' own points, beside the pin (a spot found in them)
  label?: string;
  around?: { lat: number; lon: number; zoom: number }; // where to look while there is no pin yet
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const marker = useRef<maplibregl.Marker | null>(null);
  const pick = useRef(onPick);
  pick.current = onPick;
  const [layer, setLayer] = useMapLayer();
  const layerNow = useRef(layer);
  layerNow.current = layer;
  const control = useRef<LayerControl | null>(null);

  useEffect(() => {
    if (!box.current) return;
    const made = new maplibregl.Map({
      container: box.current, style: style(dark, p, pin, cone, layerNow.current, dots), attributionControl: { compact: true },
      center: pin ? [pin.lon, pin.lat] : around ? [around.lon, around.lat] : [2, 30], zoom: pin ? (nearZoom ?? zoomFor(pin.error_m)) : around?.zoom ?? 1.5, maxZoom: 19,
      dragRotate: false, pitchWithRotate: false, fadeDuration: 0,
    });
    made.touchZoomRotate.disableRotation();
    made.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    made.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    control.current = new LayerControl(() => layerNow.current, setLayer);
    made.addControl(control.current, "top-left");
    made.on("click", (e) => pick.current?.(e.lngLat.lat, e.lngLat.lng, made.getZoom()));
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
  }, [pin?.lat, pin?.lon, pin?.error_m, cone?.direction, cone?.across]); // eslint-disable-line react-hooks/exhaustive-deps

  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    map.current?.setStyle(style(dark, p, pin, cone, layer, dots));
    control.current?.update();
  }, [dark, p, layer]); // eslint-disable-line react-hooks/exhaustive-deps

  return <div ref={box} className="pin-map" role="region" aria-label={label ?? (onPick ? "Map: click where it was taken" : "Map of where it was taken")} />;
}
