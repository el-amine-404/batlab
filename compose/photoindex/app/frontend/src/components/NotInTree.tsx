import { ChevronDown, Images, Link2, Search, TriangleAlert, UserPlus, UserRoundSearch } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { Modal } from "@/components/TreeCanvas";
import { AddToTree } from "@/components/TreeForm";
import { Avatar, NameMark, TreeSearch, type NameState, type TreeCard, type TreeData } from "@/components/TreeBits";
import { ApiError, post } from "@/lib/api";

// Named on the People page, linked to no one in the family tree (GET /tree-missing, photoindex/notyet.py): each
// with who of the tree they may be. Nothing is linked or added without a click, and a plan shown first.

export type Match = { gramps_id: string; name: string; hint: string; sex: "M" | "F" | "U"; rank: number; why: string; family_name: string | null; family_sure: boolean };
export type Missing = { key: string; name: string; faces: number; face: number | null; state?: NameState; matches: Match[] };
export type MissingData = { people: Missing[]; ready: boolean };
type Plan = { steps: string[]; done: boolean; changed?: boolean; family_name?: string | null; family_sure?: boolean };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const SHOWN = 12;

/** Linking one person here to someone of the tree: the plan, with the family name to write there if it has none. */
function LinkPlan({ who, to, family: start, onDone, onCancel }: { who: Missing; to: { gramps_id: string; name: string }; family: boolean; onDone: (text: string) => void; onCancel: () => void }) {
  const [family, setFamily] = useState(start);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const send = async (confirm: boolean, fam = family) => {
    setBusy(true);
    setProblem(null);
    try {
      const answer = await post<Plan>("/tree-missing/link", { key: who.key, gramps_id: to.gramps_id, family: fam, confirm, seen: confirm ? plan?.steps : undefined });
      if (answer.done) { onDone(`${who.name} is linked to ${to.name} (${to.gramps_id}).`); return; }
      setPlan((old) => ({ ...answer, family_name: answer.family_name ?? old?.family_name, family_sure: answer.family_sure ?? old?.family_sure }));
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  useEffect(() => { send(false); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="nt-plan" role="status" aria-live="polite">
      {problem && <p className="tf-error" role="alert"><TriangleAlert size={15} aria-hidden />{problem}</p>}
      {!plan && !problem && <p className="note">Checking…</p>}
      {plan && (
        <>
          {plan.changed && <p className="tf-warn"><TriangleAlert size={15} aria-hidden />Something changed since you looked: this is what it would do now. Check it again.</p>}
          {plan.family_name && (
            <label className="nt-family">
              <input type="checkbox" checked={family} disabled={busy} onChange={(e) => { setFamily(e.target.checked); send(false, e.target.checked); }} />
              <span>Also write the family name <b>{plan.family_name}</b> in the tree: it has only “{to.name}”.
                {!plan.family_sure && <span className="sub"> {plan.family_name} isn't a family name the tree has: maybe it is their father's name. Tick it only if you know.</span>}</span>
            </label>
          )}
          <b>This is what will change</b>
          <ul>{plan.steps.map((x) => <li key={x}>{x}</li>)}</ul>
        </>
      )}
      <span className="nt-btns">
        <button type="button" className="btn small primary" disabled={busy || !plan} onClick={() => send(true)}><Link2 size={14} aria-hidden />{busy && plan ? "Linking…" : "Link"}</button>
        <button type="button" className="btn small" disabled={busy} onClick={onCancel}>Cancel</button>
      </span>
    </div>
  );
}

function Row({ who, tree, open, onOpen, onDone }: { who: Missing; tree: TreeData; open: boolean; onOpen: (open: boolean) => void; onDone: (text: string) => void }) {
  const [linking, setLinking] = useState<{ gramps_id: string; name: string; family: boolean } | null>(null);
  const [search, setSearch] = useState(false);
  const [adding, setAdding] = useState(false);
  // Someone already linked to photos here is not offered: linking them is a join, on the People page.
  const free = useMemo(() => tree.people.filter((p) => !p.key), [tree.people]);
  const best = who.matches[0];
  return (
    <li className={`nt-row${open ? " open" : ""}`} id={`nt-${who.key}`}>
      <div className="nt-who">
        <Avatar face={who.face} name={who.name} sex={best?.sex ?? "U"} size={44} />
        <span className="nt-name"><span className="nt-line"><b>{who.name}</b> <NameMark state={who.state} /></span>
          <span className="sub">{who.faces} {who.faces === 1 ? "face" : "faces"}{best ? ` · maybe ${best.name} (${best.gramps_id})` : " · not in the tree"}</span></span>
        <a className="btn small ghost" href={`#/people/${who.key}`}><Images size={14} aria-hidden />Photos</a>
        <button type="button" className="btn small" aria-expanded={open} onClick={() => onOpen(!open)}>{open ? "Close" : best ? "Check" : "Add or link"}<ChevronDown size={14} aria-hidden className="nt-chev" /></button>
      </div>
      {open && (
        <div className="nt-body">
          {linking ? (
            <LinkPlan who={who} to={linking} family={linking.family} onCancel={() => setLinking(null)} onDone={onDone} />
          ) : (
            <>
              {who.matches.length > 0 && <p className="tf-hint">May be someone of the tree already. Is it them?</p>}
              {who.matches.map((m) => (
                <div key={m.gramps_id} className="nt-match">
                  <Avatar face={null} name={m.name} sex={m.sex} size={32} />
                  <span className="nt-name"><b>{m.name}</b> <span className="sub">{m.gramps_id}{m.hint ? ` · ${m.hint}` : ""}</span>
                    <span className={`nt-why rank-${m.rank}`}>{m.why}</span></span>
                  <a className="btn small ghost" href={`#/tree/${m.gramps_id}`}>See</a>
                  <button type="button" className="btn small primary" onClick={() => setLinking({ gramps_id: m.gramps_id, name: m.name, family: m.family_sure })}><Link2 size={14} aria-hidden />It's them</button>
                </div>
              ))}
              {search && (
                <TreeSearch people={free} autoFocus placeholder={`Who is ${who.name.split(" ")[0]} in the tree?`}
                  onPick={(p: TreeCard) => { setSearch(false); setLinking({ gramps_id: p.id, name: p.name, family: false }); }} />
              )}
              <span className="nt-btns">
                {!search && <button type="button" className="btn small" onClick={() => setSearch(true)}><Search size={14} aria-hidden />{who.matches.length ? "Someone else of the tree" : "Someone of the tree"}…</button>}
                <button type="button" className="btn small" onClick={() => setAdding(true)}><UserPlus size={14} aria-hidden />{who.matches.length ? "None of them: add to the tree" : "Add to the tree"}</button>
              </span>
            </>
          )}
        </div>
      )}
      {adding && (
        <Modal title={`Add ${who.name} to the family tree`} onClose={() => setAdding(false)} wide>
          <AddToTree tree={tree} link={who.key} name={who.name} onCancel={() => setAdding(false)}
            onDone={(gid) => { setAdding(false); onDone(`${who.name} is added to the tree (${gid}) and linked.`); }} />
        </Modal>
      )}
    </li>
  );
}

/** The section of the Family page: who is named in the photos and not in the tree yet. */
export function NotInTree({ data, tree, openKey, setOpenKey, onChanged }: {
  data: MissingData; tree: TreeData; openKey: string; setOpenKey: (key: string) => void; onChanged: () => Promise<unknown> | void;
}) {
  const [all, setAll] = useState(false);
  const [filter, setFilter] = useState("");
  const [note, setNote] = useState("");
  const maybe = data.people.filter((p) => p.matches.length);
  const only = data.people.filter((p) => !p.matches.length);
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const fits = (p: Missing) => words.every((w) => p.name.toLowerCase().includes(w));
  // The one asked for from the search: shown even past the first rows.
  const shownOnly = only.filter(fits);
  const cut = all || words.length ? shownOnly : shownOnly.filter((p, i) => i < SHOWN || p.key === openKey);
  const done = async (text: string) => { setNote(text); setOpenKey(""); await onChanged(); };
  const row = (p: Missing) => <Row key={p.key} who={p} tree={tree} open={openKey === p.key} onOpen={(o) => setOpenKey(o ? p.key : "")} onDone={done} />;
  if (!data.people.length) return null;
  return (
    <section className="nt" aria-labelledby="nt-h" id="not-in-tree">
      <div className="nt-head">
        <div>
          <h2 id="nt-h"><UserRoundSearch size={18} aria-hidden />Named in photos, not in the tree yet <span className="count-badge">{data.people.length}</span></h2>
          <p className="sub">Named on the People page, linked to no one of the family tree. Link each to who they are in the tree, or add them. Nothing changes before you check it.</p>
        </div>
        <label className="tree-search-box nt-filter"><Search size={15} aria-hidden /><input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by name" aria-label="Filter by name" /></label>
      </div>
      {note && <p className="done-note" role="status">{note}</p>}
      {!data.ready && <p className="note">photoindex has no account in the family tree yet: nothing can be linked.</p>}
      {maybe.filter(fits).length > 0 && (
        <>
          <h3 className="nt-group">Maybe in the tree already <span className="sub">({maybe.filter(fits).length})</span></h3>
          <ul className="nt-list">{maybe.filter(fits).map(row)}</ul>
        </>
      )}
      {shownOnly.length > 0 && (
        <>
          <h3 className="nt-group">Only here <span className="sub">({shownOnly.length}): no one of that name in the tree</span></h3>
          <ul className="nt-list">{cut.map(row)}</ul>
          {cut.length < shownOnly.length && <button type="button" className="btn small" onClick={() => setAll(true)}>Show all {shownOnly.length}</button>}
        </>
      )}
      {words.length > 0 && !data.people.some(fits) && <p className="note">No one named so here.</p>}
    </section>
  );
}
