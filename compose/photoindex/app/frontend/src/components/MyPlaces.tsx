import "@/styles/myplaces.css";
import { Check, ChevronDown, Copy, Download, Lock, Pencil, Plus, Search, Sparkles, Upload, WandSparkles, X } from "lucide-react";
import { Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";

import { copyText } from "@/components/Actions";
import { FoundPlaces, type Found } from "@/components/FoundPlaces";
import { HomesPage } from "@/components/Homes";
import { PlaceDetails } from "@/components/PlaceDetails";
import { PlaceForm, type Place } from "@/components/PlaceForm";
import { PlacesTabs } from "@/components/PlacesTabs";
import { Toast } from "@/components/Toast";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, useDismiss, type Palette } from "@/lib/hooks";
import { catalogue, iconOf, type Catalogue, type Details } from "@/lib/placeKinds";

const PlacesMap = lazy(() => import("@/components/PlacesMap"));

type Imported = { added: number; changed: number; same: number; problems: string[]; places: (Place & { what: "new" | "changed" | "same" })[] };
type Tidy = { id: number; name: string; kind: string; details: Details; suggested: string; guessed: boolean };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** A place's line under its name: what it is, its years. */
function about(x: Place, kinds: Catalogue | null) {
  const spec = kinds?.kinds.find((k) => k.key === x.kind);
  const what = spec?.fields.filter((f) => f.kind === "choice").map((f) => f.choices.find((c) => c.value === x.details[f.key])?.label).filter(Boolean)[0];
  const years = x.details.since || x.details.until ? `${x.details.since ?? "…"}–${x.details.until ?? "…"}` : x.details.year ?? "";
  return [what ?? spec?.label, years].filter(Boolean).join(" · ");
}

/** #/my-places: one's own places (homes, a beach, a hotel), each of a kind with its fields and an address read
 * from lab2's map, named by its kind's rule; grouped (Homes · Testville…) and shown on the map. A tap on one
 * shows it on the map; the pencil changes it. All can be taken away as a file and brought back. */
export function MyPlacesPage({ dark, p, tab = "mine" }: { dark: boolean; p: Palette; tab?: "mine" | "found" | "homes" }) {
  const [places, setPlaces] = useState<Place[] | null>(null);
  const [kinds, setKinds] = useState<Catalogue | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [seen, setSeen] = useState<number | null>(null);
  const [expanded, setExpanded] = useState<number | null>(null);
  const [q, setQ] = useState("");
  const [importing, setImporting] = useState<{ text: string; preview: Imported } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [tidying, setTidying] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const mapBox = useRef<HTMLDivElement>(null);
  const [found, setFound] = useState<Found | null>(null);
  const load = () => {
    request<Found>("/places/found?limit=5").then(setFound, () => undefined);
    return request<Place[]>("/saved-places?q=").then((all) => setPlaces(all.sort((a, b) => a.name.localeCompare(b.name))), (e) => setProblem(said(e)));
  };
  const counts = useMemo(() => new Map((found?.saved ?? []).map((x) => [x.id, x])), [found]);
  useEffect(() => { void load(); catalogue().then(setKinds, () => undefined); }, []);
  // #/my-places?place=ID (from a map's card, the Homes tab): that place opened and in view.
  const asked = Number(new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("place")) || null;
  useEffect(() => {
    if (!asked || !places?.some((x) => x.id === asked)) return;
    setExpanded(asked); setSeen(asked);
    window.setTimeout(() => document.getElementById(`my-place-${asked}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 120);
  }, [asked, places === null]); // eslint-disable-line react-hooks/exhaustive-deps

  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const shown = (places ?? []).filter((x) => words.every((w) => `${x.name} ${x.note} ${Object.values(x.details).join(" ")}`.toLowerCase().includes(w)));
  const unsorted = (places ?? []).filter((x) => !x.kind).length;
  // Groups as the kinds say (Homes, Out and about…), then by town; those with no kind yet last.
  const groups = useMemo(() => {
    const order = [...(kinds?.groups ?? []).map((g) => g.key), ""];
    const label = (g: string) => kinds?.groups.find((x) => x.key === g)?.label ?? "No kind yet";
    const out: { key: string; title: string; town: string; places: Place[] }[] = [];
    for (const g of order) {
      const inGroup = shown.filter((x) => (kinds?.kinds.some((k) => k.key === x.kind) ? x.group : "") === g);
      const towns = new Map<string, Place[]>();
      for (const x of inGroup) towns.set(x.details.town ?? "", [...(towns.get(x.details.town ?? "") ?? []), x]);
      for (const [town, list] of [...towns.entries()].sort((a, b) => (a[0] || "~").localeCompare(b[0] || "~"))) {
        list.sort((a, b) => (a.details.since ?? a.details.year ?? "9999").localeCompare(b.details.since ?? b.details.year ?? "9999") || a.name.localeCompare(b.name));
        out.push({ key: `${g}:${town}`, title: label(g), town, places: list });
      }
    }
    return out;
  }, [shown, kinds]);

  const readFile = async (f: File) => {
    setProblem(null); setNote(null);
    try {
      const text = await f.text();
      setImporting({ text, preview: await post<Imported>("/saved-places/import", { text, dry: true }) });
    } catch (e) { setProblem(said(e)); }
  };
  const confirmImport = async () => {
    if (!importing) return;
    try {
      const done = await post<Imported>("/saved-places/import", { text: importing.text });
      setImporting(null);
      setNote(`${done.added} added, ${done.changed} changed, ${done.same} already the same.`);
      await load();
    } catch (e) { setProblem(said(e)); }
  };
  const copy = async (x: Place) => {
    const text = [x.name, x.private ? "Private (a home): only its town goes into the photos" : "Public: its name goes into the photos",
      `${x.lat.toFixed(6)}, ${x.lon.toFixed(6)}${x.error_m > 15 ? ` (within ${Math.round(x.error_m)} m)` : ""}`, x.note,
      `https://www.google.com/maps/search/?api=1&query=${x.lat.toFixed(6)},${x.lon.toFixed(6)}`].filter(Boolean).join("\n");
    try { await copyText(text); setNote(`Copied: ${x.name} (name, point, note and a map link).`); } catch { setProblem("The browser refused to copy."); }
  };
  const done = (text?: string, made?: { id: number; name: string }) => {
    setOpen(null); setAdding(false);
    if (text) setNote(text);
    void load().then(() => { if (made) { setSeen(made.id); window.setTimeout(() => document.getElementById(`my-place-${made.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 80); } });
  };

  return (
    <main className="wrap">
      <section className="card my-places" aria-labelledby="places-h">
        <PlacesTabs active={tab} count={places?.length} toName={found?.groups_total} />
        {tab === "found" && (<>
          <Toast toast={note ? { text: note } : null} above={false} onClose={() => setNote(null)} onUndone={() => void load()} />
          {!found && <Skeleton height={240} />}
          {found && found.groups_total === 0 && <p className="empty">Every spot with photos is one of your places, or near one.</p>}
          <FoundPlaces data={found} mine={places ?? []} dark={dark} p={p} onSaved={(text) => { setNote(text); void load(); }} />
        </>)}
        {tab === "homes" && (<>
          <Toast toast={note ? { text: note } : null} above={false} onClose={() => setNote(null)} onUndone={() => void load()} />
          <HomesPage dark={dark} p={p} onChanged={(text) => { setNote(text); void load(); }} />
        </>)}
        {tab === "mine" && (<>
        <div className="my-places-bar">
          <label className="tree-search-box my-places-q"><Search size={15} aria-hidden />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search your places: a name, a street, a town" aria-label="Search your places" /></label>
          <div className="my-places-tools">
            <button type="button" className="btn small primary" onClick={() => { setAdding(true); setOpen(null); }} disabled={adding}
              title="A place of your own: paste a map link, its coordinates or its name, or click the map"><Plus size={15} aria-hidden />New place</button>
            <ExportMenu />
            <button type="button" className="btn small" onClick={() => file.current?.click()} title="From photo-tools' places.tsv, or a file exported here: you see what it adds first"><Upload size={15} aria-hidden />Import</button>
            <input ref={file} type="file" accept=".tsv,.txt,.json,text/plain,application/json" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void readFile(f); }} />
          </div>
        </div>
        {problem && <Problem text={problem} />}
        
        {found && found.groups_total > 0 && (
          <p className="my-places-tidy-ask"><Sparkles size={16} aria-hidden />
            <span>{fmt(found.in_groups)} photos were taken at {fmt(found.groups_total)} spots with no name yet{found.near_total ? `, and ${fmt(found.near_total)} near your places are set to none` : ""}.</span>
            <a className="btn small" href="#/my-places?tab=found">Name them</a></p>
        )}
        {places && unsorted > 0 && !tidying && (
          <p className="my-places-tidy-ask"><WandSparkles size={16} aria-hidden />
            <span>{unsorted === 1 ? "1 place has" : `${fmt(unsorted)} places have`} no kind yet: say what each is (a home, a beach…), read its address from lab2&apos;s map and name it by its kind.</span>
            <button type="button" className="btn small" onClick={() => setTidying(true)}>Sort them</button></p>
        )}
        {tidying && kinds && <TidyPanel kinds={kinds} onDone={(text) => { setTidying(false); if (text) setNote(text); void load(); }} />}
        {importing && (
          <div className="add-face my-import" role="region" aria-label="What the file adds">
            <p><b>From the file: {importing.preview.added} new, {importing.preview.changed} changed, {importing.preview.same} already the same.</b>
              <span className="sub"> A place of the same name gets the file&apos;s point and note.</span></p>
            <ul className="my-import-list">
              {importing.preview.places.filter((x) => x.what !== "same").map((x) => <li key={x.name}><span className={`tag ${x.what}`}>{x.what === "new" ? "new" : "changed"}</span> {x.name}
                {x.private && <Lock size={12} aria-label="private" />} <span className="sub">{x.lat.toFixed(5)}, {x.lon.toFixed(5)}</span></li>)}
              {importing.preview.problems.map((x) => <li key={x} className="warn">{x}</li>)}
            </ul>
            <div className="add-face-do">
              <button type="button" className="btn primary small" onClick={confirmImport} disabled={!importing.preview.added && !importing.preview.changed}><Check size={14} aria-hidden />Add them</button>
              <button type="button" className="btn small ghost" onClick={() => setImporting(null)}>Cancel</button>
            </div>
          </div>
        )}
        {adding && places && <PlaceForm places={places} dark={dark} p={p} onDone={done} />}
        {!places && !problem && <Skeleton height={240} />}
        {places && places.length > 0 && (
          <div className="my-places-map" ref={mapBox}>
            <Suspense fallback={<span className="pin-map places-map pic-wait" />}>
              <PlacesMap places={shown} dark={dark} p={p} chosen={seen} onPick={(id) => {
                setSeen(id); setExpanded(id);
                window.setTimeout(() => document.getElementById(`my-place-${id}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" }), 80);
              }} />
            </Suspense>
            <p className="sub my-places-key"><span className="dot public" aria-hidden /> Public <span className="dot private" aria-hidden /> Private (a home)
              <span className="my-places-count">{fmt(shown.length)} {shown.length === 1 ? "place" : "places"}{q.trim() ? " found" : ""} · tap one to see it on the map</span></p>
          </div>
        )}
        {places && places.length === 0 && <p className="empty">No place yet. Make one with New place, save one from a photo&apos;s Place (&ldquo;Save as one of my places&rdquo;), or import photo-tools&apos; places.tsv.</p>}
        {places && groups.map((g) => (
          <section key={g.key} className="my-places-group" aria-label={`${g.title}${g.town ? ` in ${g.town}` : ""}`}>
            <h2 className="my-places-group-head">{g.title}{g.town && <span> · {g.town}</span>}<span className="n">{g.places.length}</span></h2>
            <ul className="my-places-list">
              {g.places.map((x) => {
                if (open === x.id) return <li key={x.id} className="my-place-slot"><PlaceForm place={x} places={places} dark={dark} p={p} onDone={done} /></li>;
                const Icon = iconOf(x.icon);
                return (
                  <li key={x.id} id={`my-place-${x.id}`} className={`my-place-item${expanded === x.id ? " open" : ""}${seen === x.id ? " seen" : ""}`}>
                    <div className="my-place">
                      <span className={`my-place-pin${x.private ? " private" : ""}`} role="img" aria-label={x.private ? "Private" : "Public"}><Icon size={17} aria-hidden /></span>
                      <button type="button" className="my-place-main" onClick={() => { setExpanded(expanded === x.id ? null : x.id); setSeen(x.id); }} aria-expanded={expanded === x.id}
                        title="Open it: its map, its photos, the photos near it, better names">
                        <span className="my-place-name">{x.name}</span>
                        {(about(x, kinds) || x.note) && <span className="my-place-note">{[about(x, kinds), x.note].filter(Boolean).join(" · ")}</span>}
                        <span className="sub n">{x.private ? "Private" : "Public"} · {fmt(counts.get(x.id)?.photos ?? 0)} {counts.get(x.id)?.photos === 1 ? "photo" : "photos"}
                          {counts.get(x.id)?.near ? <b className="my-place-near"> · {fmt(counts.get(x.id)?.near ?? 0)} near it to set</b> : null}
                          {x.kind && !x.auto_name ? " · named by hand" : ""}</span>
                      </button>
                      {counts.get(x.id)?.previews.length ? (
                        <span className="my-place-thumbs" aria-hidden>{counts.get(x.id)?.previews.slice(0, 3).map((id) => <img key={id} src={`/api/v1/files/${id}/thumb.jpg`} alt="" loading="lazy" width={44} height={44} />)}</span>
                      ) : null}
                      <button type="button" className="icon-btn" onClick={() => void copy(x)} aria-label={`Copy ${x.name}`} title="Copy its details: name, public or private, point, note and a map link"><Copy size={15} /></button>
                      <button type="button" className="icon-btn" onClick={() => { setOpen(x.id); setAdding(false); }} aria-label={`Change ${x.name}`} title="Change it"><Pencil size={15} /></button>
                      <button type="button" className="icon-btn" onClick={() => { setExpanded(expanded === x.id ? null : x.id); setSeen(x.id); }} aria-label={expanded === x.id ? "Close" : "Open"} aria-expanded={expanded === x.id}>
                        <ChevronDown size={16} className={expanded === x.id ? "turned" : undefined} /></button>
                    </div>
                    {expanded === x.id && <PlaceDetails place={x} counts={counts.get(x.id)} dark={dark} p={p} onEdit={() => { setOpen(x.id); setExpanded(null); }}
                      onChanged={(text) => { setNote(text); void load(); }} />}
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
        </>)}
      </section>
    </main>
  );
}

/** Export: the places as photo-tools reads them, or as JSON. */
function ExportMenu() {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => setOpen(false));
  return (
    <div className="menu export-menu" ref={box}>
      <button type="button" className="btn small" aria-expanded={open} aria-haspopup="menu" onClick={() => setOpen(!open)}><Download size={15} aria-hidden />Export<ChevronDown size={14} aria-hidden /></button>
      {open && (
        <div role="menu" aria-label="Export as">
          <a role="menuitem" href="/api/v1/saved-places/export?kind=tsv" download="my-places.tsv" onClick={() => setOpen(false)}>
            <b>places.tsv</b><span className="sub">for photo-tools in Dolphin: name, point, note, public or private, kind</span></a>
          <a role="menuitem" href="/api/v1/saved-places/export?kind=json" download="my-places.json" onClick={() => setOpen(false)}>
            <b>JSON</b><span className="sub">everything, kinds and addresses too: to bring back here</span></a>
        </div>
      )}
    </div>
  );
}

/** Each place's kind (guessed from its name where it has none), its address from lab2's map and the name its
 * kind's rule gives, beside the name it has: only the ticked ones change. */
function TidyPanel({ kinds, onDone }: { kinds: Catalogue; onDone: (text?: string) => void }) {
  const [rows, setRows] = useState<(Tidy & { on: boolean })[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    request<Tidy[]>("/saved-places/tidy").then((all) => setRows(all.map((r) => ({ ...r, on: !!r.kind && r.guessed }))), (e) => setProblem(said(e)));
  }, []);
  const change = async (id: number, kind: string) => {
    const row = rows?.find((r) => r.id === id);
    if (!row) return;
    let suggested = "";
    if (kind) {
      try { suggested = (await post<{ name: string }>("/place-types/name", { kind, details: row.details })).name; } catch { /* left empty */ }
    }
    setRows((all) => all && all.map((r) => (r.id === id ? { ...r, kind, suggested, on: !!kind } : r)));
  };
  const apply = async () => {
    if (!rows) return;
    setBusy(true); setProblem(null);
    let n = 0;
    try {
      for (const r of rows.filter((x) => x.on && x.kind)) {
        await post(`/saved-places/${r.id}/edit`, { kind: r.kind, details: r.details, auto_name: r.kind !== "other" });
        n++;
      }
      onDone(`${n} ${n === 1 ? "place" : "places"} sorted and named by their kind.`);
    } catch (e) { setProblem(`${n} done, then: ${said(e)}`); setBusy(false); }
  };
  const ticked = rows?.filter((r) => r.on && r.kind).length ?? 0;
  return (
    <div className="my-place open my-tidy" role="region" aria-label="Sort your places">
      <div className="editor-head">
        <span className="my-place-pin" aria-hidden><WandSparkles size={17} /></span>
        <div><span className="editor-kicker">Sort your places</span><b>What each is, and the name that gives</b></div>
        <button type="button" className="icon-btn" onClick={() => onDone()} aria-label="Close without changing anything"><X size={18} /></button>
      </div>
      <div className="my-place-form">
        <p className="sub my-tidy-about">The kind is guessed from each name; the street, district and town are read from lab2&apos;s map. Check each line: only the ticked ones change.
          A home&apos;s whose (ours, the grandparents&apos;) and years are set after, with the pencil.</p>
        {!rows && !problem && <p className="sub">Reading lab2&apos;s map for each place…</p>}
        {rows && (
          <ul className="my-tidy-list">
            {rows.map((r) => (
              <li key={r.id} className={r.on ? "on" : undefined}>
                <input type="checkbox" className="round-check" checked={r.on} disabled={!r.kind} onChange={(e) => setRows(rows.map((x) => (x.id === r.id ? { ...x, on: e.target.checked } : x)))}
                  aria-label={`Change ${r.name}`} />
                <select value={r.kind} onChange={(e) => void change(r.id, e.target.value)} aria-label={`What ${r.name} is`}>
                  <option value="">What is it?</option>
                  {kinds.kinds.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
                </select>
                <span className="my-tidy-names"><span className="sub">{r.name}</span>
                  <b>{r.suggested && r.suggested !== r.name ? r.suggested : r.kind ? "keeps its name" : "—"}</b></span>
              </li>
            ))}
          </ul>
        )}
        {problem && <Problem text={problem} />}
      </div>
      <div className="editor-foot">
        <button type="button" className="btn primary" onClick={apply} disabled={busy || !ticked}><Check size={15} aria-hidden />{busy ? "Changing…" : `Change ${ticked} ${ticked === 1 ? "place" : "places"}`}</button>
        <button type="button" className="btn ghost" onClick={() => onDone()}>Cancel</button>
      </div>
    </div>
  );
}
