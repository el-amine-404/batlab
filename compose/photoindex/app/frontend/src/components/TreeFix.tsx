import { GitMerge, Trash2, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { Modal } from "@/components/TreeCanvas";
import { Avatar, NameMark, TreeSearch, type TreeData, type TreePerson } from "@/components/TreeBits";
import { ApiError, post } from "@/lib/api";

// Someone twice in the tree (merge, POST /tree-merge) or who should not be there (delete, POST /tree-delete):
// photoindex/treefix.py. The plan first, in plain words; done only on a second click.

type Plan = { steps: string[]; warnings: string[]; done: boolean; changed?: boolean };
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

function usePlan(path: string, body: Record<string, unknown> | null) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const key = JSON.stringify(body);
  const send = async (confirm: boolean): Promise<boolean> => {
    if (!body) return false;
    setBusy(true);
    setProblem(null);
    try {
      const answer = await post<Plan>(path, { ...body, confirm, seen: confirm ? plan?.steps : undefined });
      setPlan(answer);
      return answer.done;
    } catch (e) { setProblem(said(e)); setPlan(null); return false; } finally { setBusy(false); }
  };
  useEffect(() => { setPlan(null); if (body) send(false); }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return { plan, busy, problem, send };
}

function PlanBox({ plan, problem, title }: { plan: Plan | null; problem: string | null; title: string }) {
  if (problem) return <p className="tf-error" role="alert"><TriangleAlert size={15} aria-hidden />{problem}</p>;
  if (!plan) return <p className="note">Checking…</p>;
  return (
    <div className="tf-plan" aria-live="polite">
      {plan.changed && <p className="tf-warn"><TriangleAlert size={15} aria-hidden />The family tree changed since you looked: this is what it would do now. Check it again.</p>}
      <b>{title}</b>
      <ul>{plan.steps.map((s) => <li key={s}>{s}</li>)}</ul>
      {plan.warnings.map((w) => <p key={w} className="tf-warn"><TriangleAlert size={15} aria-hidden />{w}</p>)}
    </div>
  );
}

/** How much a person of the tree carries: the one with more is the one kept (its Gramps id stays). */
const weight = (p: TreePerson) => p.parents.length + p.spouses.length + p.children.length + (p.birth_year ? 1 : 0) + (p.key ? 2 : 0);

function Who({ p, label }: { p: TreePerson; label: string }) {
  return (
    <div className="fx-who">
      <span className="sub">{label}</span>
      <span className="fx-line"><Avatar face={p.face} name={p.name} sex={p.sex} size={36} /><span><b>{p.name}</b> <NameMark state={p.state} />
        <span className="sub">{p.id}{p.hint ? ` · ${p.hint}` : ""}{p.key ? " · has photos here" : ""}</span></span></span>
    </div>
  );
}

export function MergeDialog({ tree, person, onClose, onDone }: { tree: TreeData; person: string; onClose: () => void; onDone: (kept: string) => void }) {
  const me = tree.people.find((p) => p.id === person)!;
  const [other, setOther] = useState<TreePerson | null>(null);
  const [name, setName] = useState<string>("");
  // The likely other one: same parents, or a name that starts the same.
  const likely = useMemo(() => tree.people.filter((p) => p.id !== me.id && !(me.sex !== "U" && p.sex !== "U" && p.sex !== me.sex) && (
    p.parents.some((x) => me.parents.includes(x)) || p.given.slice(0, 2).toLowerCase() === me.given.slice(0, 2).toLowerCase())).slice(0, 6), [tree.people, me]);
  const [keep, drop] = other ? (weight(other) > weight(me) ? [other, me] : [me, other]) : [me, me];
  useEffect(() => { if (other) setName([me, other].sort((a, b) => b.name.length - a.name.length)[0].id); }, [other]); // eslint-disable-line react-hooks/exhaustive-deps
  const body = other && name ? { keep: keep.id, drop: drop.id, name: name === drop.id ? "drop" : "keep" } : null;
  const { plan, busy, problem, send } = usePlan("/tree-merge", body);
  return (
    <Modal title={`${me.name}: the same person as someone else`} onClose={onClose} wide>
      <div className="fx">
        <p className="note">When one person was put in the tree twice. Gramps makes them one: names, dates, places, notes, parents, partners and children of both are kept, and their photos here are put together.</p>
        <Who p={me} label="This one" />
        {!other ? (
          <>
            {likely.length > 0 && <div className="fx-likely"><span className="sub">Maybe:</span>
              {likely.map((p) => <button key={p.id} type="button" className="tree-chip" onClick={() => setOther(p)}><Avatar face={p.face} name={p.name} sex={p.sex} size={24} />{p.name} <span className="sub">{p.id}{p.hint ? ` · ${p.hint}` : ""}</span></button>)}</div>}
            <TreeSearch people={tree.people} exclude={[me.id]} autoFocus placeholder="The same person as… (search the tree)" onPick={(p) => setOther(tree.people.find((x) => x.id === p.id) ?? null)} />
          </>
        ) : (
          <>
            <Who p={other} label="and this one" />
            <button type="button" className="btn small ghost" onClick={() => setOther(null)}>Someone else</button>
            <fieldset className="fx-name">
              <legend>The name to keep</legend>
              {[me, other].map((p) => (
                <label key={p.id}><input type="radio" name="fx-name" checked={name === p.id} onChange={() => setName(p.id)} />{p.name}</label>
              ))}
              <span className="tf-hint">The other is kept in Gramps as another name.</span>
            </fieldset>
            <PlanBox plan={plan} problem={problem} title="This is what will change" />
          </>
        )}
        <div className="tree-add-end">
          <button type="button" className="btn primary" disabled={!plan || busy || plan.done}
            onClick={async () => { if (await send(true)) onDone(keep.id); }}><GitMerge size={16} aria-hidden />{busy && plan ? "Merging…" : "Make them one"}</button>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
        </div>
      </div>
    </Modal>
  );
}

export function DeleteDialog({ tree, person, onClose, onDone }: { tree: TreeData; person: string; onClose: () => void; onDone: () => void }) {
  const me = tree.people.find((p) => p.id === person)!;
  const { plan, busy, problem, send } = usePlan("/tree-delete", { person });
  return (
    <Modal title={`Delete ${me.name} from the family tree`} onClose={onClose}>
      <div className="fx">
        <Who p={me} label="Delete" />
        <PlanBox plan={plan} problem={problem} title="This is what will change" />
        <div className="tree-add-end">
          <button type="button" className="btn danger" disabled={!plan || busy || plan.done}
            onClick={async () => { if (await send(true)) onDone(); }}><Trash2 size={16} aria-hidden />{busy && plan ? "Deleting…" : `Delete ${me.name}`}</button>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
        </div>
      </div>
    </Modal>
  );
}
