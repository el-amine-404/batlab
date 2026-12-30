import { Check, ChevronDown, Search, Users, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { fmt } from "@/lib/hooks";

export type Named = { key: string; name: string; faces: number[] };
type Props = {
  everyone: Named[];            // every named person (with a face picture)
  counts: Map<string, number>;  // how many of the files the other filters leave each is in
  picked: string[];
  any: boolean;                 // two or more picked: one of them in it (else all of them)
  onChange: (picked: string[], any: boolean) => void;
};

const SHOWN = 6;
const letter = (name: string) => {
  const c = name.normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim().charAt(0).toUpperCase();
  return /[A-Z]/.test(c) ? c : "#";
};

function Face({ p }: { p: Named }) {
  return p.faces[0] !== undefined
    ? <img src={`/api/v1/faces/${p.faces[0]}.jpg?v=2`} alt="" width={28} height={28} loading="lazy" decoding="async" />
    : <span className="pf-noface" aria-hidden><Users size={14} /></span>;
}

/** People, in the Filters: those picked, then the ones in the most of these photos, and all of them (by letter,
 * searched, many at once) a click away. Two or more: the photos with all of them, or with any of them. */
export function PeopleFilter({ everyone, counts, picked, any, onChange }: Props) {
  const [all, setAll] = useState(false);
  const byKey = useMemo(() => new Map(everyone.map((p) => [p.key, p])), [everyone]);
  const toggle = (k: string) => onChange(picked.includes(k) ? picked.filter((x) => x !== k) : [...picked, k], any);
  const top = [...counts.entries()].filter(([k, n]) => n > 0 && byKey.has(k) && !picked.includes(k)).slice(0, Math.max(SHOWN - picked.length, 3));
  const rows = [...picked.filter((k) => byKey.has(k)).map((k) => [k, counts.get(k) ?? 0] as const), ...top];
  const others = everyone.length - rows.length;
  return (
    <div className="facet-slot">
      <details className="facet-group" open>
        <summary>
          <Users size={16} aria-hidden className="facet-icon" />
          <span className="facet-title">People<span className="facet-chosen">{picked.map((k) => byKey.get(k)?.name.split(" ")[0] ?? "").join(", ")}</span></span>
          <ChevronDown size={16} className="facet-open" aria-hidden />
        </summary>
        <div className="pf" role="group" aria-label="People">
          {rows.map(([k, n]) => {
            const p = byKey.get(k)!;
            const on = picked.includes(k);
            return (
              <button key={k} type="button" className={`pf-row${on ? " on" : ""}`} aria-pressed={on} onClick={() => toggle(k)}>
                <Face p={p} /><span className="pf-name">{p.name}</span><span className="fchip-n">{fmt(n)}</span>
                {on && <Check size={14} strokeWidth={2.6} aria-hidden />}
              </button>
            );
          })}
          {picked.length > 1 && (
            <span className="seg pf-how" role="group" aria-label="Which photos">
              <button type="button" aria-pressed={!any} onClick={() => onChange(picked, false)} title="Photos where every one picked is">With all of them</button>
              <button type="button" aria-pressed={any} onClick={() => onChange(picked, true)} title="Photos where at least one picked is">With any of them</button>
            </span>
          )}
          {others > 0 && <button type="button" className="link-btn pf-more" onClick={() => setAll(true)}>{rows.length ? `${fmt(others)} others…` : `All ${fmt(everyone.length)} people…`}</button>}
        </div>
      </details>
      {all && <EveryoneSheet everyone={everyone} counts={counts} picked={picked} onToggle={toggle} onClear={() => onChange([], any)} onClose={() => setAll(false)} />}
    </div>
  );
}

/** Everyone named, by letter: searched, ticked (as many as wanted), each with the photos they are in here. */
function EveryoneSheet({ everyone, counts, picked, onToggle, onClear, onClose }: {
  everyone: Named[]; counts: Map<string, number>; picked: string[]; onToggle: (k: string) => void; onClear: () => void; onClose: () => void;
}) {
  const [text, setText] = useState("");
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose]);
  const words = text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").split(/\s+/).filter(Boolean);
  const plain = (s: string) => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const shown = everyone.filter((p) => words.every((w) => plain(p.name).includes(w)));
  const groups = new Map<string, Named[]>();
  for (const p of [...shown].sort((a, b) => a.name.localeCompare(b.name))) {
    const l = letter(p.name);
    groups.set(l, [...(groups.get(l) ?? []), p]);
  }
  const letters = [...groups.keys()].sort((a, b) => (a === "#" ? 1 : b === "#" ? -1 : a.localeCompare(b)));
  // On the page's body: inside the Filters column (its own stacking) photos would show over it.
  return createPortal(
    <div className="pf-sheet-back" onClick={onClose}>
      <div className="pf-sheet" role="dialog" aria-modal="true" aria-label="Everyone named" onClick={(e) => e.stopPropagation()}>
        <div className="pf-sheet-head">
          <b>People</b><span className="sub">{picked.length ? `${fmt(picked.length)} picked` : "Tick as many as you like"}</span>
          {picked.length > 0 && <button type="button" className="link-btn" onClick={onClear}>Clear</button>}
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Done"><X size={18} /></button>
        </div>
        <label className="tree-search-box pf-search"><Search size={16} aria-hidden />
          <input autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="Search a name" aria-label="Search a name" autoComplete="off" /></label>
        <nav className="pf-letters" aria-label="Go to a letter">
          {letters.map((l) => <button key={l} type="button" onClick={() => list.current?.querySelector(`[data-letter="${l}"]`)?.scrollIntoView({ block: "start" })}>{l}</button>)}
        </nav>
        <div className="pf-list" ref={list}>
          {letters.map((l) => (
            <section key={l} data-letter={l}>
              <h3>{l}</h3>
              {groups.get(l)!.map((p) => {
                const on = picked.includes(p.key);
                const n = counts.get(p.key) ?? 0;
                return (
                  <button key={p.key} type="button" className={`pf-row${on ? " on" : ""}${n ? "" : " none-here"}`} role="checkbox" aria-checked={on} onClick={() => onToggle(p.key)}
                    title={n ? `In ${fmt(n)} of these photos` : "In none of the photos the other filters leave"}>
                    <span className="pf-tick" aria-hidden>{on && <Check size={13} strokeWidth={3} />}</span>
                    <Face p={p} /><span className="pf-name">{p.name}</span><span className="fchip-n">{n ? fmt(n) : "—"}</span>
                  </button>
                );
              })}
            </section>
          ))}
          {!shown.length && <p className="sub">No one named so.</p>}
        </div>
        <div className="pf-sheet-foot"><button type="button" className="btn primary" onClick={onClose}><Check size={15} aria-hidden />Done</button></div>
      </div>
    </div>,
    document.body,
  );
}
