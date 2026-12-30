import "@/styles/treeform.css";
import "@/styles/treelink.css";
import { ArrowLeftRight, Check, TriangleAlert, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Avatar, TreeSearch, years, type TreeData, type TreePerson } from "@/components/TreeBits";
import { ICON, KINDS, TYPES, words, type Relation } from "@/components/TreeForm";
import { ApiError, post } from "@/lib/api";

// The dialogs to link two people of the family tree: here, not in TreeCanvas, so the photo viewer can use them
// without the canvas' code (React Flow).
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** A dialog over the page: Escape or the cross closes it. */
export function Modal({ title, onClose, wide, children }: { title: string; onClose: () => void; wide?: boolean; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const d = ref.current; if (d && !d.open) d.showModal(); }, []);
  return (
    <dialog ref={ref} className={`fc-modal${wide ? " wide" : ""}`} onClose={onClose} aria-labelledby="fc-modal-title">
      <header><h2 id="fc-modal-title">{title}</h2><button className="icon-btn" aria-label="Close" onClick={() => ref.current?.close()}><X size={18} /></button></header>
      {children}
    </dialog>
  );
}

function Who({ p }: { p: TreePerson }) {
  // Two with the same name are told apart by their years and Gramps id.
  return <span className="fc-who"><Avatar face={p.face} name={p.name} sex={p.sex} size={30} /><span><b>{p.name}</b><small>{[years(p), p.id].filter(Boolean).join(" · ")}</small></span></span>;
}

export type Plan = { steps: string[]; warnings: string[]; done: boolean; changed?: boolean; question: { text: string; options: { value: string; label: string }[]; link: number } | null };

/** Two people of the tree: what one is to the other, checked against the tree, then saved. */
export function LinkDialog({ tree, from, to, guess, onClose, onSaved }: { tree: TreeData; from: TreePerson; to?: TreePerson; guess?: Relation; onClose: () => void; onSaved: (text: string) => void }) {
  const byId = useMemo(() => new Map(tree.people.map((p) => [p.id, p])), [tree.people]);
  const [pair, setPair] = useState<[string, string]>([from.id, to?.id ?? ""]);
  const [relation, setRelation] = useState<Relation>(guess ?? "spouse");
  const [also, setAlso] = useState<string[]>([]);
  const [kind, setKind] = useState("Birth");
  const [type, setType] = useState("Married");
  const [plan, setPlan] = useState<Plan | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const a = byId.get(pair[0])!, b = byId.get(pair[1]);
  const w = words(a.sex);
  const reset = () => { setPlan(null); setProblem(null); setAnswers({}); };
  // For a child: the other parent, offered among the partners of the first one.
  const partners = b ? b.spouses.map((id) => byId.get(id)).filter((p): p is TreePerson => !!p && p.id !== a.id) : [];
  const send = async (confirm: boolean, more = answers) => {
    if (!b) return;
    setBusy(true);
    setProblem(null);
    try {
      const answer = await post<Plan>("/tree-link", {
        from: a.id, relation, to: relation === "child" ? [b.id, ...also] : b.id, kind, type, answers: more, confirm, seen: plan?.steps,
      });
      if (answer.done) { onSaved(answer.steps.join(" ")); return; }
      setPlan(answer);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const sentence = b ? `${a.name} is the ${w[relation].replace(/ of$/, "").toLowerCase()} of ${[b, ...also.map((id) => byId.get(id)!)].map((p) => p.name).join(" and ")}.` : "";
  return (
    <Modal title="Link two people" onClose={onClose}>
      <form className="fc-link" onSubmit={(e) => { e.preventDefault(); if (!plan) send(false); else if (!plan.question) send(true); }}>
        <div className="fc-pair">
          <Who p={a} />
          {b ? <Who p={b} /> : <TreeSearch people={tree.people} exclude={[a.id]} onPick={(p) => { setPair([a.id, p.id]); reset(); }} placeholder="Who? Search the family tree" autoFocus />}
          {b && <button type="button" className="btn small ghost" onClick={() => { setPair([pair[1], pair[0]]); setAlso([]); reset(); }} aria-label="Switch the two"><ArrowLeftRight size={14} aria-hidden />Switch</button>}
        </div>
        <fieldset className="tf-segments" disabled={!b}>
          <legend>{a.name} is the…</legend>
          {(["child", "parent", "spouse", "sibling"] as Relation[]).map((r) => {
            const Icon = ICON[r];
            return (
              <label key={r} className={`tf-segment${relation === r ? " on" : ""}`}>
                <input type="radio" name="fc-relation" checked={relation === r} onChange={() => { setRelation(r); setAlso([]); reset(); }} />
                <Icon size={15} aria-hidden />{w[r].replace(/ of$/, "")}
              </label>
            );
          })}
          <span className="sub">…of {b?.name ?? "someone"}</span>
        </fieldset>
        {b && relation === "child" && (
          <div className="fc-more">
            {partners.length > 0 && (
              <div className="fc-also"><span className="sub">And of:</span>
                {partners.map((p) => (
                  <label key={p.id} className={`tf-segment${also.includes(p.id) ? " on" : ""}`}>
                    <input type="checkbox" checked={also.includes(p.id)} onChange={() => { setAlso(also.includes(p.id) ? [] : [p.id]); reset(); }} />{p.name}
                  </label>
                ))}
              </div>
            )}
            <label className="tf-inline">How<select value={kind} onChange={(e) => { setKind(e.target.value); reset(); }}>{KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
          </div>
        )}
        {b && relation === "spouse" && (
          <div className="fc-more"><label className="tf-inline">The couple<select value={type} onChange={(e) => { setType(e.target.value); reset(); }}>{TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label></div>
        )}
        {b && <p className="fc-sentence">{sentence}</p>}
        {problem && <p className="tf-error" role="alert"><TriangleAlert size={15} aria-hidden />{problem}</p>}
        {plan && (
          <div className="tf-plan" aria-live="polite">
            {plan.changed && <p className="tf-warn"><TriangleAlert size={15} aria-hidden />The family tree changed since you checked: this is the plan now. Check it again.</p>}
            <b>{plan.question ? "One question first" : "This is what will be saved"}</b>
            <ul>{plan.steps.map((s) => <li key={s}>{s}</li>)}</ul>
            {plan.warnings.map((s) => <p key={s} className="tf-warn"><TriangleAlert size={15} aria-hidden />{s}</p>)}
            {plan.question && (
              <fieldset className="tf-question"><legend>{plan.question.text}</legend>
                {plan.question.options.map((o) => (
                  <label key={o.value}><input type="radio" name="fc-answer" onChange={() => { const more = { ...answers, [String(plan.question!.link)]: o.value }; setAnswers(more); send(false, more); }} />{o.label}</label>
                ))}
              </fieldset>
            )}
            {!plan.question && <p className="note">Saved in Gramps under the user photoindex: see it, or undo it, in the family tree's Revisions.</p>}
          </div>
        )}
        <div className="fc-actions">
          {!plan
            ? <button className="btn primary" disabled={busy || !b}><Check size={16} aria-hidden />{busy ? "Checking…" : "Check"}</button>
            : !plan.question && <button className="btn primary" disabled={busy || plan.steps.every((s) => s.includes(" already "))}><Check size={16} aria-hidden />{busy ? "Saving…" : "Save in the family tree"}</button>}
          {plan && <button type="button" className="btn" onClick={reset}>Change it</button>}
          <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
        </div>
      </form>
    </Modal>
  );
}

