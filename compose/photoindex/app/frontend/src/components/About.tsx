import { Handshake, Mars, Sparkles, Star, UserRound, Users, Venus, X } from "lucide-react";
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

/** Who someone is besides a name, in one card where every change is kept at once (History and the toast undo
 * it): the kind and woman or man are a tap; a friend of, met through are picked in one search box; when met
 * and the note are kept when the field is left. Where they are known from and their links are rows of the
 * same card (children). Kinds and ties come from the server, so a new one needs no change here. */
export function AboutPanel({ id, name, kind, note, met, sex, onGuessed, ties, tied, changed, linked, tree, everyone, busy, act, children }: {
  id: string; name: string; kind: string; note: string; met: string; sex: SexKnown | null; onGuessed: () => void; ties: Tie[]; tied: Tied[]; changed: string; linked: boolean;
  tree: TreeData | null; everyone: Here[]; busy: boolean; act: (work: () => Promise<Done | null>) => void; children?: React.ReactNode;
}) {
  const kinds = useData<Kinds>("/people-kinds", 3_600_000).data;
  const often = useOften(everyone);
  const [n, setN] = useState(note);
  const [m, setM] = useState(met);
  const [guessing, setGuessing] = useState(false);
  const [guessError, setGuessError] = useState("");
  useEffect(() => { setN(note); setM(met); }, [note, met, id]);
  const notTree = (x: string) => !!kinds?.not_tree.includes(x);
  const keep = (body: Record<string, unknown>) => act(() => request<Done>(`/people/${id}/about`, { method: "PUT", body: JSON.stringify({ ...body, expect: changed }) }));
  const wire = (list: Tie[]) => list.map((x) => ({ rel: x.rel, to: x.to }));
  const addTie = (rel: string, to: string) => { if (!ties.some((x) => x.to === to && x.rel === rel)) keep({ ties: [...wire(ties), { rel, to }] }); };
  const dropTie = (rel: string, to: string) => keep({ ties: wire(ties.filter((y) => !(y.to === to && y.rel === rel))) });
  const first = !name ? "them" : name.includes("(name not known)") ? name.replace(" (name not known)", "") : name.split(" ")[0];
  const faceOf = (x: { to: string; key: string }) => {
    const here = everyone.find((p) => p.key === x.key || p.key === x.to || (!!p.gramps_id && p.gramps_id === x.to));
    return here?.faces[0] ?? tree?.people.find((p) => p.id === x.to)?.face ?? null;
  };
  const friends = tied.filter((x) => x.rel === "friend_of");
  const shownTies = (kinds?.ties ?? []).filter((r) => r.id !== "friend_of" || kind === "friend").filter((r) => kind === "friend" || kind === "figure" || ties.some((x) => x.rel === r.id));
  const guess = async () => { setGuessing(true); setGuessError(""); try { await post(`/people/${id}/sex-guess`, {}); onGuessed(); } catch (e) { setGuessError(e instanceof Error ? e.message : String(e)); } finally { setGuessing(false); } };
  return (
    <section className="about pd" aria-labelledby="about-h">
      <h2 id="about-h" className="pd-title"><UserRound size={16} aria-hidden /> About {first}<span className="sub"> · each change is kept at once</span></h2>
      <div className="pd-row">
        <span className="pd-label">Who</span>
        <span className="seg seg-icons seg-wrap" role="radiogroup" aria-label="Who they are">
          {(kinds?.kinds ?? []).filter((x) => x.id).map((x) => {
            const Icon = KIND_ICON[x.id] ?? UserRound;
            const off = linked && notTree(x.id);
            return <button key={x.id} type="button" role="radio" aria-checked={kind === x.id} className={kind === x.id ? "on" : ""}
              disabled={busy || off} title={off ? "Linked to the family tree: unlink first" : undefined}
              onClick={() => { if (kind !== x.id) keep({ kind: x.id }); }}><Icon size={15} aria-hidden />{x.label}</button>;
          })}
        </span>
      </div>
      {sex && <SexRow sex={sex} linked={linked} busy={busy || guessing} error={guessError} onGuess={guess}
        onChange={(v) => keep({ sex: v })} />}
      {shownTies.map((r) => (
        <div key={r.id} className="pd-row">
          <span className="pd-label">{r.label}</span>
          <span className="pd-value">
            {ties.filter((x) => x.rel === r.id).map((x) => (
              <span key={x.to} className="tree-chip">
                <Avatar face={faceOf(x)} name={x.name} sex="U" size={24} />
                {x.key ? <a href={`#/people/${x.key}`}>{x.name}</a> : x.name}
                <button type="button" className="icon-btn" disabled={busy} title={`Not ${r.label.toLowerCase()} ${x.name}`} aria-label={`Not ${r.label.toLowerCase()} ${x.name}`} onClick={() => dropTie(r.id, x.to)}><X size={14} /></button>
              </span>
            ))}
            <PeoplePick everyone={everyone} often={often} tree={tree} self={id} add="Add" picked={ties.filter((x) => x.rel === r.id).map((x) => ({ to: x.to, key: x.key, name: x.name, face: null }))}
              onPick={(x) => addTie(r.id, x.to)} placeholder={r.id === "friend_of" ? "Whose friend? Search a name" : "Who you met them through"} />
          </span>
        </div>
      ))}
      {(kind === "friend" || kind === "figure") && (
        <>
          <label className="pd-row"><span className="pd-label">{kind === "friend" ? "Met" : "Seen or met"}</span>
            <input value={m} onChange={(e) => setM(e.target.value)} onBlur={() => { if (m.trim() !== met) keep({ met: m }); }}
              onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
              maxLength={60} placeholder="When: 2015, summer 2019, at university" disabled={busy} /></label>
          <label className="pd-row top"><span className="pd-label">Note</span>
            <textarea value={n} onChange={(e) => setN(e.target.value)} onBlur={() => { if (n !== note) keep({ note: n }); }} maxLength={4000} rows={2} disabled={busy}
              placeholder={kind === "friend" ? "How and where you met, who introduced you…" : "Who they are, where you saw or met them…"} /></label>
        </>
      )}
      {kind === "family" && note && <p className="note">Note: {note}</p>}
      {kind === "" && <p className="note">Family is who belongs in the family tree; a friend or a known figure is named in the photos, never put in the tree.</p>}
      {kind === "family" && !linked && <p className="note">Of the family: link {first} to the family tree above, or add them to it.</p>}
      {children}
      {friends.length > 0 && (
        <div className="pd-row">
          <span className="pd-label">Their friends</span>
          <span className="pd-value">{friends.map((x) => <a key={x.key} className="tree-chip" href={`#/people/${x.key}`}><Avatar face={everyone.find((p) => p.key === x.key)?.faces[0] ?? null} name={x.name} sex="U" size={24} />{x.name}</a>)}</span>
        </div>
      )}
    </section>
  );
}

const KIND_ICON: Record<string, typeof UserRound> = { family: Users, friend: Handshake, figure: Star };

/** Woman or man. From the tree: shown, changed there. Else a tap keeps it; until then the faces' guess counts
 * (marked "guessed", with how many faces said so), or "not sure" with the way to choose. */
function SexRow({ sex, linked, onChange, onGuess, busy, error }: {
  sex: SexKnown; linked: boolean; onChange: (v: string) => void; onGuess: () => void; busy: boolean; error: string;
}) {
  const g = sex.guess;
  const why = g && g.faces ? (g.sex ? `${Math.round(100 * (g.sex === "F" ? g.share : 1 - g.share))} % of ${g.faces} faces look like a ${g.sex === "F" ? "woman" : "man"}`
    : g.faces < 3 ? `only ${g.faces} ${g.faces === 1 ? "face" : "faces"} to look at` : `${g.faces} faces, no clear answer (a child looks alike either way)`) : "";
  if (sex.from === "tree" || linked) {
    return <div className="pd-row"><span className="pd-label">Woman or man</span><span>{sex.sex ? SEX_WORD[sex.sex] : "Not said"} <span className="sub">· from the family tree</span></span></div>;
  }
  const mine = sex.from === "hand" ? sex.sex : "";
  return (
    <div className="pd-row">
      <span className="pd-label">Woman or man</span>
      <span className="pd-value">
        <span className="seg seg-icons" role="radiogroup" aria-label="Woman or man">
          {(["F", "M"] as const).map((s) => {
            const Icon = s === "F" ? Venus : Mars;
            return <button key={s} type="button" role="radio" aria-checked={sex.sex === s} className={sex.sex === s ? "on" : ""} disabled={busy}
              onClick={() => { if (mine !== s) onChange(s); }}><Icon size={15} aria-hidden />{SEX_WORD[s]}</button>;
          })}
        </span>
        {sex.from === "guess" && <span className="pd-guess" title="Guessed from their faces: tap Woman or Man to say it yourself"><Sparkles size={14} aria-hidden />Guessed: {why}</span>}
        {sex.from === "" && g && <span className="sub">Not sure ({why}): tap one.</span>}
        {sex.from === "" && !g && <button type="button" className="btn small ghost" onClick={onGuess} disabled={busy}><Sparkles size={14} aria-hidden />{busy ? "Looking at the faces…" : "Guess from the faces"}</button>}
        {error && <span className="error" role="alert">{error}</span>}
      </span>
    </div>
  );
}
