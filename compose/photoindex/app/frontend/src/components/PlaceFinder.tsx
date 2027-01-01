import "@/styles/placefinder.css";
/** The shared map's search: one box for a place, however it is spelled.
 * - Where to look: the map's view (each answer says how far from its middle), or a town of any country, or a
 *   country (towns completed as typed, spelled right, offline on lab2: GeoNames);
 * - what is found on lab2 as it is typed: your places, your photos' spots, Morocco's official schools, lab2's
 *   map (places, streets, neighbourhoods, outlines of schools with no name), each with a picture when there is one;
 * - an official school: found on the map from its name and address (the schools near its street, named or not);
 * - the internet when asked (Wikipedia and OpenStreetMap: only the words sent), and the same words on other
 *   sites in a new tab (Google Maps, Bing…), whose link pasted here goes to the point;
 * - what is near a point, by kind (NearPanel). */
import {
  ArrowLeft, BedDouble, Bookmark, Building, Coffee, Compass, ExternalLink, Globe, Home, Image as ImageIcon, Landmark, LayoutGrid,
  Loader2, MapPin, Pill, Route, School, Search, ShoppingBag, Trees, X,
} from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";

import { request } from "@/lib/api";
import { said } from "@/components/FoundPlaces";
import { fmt, useDismiss } from "@/lib/hooks";

export type MapShape = { type: "lines" | "area"; parts: [number, number][][] };
export type Fact = { label: string; value: string };
/** A place found (lab2's map, the internet, a school's likely spot): what the map outlines and its card says. */
export type Found = {
  key: string; source: string; name: string; about: string; lat: number; lon: number; metres?: number; url?: string;
  picture?: string | null; shape?: MapShape | null; facts?: Fact[]; named?: boolean; kind?: string; layer?: string;
  name_ar?: string; why?: string; likely?: boolean; city?: string; country?: string;
};
export type School = { id: number; key: string; name: string; official_name: string; name_ar: string; address: string; commune: string;
  province: string; level: string; level_label: string; source: string };
type Town = { id: number; name: string; region: string; country: string; lat: number; lon: number; people: number; as: string };
type Country = { name: string; code: string; towns: number; lat: number; lon: number };
/** Where a search looks: the map's view, a town, or a country. */
export type Where = { kind: "view" } | { kind: "country"; country: string } | ({ kind: "town" } & Town);
type Mine = { id: number; name: string; lat: number; lon: number; error_m: number; radius_m: number | null; kind: string; used: number; photo?: number | null };
type Used = { lat: number; lon: number; photos: number; folder: string; town: string; photo?: number | null };
type Searched = { point: { lat: number; lon: number } | null; saved: Mine[]; used: Used[]; schools: School[]; map: Found[]; online: Found[];
  town: string; problem: string; asked: boolean; around: { kind: string; name: string; country: string } };
/** A place of one's own or a photo spot chosen: its point, how exact, its name and the saved place it is. */
export type Pick = { lat: number; lon: number; error_m: number; label: string; saved: number | null };

const WHERE_KEY = "photos:search-where";
const readWhere = (): Where => { try { const w = JSON.parse(localStorage.getItem(WHERE_KEY) ?? "null"); return w && w.kind ? w : { kind: "view" }; } catch { return { kind: "view" }; } };
const POINTY = /^\s*(-?\d{1,2}(\.\d+)?\s*,\s*-?\d{1,3}(\.\d+)?|https?:\/\/)/;
const titled = (t: string) => t.trim().replace(/\s+/g, " ").replace(/(^|\s)\S/g, (c) => c.toUpperCase());
export const far = (m: number) => (m < 1000 ? `${fmt(Math.round(m / 10) * 10 || m)} m` : `${(m / 1000).toFixed(m < 10000 ? 1 : 0)} km`);
const whereName = (w: Where) => (w.kind === "town" ? `${w.name}, ${w.country}` : w.kind === "country" ? w.country : "this map view");

/** The map's kinds as the groups of what is near, and their icons. */
const GROUP_OF: Record<string, string> = {};
const GROUP_KINDS: Record<string, string[]> = {
  schools: ["school", "kindergarten", "college", "university", "language_school", "music_school", "driving_school"],
  worship: ["place_of_worship", "shrine", "monastery"], food: ["cafe", "restaurant", "fast_food", "bakery", "ice_cream", "bar", "pub", "caterer"],
  shops: ["supermarket", "convenience", "marketplace", "clothes", "butcher", "mall", "hairdresser", "bank", "atm"],
  health: ["pharmacy", "hospital", "clinic", "doctors", "dentist"], parks: ["park", "garden", "playground", "pitch", "stadium", "sports_centre", "beach"],
  stay: ["hotel", "hostel", "guest_house", "camp_site"], streets: ["highway", "major_road", "minor_road", "path"],
  areas: ["neighbourhood", "suburb", "quarter", "locality", "hamlet", "village", "residential"],
};
for (const [g, kinds] of Object.entries(GROUP_KINDS)) for (const k of kinds) GROUP_OF[k] = g;
export const GROUP_ICON: Record<string, typeof MapPin> = { schools: School, worship: Landmark, food: Coffee, shops: ShoppingBag, health: Pill,
  parks: Trees, stay: BedDouble, public: Building, streets: Route, areas: LayoutGrid };
export const iconOf = (kind = "") => GROUP_ICON[GROUP_OF[kind] ?? ""] ?? MapPin;

/** A small picture of a place: a photo of yours, the internet's picture, the satellite round its point (only when
 * the maps show the satellite: else nothing is asked of Esri), or what it is. */
export function PlaceThumb({ photo, picture, lat, lon, kind, satellite, icon }: {
  photo?: number | null; picture?: string | null; lat?: number; lon?: number; kind?: string; satellite: boolean; icon?: typeof MapPin;
}) {
  const [failed, setFailed] = useState(false);
  const Icon = icon ?? iconOf(kind);
  if (!failed && photo) return <img className="pf-thumb" src={`/api/v1/files/${photo}/thumb.jpg`} alt="" loading="lazy" onError={() => setFailed(true)} />;
  if (!failed && picture) return <img className="pf-thumb" src={picture} alt="" loading="lazy" onError={() => setFailed(true)} />;
  if (satellite && lat != null && lon != null) {
    const z = 17, n = 2 ** z;
    const px = ((lon + 180) / 360) * n, py = ((1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2) * n;
    const x = Math.floor(px), y = Math.floor(py);
    return (
      <span className="pf-thumb pf-sat" aria-hidden style={{ backgroundImage: `url(/api/v1/satellite/${z}/${x}/${y}.jpg)`,
        backgroundPosition: `${-Math.round((px - x) * 256 - 28)}px ${-Math.round((py - y) * 256 - 28)}px` }}><span className="pf-sat-dot" /></span>
    );
  }
  return <span className="pf-thumb pf-icon" aria-hidden><Icon size={20} /></span>;
}

/** Search the same words on other sites, in a new tab: their link pasted back here goes to the point. */
export function elsewhere(words: string) {
  const q = encodeURIComponent(words);
  return [
    { name: "Google Maps", url: `https://www.google.com/maps/search/${q}` },
    { name: "Google", url: `https://www.google.com/search?q=${q}` },
    { name: "Bing Maps", url: `https://www.bing.com/maps?q=${q}` },
    { name: "Apple Maps", url: `https://maps.apple.com/?q=${q}` },
    { name: "OpenStreetMap", url: `https://www.openstreetmap.org/search?query=${q}` },
    { name: "Yandex Maps", url: `https://yandex.com/maps/?text=${q}` },
    { name: "DuckDuckGo", url: `https://duckduckgo.com/?q=${q}&ia=places` },
  ];
}

type Row = { key: string; section: string; name: string; second?: string; about: string; right?: string; tag?: string;
  thumb: { photo?: number | null; picture?: string | null; lat?: number; lon?: number; kind?: string; icon?: typeof MapPin };
  run: () => void };

/** The search box of the shared map. view: the map's middle and how far it reaches (the search looks there by
 * default); onPick: a place of one's own or a photo spot chosen; onShow: a place found, outlined on the map with
 * its card; onTown: a town chosen to look in (the map goes there); onNear: what is near a point. */
export function PlaceSearch({ folder = "", view, onPick, onShow, onTown, onNear, satellite, autoFocus }: {
  folder?: string; view: () => { lat: number; lon: number; radius: number } | null; onPick: (c: Pick) => void;
  onShow: (f: Found, as?: { label?: string; why?: string; from?: string }) => void; onTown?: (t: { lat: number; lon: number }) => void;
  onNear?: (at: { lat: number; lon: number }) => void; satellite: boolean; autoFocus?: boolean;
}) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<Searched | null>(null);
  const [asking, setAsking] = useState<"" | "lab2" | "online">("");
  const [problem, setProblem] = useState("");
  const [open, setOpen] = useState(false);
  const [where, setWhereState] = useState<Where>(readWhere);
  const [picking, setPicking] = useState(false);
  const [school, setSchool] = useState<School | null>(null);
  const [active, setActive] = useState(0);
  const [mine, setMine] = useState<Mine[]>([]);
  const setWhere = (w: Where) => { setWhereState(w); try { localStorage.setItem(WHERE_KEY, JSON.stringify(w)); } catch { /* this page only */ } };
  useEffect(() => { request<Mine[]>("/saved-places").then(setMine, () => setMine([])); }, []);
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => { setOpen(false); setPicking(false); });
  const stop = useRef<AbortController | null>(null);
  const ask = async (q: string, online: "no" | "yes", at: Where = where) => {
    if (!q.trim()) return;
    stop.current?.abort();
    const c = (stop.current = new AbortController());
    setAsking(online === "yes" ? "online" : "lab2"); setProblem("");
    try {
      const v = view();
      const scope = at.kind === "town" ? `&town=${at.id}` : at.kind === "country" ? `&country=${encodeURIComponent(at.country)}`
        : v ? `&lat=${v.lat.toFixed(5)}&lon=${v.lon.toFixed(5)}&radius=${Math.round(v.radius)}` : "";
      const out = await request<Searched>(`/where/search?q=${encodeURIComponent(q)}${scope}&online=${online}${folder ? `&folder=${encodeURIComponent(folder)}` : ""}`, { signal: c.signal });
      if (out.point) { choose({ lat: out.point.lat, lon: out.point.lon, error_m: 10, label: "", saved: null }); return; }
      setFound(out); setOpen(true); setActive(0);
    } catch (e) { if (!c.signal.aborted) setProblem(said(e)); } finally { if (!c.signal.aborted) setAsking(""); }
  };
  useEffect(() => {
    const q = text.trim();
    if (!q) { setFound(null); return; }
    if (POINTY.test(q)) return;
    const t = window.setTimeout(() => ask(q, "no"), 250);
    return () => window.clearTimeout(t);
  }, [text]); // eslint-disable-line react-hooks/exhaustive-deps
  const close = () => { setOpen(false); setPicking(false); setSchool(null); };
  const choose = (c: Pick) => { onPick(c); close(); setFound(null); setText(""); };
  const show = (f: Found, as?: { label?: string; why?: string }) => { onShow(f, { ...as, from: found?.around.kind === "view" ? "the middle of the map" : `the middle of ${found?.around.name || "the town"}` }); setOpen(false); };
  const inView = found?.around.kind === "view";
  const ofMine = (s: Mine): Row => ({ key: `s${s.id}`, section: "Your places", name: s.name, about: `Your ${s.kind === "home" ? "home" : "place"}${s.used ? ` · ${fmt(s.used)} files` : ""}`,
    thumb: { photo: s.photo, lat: s.lat, lon: s.lon, icon: s.kind === "home" ? Home : Bookmark },
    run: () => choose({ lat: s.lat, lon: s.lon, error_m: Math.max(s.radius_m ?? s.error_m ?? 30, 15), label: s.name, saved: s.id }) });
  const q = text.trim();
  const usual = !q ? [...mine].sort((a, b) => b.used - a.used).slice(0, 6).map(ofMine) : [];
  const rows: Row[] = !q ? usual : found ? [
    ...found.saved.map(ofMine),
    ...found.used.map((u): Row => ({ key: `u${u.lat},${u.lon}`, section: "Where your photos are", name: u.folder.split("/").pop() ?? u.folder,
      about: `${fmt(u.photos)} photos at this spot${u.town ? ` · ${u.town}` : ""}`, thumb: { photo: u.photo, lat: u.lat, lon: u.lon, icon: ImageIcon },
      run: () => choose({ lat: u.lat, lon: u.lon, error_m: 30, label: titled(text), saved: null }) })),
    ...found.schools.map((s): Row => ({ key: `school${s.id}`, section: "Morocco's official schools", name: s.name, second: s.name_ar,
      about: `${s.level_label} · ${[s.address, s.commune].filter(Boolean).join(", ")}`, tag: "Find it on the map", thumb: { icon: School },
      run: () => setSchool(s) })),
    ...found.map.map((f): Row => ({ key: f.key, section: `On lab2's map${found.around.name ? `, round ${inView ? found.around.name : found.town || found.around.name}` : ""}`,
      name: f.name, second: f.name_ar, about: f.about, right: inView && f.metres != null ? far(f.metres) : undefined,
      thumb: { lat: f.lat, lon: f.lon, kind: f.kind }, run: () => show(f) })),
    ...found.online.slice(0, 8).map((f): Row => ({ key: `o${f.key}`, section: "On the internet", name: f.name,
      about: [f.about, f.facts?.find((x) => x.label === "Address")?.value].filter(Boolean).join(" · "),
      right: f.metres != null && inView ? far(f.metres) : undefined, thumb: { picture: f.picture, lat: f.lat, lon: f.lon, kind: f.kind, icon: Globe }, run: () => show(f) })),
  ] : [];
  const words = [q, where.kind === "town" ? `${where.name}, ${where.country}` : where.kind === "country" ? where.country : found?.around.name ? `${found.around.name}${found.around.country ? `, ${found.around.country}` : ""}` : ""].filter(Boolean).join(", ");
  const keys = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setActive((a) => Math.min(a + 1, rows.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
    else if (e.key === "Enter") { e.preventDefault(); if (POINTY.test(text)) void ask(text, "no"); else if (rows[active]) rows[active].run(); else void ask(text, "yes"); }
    else if (e.key === "Escape") close();
  };
  let section = "";
  return (
    <div className="pm-search pf" ref={box}>
      <label className="tree-search-box"><Search size={15} aria-hidden />
        <input value={text} autoFocus={autoFocus} onChange={(e) => { setText(e.target.value); setOpen(true); setSchool(null); }} onFocus={() => setOpen(true)} maxLength={300}
          autoComplete="off" placeholder="Search a place, a school, a street, or paste a map link" aria-label="Search a place" role="combobox"
          aria-expanded={open} aria-controls="pf-list" onKeyDown={keys} />
        {asking === "lab2" && <Loader2 size={15} className="pf-spin" aria-label="Looking on lab2" />}
        {text && <button type="button" className="icon-btn" aria-label="Clear" onClick={() => { setText(""); setFound(null); setSchool(null); }}><X size={14} /></button>}
      </label>
      {open && (
        <div className="pf-pop" role="dialog" aria-label="Places found">
          <div className="pf-where">
            <span className="sub">Looking in</span>
            <button type="button" className={`pf-chip${picking ? " on" : ""}`} aria-expanded={picking} onClick={() => setPicking(!picking)}>
              {where.kind === "view" ? <Compass size={14} aria-hidden /> : <MapPin size={14} aria-hidden />}{where.kind === "view" ? "This map view" : whereName(where)}</button>
            {where.kind !== "view" && <button type="button" className="pf-chip ghost" onClick={() => { setWhere({ kind: "view" }); if (q) void ask(q, "no", { kind: "view" }); }}>This map view instead</button>}
          </div>
          {picking && <WherePicker where={where} onPick={(w) => {
            setWhere(w); setPicking(false);
            if (w.kind === "town") onTown?.({ lat: w.lat, lon: w.lon });
            if (q) void ask(q, "no", w);
          }} />}
          {school ? <SchoolFound school={school} satellite={satellite} onBack={() => setSchool(null)} onShow={(f) => show(f, { label: school.name, why: f.why })} /> : (
            <ul className="pf-list" id="pf-list" role="listbox" aria-label="Places found">
              {!q && onNear && (
                <li role="option" aria-selected={false}><button type="button" className="pf-row" onMouseDown={(e) => e.preventDefault()}
                  onClick={() => { const v = view(); if (v) { onNear({ lat: v.lat, lon: v.lon }); close(); } }}>
                  <span className="pf-thumb pf-icon" aria-hidden><Compass size={20} /></span>
                  <span className="pf-text"><b>What is near the middle of the map</b><span className="sub">Schools, mosques, cafés, streets…, named or not, the nearest first</span></span></button></li>
              )}
              {rows.map((r, i) => {
                const head = r.section !== section ? (section = r.section) : "";
                return [
                  head && <li key={`h${r.key}`} className="pf-head" role="presentation">{head}</li>,
                  <li key={r.key} role="option" aria-selected={i === active}>
                    <button type="button" className={`pf-row${i === active ? " on" : ""}`} onMouseDown={(e) => e.preventDefault()} onMouseEnter={() => setActive(i)} onClick={r.run}>
                      <PlaceThumb {...r.thumb} satellite={satellite} />
                      <span className="pf-text"><b>{r.name}{r.second && <span className="pf-ar" lang="ar" dir="rtl">{r.second}</span>}</b><span className="sub">{r.about}</span>
                        {r.tag && <span className="pf-tag">{r.tag} →</span>}</span>
                      {r.right && <span className="pf-far">{r.right}</span>}
                    </button></li>,
                ];
              })}
              {asking === "lab2" && !found && q && <li className="pf-head" role="presentation">Looking on lab2…</li>}
              {found && q && !rows.length && <li className="pf-none" role="presentation">Nothing on lab2 by that name in {found.around.kind === "view" ? "this map view" : found.town || whereName(where)}.
                Try another spelling, choose the town it is in above, or search the internet.</li>}
              {found?.problem && <li className="pf-none" role="alert">{found.problem}</li>}
              {problem && <li className="pf-none" role="alert">{problem}</li>}
              {q && !POINTY.test(q) && (
                <li className="pf-more" role="presentation">
                  {!found?.asked && (
                    <button type="button" className="pf-row" onMouseDown={(e) => e.preventDefault()} onClick={() => ask(text, "yes")} disabled={asking === "online"}>
                      <span className="pf-thumb pf-icon" aria-hidden>{asking === "online" ? <Loader2 size={20} className="pf-spin" /> : <Globe size={20} />}</span>
                      <span className="pf-text"><b>{asking === "online" ? "Asking…" : `Search the internet for “${q}”`}</b>
                        <span className="sub">Wikipedia and OpenStreetMap, from lab2: only these words{words !== q ? " and the town" : ""} are sent</span></span></button>
                  )}
                  <div className="pf-else">
                    <span className="sub">Or in a new tab, for “{words}”:</span>
                    <span className="pf-else-links">{elsewhere(words).map((s) => (
                      <a key={s.name} className="pf-chip" href={s.url} target="_blank" rel="noopener noreferrer" onMouseDown={(e) => e.preventDefault()}>{s.name}<ExternalLink size={12} aria-hidden /></a>))}</span>
                    <span className="sub">Found it there? Share, Copy link, and paste the link here: the map goes to the point.</span>
                  </div>
                </li>
              )}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

/** Where to look: the map's view, a country, a town of it (completed as typed, spelled right). */
function WherePicker({ where, onPick }: { where: Where; onPick: (w: Where) => void }) {
  const [country, setCountry] = useState(where.kind === "view" ? "" : where.country);
  const [countryText, setCountryText] = useState(country);
  const [countries, setCountries] = useState<Country[]>([]);
  const [townText, setTownText] = useState("");
  const [towns, setTowns] = useState<Town[] | null>(null);
  const [focus, setFocus] = useState<"" | "country" | "town">("town");
  const [active, setActive] = useState(0);
  useEffect(() => {
    if (focus !== "country") return;
    const t = window.setTimeout(() => request<Country[]>(`/where/countries?q=${encodeURIComponent(countryText.trim() === country ? "" : countryText)}`).then(setCountries, () => setCountries([])), 120);
    return () => window.clearTimeout(t);
  }, [countryText, focus]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!townText.trim()) { setTowns(null); return; }
    const t = window.setTimeout(() => request<{ towns: Town[] }>(`/where/towns?q=${encodeURIComponent(townText)}&country=${encodeURIComponent(country)}`)
      .then((r) => { setTowns(r.towns); setActive(0); }, () => setTowns([])), 150);
    return () => window.clearTimeout(t);
  }, [townText, country]);
  const takeCountry = (c: Country | null) => { setCountry(c?.name ?? ""); setCountryText(c?.name ?? ""); setFocus("town"); setActive(0); };
  const list = focus === "country" ? countries : towns ?? [];
  const keys = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, list.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
    else if (e.key === "Enter") {
      e.preventDefault();
      if (focus === "country") takeCountry(countries[active] ?? null);
      else if (towns?.[active]) onPick({ kind: "town", ...towns[active] });
      else if (country) onPick({ kind: "country", country });
    }
  };
  return (
    <div className="pf-picker" role="group" aria-label="Where to look">
      <div className="pf-picker-fields">
        <label><span className="sub">Country</span>
          <input value={countryText} placeholder="Any country" autoComplete="off" onFocus={() => { setFocus("country"); setActive(0); }} onKeyDown={keys}
            onChange={(e) => { setCountryText(e.target.value); if (!e.target.value) setCountry(""); }} aria-label="Country" /></label>
        <label><span className="sub">Town</span>
          <input value={townText} autoFocus placeholder={country ? `A town of ${country}` : "A town, any country"} autoComplete="off" onFocus={() => { setFocus("town"); setActive(0); }}
            onKeyDown={keys} onChange={(e) => setTownText(e.target.value)} aria-label="Town" /></label>
      </div>
      <ul className="pf-list pf-picker-list" role="listbox" aria-label={focus === "country" ? "Countries" : "Towns"}>
        {focus === "country" && <li role="option" aria-selected={false}><button type="button" className="pf-pick" onMouseDown={(e) => e.preventDefault()} onClick={() => takeCountry(null)}><b>Any country</b></button></li>}
        {focus === "country" && countries.slice(0, 40).map((c, i) => (
          <li key={c.name} role="option" aria-selected={i === active}><button type="button" className={`pf-pick${i === active ? " on" : ""}`} onMouseDown={(e) => e.preventDefault()} onClick={() => takeCountry(c)}>
            <b>{c.name}</b><span className="sub">{fmt(c.towns)} towns</span></button></li>))}
        {focus === "town" && towns?.map((t, i) => (
          <li key={t.id} role="option" aria-selected={i === active}><button type="button" className={`pf-pick${i === active ? " on" : ""}`} onMouseDown={(e) => e.preventDefault()} onClick={() => onPick({ kind: "town", ...t })}>
            <b>{t.name}</b><span className="sub">{[t.region, t.country].filter(Boolean).join(", ")}{t.people ? ` · ${fmt(t.people)} people` : ""}</span>
            {(t.as === "close" || t.as === "sound") && <span className="pf-tag">spelled so</span>}</button></li>))}
        {focus === "town" && towns && !towns.length && <li className="pf-none">No town by that name{country ? ` in ${country}` : ""}. Try its start only, or another spelling.</li>}
        {focus === "town" && !towns && (
          <li className="pf-none">Type a town's first letters: it completes them, spelled right.{country ? "" : " Choose a country first to see only its towns."}</li>)}
      </ul>
      <div className="pf-picker-do">
        {country && <button type="button" className="btn small" onClick={() => onPick({ kind: "country", country })}>All of {country}</button>}
        <button type="button" className="btn small ghost" onClick={() => onPick({ kind: "view" })}><Compass size={14} aria-hidden />This map view</button>
      </div>
    </div>
  );
}

/** An official school found on lab2's map: the schools named so, the ones near the streets of its address (named
 * or not), those streets. Each shown on the map to be checked on the satellite, then used or saved. */
function SchoolFound({ school, satellite, onBack, onShow }: { school: School; satellite: boolean; onBack: () => void; onShow: (f: Found) => void }) {
  const [got, setGot] = useState<{ town: { name: string } | null; address: Found[]; candidates: Found[] } | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => { setGot(null); request<{ town: { name: string } | null; address: Found[]; candidates: Found[] }>(`/where/school/${school.id}`).then(setGot, (e) => setProblem(said(e))); }, [school.id]);
  return (
    <div className="pf-school">
      <button type="button" className="btn small ghost" onClick={onBack}><ArrowLeft size={14} aria-hidden />Back to the results</button>
      <div className="pf-school-head">
        <span className="pf-thumb pf-icon" aria-hidden><School size={22} /></span>
        <span className="pf-text"><b>{school.name}{school.name_ar && <span className="pf-ar" lang="ar" dir="rtl">{school.name_ar}</span>}</b>
          <span className="sub">{school.level_label} · {[school.address, school.commune, school.province].filter(Boolean).join(", ")}</span>
          <span className="sub">From the Ministry's list: it has no point. Below, where lab2's map puts it likely; check each on the satellite.</span></span>
      </div>
      {problem && <p className="pf-none" role="alert">{problem}</p>}
      {!got && !problem && <p className="pf-none"><Loader2 size={14} className="pf-spin" aria-hidden /> Looking round {school.commune || "its town"}…</p>}
      {got && (
        <ul className="pf-list" role="listbox" aria-label="Where it may be">
          {!got.town && <li className="pf-none">Its town, {school.commune}, isn't in lab2's list of towns.</li>}
          {got.candidates.length > 0 && <li className="pf-head" role="presentation">Schools of the map that may be it</li>}
          {got.candidates.map((f) => (
            <li key={f.key} role="option" aria-selected={false}><button type="button" className="pf-row" onClick={() => onShow(f)}>
              <PlaceThumb lat={f.lat} lon={f.lon} kind="school" satellite={satellite} />
              <span className="pf-text"><b>{f.name}</b><span className="sub">{f.why}</span>{f.likely && <span className="pf-tag good">likely</span>}</span></button></li>))}
          {got.address.length > 0 && <li className="pf-head" role="presentation">Its address on the map</li>}
          {got.address.map((f) => (
            <li key={f.key} role="option" aria-selected={false}><button type="button" className="pf-row" onClick={() => onShow(f)}>
              <PlaceThumb lat={f.lat} lon={f.lon} kind={f.kind} satellite={satellite} />
              <span className="pf-text"><b>{f.name}</b><span className="sub">{f.about} · {f.why}</span></span></button></li>))}
          {got.town && !got.candidates.length && !got.address.length && (
            <li className="pf-none">Nothing of its name or address on lab2's map round {got.town.name}. Search it in a new tab below (Google Maps knows many schools), then paste its link.</li>)}
          <li className="pf-more" role="presentation"><div className="pf-else"><span className="pf-else-links">
            {elsewhere(`${school.official_name || school.name}, ${school.commune}, Morocco`).slice(0, 4).map((s) => (
              <a key={s.name} className="pf-chip" href={s.url} target="_blank" rel="noopener noreferrer">{s.name}<ExternalLink size={12} aria-hidden /></a>))}</span></div></li>
        </ul>
      )}
    </div>
  );
}

type Near = { groups: { key: string; label: string; count: number }[]; found: Found[] };
const RADII = [200, 500, 1000] as const;

/** What is near a point, by kind, the nearest first: each row shows it on the map. */
export function NearPanel({ at, satellite, onShow, onClose, onFound }: {
  at: { lat: number; lon: number }; satellite: boolean; onShow: (f: Found) => void; onClose: () => void; onFound: (f: Found[]) => void;
}) {
  const [group, setGroup] = useState("");
  const [radius, setRadius] = useState<number>(500);
  const [got, setGot] = useState<Near | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    setGot(null); setProblem("");
    request<Near>(`/where/near?lat=${at.lat.toFixed(6)}&lon=${at.lon.toFixed(6)}&radius=${radius}${group ? `&group=${group}` : ""}`)
      .then((r) => { setGot(r); onFound(r.found); }, (e) => setProblem(said(e)));
  }, [at.lat, at.lon, group, radius]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="pf-near" role="region" aria-label="What is near this point">
      <div className="pf-near-head">
        <b>Near this point</b>
        <span className="seg" role="radiogroup" aria-label="How far">
          {RADII.map((r) => <button key={r} type="button" role="radio" aria-checked={radius === r} className={radius === r ? "on" : ""} onClick={() => setRadius(r)}>{far(r)}</button>)}
        </span>
        <button type="button" className="icon-btn" aria-label="Close what is near" onClick={onClose}><X size={16} /></button>
      </div>
      <div className="pf-groups" role="radiogroup" aria-label="What kind">
        <button type="button" role="radio" aria-checked={!group} className={`pf-chip${!group ? " on" : ""}`} onClick={() => setGroup("")}>Everything</button>
        {(got?.groups ?? []).filter((g) => g.count > 0 || g.key === group).map((g) => {
          const Icon = GROUP_ICON[g.key] ?? MapPin;
          return <button key={g.key} type="button" role="radio" aria-checked={group === g.key} className={`pf-chip${group === g.key ? " on" : ""}`} onClick={() => setGroup(g.key)}>
            <Icon size={13} aria-hidden />{g.label} <span className="pf-n">{fmt(g.count)}</span></button>;
        })}
      </div>
      {problem && <p className="pf-none" role="alert">{problem}</p>}
      {!got && !problem && <p className="pf-none"><Loader2 size={14} className="pf-spin" aria-hidden /> Reading lab2's map…</p>}
      {got && (
        <ul className="pf-list pf-near-list" aria-label="Near this point">
          {got.found.map((f) => (
            <li key={f.key}><button type="button" className="pf-row" onClick={() => onShow(f)}>
              <PlaceThumb lat={f.lat} lon={f.lon} kind={f.kind} satellite={satellite} />
              <span className="pf-text"><b className={f.named ? "" : "pf-unnamed"}>{f.name}{f.name_ar && <span className="pf-ar" lang="ar" dir="rtl">{f.name_ar}</span>}</b>
                <span className="sub">{f.about}</span></span>
              <span className="pf-far">{f.metres === 0 ? "here" : far(f.metres ?? 0)}</span></button></li>))}
          {!got.found.length && <li className="pf-none">Nothing of that kind within {far(radius)} on lab2's map.{radius < 1000 ? " Look further?" : ""}</li>}
        </ul>
      )}
    </div>
  );
}
