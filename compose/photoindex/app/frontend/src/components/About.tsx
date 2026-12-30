import { Check, UserRound, X } from "lucide-react";
import { useEffect, useState } from "react";

import { Avatar, TreeSearch, type TreeData } from "@/components/TreeBits";
import { request } from "@/lib/api";
import { useData } from "@/lib/hooks";
import type { Done } from "@/components/History";

export type Tie = { rel: string; to: string; key: string; name: string };
export type Tied = { rel: string; key: string; name: string; kind: string };
export type Label = { id: string; label: string };
export type Kinds = { kinds: Label[]; not_tree: string[]; ties: Label[]; circle_kinds: (Label & { roles: string[] })[]; roles: Label[]; sites: Label[] };
type Here = { key: string; name: string; gramps_id: string; kind?: string; faces: number[]; named: number; suggested: number };

/** Who someone is besides a name: family (the family tree is theirs), a friend (of whom, how and when met),
 * or a known figure (met, or seen in person). Kinds and ties come from the server, so a new one (a colleague,
 * a neighbour) needs no change here. */
export function AboutPanel({ id, name, kind, note, met, ties, tied, changed, linked, tree, everyone, busy, act }: {
  id: string; name: string; kind: string; note: string; met: string; ties: Tie[]; tied: Tied[]; changed: string; linked: boolean;
  tree: TreeData | null; everyone: Here[]; busy: boolean; act: (work: () => Promise<Done | null>) => void;
}) {
  const kinds = useData<Kinds>("/people-kinds", 3_600_000).data;
  const [k, setK] = useState(kind);
  const [n, setN] = useState(note);
  const [m, setM] = useState(met);
  const [t, setT] = useState<Tie[]>(ties);
  // Back to what is kept only when that changed (another section saving reloads the page with the same
  // values: what is being typed here stays).
  const kept = JSON.stringify([kind, note, met, ties.map((x) => x.rel + x.to)]);
  useEffect(() => { setK(kind); setN(note); setM(met); setT(ties); }, [kept, id]); // eslint-disable-line react-hooks/exhaustive-deps
  const notTree = (x: string) => !!kinds?.not_tree.includes(x);
  const dirty = k !== kind || n !== note || m !== met || t.map((x) => x.rel + x.to).join() !== ties.map((x) => x.rel + x.to).join();
  const save = () => act(() => request<Done>(`/people/${id}/about`, { method: "PUT", body: JSON.stringify({
    kind: k, note: n, met: m, ties: t.filter((x) => k === "friend" || x.rel !== "friend_of").map((x) => ({ rel: x.rel, to: x.to })), expect: changed }) }));
  const add = (rel: string, to: string, label: string, key = "") => {
    if (!t.some((x) => x.to === to && x.rel === rel)) setT([...t, { rel, to, key, name: label }]);
  };
  const first = name ? name.split(" ")[0] : "them";
  // Their face: the person here (named in the photos), or the one linked to them in the tree.
  const faceOf = (x: { to: string; key: string }) => {
    const here = everyone.find((p) => p.key === x.key || p.key === x.to || (!!p.gramps_id && p.gramps_id === x.to));
    return here?.faces[0] ?? tree?.people.find((p) => p.id === x.to)?.face ?? null;
  };
  const friends = tied.filter((x) => x.rel === "friend_of");
  const label = (x: string) => kinds?.kinds.find((y) => y.id === x)?.label ?? x;
  return (
    <section className="about" aria-labelledby="about-h">
      <div className="about-head">
        <b id="about-h"><UserRound size={16} aria-hidden /> Who {name ? first : "they"} {name ? "is" : "are"}</b>
        <span className="seg seg-wide" role="radiogroup" aria-label="Kind">
          {(kinds?.kinds ?? []).map((x) => (
            <button key={x.id} type="button" role="radio" aria-checked={k === x.id} className={k === x.id ? "on" : ""}
              disabled={busy || (linked && notTree(x.id))} title={linked && notTree(x.id) ? "Linked to the family tree: unlink first" : undefined}
              onClick={() => setK(x.id)}>{x.label}</button>
          ))}
        </span>
        <label className="ppl-select seg-select"><span className="sr-only">Kind</span>
          <select value={k} onChange={(e) => setK(e.target.value)} disabled={busy} aria-label="Kind">
            {(kinds?.kinds ?? []).map((x) => <option key={x.id} value={x.id} disabled={linked && notTree(x.id)}>{x.label || "Not said"}</option>)}
          </select></label>
      </div>
      {k === "" && <p className="note">Not said yet. Family is who belongs in the family tree; friends and known figures are named in the photos but never put in the tree.</p>}
      {k === "family" && !linked && <p className="note">Of the family: link {first} to the family tree below, or add them to it.</p>}
      {(kinds?.ties ?? []).filter((r) => r.id !== "friend_of" || k === "friend").filter((r) => k === "friend" || k === "figure" || t.some((x) => x.rel === r.id)).map((r) => (
        <div key={r.id} className="about-row">
          <span className="sub">{r.label}</span>
          <span className="about-ties">
            {t.filter((x) => x.rel === r.id).map((x) => (
              <span key={x.to} className="tree-chip">
                <Avatar face={faceOf(x)} name={x.name} sex="U" size={24} />
                {x.key ? <a href={`#/people/${x.key}`}>{x.name}</a> : x.name}
                <button type="button" className="icon-btn" title={`Not ${r.label.toLowerCase()} ${x.name}`} aria-label={`Not ${r.label.toLowerCase()} ${x.name}`} onClick={() => setT(t.filter((y) => !(y.to === x.to && y.rel === r.id)))}><X size={14} /></button>
              </span>
            ))}
            {!t.some((x) => x.rel === r.id) && <span className="sub">no one yet</span>}
          </span>
          {tree && <TreeSearch people={tree.people} exclude={t.filter((x) => x.rel === r.id).map((x) => x.to)}
            placeholder={r.id === "friend_of" ? "Add: whose friend (the family tree, or named here)" : "Add: who you met them through"}
            onPick={(p) => add(r.id, p.id, p.name)}
            more={everyone.filter((p) => p.key !== id && p.name && !p.gramps_id && !t.some((x) => x.to === p.key && x.rel === r.id))
              .map((p) => ({ key: p.key, name: p.name, face: p.faces[0] ?? null, faces: p.named + p.suggested }))}
            onMore={(key) => add(r.id, key, everyone.find((p) => p.key === key)?.name ?? "", key)}
            moreHint={"named here"} moreHead="Named in the photos:" />}
        </div>
      ))}
      {(k === "friend" || k === "figure") && (
        <>
          <label className="about-row"><span className="sub">{k === "friend" ? "Met" : "Seen or met"}</span>
            <input value={m} onChange={(e) => setM(e.target.value)} maxLength={60} placeholder="When: 2015, summer 2019, at university" /></label>
          <label className="about-row top"><span className="sub">Note</span>
            <textarea value={n} onChange={(e) => setN(e.target.value)} maxLength={4000} rows={3}
              placeholder={k === "friend" ? "How and where you met, who introduced you…" : "Who they are, where you saw or met them…"} /></label>
        </>
      )}
      {k === "family" && note && <p className="note">Note: {note}</p>}
      {dirty && (
        <div className="about-do">
          <button className="btn primary small" onClick={save} disabled={busy}><Check size={16} aria-hidden />Save</button>
          <button className="btn small ghost" onClick={() => { setK(kind); setN(note); setM(met); setT(ties); }} disabled={busy}>Cancel</button>
          {kind === "friend" && k !== "friend" && ties.length > 0 && <span className="note">No longer a friend: “friend of” is cleared.</span>}
        </div>
      )}
      {friends.length > 0 && (
        <div className="about-row">
          <span className="sub">Friends</span>
          <span className="about-ties">{friends.map((x) => <a key={x.key} className="tree-chip" href={`#/people/${x.key}`}><Avatar face={everyone.find((p) => p.key === x.key)?.faces[0] ?? null} name={x.name} sex="U" size={24} />{x.name}</a>)}</span>
        </div>
      )}
      {notTree(kind) && <p className="note">A {label(kind).toLowerCase()}: named in the photos, never put in the family tree, and not listed under “Not in the tree yet”.</p>}
    </section>
  );
}
