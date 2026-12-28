import { Check, GitBranchPlus, Search, X } from "lucide-react";
import { useMemo, useRef, useState } from "react";

import { Problem } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { useDismiss } from "@/lib/hooks";

/** The family tree as photoindex copies it from Gramps Web (photoindex/tree.py). */
export type NameState = "" | "unsure" | "temporary";
export type TreeCard = { id: string; name: string; sex: "M" | "F" | "U"; birth_year: number | null; hint: string; state: NameState };
export type TreeDetail = TreeCard & {
  given: string; surname: string; birth: string; birth_place: string; death: string; death_place: string; notes: string[];
  parents: TreeCard[]; siblings: TreeCard[]; spouses: TreeCard[]; children: TreeCard[]; key?: string; face?: number | null;
};
export type TreePerson = {
  id: string; name: string; given: string; surname: string; sex: "M" | "F" | "U"; birth_year: number | null; death_year: number | null;
  state: NameState; hint: string; parents: string[]; spouses: string[]; children: string[]; key?: string; face?: number | null;
};
export type TreeData = { synced: number | null; problem: string; ready: boolean; url: string; people: TreePerson[] };

/** Face pictures: v=2 since turned faces are cut upright (the browser kept the old ones a day). */
export const faceSrc = (id: number) => `/api/v1/faces/${id}.jpg?v=2`;

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

export const SEX_WORD = { M: "man", F: "woman", U: "man or woman not known" } as const;

/** A name with a * (spelling not sure) or a digit (3amti: a word for the relation, for now). */
export function NameMark({ state }: { state: NameState | undefined }) {
  if (!state) return null;
  return state === "unsure"
    ? <span className="name-mark" title="The * says the spelling isn't sure. Such names are not written into the photos.">spelling not sure</span>
    : <span className="name-mark" title="A digit (3amti, 7ala…) says this is a word for the relation, until the real name is known. Such names are not written into the photos.">for now</span>;
}

export const years = (p: { birth_year: number | null; death_year?: number | null }) =>
  p.birth_year || p.death_year ? `${p.birth_year ?? "?"}${p.death_year ? `–${p.death_year}` : ""}` : "";

/** Search the family tree's people: each with what tells them apart (born, parents). */
export function TreeSearch({ people, onPick, placeholder = "Search the family tree", exclude, autoFocus }: {
  people: TreePerson[] | TreeCard[]; onPick: (p: TreeCard) => void; placeholder?: string; exclude?: string[]; autoFocus?: boolean;
}) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => setOpen(false));
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = useMemo(() => (people as (TreePerson | TreeCard)[])
    .filter((p) => !exclude?.includes(p.id))
    .filter((p) => words.every((w) => `${p.name} ${p.id}`.toLowerCase().includes(w)))
    .slice(0, 40), [people, exclude, words.join(" ")]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="tree-search" ref={box}>
      <label className="tree-search-box">
        <Search size={15} aria-hidden />
        <input value={text} onChange={(e) => { setText(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)} autoFocus={autoFocus}
          placeholder={placeholder} aria-label={placeholder} autoComplete="off" role="combobox" aria-expanded={open} />
      </label>
      {open && (
        <ul className="name-list in-pop" role="listbox">
          {shown.map((p) => (
            <li key={p.id} role="option" aria-selected={false}>
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => { onPick(p); setOpen(false); setText(""); }}>
                {"face" in p && p.face ? <img src={faceSrc(p.face)} alt="" width={32} height={32} /> : <span className={`tree-dot sex-${p.sex}`} aria-hidden />}
                <span><b>{p.name}</b> <NameMark state={p.state} />
                  <span className="sub">{p.hint || "nothing else known"} · {p.id}</span></span>
              </button>
            </li>
          ))}
          {shown.length === 0 && <li className="name-list-head">No one in the family tree is named so.</li>}
        </ul>
      )}
    </div>
  );
}

type Plan = { steps: string[]; question: { text: string; options: { value: string; label: string }[] } | null; done: boolean; gramps_id?: string; key?: string | null };
const RELATIONS = [
  ["child", "the child of"], ["parent", "the father or mother of"], ["spouse", "the husband or wife of"],
  ["sibling", "the brother or sister of"], ["none", "not linked to anyone yet"],
] as const;

/** A person added to the family tree in one go: who they are and where they go, checked in plain words first. */
export function AddToTree({ tree, link, name = "", onDone, onCancel }: {
  tree: TreeData; link?: string; name?: string; onDone: (gramps_id: string, key: string | null) => void; onCancel: () => void;
}) {
  // The name as named here, * and digits kept: the tree shows them the same way (NameMark).
  const parts = name.trim().split(/\s+/);
  const [given, setGiven] = useState(name ? parts[0] : "");
  const [surname, setSurname] = useState(name ? parts.slice(1).join(" ") : "");
  const [sex, setSex] = useState<"M" | "F" | "U">("U");
  const [birth, setBirth] = useState("");
  const [relation, setRelation] = useState<(typeof RELATIONS)[number][0]>("child");
  const [of, setOf] = useState<TreeCard | null>(null);
  const [family, setFamily] = useState("");
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const body = { given, surname, sex, birth, relation, of: of?.id ?? "", family, link };
  // Anything changed: the plan is checked again before adding.
  const changed = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPlan(null); setFamily(""); setProblem(null); };
  const ask = async (confirm: boolean, pickedFamily = family) => {
    setBusy(true);
    setProblem(null);
    try {
      const answer = await post<Plan>("/tree-add", { ...body, family: pickedFamily, confirm });
      if (answer.done && answer.gramps_id) onDone(answer.gramps_id, answer.key ?? null);
      else setPlan(answer);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const ofSurname = (p: TreeCard) => tree.people.find((x) => x.id === p.id)?.surname ?? "";
  return (
    <form className="tree-add" onSubmit={(e) => { e.preventDefault(); ask(!!plan && !plan.question); }}>
      <div className="tree-add-row">
        <label>First name<input value={given} onChange={(e) => changed(setGiven)(e.target.value)} maxLength={80} required autoComplete="off" /></label>
        <label>Family name<input value={surname} onChange={(e) => changed(setSurname)(e.target.value)} maxLength={80} autoComplete="off" /></label>
        <label>Born<input value={birth} onChange={(e) => changed(setBirth)(e.target.value.trim())} maxLength={10} placeholder="1994 or 1994-06-21" autoComplete="off" /></label>
      </div>
      <fieldset className="tree-add-sex">
        <legend>Man or woman</legend>
        {(["M", "F", "U"] as const).map((s) => (
          <label key={s}><input type="radio" name="sex" checked={sex === s} onChange={() => changed(setSex)(s)} />{s === "U" ? "Not known" : s === "M" ? "Man" : "Woman"}</label>
        ))}
      </fieldset>
      <div className="tree-add-row">
        <label>{given || "They"} {given ? "is" : "are"}<select value={relation} onChange={(e) => changed(setRelation)(e.target.value as typeof relation)}>
          {RELATIONS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
        </select></label>
        {relation !== "none" && (of ? (
          <span className="tree-of"><b>{of.name}</b><span className="sub">{of.hint || of.id}</span>
            <button type="button" className="icon-btn" aria-label="Pick someone else" onClick={() => changed(setOf)(null)}><X size={14} /></button></span>
        ) : (
          <TreeSearch people={tree.people} placeholder="Who? Search the family tree" onPick={(p) => {
            changed(setOf)(p);
            if (!surname && (relation === "child" || relation === "sibling")) setSurname(ofSurname(p));
          }} />
        ))}
      </div>
      {problem && <Problem text={problem} />}
      {plan && (
        <div className="tree-plan" role="status">
          <b>{plan.question ? "One question first" : "This is what will be added"}</b>
          <ul>{plan.steps.map((s) => <li key={s}>{s}</li>)}</ul>
          {plan.question && (
            <fieldset>
              <legend>{plan.question.text}</legend>
              {plan.question.options.map((o) => (
                <label key={o.value}><input type="radio" name="family" checked={family === o.value} onChange={() => { setFamily(o.value); ask(false, o.value); }} />{o.label}</label>
              ))}
            </fieldset>
          )}
          {!plan.question && <p className="note">It is added in Gramps under the user photoindex: see it, or undo it, in the family tree's Revisions.</p>}
        </div>
      )}
      <div className="tree-add-end">
        {plan && !plan.question
          ? <button className="btn primary" disabled={busy}><GitBranchPlus size={16} aria-hidden />Add to the family tree</button>
          : <button className="btn primary" type="button" disabled={busy || !given.trim() || (relation !== "none" && !of)} onClick={() => ask(false)}><Check size={16} aria-hidden />Check</button>}
        <button className="btn" type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

function Who({ list, onPick, people }: { list: TreeCard[]; onPick: (id: string) => void; people: TreePerson[] }) {
  return (
    <span className="tree-who">
      {list.map((p) => {
        const face = people.find((x) => x.id === p.id)?.face;
        return (
          <button key={p.id} type="button" className="tree-chip" onClick={() => onPick(p.id)} title={p.hint || p.id}>
            {face ? <img src={faceSrc(face)} alt="" width={22} height={22} /> : <span className={`tree-dot sex-${p.sex}`} aria-hidden />}{p.name}
          </button>
        );
      })}
    </span>
  );
}

/** One person as the family tree has them: born, died, notes, and family. */
export function TreeProfile({ p, people, onPick, url }: { p: TreeDetail; people: TreePerson[]; onPick: (id: string) => void; url: string }) {
  const rows: [string, TreeCard[]][] = [["Parents", p.parents], ["Brothers and sisters", p.siblings], ["Husband or wife", p.spouses], ["Children", p.children]];
  return (
    <div className="tree-profile">
      <div className="tree-profile-head">
        {p.face ? <img src={faceSrc(p.face)} alt="" width={64} height={64} /> : <span className={`tree-dot big sex-${p.sex}`} aria-hidden />}
        <div>
          <b className="tree-profile-name">{p.name}</b> <NameMark state={p.state} />
          <div className="sub">{SEX_WORD[p.sex]} · <a href={`${url}/person/${p.id}`} target="_blank" rel="noreferrer noopener">{p.id} in Gramps Web</a></div>
        </div>
      </div>
      <dl className="tree-facts">
        <dt>Born</dt><dd>{p.birth || "not known"}{p.birth_place ? `, ${p.birth_place}` : ""}</dd>
        {(p.death || p.death_place) && <><dt>Died</dt><dd>{p.death || "date not known"}{p.death_place ? `, ${p.death_place}` : ""}</dd></>}
        {rows.filter(([, list]) => list.length).map(([label, list]) => (
          <div key={label} className="tree-fact-row"><dt>{label}</dt><dd><Who list={list} onPick={onPick} people={people} /></dd></div>
        ))}
      </dl>
      {p.notes.length > 0 && <div className="tree-notes"><b>Notes</b>{p.notes.map((n) => <p key={n}>{n}</p>)}</div>}
    </div>
  );
}
