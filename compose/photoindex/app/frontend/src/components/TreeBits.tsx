import "@/styles/treebits.css";
import { RefreshCw, Search, UserRound } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { ApiError, post } from "@/lib/api";
import { useDismiss } from "@/lib/hooks";

/** The family tree as photoindex copies it from Gramps Web (photoindex/tree.py). */
export type NameState = "" | "unsure" | "temporary";
export type TreeCard = { id: string; name: string; sex: "M" | "F" | "U"; birth_year: number | null; hint: string; state: NameState };
export type TreeDetail = TreeCard & {
  given: string; surname: string; nick: string; birth: string; birth_place: string; death: string; death_place: string;
  died: boolean; notes: string[]; parents: TreeCard[]; raised: { kind: string; people: TreeCard[] }[]; raised_kids: TreeCard[]; siblings: TreeCard[]; spouses: TreeCard[]; children: TreeCard[]; key?: string; face?: number | null;
};
export type TreePerson = {
  id: string; name: string; given: string; surname: string; sex: "M" | "F" | "U"; birth_year: number | null; death_year: number | null;
  state: NameState; hint: string; parents: string[]; spouses: string[]; children: string[]; key?: string; face?: number | null;
};
export type TreeFamily = { id: string; father: string; mother: string; children: string[]; type: string; kinds: Record<string, string> };
export type TreeData = { synced: number | null; problem: string; ready: boolean; url: string; every?: number; places?: string[]; people: TreePerson[]; families?: TreeFamily[] };

/** Face pictures: v=2 since turned faces are cut upright (the browser kept the old ones a day). */
export const faceSrc = (id: number) => `/api/v1/faces/${id}.jpg?v=2`;

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** Two letters for someone without a photo: first and last word, digits and * left out (Fatima El Amrani: FA). */
export function initials(name: string) {
  const words = name.replace(/\*/g, "").split(/\s+/).filter((w) => w && !/\d/.test(w) && /\p{L}/u.test(w));
  if (!words.length) return "";
  const first = (w: string) => [...w].find((ch) => /\p{L}/u.test(ch))!.toUpperCase();
  return words.length === 1 ? first(words[0]) : first(words[0]) + first(words[words.length - 1]);
}

/** A face when the person has photos here; else their initials on a circle tinted for woman, man or not known. */
export function Avatar({ face, name, sex, size = 32 }: { face?: number | null; name: string; sex: "M" | "F" | "U"; size?: number }) {
  if (face) return <img className="avatar" src={faceSrc(face)} alt="" width={size} height={size} />;
  const letters = initials(name);
  return (
    <span className={`avatar avatar-none sex-${sex}`} style={{ width: size, height: size, fontSize: Math.round(size * 0.4) }} aria-hidden title="No photo here yet">
      {letters || <UserRound size={Math.round(size * 0.55)} />}
    </span>
  );
}

export const SEX_WORD = { M: "man", F: "woman", U: "man or woman not known" } as const;

/** A name with a * (spelling not sure) or a digit (3amti: a word for the relation, for now). */
export function NameMark({ state }: { state: NameState | undefined }) {
  if (!state) return null;
  return state === "unsure"
    ? <span className="name-mark" title="The * says the spelling isn't sure. Such names are not written into the photos.">spelling not sure</span>
    : <span className="name-mark" title="A word for who they are (Karim's wife (name not known), 3amti), until the real name is known. Such names are not written into the photos.">name not known</span>;
}

export const years = (p: { birth_year: number | null; death_year?: number | null }) =>
  p.birth_year || p.death_year ? `${p.birth_year ?? "?"}${p.death_year ? `–${p.death_year}` : ""}` : "";

/** Search the family tree's people: each with what tells them apart (born, parents). */
export function TreeSearch({ people, onPick, placeholder = "Search the family tree", exclude, autoFocus, more, onMore, moreHint = "not in the tree yet", moreHead = "Named in the photos, not in the tree yet:" }: {
  people: TreePerson[] | TreeCard[]; onPick: (p: TreeCard) => void; placeholder?: string; exclude?: string[]; autoFocus?: boolean;
  /** Also found: people named in the photos, not in the tree (the Family page). */
  more?: { key: string; name: string; face: number | null; state?: NameState; faces: number }[]; onMore?: (key: string) => void;
  /** What is said of the photos' people, and the head above them. */
  moreHint?: string; moreHead?: string;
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
  const extra = words.length && more ? more.filter((p) => words.every((w) => p.name.toLowerCase().includes(w))).slice(0, 12) : [];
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
                <Avatar face={"face" in p ? p.face : null} name={p.name} sex={p.sex} />
                <span><b>{p.name}</b> <NameMark state={p.state} />
                  <span className="sub">{p.hint || "nothing else known"} · {p.id}</span></span>
              </button>
            </li>
          ))}
          {shown.length === 0 && <li className="name-list-head">No one in the family tree is named so{extra.length ? "; named in the photos:" : "."}</li>}
          {extra.length > 0 && shown.length > 0 && <li className="name-list-head">{moreHead}</li>}
          {extra.map((p) => (
            <li key={p.key} role="option" aria-selected={false}>
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => { onMore?.(p.key); setOpen(false); setText(""); }}>
                <Avatar face={p.face} name={p.name} sex="U" />
                <span><b>{p.name}</b> <NameMark state={p.state} />
                  <span className="sub">{moreHint} · {p.faces} faces{moreHint === "not in the tree yet" ? " · add or link them" : ""}</span></span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Who({ list, onPick, people }: { list: TreeCard[]; onPick: (id: string) => void; people: TreePerson[] }) {
  return (
    <span className="tree-who">
      {list.map((p) => {
        const face = people.find((x) => x.id === p.id)?.face;
        return (
          <button key={p.id} type="button" className="tree-chip" onClick={() => onPick(p.id)} title={p.hint || p.id}>
            <Avatar face={face} name={p.name} sex={p.sex} size={24} />{p.name}
          </button>
        );
      })}
    </span>
  );
}

/** One person as the family tree has them: born, died, notes, and family. */
export function TreeProfile({ p, people, onPick, url }: { p: TreeDetail; people: TreePerson[]; onPick: (id: string) => void; url: string }) {
  const RAISED: Record<string, string> = { Foster: "Raised by", Adopted: "Adopted by", Stepchild: "Step-parent" };
  const rows: [string, TreeCard[]][] = [["Parents", p.parents], ...(p.raised ?? []).map((r): [string, TreeCard[]] => [RAISED[r.kind] ?? "Raised by", r.people]),
    ["Brothers and sisters", p.siblings], ["Husband or wife", p.spouses], ["Children", p.children], ["Raised", p.raised_kids ?? []]];
  return (
    <div className="tree-profile">
      <div className="tree-profile-head">
        <Avatar face={p.face} name={p.name} sex={p.sex} size={64} />
        <div>
          <b className="tree-profile-name">{p.name}</b> <NameMark state={p.state} />
          <div className="sub">{SEX_WORD[p.sex]} · <a href={`${url}/person/${p.id}`} target="_blank" rel="noreferrer noopener">{p.id} in Gramps Web</a></div>
        </div>
      </div>
      <dl className="tree-facts">
        {p.nick && <><dt>Also called</dt><dd>{p.nick}</dd></>}
        <dt>Born</dt><dd>{p.birth || "not known"}{p.birth_place ? `, ${p.birth_place}` : ""}</dd>
        {(p.died || p.death || p.death_place) && <><dt>Died</dt><dd>{p.death || "date not known"}{p.death_place ? `, ${p.death_place}` : ""}</dd></>}
        {rows.filter(([, list]) => list.length).map(([label, list]) => (
          <div key={label + list.map((x) => x.id).join()} className="tree-fact-row"><dt>{label}</dt><dd><Who list={list} onPick={onPick} people={people} /></dd></div>
        ))}
      </dl>
      {p.notes.length > 0 && <div className="tree-notes"><b>Notes</b>{p.notes.map((n) => <p key={n}>{n}</p>)}</div>}
    </div>
  );
}

const ago = (seconds: number) => seconds < 60 ? "just now" : seconds < 3600 ? `${Math.floor(seconds / 60)} min ago`
  : seconds < 86400 ? `${Math.floor(seconds / 3600)} h ago` : `${Math.floor(seconds / 86400)} days ago`;

/** When the tree was last copied from Gramps Web, and a button to copy it now. */
export function TreeFreshness({ tree, onSynced }: { tree: TreeData; onSynced: () => void }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { const t = setInterval(() => setNow(Date.now() / 1000), 30_000); return () => clearInterval(t); }, []);
  const copy = async () => {
    setBusy(true);
    setProblem(null);
    try { await post("/tree-sync", {}); onSynced(); setNow(Date.now() / 1000); } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  if (!tree.ready) return null;
  const at = tree.synced ? new Date(tree.synced * 1000) : null;
  const stale = tree.synced ? now - tree.synced > 3 * (tree.every ?? 300) : true;
  return (
    <span className={`tree-fresh${stale || tree.problem ? " stale" : ""}`} title={at ? `Copied ${at.toLocaleString()}` : "Not copied yet"}>
      {at ? <>Read from Gramps Web {ago(Math.max(0, now - tree.synced!))}</> : "Not read from Gramps Web yet"}
      {` · every ${Math.round((tree.every ?? 300) / 60)} min`}
      {tree.problem && <> · last try failed: {tree.problem}</>}
      {problem && <> · {problem}</>}
      <button type="button" className="btn small ghost" onClick={copy} disabled={busy}><RefreshCw size={13} aria-hidden />{busy ? "Refreshing…" : "Refresh now"}</button>
    </span>
  );
}
