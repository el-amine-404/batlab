import { Check, Sparkles, UserRound, X } from "lucide-react";
import { useEffect, useState } from "react";

import { Avatar, type TreeData } from "@/components/TreeBits";
import { PeoplePick, useOften } from "@/components/WhoIsThis";
import { post, request } from "@/lib/api";
import { useData } from "@/lib/hooks";
import type { Done } from "@/components/History";

export type Tie = { rel: string; to: string; key: string; name: string };
export type Tied = { rel: string; key: string; name: string; kind: string };
export type Label = { id: string; label: string };
export type Kinds = { kinds: Label[]; not_tree: string[]; ties: Label[]; circle_kinds: (Label & { roles: string[] })[]; roles: Label[]; sites: Label[] };
/** Woman or man: the family tree's, said here, or guessed from the faces (sexguess.py); the guess and why. */
export type SexKnown = { sex: "" | "F" | "M"; from: "" | "tree" | "hand" | "guess"; guess: { sex: "" | "F" | "M"; share: number; faces: number } | null };
const SEX_WORD = { F: "Woman", M: "Man" } as const;
type Here = { key: string; name: string; gramps_id: string; kind?: string; faces: number[]; named: number; suggested: number; friend_of?: string[] };

/** Who someone is besides a name: family (the family tree is theirs), a friend (of whom, how and when met),
 * or a known figure (met, or seen in person). Kinds and ties come from the server, so a new one (a colleague,
 * a neighbour) needs no change here. */
export function AboutPanel({ id, name, kind, note, met, sex, onGuessed, ties, tied, changed, linked, tree, everyone, busy, act }: {
  id: string; name: string; kind: string; note: string; met: string; sex: SexKnown | null; onGuessed: () => void; ties: Tie[]; tied: Tied[]; changed: string; linked: boolean;
  tree: TreeData | null; everyone: Here[]; busy: boolean; act: (work: () => Promise<Done | null>) => void;
}) {
  const kinds = useData<Kinds>("/people-kinds", 3_600_000).data;
  const often = useOften(everyone);
  const [k, setK] = useState(kind);
  const [n, setN] = useState(note);
  const [m, setM] = useState(met);
  const [t, setT] = useState<Tie[]>(ties);
  const handSex = sex?.from === "hand" ? sex.sex : "";
  const [x, setX] = useState<string>(handSex);
  const [guessing, setGuessing] = useState(false);
  const [guessError, setGuessError] = useState("");
  // Back to what is kept only when that changed (another section saving reloads the page with the same
  // values: what is being typed here stays).
  const kept = JSON.stringify([kind, note, met, handSex, ties.map((x) => x.rel + x.to)]);
  useEffect(() => { setK(kind); setN(note); setM(met); setT(ties); setX(handSex); }, [kept, id]); // eslint-disable-line react-hooks/exhaustive-deps
  const notTree = (x: string) => !!kinds?.not_tree.includes(x);
  const dirty = k !== kind || n !== note || m !== met || x !== handSex || t.map((x) => x.rel + x.to).join() !== ties.map((x) => x.rel + x.to).join();
  const save = () => act(() => request<Done>(`/people/${id}/about`, { method: "PUT", body: JSON.stringify({
    kind: k, note: n, met: m, ...(linked ? {} : { sex: x }), ties: t.filter((x) => k === "friend" || x.rel !== "friend_of").map((x) => ({ rel: x.rel, to: x.to })), expect: changed }) }));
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
      {sex && <SexRow sex={sex} linked={linked} value={x} onChange={setX} busy={busy || guessing} error={guessError}
        onGuess={async () => { setGuessing(true); setGuessError(""); try { await post(`/people/${id}/sex-guess`, {}); onGuessed(); } catch (e) { setGuessError(e instanceof Error ? e.message : String(e)); } finally { setGuessing(false); } }} />}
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
          <PeoplePick everyone={everyone} often={often} tree={tree} self={id} picked={t.filter((x) => x.rel === r.id).map((x) => ({ to: x.to, key: x.key, name: x.name, face: null }))}
            onPick={(x) => add(r.id, x.to, x.name, x.key)}
            placeholder={r.id === "friend_of" ? "Or search: the family tree, or anyone named here" : "Or search who you met them through"} />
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
          <button className="btn small ghost" onClick={() => { setK(kind); setN(note); setM(met); setT(ties); setX(handSex); }} disabled={busy}>Cancel</button>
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

/** Woman or man. From the tree: shown, changed there. Else chosen here; until then the faces' guess counts
 * (marked "guessed", with how many faces said so), or "not sure" with the way to ask again. */
function SexRow({ sex, linked, value, onChange, onGuess, busy, error }: {
  sex: SexKnown; linked: boolean; value: string; onChange: (v: string) => void; onGuess: () => void; busy: boolean; error: string;
}) {
  const g = sex.guess;
  const why = g && g.faces ? (g.sex ? `${Math.round(100 * (g.sex === "F" ? g.share : 1 - g.share))} % of ${g.faces} faces look like a ${g.sex === "F" ? "woman" : "man"}`
    : g.faces < 3 ? `only ${g.faces} ${g.faces === 1 ? "face" : "faces"} to look at` : `${g.faces} faces, no clear answer (a child looks alike either way)`) : "";
  if (sex.from === "tree" || linked) {
    return <div className="about-row"><span className="sub">Sex</span><span>{sex.sex ? SEX_WORD[sex.sex] : "Not said"} <span className="sub">· from the family tree</span></span></div>;
  }
  const shown = value || (sex.from === "guess" ? sex.sex : "");
  return (
    <div className="about-row">
      <span className="sub">Sex</span>
      <span className="sex-row">
        <span className="seg" role="radiogroup" aria-label="Sex">
          {(["F", "M"] as const).map((s) => (
            <button key={s} type="button" role="radio" aria-checked={shown === s} className={shown === s ? "on" : ""} disabled={busy}
              onClick={() => onChange(value === s ? "" : s)}>{SEX_WORD[s]}</button>
          ))}
        </span>
        {!value && sex.from === "guess" && <span className="tag" title={why}><Sparkles size={13} aria-hidden />Guessed: {why}</span>}
        {!value && sex.from !== "guess" && g && <span className="sub">Not sure: {why}. Choose one.</span>}
        {!value && !g && <button type="button" className="btn small" onClick={onGuess} disabled={busy}><Sparkles size={14} aria-hidden />{busy ? "Looking at the faces…" : "Guess from the faces"}</button>}
        {value && <span className="sub">Said by you</span>}
        {error && <span className="error" role="alert">{error}</span>}
      </span>
    </div>
  );
}
