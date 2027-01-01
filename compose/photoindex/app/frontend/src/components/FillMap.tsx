/** The places suggested for one folder's photos on lab2's map: a point per spot, with how many photos it would
 * give that place; ticked ones in the accent colour, the others hollow. A tap on a point ticks or unticks its
 * photos. */
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef } from "react";

import { LayerControl, baseStyle, useMapLayer, type Layer } from "@/components/StreetMap";
import type { Palette } from "@/lib/hooks";
import { tapToLook } from "@/lib/mapPoint";

maplibregl.setWorkerUrl(workerUrl);

export type Spot = { lat: number; lon: number; ids: number[]; on: number };

const points = (spots: Spot[]) => ({ type: "FeatureCollection" as const,
  features: spots.map((s, i) => ({ type: "Feature" as const, properties: { i, n: s.ids.length, on: s.on > 0 ? 1 : 0 },
    geometry: { type: "Point" as const, coordinates: [s.lon, s.lat] } })) });

function style(dark: boolean, p: Palette, layer: Layer, spots: Spot[]): StyleSpecification {
  const edge = dark ? "#000" : "#fff";
  return baseStyle(dark, {
    sources: { spots: { type: "geojson", data: points(spots) } },
    layers: [
      { id: "spot", type: "circle", source: "spots",
        paint: { "circle-radius": ["min", ["+", 10, ["/", ["get", "n"], 3]], 20],
          "circle-color": ["case", ["==", ["get", "on"], 1], p.acc, edge], "circle-stroke-color": p.acc, "circle-stroke-width": 2.5 } },
      { id: "spot-n", type: "symbol", source: "spots",
        layout: { "text-field": ["number-format", ["get", "n"], { locale: "en" }], "text-font": ["Noto Sans Medium"], "text-size": 12, "text-allow-overlap": true },
        paint: { "text-color": ["case", ["==", ["get", "on"], 1], p.onColour, p.ink] } },
    ],
  }, layer);
}

export default function FillMap({ spots, dark, p, label, onSpot }: { spots: Spot[]; dark: boolean; p: Palette; label: string; onSpot: (i: number) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const now = useRef(spots);
  now.current = spots;
  const call = useRef(onSpot);
  call.current = onSpot;
  const [layer, setLayer] = useMapLayer();
  const layerNow = useRef(layer);
  layerNow.current = layer;
  const control = useRef<LayerControl | null>(null);

  useEffect(() => {
    if (!box.current || !now.current.length) return;
    const first = now.current[0];
    const made = new maplibregl.Map({
      container: box.current, style: style(dark, p, layerNow.current, now.current), attributionControl: { compact: true },
      center: [first.lon, first.lat], zoom: 16, maxZoom: 20, dragRotate: false, pitchWithRotate: false, fadeDuration: 0,
    });
    made.touchZoomRotate.disableRotation();
    made.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    made.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    control.current = new LayerControl(() => layerNow.current, setLayer);
    made.addControl(control.current, "top-left");
    if (now.current.length > 1) {
      const b = new maplibregl.LngLatBounds();
      now.current.forEach((s) => b.extend([s.lon, s.lat]));
      made.fitBounds(b, { padding: 48, maxZoom: 17, duration: 0 });
    }
    tapToLook(made, ["spot"]);
    made.on("click", (e) => {
      const hit = made.queryRenderedFeatures([[e.point.x - 10, e.point.y - 10], [e.point.x + 10, e.point.y + 10]], { layers: ["spot"] })[0];
      if (hit) call.current(Number(hit.properties?.i));
    });
    made.on("mouseenter", "spot", () => { made.getCanvas().style.cursor = "pointer"; });
    made.on("mouseleave", "spot", () => { made.getCanvas().style.cursor = ""; });
    map.current = made;
    return () => { made.remove(); map.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const put = () => (m.getSource("spots") as GeoJSONSource | undefined)?.setData(points(spots));
    if (m.isStyleLoaded()) put(); else m.once("load", put);
  }, [spots]);

  const started = useRef(true);
  useEffect(() => {
    if (started.current) { started.current = false; return; }
    map.current?.setStyle(style(dark, p, layer, now.current));
    control.current?.update();
  }, [dark, p, layer]);

  return <div ref={box} className="pin-map fill-map" role="region" aria-label={label} />;
}
