/** Every map's tap: it shows, it never changes anything. A tap on the map opens a small card at that point with
 * its coordinates and Copy, and the map's own buttons (Move the pin here…): a change is always a press on one of
 * them, never the tap itself. The card is built from DOM nodes (no HTML from data). */
import * as maplibregl from "maplibre-gl";

import { copyText } from "@/components/Actions";

export type PointAction = { label: string; run: (lat: number, lon: number) => void; primary?: boolean };
export type PointCard = { title?: string; about?: string; actions?: PointAction[] };

export const coords = (lat: number, lon: number) => `${lat.toFixed(6)}, ${lon.toFixed(6)}`;

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, text?: string) {
  const e = document.createElement(tag);
  e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** The card at a point: what it is, its coordinates, Copy and the actions given. */
export function showPoint(map: maplibregl.Map, lat: number, lon: number, card: PointCard = {}) {
  const box = el("div", "pt-pop");
  if (card.title) box.appendChild(el("b", "pt-pop-title", card.title));
  if (card.about) box.appendChild(el("span", "pt-pop-about", card.about));
  const at = el("span", "pt-pop-at", coords(lat, lon));
  box.appendChild(at);
  const row = el("div", "pt-pop-do");
  const copy = el("button", "btn small", "Copy");
  copy.type = "button";
  copy.title = "Copy the coordinates (latitude, longitude): they paste into Google Maps, a message, or the place's search here";
  copy.addEventListener("click", (e) => {
    e.stopPropagation();
    copyText(coords(lat, lon)).then(() => { copy.textContent = "Copied ✓"; }, () => {
      copy.textContent = "Select and copy";
      const range = document.createRange();
      range.selectNodeContents(at);
      window.getSelection()?.removeAllRanges();
      window.getSelection()?.addRange(range);
    });
  });
  row.appendChild(copy);
  const popup = new maplibregl.Popup({ closeButton: true, closeOnClick: true, offset: 12, maxWidth: "260px", className: "pt-popup" });
  for (const a of card.actions ?? []) {
    const b = el("button", `btn small${a.primary ? " primary" : ""}`, a.label);
    b.type = "button";
    b.addEventListener("click", (e) => { e.stopPropagation(); popup.remove(); a.run(lat, lon); });
    row.appendChild(b);
  }
  box.appendChild(row);
  return popup.setLngLat([lon, lat]).setDOMContent(box).addTo(map);
}

/** The map's credits start folded to their (i) on a phone, where open they cover a third of a small map. */
export function foldCredits(map: maplibregl.Map) {
  if (!window.matchMedia("(max-width: 700px)").matches) return;
  map.once("load", () => {
    const c = map.getContainer().querySelector(".maplibregl-ctrl-attrib.maplibregl-compact-show");
    c?.classList.remove("maplibregl-compact-show");
    c?.removeAttribute("open");
  });
}

/** Every map calls this once: a tap where none of `layers` is (their own taps do their own thing) shows the point's card. */
export function tapToLook(map: maplibregl.Map, layers: string[], card: () => PointCard = () => ({})) {
  foldCredits(map);
  map.on("click", (e) => {
    const there = layers.filter((id) => map.getLayer(id));
    if (there.length && map.queryRenderedFeatures([[e.point.x - 10, e.point.y - 10], [e.point.x + 10, e.point.y + 10]], { layers: there }).length) return;
    showPoint(map, e.lngLat.lat, e.lngLat.lng, card());
  });
}
