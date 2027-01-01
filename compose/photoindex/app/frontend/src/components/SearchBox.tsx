import { FileSearch, FolderOpen, Landmark, ScanSearch, Search, UserRound, X } from "lucide-react";
import { Fragment, useEffect, useId, useMemo, useRef, useState } from "react";

import { request } from "@/lib/api";
import { fmt } from "@/lib/hooks";

// ---- the Photos page's one search box -------------------------------------------------------------------
// While typing, a list under the box (GET /search/suggest, photoindex/search.py): the files with these words in
// their folder or name, here and everywhere, then the folders, people and places shown they match, each with its
// count. Arrows and Enter pick, Escape closes; Enter on its own searches the files (the first line). Nothing is
// asked of the photos list until one is picked: typing stays fast however big the library. After the names, the
// photos that show what the words say (GET /search/shows, words.py: SigLIP 2 on lab2), asked once typing stops.

export type Suggested = {
  words: string; here: number | null; everywhere: number;
  folders: { path: string; name: string; files: number }[];
  people: { key: string; name: string; faces: number[] }[];
  places: { id: number; name: string; city: string | null; photos: number }[];
};
export type Shows = { words: string; everywhere: number; here: number | null; described: number };
export type Picked =
  | { kind: "files"; words: string; everywhere: boolean }
  | { kind: "look"; words: string; everywhere: boolean }
  | { kind: "folder"; path: string }
  | { kind: "person"; key: string }
  | { kind: "place"; id: number; name: string };
type Option = { id: string; pick: Picked; group: string; label: React.ReactNode; sub?: string; count: string; dim?: boolean; icon: React.ReactNode };

const WAIT_MS = 120;
const LOOK_WAIT_MS = 350; // the words' own description costs lab2 more: asked when typing stops

/** The words typed in bold where they are in the text (case and _ aside). */
function Lit({ text, words }: { text: string; words: string[] }) {
  if (!words.length) return <>{text}</>;
  const flat = text.toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
  const marks = new Array(text.length).fill(false);
  for (const w of words) {
    let at = flat.indexOf(w);
    while (at >= 0) { for (let i = at; i < at + w.length && i < text.length; i++) marks[i] = true; at = flat.indexOf(w, at + w.length); }
  }
  const out: React.ReactNode[] = [];
  let i = 0;
  while (i < text.length) {
    let j = i;
    while (j < text.length && marks[j] === marks[i]) j++;
    out.push(marks[i] ? <b key={i}>{text.slice(i, j)}</b> : <Fragment key={i}>{text.slice(i, j)}</Fragment>);
    i = j;
  }
  return <>{out}</>;
}

// The words' model takes 10 s to load on lab2: asked to load when the box is first shown this visit, so it is
// there by the time the words are typed.
// lab2 lets it go after 10 minutes unused: asked again when the box is used after 5.
let warmedAt = 0;
function warm() {
  if (Date.now() - warmedAt < 300_000) return;
  warmedAt = Date.now();
  request("/search/shows?warm=true").catch(() => { warmedAt = 0; });
}

export function SearchBox({ value, folder, onPick, onClear }: { value: string; folder: string; onPick: (p: Picked) => void; onClear: () => void }) {
  const [text, setText] = useState(value);
  const [open, setOpen] = useState(false);
  const [got, setGot] = useState<Suggested | null>(null);
  const [look, setLook] = useState<Shows | null>(null);
  const [active, setActive] = useState<number | null>(null); // null: the first line that finds something
  const listId = useId();
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => setText(value), [value]);
  useEffect(warm, []);

  useEffect(() => {
    const typed = text.trim();
    if (!typed || !open) { setGot(null); return; }
    const stop = new AbortController();
    const t = window.setTimeout(() => {
      request<Suggested>(`/search/suggest?${new URLSearchParams({ q: typed, folder })}`, { signal: stop.signal })
        .then((s) => { setGot(s); setActive(null); }, () => undefined);
    }, WAIT_MS);
    return () => { window.clearTimeout(t); stop.abort(); };
  }, [text, folder, open]);

  useEffect(() => {
    const typed = text.trim();
    if (!typed || !open) { setLook(null); return; }
    const stop = new AbortController();
    const t = window.setTimeout(() => {
      request<Shows>(`/search/shows?${new URLSearchParams({ q: typed, folder })}`, { signal: stop.signal })
        .then(setLook, () => setLook(null));
    }, LOOK_WAIT_MS);
    return () => { window.clearTimeout(t); stop.abort(); };
  }, [text, folder, open]);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);

  const words = useMemo(() => (got?.words ?? "").split(" ").filter(Boolean), [got]);
  const options = useMemo<Option[]>(() => {
    if (!got || !text.trim()) return [];
    const said = `“${text.trim()}”`;
    const files: Option[] = [];
    const here = got.here !== null ? { id: "here", pick: { kind: "files", words: text.trim(), everywhere: false } as Picked, group: "Files",
      label: <>Files with {said} in this folder</>, count: got.here ? `${fmt(got.here)}` : "none", dim: !got.here, icon: <FileSearch size={16} aria-hidden /> } : null;
    const all: Option = { id: "all", pick: { kind: "files", words: text.trim(), everywhere: true }, group: "Files",
      label: <>Files with {said} in their folder or name{got.here !== null ? ", everywhere" : ""}</>, count: got.everywhere ? fmt(got.everywhere) : "none",
      dim: !got.everywhere, icon: <Search size={16} aria-hidden /> };
    // The one with files first: Enter does what finds something.
    if (here && got.here) files.push(here, all); else files.push(all, ...(here ? [here] : []));
    // What they show: the count once lab2 has described the words (a moment after typing stops).
    const known = look && look.words === text.trim().split(/\s+/).join(" ");
    const lookHere = known && look.here !== null;
    const showing: Option = { id: "look", pick: { kind: "look", words: text.trim(), everywhere: !lookHere || !look?.here }, group: "What they show",
      label: <>Photos that show {said}{lookHere && look?.here ? " in this folder" : ""}</>,
      sub: "Found by what is in them, not their names",
      count: !known ? "…" : lookHere && look.here ? fmt(look.here) : look.everywhere ? fmt(look.everywhere) : "none",
      dim: !!known && !look.everywhere, icon: <ScanSearch size={16} aria-hidden /> };
    return [
      ...files,
      showing,
      ...got.folders.map((f): Option => ({ id: `f:${f.path}`, pick: { kind: "folder", path: f.path }, group: "Folders", label: <Lit text={f.name} words={words} />,
        sub: f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")).replaceAll("/", " › ") : undefined, count: fmt(f.files), icon: <FolderOpen size={16} aria-hidden /> })),
      ...got.people.map((p): Option => ({ id: `p:${p.key}`, pick: { kind: "person", key: p.key }, group: "People", label: <Lit text={p.name} words={words} />, count: "",
        icon: p.faces[0] ? <img src={`/api/v1/faces/${p.faces[0]}.jpg?v=2`} alt="" width={24} height={24} loading="lazy" /> : <UserRound size={16} aria-hidden /> })),
      ...got.places.map((p): Option => ({ id: `s:${p.id}`, pick: { kind: "place", id: p.id, name: p.name }, group: "Places shown", label: <Lit text={p.name} words={words} />,
        sub: p.city ?? undefined, count: fmt(p.photos), icon: <Landmark size={16} aria-hidden /> })),
    ];
  }, [got, text, words, look]);
  const first = Math.max(0, options.findIndex((o) => !o.dim));
  const at = Math.min(active ?? first, Math.max(options.length - 1, 0));
  const shown = open && text.trim() !== "" && options.length > 0;

  const pick = (o: Option | undefined) => {
    if (!o) return;
    setOpen(false);
    if (o.pick.kind !== "files" && o.pick.kind !== "look") setText("");
    onPick(o.pick);
  };
  const key = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) { setOpen(true); return; }
      // The next line that finds something (a "none" line is said, not stepped on).
      const n = options.length;
      for (let step = 1; step <= n; step++) {
        const i = (at + (e.key === "ArrowDown" ? step : n - step)) % n;
        if (!options[i].dim) { setActive(i); break; }
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (shown) pick(options[at]);
      else if (text.trim()) { setOpen(false); onPick({ kind: "files", words: text.trim(), everywhere: false }); }
    } else if (e.key === "Escape") {
      if (open) { e.preventDefault(); setOpen(false); }
    }
  };

  let group = "";
  return (
    <div className="search-box" ref={box}>
      <label className="tree-search-box photos-search">
        <Search size={16} aria-hidden />
        <input value={text} onChange={(e) => { setText(e.target.value); setOpen(true); setActive(null); }} onFocus={() => { setOpen(true); warm(); }} onKeyDown={key}
          placeholder="Search folders, people, places, file names" aria-label="Search folders, people, places and file names" autoComplete="off" enterKeyHint="search"
          role="combobox" aria-expanded={shown} aria-controls={listId} aria-autocomplete="list" aria-activedescendant={shown ? `${listId}-${at}` : undefined} />
        {text && <button type="button" className="icon-btn" onClick={() => { setText(""); setOpen(false); onClear(); }} aria-label="Clear the search" title="Clear the search"><X size={14} /></button>}
      </label>
      {shown && (
        <ul className="search-list" id={listId} role="listbox" aria-label="Suggestions">
          {options.map((o, i) => {
            const head = o.group !== group ? (group = o.group) : null;
            return (
              <Fragment key={o.id}>
                {head && head !== "Files" && <li className="search-head" role="presentation">{head}</li>}
                <li id={`${listId}-${i}`} role="option" aria-selected={i === at} className={o.dim ? "dim" : undefined}
                  onMouseDown={(e) => e.preventDefault()} onClick={() => pick(o)} onMouseMove={() => i !== at && setActive(i)}>
                  <span className="search-icon">{o.icon}</span>
                  <span className="search-text"><span className="search-label">{o.label}</span>{o.sub && <span className="sub">{o.sub}</span>}</span>
                  {o.count && <span className="search-count">{o.count}</span>}
                </li>
              </Fragment>
            );
          })}
        </ul>
      )}
    </div>
  );
}
