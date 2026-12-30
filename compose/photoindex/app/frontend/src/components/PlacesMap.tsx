/** Every place of one's own on lab2's map: public ones blue, private ones (homes) amber, each with its name;
 * a tap on one opens it. Map / Satellite as on every map. Nothing is asked of another server (Satellite: lab2 asks). */
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef } from "react";

import { LayerControl, baseStyle, useMapLayer, type Layer } from "@/components/StreetMap";
import type { Palette } from "@/lib/hooks";

maplibregl.setWorkerUrl(workerUrl);

export type MapPlace = { id: number; name: string; lat: number; lon: number; private: boolean };

const collection = (places: MapPlace[], chosen: number | null) => ({
  type: "FeatureCollection" as const,
  features: places.map((x) => ({
    type: "Feature" as const, id: x.id, geometry: { type: "Point" as const, coordinates: [x.lon, x.lat] },
    properties: { id: x.id, name: x.name.split(/ [–—-] /)[0].replace(/, [^,]+$/, ""), private: x.private ? 1 : 0, chosen: x.id === chosen ? 1 : 0 },
  })),
});

function style(dark: boolean, p: Palette, places: MapPlace[], chosen: number | null, layer: Layer): StyleSpecification {
  const colour = ["case", ["==", ["get", "private"], 1], p.acc2, p.acc] as unknown as string;
  return baseStyle(dark, {
    sources: { mine: { type: "geojson", data: collection(places, chosen) } },
    layers: [
      { id: "mine-halo", type: "circle", source: "mine", filter: ["==", ["get", "chosen"], 1],
        paint: { "circle-radius": 16, "circle-color": colour, "circle-opacity": 0.25 } },
      { id: "mine", type: "circle", source: "mine",
        paint: { "circle-radius": ["case", ["==", ["get", "chosen"], 1], 9, 7], "circle-color": colour, "circle-stroke-color": p.card, "circle-stroke-width": 2 } },
      { id: "mine-name", type: "symbol", source: "mine",
        layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Medium"], "text-size": 12, "text-offset": [0, 1.1], "text-anchor": "top",
          "text-max-width": 10, "text-optional": true },
        paint: { "text-color": p.ink, "text-halo-color": p.card, "text-halo-width": 1.6 } },
    ],
  }, layer);
}

/** Fits them all in (one alone: close round it). */
function fit(map: maplibregl.Map, places: MapPlace[], quick = false) {
  if (!places.length) return;
  if (places.length === 1) { map.jumpTo({ center: [places[0].lon, places[0].lat], zoom: 15 }); return; }
  const b = new maplibregl.LngLatBounds();
  for (const x of places) b.extend([x.lon, x.lat]);
  // Room for the buttons (top), and for the names under the points (bottom).
  map.fitBounds(b, { padding: { top: 64, right: 64, bottom: 56, left: 48 }, maxZoom: 15, duration: quick ? 0 : 600 });
}

export default function PlacesMap({ places, dark, p, chosen, onPick }: {
  places: MapPlace[]; dark: boolean; p: Palette; chosen: number | null; onPick: (id: number) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const pick = useRef(onPick);
  pick.current = onPick;
  const now = useRef({ places, chosen });
  now.current = { places, chosen };
  const [layer, setLayer] = useMapLayer();
  const layerNow = useRef(layer);
  layerNow.current = layer;
  const control = useRef<LayerControl | null>(null);

  useEffect(() => {
    if (!box.current) return;
    const made = new maplibregl.Map({
      container: box.current, style: style(dark, p, places, chosen, layerNow.current), attributionControl: { compact: true },
      center: [0, 30], zoom: 1.5, maxZoom: 19, dragRotate: false, pitchWithRotate: false, fadeDuration: 0,
    });
    made.touchZoomRotate.disableRotation();
    made.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    made.addControl(new maplibregl.FullscreenControl(), "top-right");
    control.current = new LayerControl(() => layerNow.current, setLayer);
    made.addControl(control.current, "top-left");
    made.on("click", "mine", (e) => { const id = e.features?.[0]?.properties?.id; if (typeof id === "number") pick.current(id); });
    made.on("mouseenter", "mine", () => { made.getCanvas().style.cursor = "pointer"; });
    made.on("mouseleave", "mine", () => { made.getCanvas().style.cursor = ""; });
    fit(made, places, true);
    map.current = made;
    return () => { made.remove(); map.current = null; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // A new list (renamed, moved, imported) or another one chosen: the points again, the view kept.
  useEffect(() => {
    const source = map.current?.getSource("mine") as GeoJSONSource | undefined;
    source?.setData(collection(places, chosen));
  }, [places, chosen]);
  // Fitted again only when places are added or taken away.
  const count = places.length;
  useEffect(() => { if (map.current) fit(map.current, now.current.places); }, [count]);
  // The one chosen in the list: the map goes to it.
  useEffect(() => {
    const x = places.find((y) => y.id === chosen);
    if (x && map.current) map.current.easeTo({ center: [x.lon, x.lat], zoom: Math.max(map.current.getZoom(), 15), duration: 500 });
  }, [chosen]); // eslint-disable-line react-hooks/exhaustive-deps

  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }  // made with it
    map.current?.setStyle(style(dark, p, now.current.places, now.current.chosen, layer));
    control.current?.update();
  }, [dark, p, layer]);

  return <div ref={box} className="pin-map places-map" role="region" aria-label="Your places on the map" />;
}
