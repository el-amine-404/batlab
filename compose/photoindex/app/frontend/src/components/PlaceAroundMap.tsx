/** One place of one's own on lab2's map with what is round it: its pin (dragged, the place is offered to move),
 * the ring of NEAR_M, the photos near it set to no place as numbered points (a tap picks or unpicks one), its own
 * photos where their files say they were taken (to see whether the pin is right), and the other places. */
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef } from "react";

import { LayerControl, baseStyle, useMapLayer, type Layer } from "@/components/StreetMap";
import type { Palette } from "@/lib/hooks";
import { tapToLook } from "@/lib/mapPoint";

maplibregl.setWorkerUrl(workerUrl);

export type Point = { lat: number; lon: number; ids: number[]; photos: number; videos: number; first: string; last: string };
export type Other = { id: number; name: string; lat: number; lon: number; metres: number };
type At = { lat: number; lon: number };

const ring = (at: At, r: number) => {
  const out: [number, number][] = [];
  for (let i = 0; i <= 64; i++) {
    const a = (i / 64) * 2 * Math.PI;
    out.push([at.lon + (r * Math.sin(a)) / (111320 * Math.cos((at.lat * Math.PI) / 180)), at.lat + (r * Math.cos(a)) / 110540]);
  }
  return { type: "FeatureCollection" as const, features: [{ type: "Feature" as const, properties: {}, geometry: { type: "LineString" as const, coordinates: out } }] };
};
const points = (list: Point[], picked?: Set<number>) => ({ type: "FeatureCollection" as const,
  features: list.map((pt, i) => ({ type: "Feature" as const, id: i, properties: { i, n: pt.ids.length, picked: picked?.has(i) ? 1 : 0 },
    geometry: { type: "Point" as const, coordinates: [pt.lon, pt.lat] } })) });
const named = (list: Other[]) => ({ type: "FeatureCollection" as const,
  features: list.map((o) => ({ type: "Feature" as const, properties: { name: o.name }, geometry: { type: "Point" as const, coordinates: [o.lon, o.lat] } })) });

/** Its own photos farther than this from the pin are left out of the first view (they are on the map). */
export const FIT_M = 1000;
export const metres = (a: At, b: At) => {
  const k = Math.PI / 180;
  const x = (b.lon - a.lon) * k * Math.cos(((a.lat + b.lat) / 2) * k);
  return Math.round(Math.hypot(x, (b.lat - a.lat) * k) * 6371000);
};

type Data = { pin: At; near: Point[]; own: Point[]; others: Other[]; picked: Set<number>; nearM: number };

function style(dark: boolean, p: Palette, layer: Layer, d: Data): StyleSpecification {
  const edge = dark ? "#000" : "#fff";
  const font = ["Noto Sans Medium"];
  return baseStyle(dark, {
    sources: { ring: { type: "geojson", data: ring(d.pin, d.nearM) }, near: { type: "geojson", data: points(d.near, d.picked) },
      own: { type: "geojson", data: points(d.own) }, others: { type: "geojson", data: named(d.others) } },
    layers: [
      { id: "ring-edge", type: "line", source: "ring", paint: { "line-color": "#ffffff", "line-width": 4, "line-opacity": 0.45 } },
      { id: "ring", type: "line", source: "ring", paint: { "line-color": p.acc, "line-width": 2, "line-dasharray": [2, 2], "line-opacity": 0.9 } },
      { id: "others-dot", type: "circle", source: "others", paint: { "circle-radius": 6, "circle-color": p.muted, "circle-stroke-color": edge, "circle-stroke-width": 2 } },
      { id: "others-name", type: "symbol", source: "others",
        layout: { "text-field": ["get", "name"], "text-font": font, "text-size": 12, "text-offset": [0, 1.2], "text-anchor": "top", "text-max-width": 10 },
        paint: { "text-color": p.ink, "text-halo-color": edge, "text-halo-width": 1.5 } },
      { id: "own-dot", type: "circle", source: "own",
        paint: { "circle-radius": ["min", ["+", 6, ["/", ["get", "n"], 4]], 14], "circle-color": p.good, "circle-opacity": 0.35, "circle-stroke-color": p.good, "circle-stroke-width": 2 } },
      { id: "own-n", type: "symbol", source: "own", filter: [">", ["get", "n"], 1],
        layout: { "text-field": ["number-format", ["get", "n"], { locale: "en" }], "text-font": font, "text-size": 11, "text-allow-overlap": true },
        paint: { "text-color": p.ink } },
      { id: "near-dot", type: "circle", source: "near",
        paint: { "circle-radius": ["min", ["+", 9, ["/", ["get", "n"], 3]], 20], "circle-color": ["case", ["==", ["get", "picked"], 1], p.acc, p.acc2],
          "circle-stroke-color": ["case", ["==", ["get", "picked"], 1], p.ink, edge], "circle-stroke-width": ["case", ["==", ["get", "picked"], 1], 3, 1.5] } },
      { id: "near-n", type: "symbol", source: "near",
        layout: { "text-field": ["number-format", ["get", "n"], { locale: "en" }], "text-font": font, "text-size": 12, "text-allow-overlap": true },
        paint: { "text-color": p.onColour } },
    ],
  }, layer);
}

export default function PlaceAroundMap({ pin, near, own, others, picked, nearM, dark, p, label, onNear, onOwn, onMove }: Data & {
  dark: boolean; p: Palette; label: string;
  onNear: (i: number) => void; onOwn: (i: number) => void; onMove: (lat: number, lon: number) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const marker = useRef<maplibregl.Marker | null>(null);
  const data = useRef<Data>({ pin, near, own, others, picked, nearM });
  data.current = { pin, near, own, others, picked, nearM };
  const calls = useRef({ onNear, onOwn, onMove });
  calls.current = { onNear, onOwn, onMove };
  const [layer, setLayer] = useMapLayer();
  const layerNow = useRef(layer);
  layerNow.current = layer;
  const control = useRef<LayerControl | null>(null);

  useEffect(() => {
    if (!box.current) return;
    const d = data.current;
    const made = new maplibregl.Map({
      container: box.current, style: style(dark, p, layerNow.current, d), attributionControl: { compact: true },
      center: [d.pin.lon, d.pin.lat], zoom: 17, maxZoom: 20, dragRotate: false, pitchWithRotate: false, fadeDuration: 0,
    });
    made.touchZoomRotate.disableRotation();
    made.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    made.addControl(new maplibregl.FullscreenControl(), "top-right");
    made.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    control.current = new LayerControl(() => layerNow.current, setLayer);
    made.addControl(control.current, "top-left");
    // In view: the pin, the points near it and its own photos' points within FIT_M (one file far off, a wrong
    // set or a wrong fix, would show the whole region with every point under the pin; the page says how many).
    // The dashed ring too: what is inside it and what is just outside are seen at once.
    const dLat = d.nearM / 111320, dLon = d.nearM / (111320 * Math.cos((d.pin.lat * Math.PI) / 180));
    const all = [d.pin, { lat: d.pin.lat - dLat, lon: d.pin.lon - dLon }, { lat: d.pin.lat + dLat, lon: d.pin.lon + dLon },
      ...d.near, ...d.own.filter((x) => metres(d.pin, x) <= FIT_M)];
    const b = new maplibregl.LngLatBounds();
    all.forEach((x) => b.extend([x.lon, x.lat]));
    made.fitBounds(b, { padding: 32, maxZoom: 18, duration: 0 });
    // A tap: the nearest point under the finger (a few pixels round it: a finger is wide).
    // Elsewhere, a tap shows the point and its coordinates, to copy; it changes nothing.
    tapToLook(made, ["near-dot", "own-dot"]);
    made.on("click", (e) => {
      const near = made.queryRenderedFeatures([[e.point.x - 10, e.point.y - 10], [e.point.x + 10, e.point.y + 10]], { layers: ["near-dot", "own-dot"] });
      const hit = near.find((f) => f.layer.id === "near-dot") ?? near[0];
      if (!hit) return;
      const i = Number(hit.properties?.i);
      if (hit.layer.id === "near-dot") calls.current.onNear(i); else calls.current.onOwn(i);
    });
    for (const id of ["near-dot", "own-dot"]) {
      made.on("mouseenter", id, () => { made.getCanvas().style.cursor = "pointer"; });
      made.on("mouseleave", id, () => { made.getCanvas().style.cursor = ""; });
    }
    marker.current = new maplibregl.Marker({ color: p.acc, draggable: true }).setLngLat([d.pin.lon, d.pin.lat]).addTo(made);
    marker.current.on("dragend", () => { const at = marker.current!.getLngLat(); calls.current.onMove(at.lat, at.lng); });
    map.current = made;
    return () => { made.remove(); map.current = null; marker.current = null; };
    // Made once; the data moves through the effects below, so the view stays where it is.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const put = () => {
      (m.getSource("near") as GeoJSONSource | undefined)?.setData(points(near, picked));
      (m.getSource("own") as GeoJSONSource | undefined)?.setData(points(own));
      (m.getSource("others") as GeoJSONSource | undefined)?.setData(named(others));
      (m.getSource("ring") as GeoJSONSource | undefined)?.setData(ring(pin, nearM));
    };
    if (m.isStyleLoaded()) put(); else m.once("load", put);
    marker.current?.setLngLat([pin.lon, pin.lat]);
  }, [near, own, others, picked, pin.lat, pin.lon, nearM]);

  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    map.current?.setStyle(style(dark, p, layer, data.current));
    control.current?.update();
  }, [dark, p, layer]);

  return <div ref={box} className="pin-map place-around-map" role="region" aria-label={label} />;
}
