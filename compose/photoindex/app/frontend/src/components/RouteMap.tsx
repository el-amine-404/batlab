/** An event's stops on lab2's map, in time order: a line from one to the next and each stop numbered. A tap on a
 * stop opens its first photo. */
import * as maplibregl from "maplibre-gl";
import type { StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef } from "react";

import { LayerControl, baseStyle, useMapLayer, type Layer } from "@/components/StreetMap";
import type { Palette } from "@/lib/hooks";
import { tapToLook } from "@/lib/mapPoint";

maplibregl.setWorkerUrl(workerUrl);

export type Stop = { lat: number; lon: number; count: number };

/** One marker per place: a route that comes back to a stop shows its numbers on one (1·3), not one over another. */
function markers(stops: Stop[]) {
  const out: { lat: number; lon: number; n: number[]; i: number }[] = [];
  stops.forEach((s, i) => {
    const same = out.find((m) => Math.abs(m.lat - s.lat) < 0.0015 && Math.abs(m.lon - s.lon) < 0.0015 / Math.cos((s.lat * Math.PI) / 180));
    if (same) same.n.push(i + 1); else out.push({ lat: s.lat, lon: s.lon, n: [i + 1], i });
  });
  return out;
}

function style(dark: boolean, p: Palette, layer: Layer, stops: Stop[]): StyleSpecification {
  const edge = dark ? "#000" : "#fff";
  return baseStyle(dark, {
    sources: {
      route: { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: stops.map((s) => [s.lon, s.lat]) } } },
      stops: { type: "geojson", data: { type: "FeatureCollection", features: markers(stops).map((m) => ({
        type: "Feature", properties: { i: m.i, n: m.n.join("·"), wide: m.n.length > 1 ? 1 : 0 }, geometry: { type: "Point", coordinates: [m.lon, m.lat] } })) } },
    },
    layers: [
      { id: "route-edge", type: "line", source: "route", layout: { "line-join": "round", "line-cap": "round" }, paint: { "line-color": edge, "line-width": 7 } },
      { id: "route", type: "line", source: "route", layout: { "line-join": "round", "line-cap": "round" }, paint: { "line-color": p.acc, "line-width": 4 } },
      { id: "stop", type: "circle", source: "stops", paint: { "circle-radius": ["case", ["==", ["get", "wide"], 1], 16, 12], "circle-color": p.acc, "circle-stroke-color": edge, "circle-stroke-width": 2.5 } },
      { id: "stop-n", type: "symbol", source: "stops",
        layout: { "text-field": ["get", "n"], "text-font": ["Noto Sans Medium"], "text-size": 12, "text-allow-overlap": true },
        paint: { "text-color": p.onColour } },
    ],
  }, layer);
}

export default function RouteMap({ stops, dark, p, label, onStop }: { stops: Stop[]; dark: boolean; p: Palette; label: string; onStop: (i: number) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const now = useRef(stops);
  now.current = stops;
  const call = useRef(onStop);
  call.current = onStop;
  const [layer, setLayer] = useMapLayer();
  const layerNow = useRef(layer);
  layerNow.current = layer;
  const control = useRef<LayerControl | null>(null);

  useEffect(() => {
    if (!box.current || !now.current.length) return;
    const first = now.current[0];
    const made = new maplibregl.Map({
      container: box.current, style: style(dark, p, layerNow.current, now.current), attributionControl: { compact: true },
      center: [first.lon, first.lat], zoom: 15, maxZoom: 20, dragRotate: false, pitchWithRotate: false, fadeDuration: 0,
      cooperativeGestures: true,
    });
    made.touchZoomRotate.disableRotation();
    made.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    made.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    control.current = new LayerControl(() => layerNow.current, setLayer);
    made.addControl(control.current, "top-left");
    if (now.current.length > 1) {
      const b = new maplibregl.LngLatBounds();
      now.current.forEach((s) => b.extend([s.lon, s.lat]));
      made.fitBounds(b, { padding: 56, maxZoom: 16, duration: 0 });
    }
    tapToLook(made, ["stop"]);
    made.on("click", (e) => {
      const hit = made.queryRenderedFeatures([[e.point.x - 12, e.point.y - 12], [e.point.x + 12, e.point.y + 12]], { layers: ["stop"] })[0];
      if (hit) call.current(Number(hit.properties?.i));
    });
    made.on("mouseenter", "stop", () => { made.getCanvas().style.cursor = "pointer"; });
    made.on("mouseleave", "stop", () => { made.getCanvas().style.cursor = ""; });
    map.current = made;
    return () => { made.remove(); map.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const started = useRef(true);
  useEffect(() => {
    if (started.current) { started.current = false; return; }
    map.current?.setStyle(style(dark, p, layer, now.current));
    control.current?.update();
  }, [dark, p, layer]);

  return <div ref={box} className="pin-map route-map" role="region" aria-label={label} />;
}
