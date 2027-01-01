import "@/styles/people.css";
import { LikelyVideos } from "@/components/VideoLikely";
import { ArrowDownUp, Handshake, Search, Star, Users, Check, CircleHelp, SpellCheck, Info, Combine, GitBranch, GitBranchPlus, History as HistoryIcon, ImageOff, Link2, Maximize2, PenLine, RefreshCw, Save, ScanFace, Undo2, Unlink, UserMinus, UserPlus, UserX, X } from "lucide-react";
import { Crumbs } from "@/components/Crumbs";
import { useEffect, useMemo, useRef, useState } from "react";

import { CopyPath, useCopyRoot } from "@/components/Actions";
import { SpellingCheck } from "@/components/Spelling";
import { FamilyNamesPanel, type FamilyNamesData } from "@/components/FamilyNames";
import { HistoryPanel, LastNote, joinPeople, useAsk, type Done, type Last } from "@/components/History";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { Pager } from "@/components/Pager";
import { Maybes } from "@/components/Maybes";
import { FILTER_TEXT, PhotoView } from "@/components/PhotoView";
import { AddToTree } from "@/components/TreeForm";
import { AboutPanel, type SexKnown, type Tie, type Tied } from "@/components/About";
import { WhoIsThis } from "@/components/WhoIsThis";
import { CirclesPanel, LinksPanel, type LinkRow, type Membership, type Together } from "@/components/Orgs";
import { NameMark, TreeFreshness, TreeProfile, TreeSearch, faceSrc, type NameState, type TreeCard, type TreeData, type TreeDetail } from "@/components/TreeBits";
import { fmt, useData, useDismiss, usePersisted, useTabState } from "@/lib/hooks";

type Card = { key: string; name: string; gramps_id: string; kind?: string; named: number; suggested: number; faces: number[]; paths: string[]; state?: NameState; tree?: TreeCard | null;
  created?: string; changed?: string; friend_of?: string[] };
type Overview = { people: Card[]; groups: Card[]; aside: Card[]; alone: number; faces: number; named: number; found: number; in_videos: number; too_small: number };
type Face = { id: number; file_id: number; path: string | null; named: boolean; filtered?: boolean };
type Detail = { key: string; name: string; gramps_id: string; changed: string; by: string; total: number; offset: number; named: number; faces: Face[]; aside: boolean; state?: NameState; tree: TreeDetail | null;
  kind: string; note: string; met: string; ties: Tie[]; tied: Tied[]; circles: Membership[]; together?: Together[]; links?: LinkRow[]; sex?: SexKnown | null };

/** What tells two people of one name apart: the family tree's born and parents, else the faces. */
const told = (c: Card) => c.tree?.hint || (c.gramps_id ? c.gramps_id : "");

const GROUP_SIZES = ["24", "48", "96", "192"] as const;
const FACE_SIZES = ["48", "96", "192", "480"] as const;

// Named in the photos, never put in the family tree (people.NOT_TREE).
const NOT_TREE = ["friend", "figure"];
// Who each one is, as a small mark on their card: the icon, the word, and what it means on hover.
const KIND_BADGE: Record<string, { label: string; icon: typeof Users; hint: string }> = {
  family: { label: "Family", icon: Users, hint: "Of the family: in the family tree, or to be put in it" },
  friend: { label: "Friend", icon: Handshake, hint: "A friend: named in the photos, never put in the family tree" },
  figure: { label: "Known figure", icon: Star, hint: "Someone known (a singer, a leader…): named in the photos, never put in the family tree" },
};
const kindOf = (c: { kind?: string; gramps_id: string }) => (c.kind && KIND_BADGE[c.kind] ? c.kind : c.gramps_id ? "family" : "");
const SORTS = [["name", "Name, A to Z"], ["faces", "Most faces"], ["changed", "Changed last"], ["created", "Named last"]] as const;
type Sort = (typeof SORTS)[number][0];
const plain = (t: string) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\*/g, "").toLowerCase();

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const go = (hash: string) => { location.hash = hash; };

/** #/people: everyone the faces were grouped into; #/people/<key>: one of them. */
export function PeoplePage({ path }: { path: string }) {
  const key = path.split("/")[2];
  return <main className="wrap">{key === "maybe" ? <Maybes /> : key ? <Person key={key} id={key} /> : <Everyone />}</main>;
}

const SHOW = [["all", "Everyone"], ["family", "Family"], ["friend", "Friends"], ["figure", "Known figures"]] as const;
type Show = (typeof SHOW)[number][0];
const shows = (v: Show, c: Card) => v === "all" || (v === "family" ? !NOT_TREE.includes(c.kind ?? "") : c.kind === v);
const sorted = (list: Card[], by: Sort) => [...list].sort((a, b) =>
  by === "faces" ? b.named + b.suggested - (a.named + a.suggested)
  : by === "changed" ? (b.changed ?? "").localeCompare(a.changed ?? "")
  : by === "created" ? (b.created ?? "").localeCompare(a.created ?? "")
  : plain(a.name).localeCompare(plain(b.name)));

function Everyone() {
  const [show, setShow] = usePersisted<Show>("people:show", "all", SHOW.map(([v]) => v));
  const [sortBy, setSortBy] = usePersisted<Sort>("people:sort", "name", SORTS.map(([v]) => v));
  const [search, setSearch] = useTabState<string>("people:search", "");
  const [friendsOf, setFriendsOf] = useTabState<string>("people:friends-of", "");
  const { data, error, reload } = useData<Overview>("/people", 120_000);
  const maybes = useData<{ waiting: number }>("/maybes?limit=1", 300_000);
  // Kept for the tab: open a group, come back, and the page and the ticks are as they were.
  const [picked, setPicked] = useTabState<string[]>("people:picked", []);
  const [page, setPage] = useTabState<number>("people:page", 0);
  const [sizeText, setSizeText] = usePersisted("people:groups-per-page", "48", GROUP_SIZES);
  const GROUPS_PAGE = Number(sizeText);
  // A new size keeps the first group shown where it was.
  const resize = (n: number) => { setPage(Math.floor((Math.min(page, pages - 1) * GROUPS_PAGE) / n)); setSizeText(String(n) as (typeof GROUP_SIZES)[number]); };
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const toggle = (k: string) => setPicked((p) => (p.includes(k) ? p.filter((x) => x !== k) : [...p, k]));
  const all = data ? [...data.people, ...data.groups] : [];
  const pages = data ? Math.max(1, Math.ceil(data.groups.length / GROUPS_PAGE)) : 1;
  const shownPage = Math.min(page, pages - 1);
  const turn = (n: number) => { setPage(n); document.getElementById("not-named")?.scrollIntoView({ block: "start", behavior: "smooth" }); };
  // A ticked group that is gone (joined, grouped again) is dropped.
  useEffect(() => { if (data) setPicked((p) => p.filter((k) => all.some((c) => c.key === k))); }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  const regroup = async () => {
    setBusy("Grouping the faces again, about a minute…");
    setProblem(null);
    try { await post("/people-regroup", {}, 20 * 60_000); /* a minute, longer while lab2 cools */ await reload(); } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  // The last change, with its Undo: kept for the tab, so it is still there on a person's page and back.
  const [last, setLast] = useTabState<Last | null>("people:last", null);
  const { ask, dialog } = useAsk();
  const [history, setHistory] = useState(false);
  const tidy = useData<{ names: { key: string; name: string; proper: string }[] }>("/people-tidy", 300_000);
  const [tidyOpen, setTidyOpen] = useState(false);
  const familyNames = useData<FamilyNamesData>("/family-names", 300_000);
  const [namesOpen, setNamesOpen] = useState(false);
  const toFix = (familyNames.data?.alike.length ?? 0) + (familyNames.data?.cases.length ? 1 : 0);
  const tidyAll = async () => {
    setBusy("Writing the names the usual way…");
    setProblem(null);
    try {
      const out = await post<{ changed: number; change: number | null }>("/people-tidy", {});
      setLast({ text: `Wrote ${out.changed} names the usual way.`, change: out.change });
      setTidyOpen(false);
      setHistoryRound((n) => n + 1);
      await Promise.all([reload(), tidy.reload()]);
    } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  const [historyRound, setHistoryRound] = useState(0);
  // Groups added to someone already named, from the list: stay where you are, and say what happened.
  const addTo = async (keys: string[], person: Card) => {
    setBusy(`Adding to ${person.name}…`);
    setProblem(null);
    try {
      const out = await joinPeople([...keys.filter((k) => k !== person.key), person.key], person.key, ask);
      if (!out) return;
      const faces = keys.reduce((n, k) => { const c = all.find((x) => x.key === k); return n + (c ? c.named + c.suggested : 0); }, 0);
      setPicked((p) => p.filter((k) => !keys.includes(k)));
      await reload();
      setLast({ text: `Added ${keys.length === 1 ? "1 group" : `${keys.length} groups`} (${fmt(faces)} faces) to ${person.name}.`, change: out.change });
      setHistoryRound((n) => n + 1);
    } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  // A group named from the list: it becomes a person, and the list stays where it was.
  const nameGroup = async (key: string, name: string) => {
    setBusy(`Naming ${name}…`);
    setProblem(null);
    try {
      const out = await request<Done>(`/people/${key}`, { method: "PUT", body: JSON.stringify({ name, gramps_id: "" }) });
      const c = all.find((x) => x.key === key);
      setPicked((p) => p.filter((k) => k !== key));
      await reload();
      setLast({ text: `Named ${name}${c ? ` (${fmt(c.named + c.suggested)} faces)` : ""}. It is now under Named.`, change: out.change });
      setHistoryRound((n) => n + 1);
    } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  // Not sure who: the group goes to the list at the bottom, out of the way, and can come back.
  const aside = async (key: string, back: boolean) => {
    setBusy(back ? "Putting back…" : "Putting aside…");
    setProblem(null);
    try {
      const out = await post<Done>(`/people/${key}/aside`, { back });
      setPicked((p) => p.filter((k) => k !== key));
      await reload();
      setLast({ text: back ? "Put back with the groups not named yet." : "Put aside under Not sure who, at the bottom of the page.", change: out.change });
      setHistoryRound((n) => n + 1);
    } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  const merge = async (into: string) => {
    setBusy("Merging…");
    setProblem(null);
    try {
      const out = await joinPeople(picked, into, ask);
      if (!out) return;
      const { key } = out;
      setLast({ text: `${out.what}.`, change: out.change, key });
      setPicked([]);
      await reload();
      go(`#/people/${key}`);
    } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  return (
    <section className="card" aria-labelledby="pph">
      <div className="head">
        <div>
          <h1 id="pph" style={{ fontSize: 22, margin: 0 }}>People</h1>
          <div className="sub" style={{ maxWidth: "75ch" }}>
            {data ? <>Of the {fmt(data.found)} faces found, {fmt(data.faces)} are grouped, one group per person as far as the computer can tell; {fmt(data.named)} named.
              Not grouped yet: {fmt(data.in_videos)} in videos (no picture of them to show yet) and {fmt(data.too_small)} too small or too unsure to recognise. </> : null}
            Open a group to name it and link it to the family tree, or take out faces that aren't that person.
            Nothing is written to the photos from here: names go into their tags later, after you agree the plan.
          </div>
        </div>
        <div className="tools">
          <a className="btn" href="#/tree" title="The family tree: who is whose parent, husband or wife"><GitBranch size={16} aria-hidden />Family tree</a>
          <button className={`btn${namesOpen ? " primary" : ""}`} onClick={() => setNamesOpen(!namesOpen)} aria-expanded={namesOpen} title="The family names used here, and the ones that may be one name written two ways">
            <SpellCheck size={16} aria-hidden />Family names{toFix > 0 && <span className="count-badge" aria-label={`${toFix} to check`}>{toFix}</span>}</button>
          {(maybes.data?.waiting ?? 0) > 0 && <a className="btn" href="#/people/maybe" title="Faces the finder wasn't sure of: say which are faces"><ScanFace size={16} aria-hidden />Maybe a face?<span className="count-badge" aria-label={`${maybes.data!.waiting} to answer`}>{fmt(maybes.data!.waiting)}</span></a>}
          <button className={`btn${history ? " primary" : ""}`} onClick={() => setHistory(!history)} aria-expanded={history} title="Every change made on these pages, who made it, and Undo"><HistoryIcon size={16} aria-hidden />History</button>
          <button className="btn" onClick={regroup} disabled={!!busy} title={"Puts the faces not named yet into groups again, now, instead of in the next nightly run (about a minute).\nNames, and faces taken out of someone, are kept: only the groups “Who is this?” change."}><RefreshCw size={16} aria-hidden />Group again</button>
        </div>
      </div>
      {busy && <p className="note" role="status">{busy}</p>}
      {last && !busy && <LastNote last={last} onClose={() => setLast(null)}
        onUndone={(next) => { setLast(next); setHistoryRound((n) => n + 1); reload(); }} />}
      {problem && <Problem text={problem} />}
      {namesOpen && familyNames.data && (
        <FamilyNamesPanel data={familyNames.data} onChanged={(text, change) => { setLast({ text, change }); reload(); tidy.reload(); familyNames.reload(); }} />
      )}
      {history && <HistoryPanel key={historyRound} onUndone={() => { setLast(null); reload(); tidy.reload(); }} />}
      {!!tidy.data?.names.length && (
        <div className="tidy">
          <p className="note"><Info size={15} aria-hidden /><span>{tidy.data.names.length} {tidy.data.names.length === 1 ? "name isn't" : "names aren't"} written the usual way, each word with a capital
            (like {tidy.data.names[0].name} → <b>{tidy.data.names[0].proper}</b>). New names are written so when saved.</span>
            <button className="btn small" onClick={() => setTidyOpen(!tidyOpen)} aria-expanded={tidyOpen}>{tidyOpen ? "Hide" : "See them"}</button></p>
          {tidyOpen && (
            <>
              <ul className="tidy-list">{tidy.data.names.map((n) => <li key={n.key}><span>{n.name}</span><span aria-hidden>→</span><b>{n.proper}</b></li>)}</ul>
              <button className="btn primary small" onClick={tidyAll} disabled={!!busy}><Check size={15} aria-hidden />Write these {tidy.data.names.length} the usual way</button>
              <span className="sub"> · one change in the history: one Undo puts them all back. People linked to the family tree are named there.</span>
            </>
          )}
        </div>
      )}
      {dialog}
      {picked.length > 0 ? <JoinPanel picked={picked.map((k) => all.find((x) => x.key === k)).filter((c): c is Card => !!c)}
        busy={!!busy} onJoin={merge} onClear={() => setPicked([])} onDrop={toggle} people={data?.people ?? []} onAdd={addTo} />
        : all.length > 1 && <p className="join-hint">Same person in two groups? Tick <span className="tick" aria-hidden /> on both cards to join them.</p>}
      {error ? <Problem text={error} /> : !data ? <Skeleton height={420} /> : all.length === 0 ? (
        <div className="empty">No groups yet: the faces are grouped in the build, after the duplicates.</div>
      ) : (
        <>
          {data.people.length > 0 && (() => {
            const words = plain(search).split(/\s+/).filter(Boolean);
            const friendsHere = data.people.filter((p) => data.people.some((c) => c.friend_of?.includes(p.key)));
            const of = friendsHere.find((p) => p.key === friendsOf) ? friendsOf : "";
            const kept = data.people.filter((c) => (!of || c.friend_of?.includes(of)) && words.every((w) => plain(c.name).includes(w)));
            const list = sorted(kept.filter((c) => shows(show, c)), sortBy);
            const nameOf = (k: string) => data.people.find((p) => p.key === k)?.name ?? "";
            return (<>
              <div className="ppl-h-row">
                <h2 className="ppl-h">Named <span className="sub">{fmt(data.people.length)} {data.people.length === 1 ? "person" : "people"}</span></h2>
                <span className="seg seg-wide" role="radiogroup" aria-label="Show">
                  {SHOW.map(([v, label]) => {
                    const n = kept.filter((c) => shows(v, c)).length;
                    return <button key={v} type="button" role="radio" aria-checked={show === v} onClick={() => setShow(v)} disabled={v !== "all" && n === 0 && show !== v}
                      title={v === "all" ? "Everyone named" : KIND_BADGE[v]?.hint}>{label} <span className="sub">{fmt(n)}</span></button>;
                  })}
                </span>
                <label className="ppl-select seg-select"><span className="sr-only">Show</span>
                  <select value={show} onChange={(e) => setShow(e.target.value as typeof show)} aria-label="Show">
                    {SHOW.map(([v, label]) => <option key={v} value={v}>{label} ({fmt(kept.filter((c) => shows(v, c)).length)})</option>)}
                  </select></label>
              </div>
              <div className="ppl-tools" role="search">
                <label className="tree-search-box ppl-search"><Search size={16} aria-hidden />
                  <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search a name" aria-label="Search a name" autoComplete="off" />
                  {search && <button type="button" className="icon-btn" onClick={() => setSearch("")} title="Clear the search" aria-label="Clear the search"><X size={14} /></button>}</label>
                {friendsHere.length > 0 && <label className="ppl-select" title="Only the friends of one person"><Handshake size={16} aria-hidden />
                  <select value={of} onChange={(e) => setFriendsOf(e.target.value)} aria-label="Friends of">
                    <option value="">Friends of anyone</option>
                    {sorted(friendsHere, "name").map((p) => <option key={p.key} value={p.key}>Friends of {p.name}</option>)}
                  </select></label>}
                <label className="ppl-select" title="The order of the cards"><ArrowDownUp size={16} aria-hidden />
                  <select value={sortBy} onChange={(e) => setSortBy(e.target.value as Sort)} aria-label="Order">
                    {SORTS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                  </select></label>
                {(words.length > 0 || of) && <span className="sub">{fmt(list.length)} shown{of ? ` · friends of ${nameOf(of)}` : ""}</span>}
              </div>
              <div className="ppl">{list.map((c) => <PersonCard key={c.key} c={c} picked={picked.includes(c.key)} onPick={toggle} nameOf={nameOf} />)}</div>
              {list.length === 0 && <p className="empty">No one named so{of ? ` among the friends of ${nameOf(of)}` : ""}.</p>}
            </>);
          })()}
          <h2 className="ppl-h" id="not-named">Not named yet <span className="sub">{fmt(data.groups.length)} {data.groups.length === 1 ? "group" : "groups, biggest first"}{data.alone ? ` · ${fmt(data.alone)} faces alike no other` : ""}</span></h2>
          <Pager page={shownPage} size={GROUPS_PAGE} total={data.groups.length} onPage={turn} label="Pages of groups" sizes={GROUP_SIZES.map(Number)} onSize={resize} unit="groups a page" />
          <div className="ppl">{data.groups.slice(shownPage * GROUPS_PAGE, (shownPage + 1) * GROUPS_PAGE).map((c) => <PersonCard key={c.key} c={c} picked={picked.includes(c.key)} onPick={toggle} people={data.people} onAdd={addTo} onName={nameGroup} onAside={() => aside(c.key, false)} busy={!!busy} />)}</div>
          <Pager page={shownPage} size={GROUPS_PAGE} total={data.groups.length} onPage={turn} label="Pages of groups" sizes={GROUP_SIZES.map(Number)} onSize={resize} unit="groups a page" />
          {data.aside.length > 0 && (
            <details className="aside-list">
              <summary><h2 className="ppl-h">Not sure who <span className="sub">{fmt(data.aside.length)} {data.aside.length === 1 ? "group" : "groups"} put aside: open one to see the whole photos, or put it back</span></h2></summary>
              <div className="ppl">{data.aside.map((c) => <PersonCard key={c.key} c={c} picked={picked.includes(c.key)} onPick={toggle} people={data.people} onAdd={addTo} onName={nameGroup} onBack={() => aside(c.key, true)} busy={!!busy} />)}</div>
            </details>
          )}
        </>
      )}
    </section>
  );
}

/** The picked groups, a face of each, and one button to join them under a name. */
function JoinPanel({ picked, busy, onJoin, onClear, onDrop, people, onAdd }: {
  picked: Card[]; busy: boolean; onJoin: (into: string) => void; onClear: () => void; onDrop: (k: string) => void;
  people: Card[]; onAdd: (keys: string[], person: Card) => void;
}) {
  // The names among them, each once; the first is the biggest group's.
  const names = useMemo(() => {
    const seen = new Map<string, Card>();
    for (const c of [...picked].sort((a, b) => b.named + b.suggested - (a.named + a.suggested)))
      if (c.name && !seen.has(c.name.toLowerCase())) seen.set(c.name.toLowerCase(), c);
    return [...seen.values()];
  }, [picked]);
  const [choice, setChoice] = useState<string | null>(null);
  const into = (choice && picked.some((c) => c.key === choice) ? choice : null) ?? names[0]?.key ?? [...picked].sort((a, b) => b.named + b.suggested - (a.named + a.suggested))[0]?.key;
  const total = picked.reduce((n, c) => n + c.named + c.suggested, 0);
  const target = picked.find((c) => c.key === into);
  return (
    <div className="join" role="region" aria-label="Join groups">
      <span className="join-title">{picked.length < 2 ? "Join" : `Join ${picked.length}`}</span>
      <div className="join-list">
        {picked.map((c) => (
          <span key={c.key} className="join-item" title={`${fmt(c.named + c.suggested)} faces`}>
            {c.faces[0] !== undefined && <img src={faceSrc(c.faces[0])} alt="" width={26} height={26} />}
            {c.name || "Not named"}
            <button className="icon-btn" aria-label={`Leave out ${c.name || "this group"}`} onClick={() => onDrop(c.key)}><X size={13} /></button>
          </span>
        ))}
      </div>
      {picked.length < 2 ? <span className="sub" style={{ fontSize: 13 }}>with… tick another card, or add it to someone</span> : names.length > 1 && (
        <div className="join-names" role="radiogroup" aria-label="The name to keep">
          <span className="sub">Keep the name</span>
          {names.map((c) => (
            <label key={c.key}><input type="radio" name="keep" checked={into === c.key} onChange={() => setChoice(c.key)} />{c.name}</label>
          ))}
        </div>
      )}
      <span className="join-end">
        {people.length > 0 && <AddTo people={people.filter((p) => !picked.some((c) => c.key === p.key))} busy={busy}
          label={picked.length === 1 ? "Add to…" : "Add all to…"} onPick={(person) => onAdd(picked.map((c) => c.key), person)} />}
        {picked.length >= 2 && <button className="btn primary small" onClick={() => into && onJoin(into)} disabled={busy}>
          <Combine size={15} aria-hidden />Join as {target?.name || "one person"} · {fmt(total)} faces
        </button>}
        <button className="icon-btn" aria-label="Clear selection" title="Clear selection" onClick={onClear}><X size={16} /></button>
      </span>
    </div>
  );
}

/** A button that opens the people already named, searchable; picking one adds to them. */
function AddTo({ people, busy, label, onPick, small, onNew, onAside }: {
  people: Card[]; busy: boolean; label: string; onPick: (person: Card) => void; small?: boolean; onNew?: (name: string) => void; onAside?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => setOpen(false));
  const typed = text.trim().replace(/\s+/g, " ");
  const shown = people.filter((p) => p.name.toLowerCase().includes(typed.toLowerCase())).slice(0, 30);
  // Two cousins of one name: neither is picked for you, each shows what tells them apart.
  const namesakes = people.filter((p) => p.name.trim().toLowerCase() === typed.toLowerCase());
  const same = namesakes.length === 1 ? namesakes[0] : undefined;
  const fresh = onNew && typed && !namesakes.length ? typed : null;
  const enter = () => {
    if (same) onPick(same);
    else if (fresh) onNew!(fresh);
    else if (shown[0]) onPick(shown[0]);
    else return;
    setOpen(false);
  };
  return (
    <div className="add-to" ref={box}>
      <button type="button" className={`btn small${small ? " ghost" : ""}`} onClick={() => { setOpen((o) => !o); setText(""); }} disabled={busy} aria-expanded={open}>
        {onNew ? <PenLine size={14} aria-hidden /> : <UserPlus size={14} aria-hidden />}{label}
      </button>
      {open && (
        <div className="add-to-pop" role="dialog" aria-label="Add to someone already named">
          <input autoFocus value={text} onChange={(e) => setText(e.target.value)} maxLength={120}
            placeholder={onNew ? "First name and family name" : "Search a name"} aria-label={onNew ? "Their name" : "Search a name"}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); enter(); } }} />
          {fresh && (
            <button type="button" className="btn primary small" onClick={() => { onNew!(fresh); setOpen(false); }}>
              <PenLine size={14} aria-hidden />Name this group “{fresh}”
            </button>
          )}
          {onNew && shown.length > 0 && <div className="name-list-head">{namesakes.length > 1 ? `${namesakes.length} people are named ${namesakes[0].name}: pick the right one` : same ? `${same.name} is already named: pick to add this group to them` : typed ? "Or add to someone already named" : "Already named: pick one to add this group to them"}</div>}
          <ul className="name-list in-pop" role="listbox">
            {shown.map((p) => (
              <li key={p.key} role="option" aria-selected={false}>
                <button type="button" onClick={() => { onPick(p); setOpen(false); }}>
                  {p.faces[0] !== undefined && <img src={faceSrc(p.faces[0])} alt="" width={32} height={32} />}
                  <span><b>{p.name}</b> <NameMark state={p.state} /><span className="sub">{fmt(p.named + p.suggested)} faces{told(p) ? ` · ${told(p)}` : ""}</span></span>
                </button>
              </li>
            ))}
            {shown.length === 0 && !onNew && <li className="name-list-head">No one named so.</li>}
          </ul>
          {onAside && <button type="button" className="btn small ghost" onClick={() => { onAside(); setOpen(false); }}><CircleHelp size={14} aria-hidden />Not sure who: put aside</button>}
        </div>
      )}
    </div>
  );
}

function PersonCard({ c, picked, onPick, people, onAdd, onName, onAside, onBack, busy, nameOf }: {
  c: Card; picked: boolean; onPick: (k: string) => void; people?: Card[]; onAdd?: (keys: string[], person: Card) => void; nameOf?: (key: string) => string;
  onName?: (key: string, name: string) => void; onAside?: () => void; onBack?: () => void; busy?: boolean;
}) {
  const total = c.named + c.suggested;
  return (
    <div className={`ppl-card${picked ? " picked" : ""}`}>
      <a href={`#/people/${c.key}`} className="ppl-faces" aria-label={`${c.name || "Unnamed group"}, ${total} faces`}>
        {c.faces.slice(0, 4).map((f, i) => <img key={f} src={faceSrc(f)} alt="" title={c.paths?.[i] ?? ""} loading="lazy" width={96} height={96} />)}
      </a>
      <div className="ppl-text">
        <a href={`#/people/${c.key}`}><b>{c.name || "Who is this?"}</b></a>
        {(() => {
          const k = kindOf(c);
          if (!k) return null;
          const { label, icon: Icon, hint } = KIND_BADGE[k];
          const whose = k === "friend" && nameOf ? (c.friend_of ?? []).map(nameOf).filter(Boolean) : [];
          return <span className={`kind-badge ${k}`} title={whose.length ? `${hint}\nFriend of ${whose.join(", ")}` : hint}><Icon size={13} aria-hidden />{label}{whose.length ? <span className="kind-of"> of {whose[0].split(" ")[0]}{whose.length > 1 ? ` +${whose.length - 1}` : ""}</span> : null}</span>;
        })()}
        {c.state && <span><NameMark state={c.state} /></span>}
        {c.tree?.hint && <span className="sub tree-hint" title="From the family tree">{c.tree.hint}</span>}
        <span className="sub">{fmt(total)} faces{c.named && c.suggested ? ` · ${fmt(c.suggested)} to check` : ""}{c.gramps_id ? ` · ${c.gramps_id}` : ""}{c.gramps_id && c.tree === null ? " (not in the tree any more)" : ""}</span>
      </div>
      {people && onAdd && onName && <AddTo people={people} busy={!!busy} label="Name…" small onPick={(person) => onAdd([c.key], person)} onNew={(name) => onName(c.key, name)} onAside={onAside} />}
      {onBack && <button className="btn small ghost aside-back" onClick={onBack} disabled={busy}><Undo2 size={14} aria-hidden />Put back</button>}
      <label className="ppl-pick" title="Tick to join with another group"><input type="checkbox" checked={picked} onChange={() => onPick(c.key)} /><span className="visually-hidden">Join {c.name || "this group"} with another group</span></label>
    </div>
  );
}

/** A group nobody is named for: the steps (who they are first); anyone else: the name and the tree as they are. */
function NameOrSteps({ group, children, ...steps }: { group: boolean; children: React.ReactNode } & Omit<React.ComponentProps<typeof WhoIsThis>, "children">) {
  return group ? <WhoIsThis {...steps}>{children}</WhoIsThis> : <>{children}</>;
}

function Person({ id }: { id: string }) {
  const [page, setPage] = useTabState<number>(`people:${id}:page`, 0);
  const [sizeText, setSizeText] = usePersisted("people:faces-per-page", "96", FACE_SIZES);
  const FACES_PAGE = Number(sizeText);
  const resize = (n: number) => { setPage(Math.floor((page * FACES_PAGE) / n)); setSizeText(String(n) as (typeof FACE_SIZES)[number]); };
  const root = useCopyRoot();
  const { data, error, reload } = useData<Detail>(`/people/${id}?offset=${page * FACES_PAGE}&limit=${FACES_PAGE}`, 300_000);
  const turn = (n: number) => { setPage(n); document.getElementById("faces-top")?.scrollIntoView({ block: "start", behavior: "smooth" }); };
  const everyone = useData<Overview>("/people", 120_000);
  const family = useData<TreeData>("/tree", 300_000);
  const [listOpen, setListOpen] = useState(false);
  const [name, setName] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [treeMode, setTreeMode] = useState<"" | "link" | "add" | "edit">("");
  const [whole, setWhole] = useState<Face | null>(null);
  const [renaming, setRenaming] = useState(false);
  useEffect(() => setRenaming(false), [id, data?.name]);
  useEffect(() => { if (data) { setName(data.name); setChosen(null); } }, [data?.key, data?.name]); // eslint-disable-line react-hooks/exhaustive-deps
  const [last, setLast] = useTabState<Last | null>("people:last", null);
  const { ask, dialog } = useAsk();
  const act = async (work: () => Promise<Done | null>) => {
    setBusy(true);
    setProblem(null);
    try {
      const out = await work();
      if (!out) return;
      const { key } = out;
      if (out.change) setLast({ text: `${out.what}.`, change: out.change, key });
      setPicked([]);
      setTreeMode("");
      if (key !== id) go(`#/people/${key}`);
      else await reload();
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const linked = !!data?.gramps_id;
  // Someone already named so (another person): saving joins this group to them instead of naming it twice.
  // Two of that name (cousins, each linked to the tree): the one picked in the list.
  const others = (everyone.data?.people ?? []).filter((c) => c.key !== id && c.name);
  const typed = name.trim().replace(/\s+/g, " ").toLowerCase();
  const namesakes = others.filter((c) => c.name.trim().toLowerCase() === typed);
  const sameName = namesakes.length === 1 ? namesakes[0] : namesakes.find((c) => c.key === chosen);
  const matches = others.filter((c) => !name.trim() || c.name.toLowerCase().includes(name.trim().toLowerCase())).slice(0, 12);
  const save = () => sameName
    ? act(() => joinPeople([id, sameName.key], sameName.key, ask))
    : act(() => request<Done>(`/people/${id}`, { method: "PUT", body: JSON.stringify({ name, gramps_id: data?.gramps_id ?? "", expect: data?.changed }) }));
  const link = (gramps_id: string, treeName: string) => {
    // Linked already to a group here: this group joins it, rather than one person twice.
    const holder = (everyone.data?.people ?? []).find((c) => c.key !== id && c.gramps_id === gramps_id);
    return holder
      ? act(() => joinPeople([id, holder.key], holder.key, ask))
      : act(() => request<Done>(`/people/${id}`, { method: "PUT", body: JSON.stringify({ name: treeName, gramps_id, expect: data?.changed }) }));
  };
  const unlink = () => act(() => request<Done>(`/people/${id}`, { method: "PUT", body: JSON.stringify({ name: data?.name ?? "", gramps_id: "", expect: data?.changed }) }));
  const out = (notAFace: boolean) => act(() => post<Done>(`/people/${id}/remove`, { faces: picked, not_a_face: notAFace }));
  const strangers = () => act(() => post<Done>(`/people/${id}/remove`, { faces: picked, not_family: true }));
  const confirm = () => act(() => post<Done>(`/people/${id}/confirm`, {}));
  const aside = (back: boolean) => act(async () => { const done = await post<Done>(`/people/${id}/aside`, { back }); if (!back) go("#/people"); return done; });
  // Undone here: if this person was made by the change undone, they are gone, and the list is where to be.
  const undone = async () => {
    everyone.reload();
    const left = await request<Detail>(`/people/${id}?offset=0&limit=1`).catch(() => null);
    if (!left || (id.startsWith("p") && left.total === 0 && !left.name)) go("#/people");
    else reload();
  };
  const toggle = (f: number) => setPicked((p) => (p.includes(f) ? p.filter((x) => x !== f) : [...p, f]));
  const suggested = data ? data.total - data.named : 0;
  const tree = family.data;
  const openTree = (gid: string) => {
    const holder = tree?.people.find((p) => p.id === gid)?.key;
    go(holder ? `#/people/${holder}` : `#/tree/${gid}`);
  };
  return (
    <section className="card" aria-labelledby="one">
      <Crumbs items={[{ label: "People", href: "#/people" }, { label: data ? data.name || "Who is this?" : "…" }]} />
      {error ? <Problem text={error} /> : !data ? <Skeleton height={420} /> : (
        <>
          <div className="head">
            <div>
              <h1 id="one" className="pd-name">
                {data.faces[0] && data.name && <img className="pd-face" src={faceSrc(data.faces[0].id)} alt="" width={44} height={44} />}
                {data.name || "Who is this?"} <NameMark state={data.state} />
                {data.name && !linked && !renaming && <button type="button" className="icon-btn" onClick={() => setRenaming(true)} aria-label={`Rename ${data.name}`} title="Rename, or join to someone named so"><PenLine size={16} /></button>}
              </h1>
              <div className="sub">{fmt(data.total)} faces{data.named ? ` · ${fmt(data.named)} named` : ""}{suggested && data.named ? ` · ${fmt(suggested)} suggested, look alike` : ""}
                {data.aside ? " · put aside: not sure who" : ""}</div>
            </div>
            <div className="tools">
              {data.key.startsWith("g") && (data.aside
                ? <button className="btn" onClick={() => aside(true)} disabled={busy}><Undo2 size={16} aria-hidden />Put back</button>
                : <button className="btn" onClick={() => aside(false)} disabled={busy} title="Out of the way, under Not sure who at the bottom of People"><CircleHelp size={16} aria-hidden />Not sure who</button>)}
            </div>
          </div>
          {linked && data.tree ? (<>
            <div className="tree-linked">
              <TreeProfile p={{ ...data.tree, face: data.tree.face ?? data.faces[0]?.id }} people={tree?.people ?? []} onPick={openTree} url={tree?.url ?? ""} />
              <div className="tree-linked-end">
                {tree?.ready && <button className={`btn${treeMode === "edit" ? " primary" : ""}`} onClick={() => setTreeMode(treeMode === "edit" ? "" : "edit")} aria-expanded={treeMode === "edit"}>
                  <PenLine size={16} aria-hidden />Edit, or add relations</button>}
                <a className="btn" href={`#/tree/${data.gramps_id}`}><GitBranch size={16} aria-hidden />See in the family tree</a>
                <button className="btn" onClick={unlink} disabled={busy}><Unlink size={16} aria-hidden />Unlink</button>
                <p className="note">The name and the facts come from the family tree: change them with Edit (saved in Gramps), or in Gramps Web, and this page follows.</p>
                {tree && <TreeFreshness tree={tree} onSynced={() => { family.reload(); reload(); }} />}
              </div>
            </div>
            {treeMode === "edit" && tree && (
              <div className="tree-offer-body tree-edit">
                <AddToTree tree={tree} edit={data.gramps_id} name={data.name} onCancel={() => setTreeMode("")} onTreeChanged={() => family.reload()}
                  onDone={() => { setTreeMode(""); family.reload(); everyone.reload(); reload(); setLast({ text: `Saved ${data.name} in the family tree.`, change: null, key: id }); }} />
              </div>
            )}
          </>) : (
            <NameOrSteps group={data.key.startsWith("g") && !data.name} id={id} faces={data.total} everyone={everyone.data?.people ?? []} tree={tree ?? null} busy={busy} act={act}
              onAside={() => aside(false)} onJoin={(key) => joinPeople([id, key], key, ask)}
              sameName={(t) => others.find((c) => c.name.trim().toLowerCase() === t.replace(/\s+/g, " ").toLowerCase())}>
              {(renaming || !data.name) && <><form className="ppl-form" onSubmit={(e) => { e.preventDefault(); save(); }} onKeyDown={(e) => { if (e.key === "Escape" && data.name) { setName(data.name); setRenaming(false); } }}>
                <div className="name-pick">
                  <label>Name<input value={name} onChange={(e) => { setName(e.target.value); setChosen(null); setListOpen(true); }} onFocus={() => setListOpen(true)}
                    onBlur={() => setTimeout(() => setListOpen(false), 150)} onKeyDown={(e) => { if (e.key === "Escape") setListOpen(false); }}
                    maxLength={120} placeholder="First name and family name" autoComplete="off" role="combobox" aria-expanded={listOpen && matches.length > 0} aria-controls="named-list" /></label>
                  {listOpen && matches.length > 0 && (
                    <ul id="named-list" className="name-list" role="listbox" aria-label="Already named">
                      <li className="name-list-head" aria-hidden>Already named · pick one to join this group to them</li>
                      {matches.map((c) => (
                        <li key={c.key} role="option" aria-selected={sameName?.key === c.key}>
                          <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => { setName(c.name); setChosen(c.key); setListOpen(false); }}>
                            {c.faces[0] !== undefined && <img src={faceSrc(c.faces[0])} alt="" width={32} height={32} />}
                            <span><b>{c.name}</b> <NameMark state={c.state} /><span className="sub">{fmt(c.named + c.suggested)} faces{told(c) ? ` · ${told(c)}` : ""}</span></span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                {sameName
                  ? <button className="btn primary" disabled={busy}><Combine size={16} aria-hidden />Join to {sameName.name}</button>
                  : <button className="btn primary" disabled={busy || namesakes.length > 1 || name === data.name}><Save size={16} aria-hidden />Save</button>}
                {data.name && <button type="button" className="btn ghost" onClick={() => { setName(data.name); setRenaming(false); }}>Cancel</button>}
              </form>
              <p className="note" style={{ margin: "6px 0 14px" }}>
                {sameName ? <>{sameName.name}{told(sameName) ? ` (${told(sameName)})` : ""} is already a person ({fmt(sameName.named + sameName.suggested)} faces): this group's {fmt(data.total)} faces join them.</>
                  : namesakes.length > 1 ? <>{namesakes.length} people are named {namesakes[0].name}: pick the right one in the list, or link this group to the family tree below.</>
                  : <>A * marks a spelling you aren't sure of, a word like 3amti a name for now: both are kept, shown, and not written into the photos.</>}
              </p></>}
              {linked && !data.tree && <Problem text={`${data.gramps_id} is linked, but the family tree doesn't have it any more (merged or deleted there). Link the right person below, or unlink.`} />}
              {!NOT_TREE.includes(data.kind) && <div className="tree-offer">
                <b>Family tree</b>
                {tree && <TreeFreshness tree={tree} onSynced={() => family.reload()} />}
                {!tree ? <span className="sub">{family.error ?? "Loading…"}</span> : !tree.ready ? <span className="sub">photoindex has no account in the family tree.</span> : (
                  <>
                    <span className="sub">Link {data.name || "this person"} to the family tree, so their birth, parents and family show here, and two people of one name stay apart.</span>
                    <span className="tree-offer-btns">
                      <button className={`btn${treeMode === "link" ? " primary" : ""}`} onClick={() => setTreeMode(treeMode === "link" ? "" : "link")}><Link2 size={16} aria-hidden />Already in the tree</button>
                      <button className={`btn${treeMode === "add" ? " primary" : ""}`} onClick={() => setTreeMode(treeMode === "add" ? "" : "add")}><GitBranchPlus size={16} aria-hidden />Add to the tree</button>
                      {linked && <button className="btn" onClick={unlink} disabled={busy}><Unlink size={16} aria-hidden />Unlink</button>}
                    </span>
                    {treeMode === "link" && (
                      <div className="tree-offer-body">
                        <TreeSearch people={tree.people} autoFocus placeholder={`Search ${data.name ? data.name.split(" ")[0] : "a name"} in the family tree`}
                          onPick={(p) => link(p.id, p.name)} />
                        <p className="note">Each comes with what tells them apart: born, parents. Someone linked already to another group here: the two groups are joined.</p>
                      </div>
                    )}
                    {treeMode === "add" && (
                      <div className="tree-offer-body">
                        <AddToTree tree={tree} link={id} name={data.name} onCancel={() => setTreeMode("")}
                          onDone={(_gid, key) => { family.reload(); everyone.reload(); setTreeMode(""); if (key && key !== id) go(`#/people/${key}`); else reload(); }} />
                      </div>
                    )}
                  </>
                )}
              </div>}
            </NameOrSteps>
          )}
          {data.key.startsWith("p") && data.name && <LikelyVideos id={id} name={data.name} onDone={(text, change) => setLast({ text, change, key: id })} />}
          {data.key.startsWith("p") && data.name && <AboutPanel id={id} name={data.name} kind={data.kind} note={data.note} met={data.met} sex={data.sex ?? null} onGuessed={reload}
            ties={data.ties} tied={data.tied} changed={data.changed} linked={linked} tree={tree ?? null}
            everyone={everyone.data?.people ?? []} busy={busy} act={act}>
            <CirclesPanel id={id} name={data.name} circles={data.circles ?? []} together={data.together ?? []} busy={busy} act={act} />
            <LinksPanel id={id} name={data.name} links={data.links ?? []} busy={busy} act={act} />
          </AboutPanel>}
          {data.key.startsWith("p") && data.name && <SpellingCheck name={data.name} busy={busy}
            linkedTo={data.gramps_id || undefined} treeUrl={data.gramps_id && tree?.url ? `${tree.url}/person/${data.gramps_id}` : undefined}
            onUse={(spelling) => act(() => request<Done>(`/people/${id}`, { method: "PUT", body: JSON.stringify({ name: spelling, gramps_id: data.gramps_id, expect: data.changed }) }))} />}
          {last && !busy && (!last.key || last.key === id) && <LastNote last={last} onClose={() => setLast(null)} onUndone={(next) => { setLast(next); undone(); }} />}
          {problem && <Problem text={problem} />}
          {dialog}
          <div className="ppl-actions" aria-live="polite">
            {picked.length ? (
              <>
                <span><b>{picked.length}</b> picked</span>
                <button className="btn" onClick={() => out(false)} disabled={busy}><UserX size={16} aria-hidden />Not {data.name || "this person"}</button>
                <button className="btn" onClick={strangers} disabled={busy} title="People not of the family, in the background: kept as faces, but not among the faces to name"><UserMinus size={16} aria-hidden />Not family</button>
                <button className="btn" onClick={() => out(true)} disabled={busy}><ImageOff size={16} aria-hidden />Not a person (statue, TV…)</button>
                <button className="btn" onClick={() => setPicked([])}>Clear selection</button>
              </>
            ) : (
              <>
                <span className="sub">Click faces that don't belong, then say why. <Maximize2 size={13} aria-hidden /> under a face shows its whole photo.</span>
                {data.key.startsWith("p") && suggested > 0 && <button className="btn" onClick={confirm} disabled={busy}><Check size={16} aria-hidden />The {fmt(suggested)} suggested are {data.name || "this person"} too</button>}
              </>
            )}
          </div>
          <div id="faces-top" />
          <Pager page={page} size={FACES_PAGE} total={data.total} onPage={turn} label="Pages of faces" sizes={FACE_SIZES.map(Number)} onSize={resize} unit="faces a page" />
          <div className="faces big">
            {data.faces.map((f) => (
              <figure key={f.id} className="face-cell">
                <button className={`face${picked.includes(f.id) ? " picked" : ""}${f.named ? "" : " guess"}`} onClick={() => toggle(f.id)}
                  aria-pressed={picked.includes(f.id)} aria-label={`${f.named ? "Named" : "Suggested"} face from ${f.path ?? "a photo"}`} title={`${root && f.path ? `${root}/` : ""}${f.path ?? ""}\n${f.named ? "Named" : "Suggested: looks alike"} · click to pick`}>
                  <img src={faceSrc(f.id)} alt="" loading="lazy" decoding="async" width={192} height={192} />
                  {f.filtered && <span className="filter-badge" title={FILTER_TEXT}>Filter</span>}
                </button>
                {f.path && <figcaption>
                  <span title={root ? `${root}/${f.path}` : f.path}>{f.path.split("/").pop()}</span>
                  <button className="icon-btn" aria-label="See the whole photo" title="See the whole photo" onClick={() => setWhole(f)}><Maximize2 size={14} /></button>
                  <CopyPath path={f.path} root={root} />
                </figcaption>}
              </figure>
            ))}
          </div>
          <Pager page={page} size={FACES_PAGE} total={data.total} onPage={turn} label="Pages of faces" sizes={FACE_SIZES.map(Number)} onSize={resize} unit="faces a page" />
          {whole && <PhotoView fileId={whole.file_id} faceId={whole.id} person={id} list={data.faces.filter((f) => f.path).map((f) => ({ file_id: f.file_id, face_id: f.id }))} onClose={() => setWhole(null)} onChanged={() => { reload(); everyone.reload(); }} />}
        </>
      )}
    </section>
  );
}
