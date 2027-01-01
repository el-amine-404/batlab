/** A place of one's own, new or changed, drawn from its kind (lib/placeKinds): where it is (a map link pasted,
 * coordinates, a name on lab2's map, or a click), what it is (a home, a stay, a beach…), that kind's fields, its
 * address (filled from lab2's map when the point is set: nothing is asked elsewhere), its name (made by the
 * kind's rule, or given by hand), a note, and public or private. */
import "@/styles/placearound.css";
import { Check, ExternalLink, Globe, Lock, RefreshCw, Search, Trash2, X } from "lucide-react";
import { Suspense, lazy, useEffect, useRef, useState } from "react";

import { copyText } from "@/components/Actions";
import { PhotoView } from "@/components/LazyPhotoView";
import type { Point as AroundPointBase } from "@/components/PlaceAroundMap";
import type { Spot as MapSpot } from "@/components/PinMap";
import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, type Palette } from "@/lib/hooks";
import { catalogue, iconOf, type Catalogue, type Details, type FieldSpec, type KindSpec } from "@/lib/placeKinds";

const PinMap = lazy(() => import("@/components/PinMap"));

export type Place = {
  id: number; name: string; lat: number; lon: number; error_m: number; used: number; note: string; private: boolean;
  kind: string; details: Details; auto_name: boolean; icon: string; group: string; suggested: string;
};
type Found = { name: string; about: string; lat: number; lon: number };
type Searched = { point: { lat: number; lon: number } | null; saved: Place[]; map: Found[]; online: Found[]; town: string; problem: string; asked: boolean };
type Near = { name: string; kind: string; about: string; metres: number };
type Address = Details & { near?: Near[]; details?: Details };
type Made = { name: string; private: boolean | null; icon: string };
type AroundPoint = AroundPointBase & { kind: "own" | "near" };
type Person = { id: string; name: string; birth_year: number | null; death_year: number | null };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const ADDRESS_HINT = "From lab2's map; change what is wrong.";

export function PlaceForm({ place, places, dark, p, onDone }: {
  place?: Place; places: Place[]; dark: boolean; p: Palette; onDone: (text?: string, made?: { id: number; name: string }) => void;
}) {
  const [kinds, setKinds] = useState<Catalogue | null>(null);
  const [kind, setKind] = useState(place?.kind ?? "");
  const [details, setDetails] = useState<Details>(place?.details ?? {});
  const touched = useRef(new Set<string>(place ? Object.keys(place.details) : []));
  const [auto, setAuto] = useState(place ? place.auto_name || !place.kind : true);
  // (a place with no kind yet keeps its own name until a kind is chosen)
  const [name, setName] = useState(place?.name ?? "");
  const [note, setNote] = useState(place?.note ?? "");
  const [pin, setPin] = useState(place ? { lat: place.lat, lon: place.lon, error_m: place.error_m } : null);
  const [secret, setSecret] = useState<boolean | null>(place ? place.private : null);
  const secretChosen = useRef(!!place);
  const [made, setMade] = useState<Made | null>(null);
  const [near, setNear] = useState<Near[]>([]);
  const [filling, setFilling] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { catalogue().then(setKinds, (e) => setProblem(said(e))); }, []);
  const spec = kinds?.kinds.find((k) => k.key === kind);

  // The address of the point, for the kind chosen: into the fields not changed by hand.
  const fill = async (force = false) => {
    if (!pin) return;
    setFilling(true);
    try {
      const found = await request<Address>(`/where/address?lat=${pin.lat}&lon=${pin.lon}&kind=${encodeURIComponent(kind)}`);
      setNear(found.near ?? []);
      if (force) touched.current.clear();
      const from = found.details ?? {};
      setDetails((d) => {
        const next = { ...d };
        for (const [k, v] of Object.entries(from)) if (!touched.current.has(k) || !next[k]) next[k] = v;
        return next;
      });
    } catch (e) { setProblem(said(e)); } finally { setFilling(false); }
  };
  const pinKey = pin ? `${pin.lat.toFixed(6)},${pin.lon.toFixed(6)}` : "";
  const firstFill = useRef(!!place);
  useEffect(() => {
    if (!pin || !kind) return;
    if (firstFill.current) { firstFill.current = false; if (place?.kind === kind && Object.keys(place.details).length) { void loadNear(); return; } }
    void fill();
  }, [pinKey, kind]); // eslint-disable-line react-hooks/exhaustive-deps
  const loadNear = async () => {
    if (!pin) return;
    try { setNear((await request<Address>(`/where/address?lat=${pin.lat}&lon=${pin.lon}`)).near ?? []); } catch { /* the chips are a help only */ }
  };

  // The name the kind's rule gives, its icon, and whether it is private by default: asked as the fields change.
  useEffect(() => {
    if (!spec) { setMade(null); return; }
    const t = window.setTimeout(() => {
      post<Made>("/place-types/name", { kind, details }).then((m) => {
        setMade(m);
        if (!secretChosen.current && m.private !== null) setSecret(m.private);
      }, () => setMade(null));
    }, 180);
    return () => window.clearTimeout(t);
    // spec too: the kinds arrive after the form opens, and the name is asked again then.
  }, [kind, spec, JSON.stringify(details)]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (key: string, value: string) => { touched.current.add(key); setDetails((d) => ({ ...d, [key]: value })); };
  // Named by its kind: the name the rule gives (until it is known, the one it has). A place made before kinds
  // can be changed (a note, a point) without choosing one; a new place says what it is.
  const named = spec && auto && spec.fields.length ? made?.name || place?.name || "" : name;
  const missing = !pin ? "Put it on the map first." : !kind && !place ? "Say what it is." : !named.trim() ? "Give it a name." : secret === null ? "Say whether it is public or private." : "";
  const save = async () => {
    if (missing || !pin) return;
    setBusy(true); setProblem(null);
    const body = { name: named, note, lat: pin.lat, lon: pin.lon, error_m: pin.error_m, private: secret, kind, details, auto_name: !!(spec?.fields.length && auto) };
    try {
      if (place) {
        const done = await post<{ id: number; name: string }>(`/saved-places/${place.id}/edit`, body);
        onDone(`${done.name} saved.`);
      } else {
        const done = await post<{ id: number; name: string }>("/saved-places", { ...body, only_new: true });
        onDone(`${done.name} saved.`, done);
      }
    } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  const forget = async () => {
    if (!place || !window.confirm(`Forget “${place.name}”? Photos already set there keep their place.`)) return;
    try { await post(`/saved-places/${place.id}/delete`, {}); onDone(`${place.name} forgotten.`); } catch (e) { setProblem(said(e)); }
  };
  const Icon = iconOf(made?.icon ?? spec?.icon ?? place?.icon);
  const around = places.length
    ? { lat: places.reduce((a, x) => a + x.lat, 0) / places.length, lon: places.reduce((a, x) => a + x.lon, 0) / places.length, zoom: 10 }
    : undefined;

  return (
    <div id={place ? `my-place-${place.id}` : undefined} className={`my-place open${place ? "" : " my-place-new"}`} role="region"
      aria-label={place ? `Changing ${place.name}` : "A new place"}>
      <div className="editor-head">
        <span className={`my-place-pin${secret ? " private" : ""}`} aria-hidden><Icon size={17} /></span>
        <div><span className="editor-kicker">{place ? "Changing" : "New place"}{spec ? ` · ${spec.label}` : ""}</span><b>{named.trim() || "Not named yet"}</b></div>
        <button type="button" className="icon-btn" onClick={() => onDone()} aria-label="Close without saving" title="Close without saving"><X size={18} /></button>
      </div>
      <div className="my-place-form">
        <Where pin={pin} setPin={setPin} around={around} dark={dark} p={p} moving={!!place} placeId={place?.id}
          start={place ? { lat: place.lat, lon: place.lon, error_m: place.error_m } : undefined} />
        <section className="editor-part">
          <span className="field-title">What it is</span>
          {!kinds && <span className="sub">…</span>}
          {kinds && kinds.groups.map((g) => (
            <div key={g.key} className="kind-group" role="radiogroup" aria-label={g.label}>
              <span className="sub kind-group-name">{g.label}</span>
              <div className="kind-cards">
                {kinds.kinds.filter((k) => k.group === g.key).map((k) => {
                  const KIcon = iconOf(k.icon);
                  return (
                    <button key={k.key} type="button" role="radio" aria-checked={kind === k.key} className={`kind-card${kind === k.key ? " on" : ""}`}
                      onClick={() => { setKind(k.key); if (!k.fields.length) setAuto(false); }} title={k.about}>
                      <KIcon size={18} aria-hidden /><span>{k.label}</span></button>
                  );
                })}
              </div>
            </div>
          ))}
          {spec && <span className="sub">{spec.about}</span>}
        </section>
        {spec && spec.fields.length > 0 && (
          <section className="editor-part">
            <span className="field-title">About it</span>
            <div className="kind-fields">
              {spec.fields.map((f) => <KindField key={f.key} f={f} value={details[f.key] ?? ""} set={(v) => set(f.key, v)} near={near} />)}
            </div>
          </section>
        )}
        {spec && (
          <section className="editor-part">
            <span className="field-title">Address <span className="sub">{filling ? "reading lab2's map…" : ADDRESS_HINT}</span></span>
            <div className="address-grid">
              {spec.address.map((key) => {
                const label = kinds?.address.find((a) => a.key === key)?.label ?? key;
                return (
                  <label key={key} className={`field addr-${key}`}><span>{label}</span>
                    <input value={details[key] ?? ""} onChange={(e) => set(key, e.target.value)} maxLength={120} /></label>
                );
              })}
            </div>
            <div className="my-place-ask">
              <button type="button" className="btn small" onClick={() => void fill(true)} disabled={!pin || filling}><RefreshCw size={14} aria-hidden />Fill again from the map</button>
              {pin && <a className="btn small ghost" href={`https://www.google.com/maps/search/?api=1&query=${pin.lat.toFixed(6)},${pin.lon.toFixed(6)}`} target="_blank"
                rel="noreferrer noopener" title="Opens Google Maps in this browser, to look by eye"><ExternalLink size={14} aria-hidden />See it on Google Maps</a>}
            </div>
          </section>
        )}
        {(spec || place) && (
          <section className="editor-part">
            <span className="field-title">Name</span>
            {spec && spec.fields.length > 0 && (
              <div className="seg name-mode" role="radiogroup" aria-label="How it is named">
                <button type="button" role="radio" aria-checked={auto} onClick={() => setAuto(true)}>From what it is</button>
                <button type="button" role="radio" aria-checked={!auto} onClick={() => { if (auto) setName(made?.name || name); setAuto(false); }}>My own</button>
              </div>
            )}
            {spec && auto && spec.fields.length > 0
              ? <p className="made-name"><b>{named || "…"}</b><span className="sub"> made from its kind, the fields and the address: it changes with them.</span></p>
              : <label className="field"><span className="sr-only">Name</span><input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder={made?.name || "Its name"} /></label>}
            {place && place.name !== named && named && <span className="sub">Now: {place.name}</span>}
          </section>
        )}
        <section className="editor-part">
          <label className="field"><span>Note <span className="sub">optional: which floor, what happened there…</span></span>
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} /></label>
        </section>
        <section className="editor-part">
          <span className="field-title">In the photos {!secretChosen.current && secret !== null && <span className="sub">as {spec?.label.toLowerCase() ?? "this kind"} usually is; change it if not</span>}</span>
          <div className="privacy-choice" role="radiogroup" aria-label="In the photos">
            <button type="button" role="radio" aria-checked={secret === false} className={secret === false ? "on" : undefined} onClick={() => { secretChosen.current = true; setSecret(false); }}>
              <Globe size={18} aria-hidden /><span><b>Public</b><small>A square, a beach, a park: its name goes into the photos.</small></span></button>
            <button type="button" role="radio" aria-checked={secret === true} className={secret === true ? "on" : undefined} onClick={() => { secretChosen.current = true; setSecret(true); }}>
              <Lock size={18} aria-hidden /><span><b>Private</b><small>A home: only the town and the country go into the photos.</small></span></button>
          </div>
        </section>
        {problem && <Problem text={problem} />}
      </div>
      <div className="editor-foot">
        <button type="button" className="btn primary" onClick={save} disabled={busy || !!missing} title={missing || undefined}><Check size={15} aria-hidden />{busy ? "Saving…" : "Save"}</button>
        <button type="button" className="btn ghost" onClick={() => onDone()}>Cancel</button>
        {missing && <span className="sub">{missing}</span>}
        {place && <button type="button" className="btn ghost danger-text" onClick={forget}><Trash2 size={15} aria-hidden />Forget this place</button>}
      </div>
    </div>
  );
}

/** Where: a link, coordinates or a name, else a point of the map put on purpose (Put it here, Move the pin here,
 * or the pin dragged: a tap alone moves nothing). A place being changed keeps its photos on the map: its own
 * where their files say, and those near it set to no place, each opened from its point. */
function Where({ pin, setPin, around, dark, p, moving, placeId, start }: {
  pin: { lat: number; lon: number; error_m: number } | null; setPin: (x: { lat: number; lon: number; error_m: number }) => void;
  around?: { lat: number; lon: number; zoom: number }; dark: boolean; p: Palette; moving: boolean;
  placeId?: number; start?: { lat: number; lon: number; error_m: number };
}) {
  // The place's photos round it, as on its card: they stay on the map while it is changed.
  const [points, setPoints] = useState<AroundPoint[]>([]);
  const [opened, setOpened] = useState<AroundPoint | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  useEffect(() => {
    if (placeId === undefined) return;
    request<{ own: AroundPoint[]; near: AroundPoint[] }>(`/saved-places/${placeId}/around`).then(
      (r) => setPoints([...r.own.map((x) => ({ ...x, kind: "own" as const })), ...r.near.map((x) => ({ ...x, kind: "near" as const }))]), () => setPoints([]));
  }, [placeId]);
  const spots: MapSpot[] = points.map((x) => ({ lat: x.lat, lon: x.lon, n: x.ids.length, kind: x.kind }));
  const own = points.filter((x) => x.kind === "own").reduce((n, x) => n + x.ids.length, 0);
  const nearN = points.filter((x) => x.kind === "near").reduce((n, x) => n + x.ids.length, 0);
  const moved = start && pin ? Math.round(Math.hypot((pin.lat - start.lat) * 111320, (pin.lon - start.lon) * 111320 * Math.cos((pin.lat * Math.PI) / 180))) : 0;
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Searched | null>(null);
  const [looking, setLooking] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const search = async (online: "no" | "yes", text = q.trim()) => {
    if (!text) return;
    setLooking(true); setProblem(null);
    const at = pin ?? around;
    try {
      const out = await request<Searched>(`/where/search?q=${encodeURIComponent(text)}${at ? `&lat=${at.lat}&lon=${at.lon}` : ""}&online=${online}`);
      if (out.point) { setPin({ lat: out.point.lat, lon: out.point.lon, error_m: 10 }); setFound(null); setQ(""); }
      else setFound(out);
    } catch (e) { setProblem(said(e)); setFound(null); } finally { setLooking(false); }
  };
  const results = found ? [...found.map, ...found.online] : [];
  return (
    <section className="editor-part">
      <span className="field-title">Where <span className="sub">{moving ? "paste a link or coordinates, or drag the pin; a tap on the map only shows a point" : "paste a map link or coordinates, or type its name; or tap the map and press Put it here"}</span></span>
      <form className="my-place-find" onSubmit={(e) => { e.preventDefault(); void search("no"); }}>
        <label className="tree-search-box"><Search size={15} aria-hidden />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="A Google Maps link, 45.5, -7.25, or a name" aria-label="Find the place"
            autoFocus={!moving} onPaste={(e) => { const text = e.clipboardData.getData("text").trim(); if (/^(https?:|geo:)|^-?\d+\.\d+\s*[, ]\s*-?\d+\.\d+$/.test(text)) { e.preventDefault(); setQ(text); void search("no", text); } }} /></label>
        <button type="submit" className="btn small" disabled={looking || !q.trim()}>{looking ? "Looking…" : "Find"}</button>
      </form>
      {found && (
        <div className="my-place-names" aria-label="Found">
          {found.saved.length > 0 && <span className="sub">Already yours: {found.saved.map((x) => x.name).join(", ")}.</span>}
          {results.map((f) => <button key={`${f.name}${f.lat}${f.lon}`} type="button" className="fchip" onClick={() => { setPin({ lat: f.lat, lon: f.lon, error_m: 10 }); setFound(null); }}
            title={f.about}>{f.name}<span className="sub"> · {f.about}</span></button>)}
          {results.length === 0 && <span className="sub">Nothing of that name on lab2&apos;s map{found.town ? ` round ${found.town}` : ""}.</span>}
          {!found.asked && <button type="button" className="btn small ghost" onClick={() => void search("yes")} disabled={looking}
            title="Sends the words typed (nothing else) to Wikipedia and OpenStreetMap"><Globe size={14} aria-hidden />Search online too</button>}
          {found.problem && <span className="sub warn">{found.problem}</span>}
        </div>
      )}
      {problem && <Problem text={problem} />}
      <Suspense fallback={<span className="pin-map pic-wait" />}>
        <PinMap pin={pin} dark={dark} p={p} nearZoom={17} around={around} spots={spots} onSpot={(i) => setOpened(points[i] ?? null)}
          onPick={(lat, lon) => setPin({ lat, lon, error_m: pin?.error_m ?? 10 })} />
      </Suspense>
      {points.length > 0 && (
        <p className="sub place-form-key"><span><i className="key-dot own" aria-hidden /> Its {fmt(own)} {own === 1 ? "photo" : "photos"}, where their files say</span>
          {nearN > 0 && <span><i className="key-dot near" aria-hidden /> {fmt(nearN)} near it, set to no place</span>}
          <span>Tap a point to see its photos</span></p>
      )}
      <span className="sub n">{pin ? `${pin.lat.toFixed(6)}, ${pin.lon.toFixed(6)}` : "No point yet: tap the map where it is and press Put it here."}
        {pin && <button type="button" className="link-btn place-form-copy" onClick={() => void copyText(`${pin.lat.toFixed(6)}, ${pin.lon.toFixed(6)}`)}
          title="Copy the coordinates (latitude, longitude)">Copy</button>}</span>
      {moved > 0 && start && (
        <p className="found-moved" role="status"><b>Moved {fmt(moved)} m</b><span className="sub">saved only with Save</span>
          <button type="button" className="btn small ghost" onClick={() => setPin(start)}>Put it back</button></p>
      )}
      {opened && (
        <div className="around-point">
          <p className="around-point-head"><b>{opened.ids.length === 1 ? "1 photo" : `${fmt(opened.ids.length)} photos`}</b>
            <span className="sub">{opened.kind === "own" ? "of its own, where their files say" : "near it, set to no place"}{opened.first ? ` · ${opened.first === opened.last ? opened.first : `${opened.first} to ${opened.last}`}` : ""}</span>
            <button type="button" className="icon-btn" onClick={() => setOpened(null)} aria-label="Close"><X size={15} /></button></p>
          <span className="around-thumbs">
            {opened.ids.slice(0, 24).map((id) => <button key={id} type="button" className="around-thumb" onClick={() => setViewing(id)} aria-label="Open this photo">
              <img src={`/api/v1/files/${id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={64} height={64} /></button>)}
          </span>
        </div>
      )}
      {viewing !== null && opened && <PhotoView fileId={viewing} list={opened.ids.map((file_id) => ({ file_id }))} onClose={() => setViewing(null)} />}
    </section>
  );
}

/** One field of a kind: a choice as chips with their icons, a year, people of the family tree, or text (with
 * the named things near the point to take, for a field that starts from them). */
function KindField({ f, value, set, near }: { f: FieldSpec; value: string; set: (v: string) => void; near: Near[] }) {
  if (f.kind === "choice") {
    return (
      <div className="field kind-field-wide"><span>{f.label}</span>
        <div className="kind-choices" role="radiogroup" aria-label={f.label}>
          {f.choices.map((c) => {
            const CIcon = iconOf(c.icon);
            return <button key={c.value} type="button" role="radio" aria-checked={value === c.value} className={`fchip${value === c.value ? " on" : ""}`}
              onClick={() => set(value === c.value ? "" : c.value)}><CIcon size={14} aria-hidden />{c.label}</button>;
          })}
        </div>
      </div>
    );
  }
  if (f.kind === "people") return <PeopleField f={f} value={value} set={set} />;
  const chips = f.fill === "near" ? near.filter((n) => n.name !== value).slice(0, 5) : [];
  return (
    <label className={`field${f.kind === "year" ? " kind-field-year" : " kind-field-wide"}`}><span>{f.label}{f.hint && <span className="sub"> {f.hint}</span>}</span>
      <input value={value} onChange={(e) => set(e.target.value)} maxLength={f.kind === "year" ? 4 : 120} inputMode={f.kind === "year" ? "numeric" : undefined}
        placeholder={f.kind === "year" ? "Year" : undefined} />
      {chips.length > 0 && (
        <span className="my-place-names">{chips.map((n) => <button key={n.name} type="button" className="fchip" onClick={(e) => { e.preventDefault(); set(n.name); }}
          title={`${n.about}, ${n.metres} m away`}>{n.name}<span className="sub"> · {n.metres} m</span></button>)}</span>
      )}
    </label>
  );
}

let everyone: Promise<Person[]> | null = null;
/** People of the family tree, chosen by name: kept as their tree ids, shown by name. */
function PeopleField({ f, value, set }: { f: FieldSpec; value: string; set: (v: string) => void }) {
  const [all, setAll] = useState<Person[] | null>(null);
  const [text, setText] = useState("");
  useEffect(() => {
    everyone ??= request<{ people: Person[] }>("/tree").then((t) => t.people.filter((x) => x.name), () => { everyone = null; return []; });
    void everyone.then(setAll);
  }, []);
  const ids = value ? value.split(",") : [];
  const byId = new Map((all ?? []).map((x) => [x.id, x]));
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = words.length ? (all ?? []).filter((x) => !ids.includes(x.id) && words.every((w) => x.name.toLowerCase().includes(w))).slice(0, 6) : [];
  const years = (x: Person) => (x.birth_year || x.death_year ? ` (${x.birth_year ?? ""}–${x.death_year ?? ""})` : "");
  return (
    <div className="field kind-field-wide"><span>{f.label}{f.hint && <span className="sub"> {f.hint}</span>}</span>
      <div className="my-place-names">
        {ids.map((id) => <button key={id} type="button" className="fchip on" onClick={() => set(ids.filter((x) => x !== id).join(","))} aria-label={`Take ${byId.get(id)?.name ?? id} away`}>
          {byId.get(id)?.name ?? id}<X size={13} aria-hidden /></button>)}
      </div>
      <input value={text} onChange={(e) => setText(e.target.value)} placeholder={all ? "Search a name in the tree" : "Reading the tree…"} aria-label={`${f.label}: search a name`} />
      {shown.length > 0 && (
        <span className="my-place-names">{shown.map((x) => <button key={x.id} type="button" className="fchip" onClick={() => { set([...ids, x.id].join(",")); setText(""); }}>
          {x.name}<span className="sub">{years(x)}</span></button>)}</span>
      )}
    </div>
  );
}

export type { KindSpec };
