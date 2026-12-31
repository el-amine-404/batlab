import "@/styles/treeform.css";
import { Baby, Briefcase, Cake, Check, ChevronDown, CircleHelp, Flower2, GitBranchPlus, Heart, Info, MapPin, Mars, Plus, StickyNote, Trash2, TriangleAlert, UserRound, Users, UsersRound, Venus, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { alikeName } from "@/components/FamilyNames";
import { Avatar, NameMark, TreeSearch, type TreeCard, type TreeData } from "@/components/TreeBits";
import { ApiError, post, request } from "@/lib/api";
import { useDismiss } from "@/lib/hooks";

// The form to add someone to the family tree (photoindex/tree.py check, plan, add). Guidance followed:
// GOV.UK Design System (labels above fields, a date as day, month and year fields rather than a calendar,
// an error summary at the top linking to each field, the button never greyed out) and Baymard's inline
// validation (a field is checked when you leave it, its error goes as soon as it is right).

type Sex = "" | "F" | "M" | "U";
type Mod = "" | "about" | "before" | "after";
type When = { day: string; month: string; year: string; mod: Mod };
type Live = { given: string; surname: string; nickname: string; sex: "F" | "M" | "U"; birth: (When & { locked?: boolean; text?: string }) | null;
  birth_place: string; alive: boolean; death: (When & { locked?: boolean; text?: string }) | null; death_place: string };
export type Relation = "child" | "parent" | "spouse" | "sibling";
type Link = { id: number; relation: Relation; of: TreeCard[]; kind: string; type: string };
type Taken = { gramps_id: string; name: string; hint: string; slot: "father" | "mother"; of: string; of_name: string };
type Plan = {
  steps: string[]; warnings: string[]; done: boolean; changed?: boolean; gramps_id?: string; key?: string | null;
  taken?: Taken; problem?: string;
  question: { text: string; options: { value: string; label: string }[]; link: number } | null;
};

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const MODS: [Mod, string][] = [["", "Exactly"], ["about", "About"], ["before", "Before"], ["after", "After"]];
export const KINDS: [string, string][] = [["Birth", "by birth"], ["Adopted", "adopted"], ["Stepchild", "stepchild"], ["Foster", "foster"]];
export const TYPES: [string, string][] = [["Married", "married"], ["Unmarried", "not married"], ["Civil Union", "civil union"], ["Unknown", "not known"]];
const EMPTY: When = { day: "", month: "", year: "", mod: "" };
const NAME_MARKS = " -'’";

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** As tree.proper: each word with a capital, the rest small; a word mixed on purpose or with a digit as written. */
export function proper(name: string) {
  const part = (p: string) => {
    const letters = [...p].filter((ch) => ch.toLowerCase() !== ch.toUpperCase());
    if (!letters.length || /\d/.test(p)) return p;
    const lower = letters.every((ch) => ch === ch.toLowerCase());
    const upper = letters.every((ch) => ch === ch.toUpperCase());
    if (!lower && !upper) return p;
    const i = [...p].findIndex((ch) => ch.toLowerCase() !== ch.toUpperCase());
    const chars = [...p];
    return chars.slice(0, i).join("") + chars[i].toUpperCase() + chars.slice(i + 1).join("").toLowerCase();
  };
  return name.split(/\s+/).filter(Boolean).map((w) => w.split("-").map(part).join("-")).join(" ");
}

function nameProblem(text: string, label: string, opts: { required?: boolean; digits?: boolean } = {}) {
  const t = text.trim().replace(/\s+/g, " ");
  if (!t) return opts.required ? `Enter the ${label.toLowerCase()}` : null;
  for (const ch of t) {
    const letter = /\p{L}|\p{M}/u.test(ch);
    if (!letter && !NAME_MARKS.includes(ch) && !(opts.digits && /\d/.test(ch)))
      return `${label} can only have letters${opts.digits ? " and digits" : ""}, and a space, - or ' between words (not “${ch}”)`;
  }
  if (NAME_MARKS.includes(t[0]) || NAME_MARKS.includes(t[t.length - 1]) || /[-'’ ]{2,}/.test(t)) return `In the ${label.toLowerCase()}, a - or ' goes between two letters`;
  return null;
}

function whenProblem(w: When, label: string) {
  if (!w.day && !w.month && !w.year) return null;
  if (!w.year) return `${label}: enter the year, at least`;
  if (!/^\d{4}$/.test(w.year)) return `${label}: the year has 4 digits, like 1994`;
  const now = new Date();
  const y = Number(w.year), m = Number(w.month || 0), d = Number(w.day || 0);
  if (y < 1000 || y > now.getFullYear()) return `${label}: a year between 1000 and ${now.getFullYear()}`;
  if (d && !m) return `${label}: choose the month too`;
  if (d && d > new Date(y, m, 0).getDate()) return `${label}: ${MONTHS[m - 1]} ${y} has ${new Date(y, m, 0).getDate()} days`;
  if (new Date(y, (m || 1) - 1, d || 1) > now) return `${label}: that is after today`;
  return null;
}

const whenBody = (w: When) => (w.year ? { year: w.year, month: w.month, day: w.day, mod: w.mod } : null);
const before = (a: When, b: When) => Number(a.year) * 10000 + Number(a.month || 0) * 100 + Number(a.day || 0) < Number(b.year) * 10000 + Number(b.month || 0) * 100 + Number(b.day || 0);

/** The words for one relation, as the person is a woman, a man, or not known. */
export function words(sex: Sex) {
  return sex === "F" ? { child: "Daughter of", parent: "Mother of", spouse: "Wife of", sibling: "Sister of" }
    : sex === "M" ? { child: "Son of", parent: "Father of", spouse: "Husband of", sibling: "Brother of" }
    : { child: "Child of", parent: "Father or mother of", spouse: "Husband or wife of", sibling: "Brother or sister of" };
}
const NOT_KNOWN = "(name not known)";
const RELATION_WORDS: Record<Relation, [string, string, string]> = {
  child: ["son", "daughter", "child"], parent: ["father", "mother", "parent"],
  spouse: ["husband", "wife", "husband or wife"], sibling: ["brother", "sister", "brother or sister"],
};
export const ICON: Record<Relation, typeof Baby> = { child: Baby, parent: Users, spouse: Heart, sibling: UsersRound };

/** A name as named here, for the form: * left out (said in the note instead), a word with digits as the nickname. */
function fromName(name: string) {
  const words = name.replace(/\*/g, "").trim().split(/\s+/).filter(Boolean);
  const nick = words.filter((w) => /\d/.test(w));
  const rest = words.filter((w) => !/\d/.test(w));
  return { given: proper(rest[0] ?? ""), surname: proper(rest.slice(1).join(" ")), nickname: nick.join(" "), unsure: name.includes("*") };
}

function Field({ id, label, hint, error, children, icon: Icon }: { id: string; label: string; hint?: string; error?: string | null; children: React.ReactNode; icon?: typeof Baby }) {
  return (
    <div className={`tf-field${error ? " has-error" : ""}`}>
      <label htmlFor={id}>{Icon && <Icon size={15} aria-hidden />}{label}</label>
      {hint && <span className="tf-hint" id={`${id}-hint`}>{hint}</span>}
      {error && <span className="tf-error" id={`${id}-error`}><span className="visually-hidden">Error: </span>{error}</span>}
      {children}
    </div>
  );
}

function DateFields({ id, value, onChange, onBlur, error, label, locked }: { id: string; value: When; onChange: (w: When) => void; onBlur: () => void; error?: string | null; label: string; locked?: string }) {
  if (locked) return (
    <div className="tf-date"><span className="tf-field-label">{label === "Born" ? <Cake size={15} aria-hidden /> : <Flower2 size={15} aria-hidden />}{label}</span>
      <span className="tf-hint">{locked}: change it in Gramps Web</span></div>
  );
  const set = (k: keyof When) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => onChange({ ...value, [k]: e.target.value });
  const days = value.year && value.month ? new Date(Number(value.year), Number(value.month), 0).getDate() : 31;
  return (
    <fieldset className={`tf-date${error ? " has-error" : ""}`} aria-describedby={`${id}-hint${error ? ` ${id}-error` : ""}`} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) onBlur(); }}>
      <legend>{label === "Born" ? <Cake size={15} aria-hidden /> : <Flower2 size={15} aria-hidden />}{label}</legend>
      <span className="tf-hint" id={`${id}-hint`}>The year is enough when that is all you know</span>
      {error && <span className="tf-error" id={`${id}-error`}><span className="visually-hidden">Error: </span>{error}</span>}
      <div className="tf-date-row">
        <label>When<select value={value.mod} onChange={set("mod")} aria-label={`${label}: exactly, about, before or after`}>{MODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label>Day<select id={`${id}-day`} value={value.day} onChange={set("day")} autoComplete="off"><option value="">—</option>{Array.from({ length: days }, (_, i) => <option key={i + 1} value={String(i + 1)}>{i + 1}</option>)}</select></label>
        <label>Month<select value={value.month} onChange={set("month")}><option value="">—</option>{MONTHS.map((m, i) => <option key={m} value={String(i + 1)}>{m}</option>)}</select></label>
        <label>Year<input id={`${id}-year`} className="tf-year" value={value.year} onChange={(e) => onChange({ ...value, year: e.target.value.replace(/\D/g, "").slice(0, 4) })}
          inputMode="numeric" autoComplete="off" placeholder="1994" aria-invalid={!!error} /></label>
      </div>
    </fieldset>
  );
}

/** A text field with its own list (a datalist shows only names starting like what is typed, and in some browsers
 * nothing until you type): the whole list when the field is empty or holds one of them, else the ones that
 * contain or look like what is typed, first those that start so. Arrows, Enter and Escape work as in a select. */
function Combo({ id, value, onChange, onBlur, options, alike, describedBy, invalid, maxLength, placeholder }: {
  id: string; value: string; onChange: (v: string) => void; onBlur?: () => void; options: [string, string][]; alike?: (a: string, b: string) => boolean;
  describedBy?: string; invalid?: boolean; maxLength: number; placeholder?: string;
}) {
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(-1);
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => setOpen(false));
  const shown = useMemo(() => {
    const q = value.trim().toLowerCase();
    if (!q || options.some(([v]) => v.toLowerCase() === q)) return options;
    const starts = options.filter(([v]) => v.toLowerCase().startsWith(q));
    const has = options.filter(([v]) => !v.toLowerCase().startsWith(q) && v.toLowerCase().includes(q));
    const looks = alike ? options.filter(([v]) => !v.toLowerCase().includes(q) && alike(v, value.trim())) : [];
    return [...starts, ...has, ...looks];
  }, [value, options, alike]);
  const pick = (v: string) => { onChange(v); setOpen(false); setAt(-1); };
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) { setOpen(true); return; }
      const n = shown.length;
      setAt((i) => (!n ? -1 : e.key === "ArrowDown" ? (i + 1) % n : i <= 0 ? n - 1 : i - 1));
    } else if (e.key === "Enter" && open && at >= 0 && shown[at]) { e.preventDefault(); pick(shown[at][0]); }
    else if (e.key === "Escape" && open) { e.preventDefault(); e.stopPropagation(); setOpen(false); }
  };
  useEffect(() => { if (open && at >= 0) document.getElementById(`${id}-opt-${at}`)?.scrollIntoView({ block: "nearest" }); }, [open, at, id]);
  return (
    <div className="tf-combo" ref={box}>
      <div className="tf-combo-box">
        <input id={id} value={value} onChange={(e) => { onChange(e.target.value); setOpen(true); setAt(-1); }} onFocus={() => setOpen(true)} onClick={() => setOpen(true)}
          onBlur={onBlur} onKeyDown={keys} maxLength={maxLength} autoComplete="off" spellCheck={false} placeholder={placeholder}
          role="combobox" aria-expanded={open && shown.length > 0} aria-controls={`${id}-list`} aria-autocomplete="list"
          aria-activedescendant={open && at >= 0 ? `${id}-opt-${at}` : undefined} aria-invalid={invalid} aria-describedby={describedBy} />
        {options.length > 0 && (
          <button type="button" className="tf-combo-open" tabIndex={-1} aria-label="Show the list" onMouseDown={(e) => e.preventDefault()}
            onClick={() => { setOpen((o) => !o); document.getElementById(id)?.focus(); }}><ChevronDown size={16} aria-hidden /></button>
        )}
      </div>
      {open && shown.length > 0 && (
        <ul className="name-list tf-combo-list" role="listbox" id={`${id}-list`}>
          {shown.map(([v, sub], i) => (
            <li key={v} role="option" id={`${id}-opt-${i}`} aria-selected={i === at}>
              <button type="button" className={i === at ? "on" : undefined} tabIndex={-1} onMouseDown={(e) => e.preventDefault()} onClick={() => pick(v)}>
                <span><b>{v}</b>{sub && <span className="sub">{sub}</span>}</span>
                {v.toLowerCase() === value.trim().toLowerCase() && <Check size={14} aria-hidden />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** One relation: who, and for a child how (by birth, adopted…), for a couple what kind. */
function LinkRow({ link, sex, tree, onChange, onRemove, error }: { link: Link; sex: Sex; tree: TreeData; onChange: (l: Link) => void; onRemove: () => void; error?: string | null }) {
  const Icon = ICON[link.relation];
  const first = link.of[0];
  // The first parent's partners in the tree: one tap makes them the other parent.
  const partners = useMemo(() => {
    if (link.relation !== "child" || !first || link.of[1]) return [];
    const p = tree.people.find((x) => x.id === first.id);
    return (p?.spouses ?? []).map((id) => tree.people.find((x) => x.id === id)).filter((x): x is NonNullable<typeof x> => !!x);
  }, [link, first, tree.people]);
  const chip = (p: TreeCard, i: number) => (
    <span key={p.id} className="tree-of"><Avatar face={tree.people.find((x) => x.id === p.id)?.face} name={p.name} sex={p.sex} size={28} /><b>{p.name}</b> <NameMark state={p.state} /><span className="sub">{p.hint || p.id}</span>
      <button type="button" className="icon-btn" aria-label={`Not ${p.name}`} onClick={() => onChange({ ...link, of: link.of.filter((_, j) => j !== i) })}><X size={14} /></button></span>
  );
  return (
    <div className={`tf-link${error ? " has-error" : ""}`} id={`link-${link.id}`}>
      <span className="tf-link-what"><Icon size={16} aria-hidden />{words(sex)[link.relation]}</span>
      <div className="tf-link-who">
        {error && <span className="tf-error"><span className="visually-hidden">Error: </span>{error}</span>}
        {link.of.map(chip)}
        {(link.of.length === 0 || (link.relation === "child" && link.of.length === 1)) && (
          <>
            {link.relation === "child" && link.of.length === 1 && partners.length > 0 && (
              <span className="tf-suggest">and {partners.map((p) => (
                <button key={p.id} type="button" className="btn small ghost" onClick={() => onChange({ ...link, of: [...link.of, p] })}><Plus size={13} aria-hidden />{p.name}</button>
              ))}?</span>
            )}
            <TreeSearch people={tree.people} exclude={link.of.map((p) => p.id)}
              placeholder={link.of.length ? "And the other parent? (if in the tree)" : "Who? Search the family tree"}
              onPick={(p) => onChange({ ...link, of: [...link.of, p] })} />
          </>
        )}
        {link.relation === "child" && (
          <label className="tf-inline">How<select value={link.kind} onChange={(e) => onChange({ ...link, kind: e.target.value })}>{KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        )}
        {link.relation === "spouse" && (
          <label className="tf-inline">The couple<select value={link.type} onChange={(e) => onChange({ ...link, type: e.target.value })}>{TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        )}
      </div>
      <button type="button" className="icon-btn" aria-label="Leave this relation out" title="Leave this relation out" onClick={onRemove}><Trash2 size={15} /></button>
    </div>
  );
}

/** Someone's relations in the tree now, each with a way to take it away (POST /tree-unlink, its plan shown
 * first): their parents, partners and children; brothers and sisters are shown, they come with the parents. */
function NowFamily({ gid, sex, tree, onChanged }: { gid: string; sex: Sex; tree: TreeData; onChanged?: () => Promise<unknown> | void }) {
  const person = (id: string) => tree.people.find((p) => p.id === id);
  const [asking, setAsking] = useState<{ person: string; family: string; steps: string[]; changed?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const w = words(sex);
  const rows = useMemo(() => {
    const out: { key: string; relation: Relation; who: string[]; more: string; family: string; cut?: string; what?: string }[] = [];
    for (const f of tree.families ?? []) {
      if (f.children.includes(gid)) {
        const parents = [f.father, f.mother].filter(Boolean);
        const kind = KINDS.find(([v]) => v === (f.kinds[gid] || "Birth"))?.[1] ?? f.kinds[gid];
        out.push({ key: `c-${f.id}`, relation: "child", who: parents, more: parents.length < 2 ? `${kind}, ${f.father ? "mother" : "father"} not known` : kind, family: f.id, cut: gid, what: "these parents" });
        const sibs = f.children.filter((c) => c !== gid);
        if (sibs.length) out.push({ key: `s-${f.id}`, relation: "sibling", who: sibs, more: "same parents", family: f.id });
      }
    }
    for (const f of tree.families ?? []) {
      if (f.father !== gid && f.mother !== gid) continue;
      const partner = f.father === gid ? f.mother : f.father;
      if (partner) out.push({ key: `p-${f.id}`, relation: "spouse", who: [partner], more: f.type && f.type !== "Unknown" ? TYPES.find(([v]) => v === f.type)?.[1] ?? "" : "", family: f.id, cut: gid, what: "this couple" });
      for (const c of f.children) out.push({ key: `k-${f.id}-${c}`, relation: "parent", who: [c], more: partner ? `with ${person(partner)?.name ?? partner}` : "other parent not known", family: f.id, cut: c, what: "this child" });
    }
    return out;
  }, [tree.families, tree.people, gid]); // eslint-disable-line react-hooks/exhaustive-deps
  const send = async (cut: string, family: string, confirm: boolean) => {
    setBusy(true);
    setProblem(null);
    try {
      const answer = await post<Plan>("/tree-unlink", { person: cut, family, confirm, seen: confirm ? asking?.steps : undefined });
      if (answer.done) { setAsking(null); await onChanged?.(); return; }
      setAsking({ person: cut, family, steps: answer.steps, changed: answer.changed });
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  if (!tree.families) return null;
  return (
    <div className="tf-now" aria-label="Their relations in the tree now">
      <b className="tf-now-head">In the family tree now</b>
      {rows.length === 0 && <p className="tf-note"><Info size={14} aria-hidden />No relation yet.</p>}
      {rows.map((r) => {
        const Icon = ICON[r.relation];
        const open = asking && asking.person === r.cut && asking.family === r.family;
        return (
          <div key={r.key} className={`tf-now-row${open ? " asking" : ""}`}>
            <span className="tf-link-what"><Icon size={16} aria-hidden />{w[r.relation]}</span>
            <span className="tf-now-who">
              {r.who.map((id) => { const p = person(id); return (
                <span key={id} className="tree-of"><Avatar face={p?.face} name={p?.name ?? id} sex={p?.sex ?? "U"} size={24} /><b>{p?.name ?? id}</b>{p && <NameMark state={p.state} />}</span>
              ); })}
              <span className="sub">{r.more}{r.more ? " · " : ""}{r.family}</span>
            </span>
            {r.cut && !open && <button type="button" className="btn small ghost" disabled={busy} onClick={() => send(r.cut!, r.family, false)}><X size={14} aria-hidden />Take away</button>}
            {open && (
              <div className="tf-now-ask" role="status">
                {asking.changed && <p className="tf-warn"><TriangleAlert size={15} aria-hidden />The family tree changed since: this is what it would do now.</p>}
                <ul>{asking.steps.map((x) => <li key={x}>{x}</li>)}</ul>
                <span className="tf-now-btns">
                  <button type="button" className="btn small danger" disabled={busy} onClick={() => send(r.cut!, r.family, true)}><Trash2 size={14} aria-hidden />{busy ? "Taking away…" : `Take ${r.what} away`}</button>
                  <button type="button" className="btn small" disabled={busy} onClick={() => setAsking(null)}>Keep</button>
                </span>
              </div>
            )}
          </div>
        );
      })}
      {problem && <p className="tf-error" role="alert">{problem}</p>}
      {rows.some((r) => r.relation === "sibling") && <p className="tf-hint">Brothers and sisters come with the parents: to change one, edit them.</p>}
    </div>
  );
}

/** A person added to the family tree in one go: who they are and where they go, checked in plain words first. */
export function AddToTree({ tree, link, name = "", edit, relate, onDone, onCancel, onTreeChanged }: {
  tree: TreeData; link?: string; name?: string; edit?: string; relate?: { relation: Relation; of: TreeCard[] }; onTreeChanged?: () => Promise<unknown> | void;
  onDone: (gramps_id: string, key: string | null) => void; onCancel: () => void;
}) {
  const start = useMemo(() => fromName(name), [name]);
  const [given, setGiven] = useState(start.given);
  const [surname, setSurname] = useState(start.surname);
  const [nickname, setNickname] = useState(start.nickname);
  const [sex, setSex] = useState<Sex>("");
  const [birth, setBirth] = useState<When>(EMPTY);
  const [birthPlace, setBirthPlace] = useState("");
  const [alive, setAlive] = useState(true);
  const [death, setDeath] = useState<When>(EMPTY);
  const [deathPlace, setDeathPlace] = useState("");
  const [occupation, setOccupation] = useState("");
  const [note, setNote] = useState(start.unsure ? "Spelling of the name not sure." : "");
  const [links, setLinks] = useState<Link[]>(relate ? [{ id: 0, relation: relate.relation, of: relate.of, kind: "Birth", type: "Married" }] : []);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [showAll, setShowAll] = useState(false);
  const summary = useRef<HTMLDivElement>(null);
  const nextId = useRef(1);
  // Changing someone already in the tree: the form starts as Gramps has them now.
  // The person edited: the one asked for, or someone already in the tree the form turned out to be ("that's them").
  const [target, setTarget] = useState(edit);
  const typedRef = useRef<{ given: string; surname: string; nickname: string; sex: Sex; birth: When; birthPlace: string; alive: boolean; death: When; deathPlace: string; occupation: string; note: string } | null>(null);
  const [loading, setLoading] = useState(!!target);
  const [locked, setLocked] = useState<{ birth?: string; death?: string }>({});
  const [died, setDied] = useState(false);
  useEffect(() => {
    if (!target) return;
    setLoading(true);
    request<{ form: Live }>(`/tree-edit/${target}`).then(({ form }) => {
      const when = (w: Live["birth"]) => (w && !w.locked ? { day: w.day, month: w.month, year: w.year, mod: w.mod } : EMPTY);
      // What was typed first wins over what the tree has (a placeholder "Grandfather" given his name).
      const t = typedRef.current;
      setGiven(t?.given.trim() || form.given); setSurname(t?.surname.trim() || form.surname); setNickname(t?.nickname.trim() || form.nickname);
      setSex(t?.sex && t.sex !== "U" ? t.sex : form.sex);
      setBirth(t?.birth.year ? t.birth : when(form.birth)); setBirthPlace(t?.birthPlace.trim() || form.birth_place);
      setAlive(t && !t.alive ? false : form.alive); setDied(!form.alive);
      setDeath(t?.death.year ? t.death : when(form.death)); setDeathPlace(t?.deathPlace.trim() || form.death_place);
      setNote(t?.note ?? ""); if (t?.occupation) setOccupation(t.occupation);
      setLocked({ birth: form.birth?.locked ? form.birth.text : undefined, death: form.death?.locked ? form.death.text : undefined });
    }, (e) => setProblem(said(e))).finally(() => setLoading(false));
  }, [target]);
  const touch = (k: string) => () => setTouched((t) => ({ ...t, [k]: true }));
  // Anything changed: the plan is checked again before adding.
  const changed = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPlan(null); setProblem(null); };
  useEffect(() => { setPlan(null); setAnswers({}); }, [links]);

  const errors = useMemo(() => {
    const e: Record<string, string | null> = {
      // Someone new whose name isn't known: called by their first relation (byRelation), renamed later.
      given: nameProblem(given, "First name", { required: !!target || !links.some((l) => l.of.length) }),
      surname: nameProblem(surname, "Family name"),
      nickname: nameProblem(nickname, "Also called", { digits: true }),
      sex: !sex ? "Choose woman, man or not known" : links.some((l) => l.relation === "parent") && sex === "U" ? "A parent goes in the mother's or the father's place: choose woman or man" : null,
      birth: whenProblem(birth, "Born"),
      death: alive ? null : whenProblem(death, "Died") ?? (birth.year && death.year && before(death, birth) ? "Died: that is before they were born" : null),
    };
    for (const l of links) e[`link-${l.id}`] = l.of.length ? null : `${words(sex)[l.relation]}: search and pick the person in the family tree`;
    return e;
  }, [given, surname, nickname, sex, birth, alive, death, links, target]);
  // The name the server gives someone new left without one (tree.py name_by_relation), shown before adding.
  const byRelation = useMemo(() => {
    const l = links.find((x) => x.of.length);
    if (target || !l) return null;
    const names = l.of.map((c) => {
      let g = (tree.people.find((x) => x.id === c.id)?.given || c.name).replace(/\*/g, "").trim();
      if (g.toLowerCase().endsWith(NOT_KNOWN)) g = g.slice(0, -NOT_KNOWN.length).trim();
      return g || c.id;
    });
    const word = RELATION_WORDS[l.relation][sex === "M" ? 0 : sex === "F" ? 1 : 2];
    return `${names.join(" and ")}'s ${word} ${NOT_KNOWN}`;
  }, [links, sex, target, tree.people]);
  const givenHint = target || given.trim() ? undefined
    : byRelation ? `Not known? Leave it empty: they are added as “${byRelation}”, to rename when you know it`
    : "Not known? Leave it empty and say below how they are related: they are named by it";
  const shown = (k: string) => (showAll || touched[k] ? errors[k] : null);
  const failing = Object.entries(errors).filter(([, v]) => v) as [string, string][];
  const FIELD: Record<string, string> = { given: "tf-given", surname: "tf-surname", nickname: "tf-nickname", sex: "tf-sex-F", birth: "tf-birth-year", death: "tf-death-year" };

  const body = {
    given, surname, nickname, sex: sex || "U", birth: whenBody(birth), birth_place: birthPlace, alive, death: alive ? null : whenBody(death),
    death_place: alive ? "" : deathPlace, occupation, note, link, answers,
    links: links.map((l) => ({ relation: l.relation, of: l.relation === "child" ? l.of.map((p) => p.id) : l.of[0]?.id, kind: l.kind, type: l.type })),
  };
  const send = async (confirm: boolean, more: Record<string, string> = answers) => {
    setBusy(true);
    setProblem(null);
    try {
      const answer = await post<Plan>(target ? `/tree-edit/${target}` : "/tree-add", { ...body, answers: more, confirm, seen: plan?.steps });
      if (answer.done && answer.gramps_id) {
        // Someone of the tree found to be them: their photos linked to them too.
        let key = answer.key ?? null;
        if (link && target && target !== edit) key = (await request<{ key: string }>(`/people/${link}`, { method: "PUT", body: JSON.stringify({ name: "", gramps_id: target }) })).key;
        onDone(answer.gramps_id, key);
      } else setPlan(answer);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const check = () => {
    if (failing.length) { setShowAll(true); setTimeout(() => summary.current?.focus(), 0); return; }
    send(false);
  };
  const addLink = (relation: Relation) => setLinks((ls) => [...ls, { id: nextId.current++, relation, of: [], kind: "Birth", type: "Married" }]);
  const w = words(sex);
  const shownName = proper(`${given} ${surname}`.trim());
  const typedName = `${given} ${surname}`.trim().replace(/\s+/g, " ");
  // The family names of the tree, most used first; and the one meant, when what is typed only looks like it.
  const familyNames = useMemo(() => {
    const count = new Map<string, number>();
    for (const p of tree.people) if (p.surname.trim()) { const n = proper(p.surname.trim()); count.set(n, (count.get(n) ?? 0) + 1); }
    return [...count.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [tree.people]);
  const meant = useMemo(() => {
    const typed = proper(surname.trim());
    if (!typed || familyNames.some(([n]) => n.toLowerCase() === typed.toLowerCase())) return null;
    return familyNames.find(([n]) => alikeName(n, typed)) ?? null;
  }, [surname, familyNames]);
  const placeOptions = useMemo(() => (tree.places ?? []).map((p): [string, string] => [p, ""]), [tree.places]);
  if (loading) return <p className="note">Reading {name || target} from Gramps Web…</p>;

  return (
    <form className="tree-form" noValidate onSubmit={(e) => { e.preventDefault(); if (plan && !plan.question) send(true); else check(); }}>
      {showAll && failing.length > 0 && (
        <div className="tf-summary" ref={summary} tabIndex={-1} role="alert" aria-labelledby="tf-summary-h">
          <b id="tf-summary-h"><TriangleAlert size={16} aria-hidden />There is a problem</b>
          <ul>{failing.map(([k, v]) => <li key={k}><a href={`#${FIELD[k] ?? k}`} onClick={(e) => { e.preventDefault(); document.getElementById(FIELD[k] ?? k)?.focus(); document.getElementById(FIELD[k] ?? k)?.scrollIntoView({ block: "center" }); }}>{v}</a></li>)}</ul>
        </div>
      )}

      <section className="tf-section" aria-labelledby="tf-who">
        <h3 id="tf-who"><UserRound size={17} aria-hidden />Who</h3>
        <div className="tf-row">
          <Field id="tf-given" label="First name" hint={givenHint} error={shown("given")}>
            <input id="tf-given" value={given} onChange={(e) => changed(setGiven)(e.target.value)} onBlur={touch("given")} maxLength={80} autoComplete="off" spellCheck={false}
              placeholder={byRelation && !given.trim() ? byRelation : undefined}
              aria-invalid={!!shown("given")} aria-describedby={`${givenHint ? "tf-given-hint" : ""}${shown("given") ? " tf-given-error" : ""}`.trim() || undefined} />
          </Field>
          <Field id="tf-surname" label="Family name (optional)" hint={familyNames.length ? "Pick one the tree has, or write a new one" : undefined} error={shown("surname")}>
            <Combo id="tf-surname" value={surname} onChange={changed(setSurname)} onBlur={touch("surname")} maxLength={80} alike={alikeName}
              options={familyNames.map(([n, count]) => [n, `${count} in the tree`])} invalid={!!shown("surname")}
              describedBy={`${familyNames.length ? "tf-surname-hint" : ""}${shown("surname") ? " tf-surname-error" : ""}`.trim() || undefined} />
            {meant && (
              <p className="tf-meant"><Info size={14} aria-hidden />The tree writes it <b>{meant[0]}</b> ({meant[1]} {meant[1] === 1 ? "person" : "people"}).
                <button type="button" className="btn small" onClick={() => changed(setSurname)(meant[0])}>Use {meant[0]}</button></p>
            )}
          </Field>
          <Field id="tf-nickname" label="Also called (optional)" hint="What the family calls them, like 3amti" error={shown("nickname")}>
            <input id="tf-nickname" value={nickname} onChange={(e) => changed(setNickname)(e.target.value)} onBlur={touch("nickname")} maxLength={40} autoComplete="off" spellCheck={false}
              aria-invalid={!!shown("nickname")} aria-describedby={`tf-nickname-hint${shown("nickname") ? " tf-nickname-error" : ""}`} />
          </Field>
        </div>
        {typedName && !errors.given && !errors.surname && shownName !== typedName && (
          <p className="tf-note"><Info size={14} aria-hidden />Written in the tree as <b>{shownName}</b>: each word with a capital.</p>
        )}
        {start.unsure && <p className="tf-note"><Info size={14} aria-hidden />The * is left out of the name: the tree takes letters only. The note below says the spelling isn't sure.</p>}

        <fieldset className={`tf-sex${shown("sex") ? " has-error" : ""}`} aria-describedby={shown("sex") ? "tf-sex-error" : undefined}>
          <legend>Woman or man</legend>
          {shown("sex") && <span className="tf-error" id="tf-sex-error"><span className="visually-hidden">Error: </span>{shown("sex")}</span>}
          <div className="tf-segments" role="radiogroup">
            {([["F", "Woman", Venus], ["M", "Man", Mars], ["U", "Not known", CircleHelp]] as const).map(([v, label, Icon]) => (
              <label key={v} className={`tf-segment sex-${v}${sex === v ? " on" : ""}`}>
                <input type="radio" id={`tf-sex-${v}`} name="tf-sex" checked={sex === v} onChange={() => { changed(setSex)(v); touch("sex")(); }} />
                <Icon size={18} aria-hidden />{label}
              </label>
            ))}
          </div>
        </fieldset>
      </section>

      <section className="tf-section" aria-labelledby="tf-life">
        <h3 id="tf-life"><Cake size={17} aria-hidden />Life</h3>
        <div className="tf-row">
          <DateFields id="tf-birth" label="Born" value={birth} onChange={changed(setBirth)} onBlur={touch("birth")} error={shown("birth")} locked={locked.birth} />
          <Field id="tf-birth-place" label="Born in (optional)" hint="A town the tree has, or a new one" icon={MapPin}>
            <Combo id="tf-birth-place" value={birthPlace} onChange={changed(setBirthPlace)} maxLength={120} options={placeOptions} />
          </Field>
        </div>
        <div className="tf-segments small" role="radiogroup" aria-label="Living or died">
          {!died && <label className={`tf-segment${alive ? " on" : ""}`}><input type="radio" name="tf-alive" checked={alive} onChange={() => changed(setAlive)(true)} />Living</label>}
          <label className={`tf-segment${!alive ? " on" : ""}`}><input type="radio" name="tf-alive" checked={!alive} onChange={() => changed(setAlive)(false)} /><Flower2 size={15} aria-hidden />Died</label>
        </div>
        {died && <p className="tf-note"><Info size={14} aria-hidden />The tree says they died: to undo that, change it in Gramps Web.</p>}
        {!alive && (
          <div className="tf-row">
            <DateFields id="tf-death" label="Died" value={death} onChange={changed(setDeath)} onBlur={touch("death")} error={shown("death")} locked={locked.death} />
            <Field id="tf-death-place" label="Died in (optional)" icon={MapPin}>
              <Combo id="tf-death-place" value={deathPlace} onChange={changed(setDeathPlace)} maxLength={120} options={placeOptions} />
            </Field>
          </div>
        )}
      </section>

      <section className="tf-section" aria-labelledby="tf-family">
        <h3 id="tf-family"><Users size={17} aria-hidden />Family</h3>
        {target && <NowFamily gid={target} sex={sex} tree={tree} onChanged={onTreeChanged} />}
        <p className="tf-hint">{target ? "Add new ones: " : "Add as many as you know: "} {w.child.toLowerCase()} two parents, {w.spouse.toLowerCase()} someone, {w.parent.toLowerCase()} someone… Each is checked against the tree before anything is added.</p>
        {links.map((l) => (
          <LinkRow key={l.id} link={l} sex={sex} tree={tree} error={shown(`link-${l.id}`)}
            onChange={(n) => setLinks((ls) => ls.map((x) => (x.id === l.id ? n : x)))} onRemove={() => setLinks((ls) => ls.filter((x) => x.id !== l.id))} />
        ))}
        <div className="tf-add-links">
          {(["child", "parent", "spouse", "sibling"] as const).map((r) => {
            const Icon = ICON[r];
            return <button key={r} type="button" className="btn small" onClick={() => addLink(r)}><Plus size={13} aria-hidden /><Icon size={15} aria-hidden />{w[r]}…</button>;
          })}
        </div>
        {links.length === 0 && !target && <p className="tf-note"><Info size={14} aria-hidden />No relation yet: they are added on their own, to link later.</p>}
      </section>

      <details className="tf-section tf-more">
        <summary><h3><StickyNote size={17} aria-hidden />More <span className="sub">work, a note</span></h3></summary>
        <div className="tf-row">
          <Field id="tf-occupation" label="Work (optional)" icon={Briefcase}>
            <input id="tf-occupation" value={occupation} onChange={(e) => changed(setOccupation)(e.target.value)} maxLength={80} autoComplete="off" />
          </Field>
        </div>
        <Field id="tf-note" label={target ? "Add a note (optional)" : "Note (optional)"} hint={target ? "Added beside the notes they have" : "Who told you, what isn't sure"} icon={StickyNote}>
          <textarea id="tf-note" value={note} onChange={(e) => changed(setNote)(e.target.value)} maxLength={2000} rows={3} />
        </Field>
      </details>

      {problem && <div className="empty problem" role="alert">{problem}</div>}
      {plan?.taken && (
        <div className="tree-plan tf-taken" role="status">
          <b><TriangleAlert size={15} aria-hidden />{plan.taken.of_name} already has a {plan.taken.slot} in the tree</b>
          <p className="tf-taken-who"><b>{plan.taken.name}</b> <span className="sub">{plan.taken.gramps_id}{plan.taken.hint ? ` · ${plan.taken.hint}` : ""}</span></p>
          <p>Is {shownName || "this person"} {plan.taken.name}? Then {plan.taken.name} is given what you typed here (names, dates){link ? ", and the photos are linked to them" : ""}: no one new is added. You see the changes before they are saved.</p>
          <span className="tf-taken-btns">
            <button type="button" className="btn primary" onClick={() => {
              const t = plan.taken!;
              typedRef.current = { given, surname, nickname, sex, birth, birthPlace, alive, death, deathPlace, occupation, note };
              setLinks((ls) => ls.filter((l) => !(l.relation === "parent" && l.of.some((p) => p.id === t.of))));
              setPlan(null); setTarget(t.gramps_id);
            }}><Check size={16} aria-hidden />Yes, {shownName || "they"} is {plan.taken.name}</button>
            <a className="btn" href={`#/tree/${plan.taken.gramps_id}`} target="_blank" rel="noreferrer">See {plan.taken.name} in the tree</a>
          </span>
          <p className="note">If not, take {plan.taken.name} away as {plan.taken.of_name}'s {plan.taken.slot} first (Family page, Edit, then click the line), or leave this relation out.</p>
        </div>
      )}
      {plan && !plan.taken && (
        <div className="tree-plan" role="status">
          {plan.changed && <p className="tf-warn"><TriangleAlert size={15} aria-hidden />The family tree changed since you checked (someone edited it): this is the plan now. Check it again.</p>}
          <b>{plan.question ? "One question first" : target ? "This is what will change" : "This is what will be added"}</b>
          <ul>{plan.steps.map((s) => <li key={s}>{s}</li>)}</ul>
          {plan.warnings.map((x) => <p key={x} className="tf-warn"><TriangleAlert size={15} aria-hidden />{x}</p>)}
          {plan.question && (
            <fieldset>
              <legend>{plan.question.text}</legend>
              {plan.question.options.map((o) => (
                <label key={o.value}><input type="radio" name="tf-family-choice" checked={answers[String(plan.question!.link)] === o.value}
                  onChange={() => { const more = { ...answers, [String(plan.question!.link)]: o.value }; setAnswers(more); send(false, more); }} />{o.label}</label>
              ))}
            </fieldset>
          )}
          {!plan.question && <p className="note">It is {target ? "saved" : "added"} in Gramps under the user photoindex: see it, or undo it, in the family tree's Revisions.</p>}
        </div>
      )}
      <div className="tree-add-end">
        {plan && !plan.question && !plan.taken
          ? <button className="btn primary" disabled={busy || plan.steps[0] === "Nothing to change."}><GitBranchPlus size={16} aria-hidden />{busy ? (target ? "Saving…" : "Adding…") : target ? "Save in the family tree" : "Add to the family tree"}</button>
          : <button className="btn primary" disabled={busy}><Check size={16} aria-hidden />{busy ? "Checking…" : "Check"}</button>}
        <button className="btn" type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}
