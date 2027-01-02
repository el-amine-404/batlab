import "@/styles/family.css";
import { ChevronDown, CircleHelp, Ellipsis, ExternalLink, FileText, GitFork, GitMerge, PenLine, Trash2, X, Images, Link2, Network, RefreshCw, UserPlus, UserRound } from "lucide-react";
import { Crumbs } from "@/components/Crumbs";
import { useEffect, useMemo, useRef, useState } from "react";
import * as f3 from "family-chart";
import "family-chart/styles/family-chart.css";

import { Modal, TreeCanvas, type Draw } from "@/components/TreeCanvas";
import { AddToTree } from "@/components/TreeForm";
import { NotInTree, type MissingData } from "@/components/NotInTree";
import { DeleteDialog, MergeDialog } from "@/components/TreeFix";
import { TreeFile } from "@/components/TreeFile";
import { TreeChecks } from "@/components/TreeChecks";
import { TreeProfile, TreeSearch, faceSrc, years, type TreeData, type TreeDetail, type TreeFamily, type TreePerson } from "@/components/TreeBits";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { useData, useDismiss } from "@/lib/hooks";

const initials = (name: string) => name.replace(/[^\p{L}\s]/gu, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
const small = () => window.matchMedia("(max-width: 700px)").matches;
const esc = (text: string) => text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

/** #/tree: the family tree, drawn from the copy of Gramps Web; #/tree/<Gramps id>: centred on that person. */
export function FamilyPage({ path }: { path: string }) {
  const first = path.split("/")[2] || "";
  const { data, error, reload } = useData<TreeData>("/tree", 300_000);
  const missing = useData<MissingData>("/tree-missing", 300_000);
  const [openKey, setOpenKey] = useState("");
  // From the search: that person's row, opened, in sight.
  const toMissing = (key: string) => { setOpenKey(key); setTimeout(() => document.getElementById(`nt-${key}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 50); };
  const [main, setMain] = useState(first);
  // Everyone on one canvas (and editing there), or the chart around one person.
  const [view, setView] = useState<"all" | "one">(() => (localStorage.getItem("tree-view") === "one" ? "one" : "all"));
  const [draw, setDraw] = useState<Draw | null>(null);
  // Full screen: the canvas and the side panel over the whole window, and the browser's own full screen where it has one
  // (not on iPhone: there the page alone covers the window).
  const [full, setFull] = useState(false);
  const layoutRef = useRef<HTMLDivElement>(null);
  const toggleFull = () => {
    if (full) {
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
      setFull(false);
    } else {
      setFull(true);
      layoutRef.current?.requestFullscreen?.().catch(() => {});
    }
  };
  useEffect(() => {
    const left = () => { if (!document.fullscreenElement) setFull(false); };
    document.addEventListener("fullscreenchange", left);
    return () => document.removeEventListener("fullscreenchange", left);
  }, []);
  useEffect(() => {
    document.body.classList.toggle("no-scroll", full);
    return () => document.body.classList.remove("no-scroll");
  }, [full]);
  const show = (v: "all" | "one") => { setView(v); localStorage.setItem("tree-view", v); };
  const [busy, setBusy] = useState(false);
  const [asText, setAsText] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { if (first) setMain(first); }, [first]);
  // With no one asked for: the person with the most relations (the middle of the family).
  const start = useMemo(() => {
    if (!data?.people.length) return "";
    if (main && data.people.some((p) => p.id === main)) return main;
    if (view === "all") return "";
    return [...data.people].sort((a, b) => b.parents.length + b.spouses.length + b.children.length - (a.parents.length + a.spouses.length + a.children.length))[0].id;
  }, [data, main, view]);
  const pick = (id: string) => { setMain(id); if (id) localStorage.setItem("tree-last", id); history.replaceState(null, "", id ? `#/tree/${id}` : "#/tree"); };
  const sync = async () => {
    setBusy(true);
    setProblem(null);
    try { await post("/tree-sync", {}); await reload(); } catch (e) { setProblem(e instanceof ApiError ? e.message : "Something went wrong."); } finally { setBusy(false); }
  };
  const withPhotos = data?.people.filter((p) => p.key).length ?? 0;
  return (
    <main className="wrap">
      <section className="card" aria-labelledby="fth">
        <Crumbs items={[{ label: "People", href: "#/people" }, { label: "Family tree" }]} />
        <div className="tree-head">
          <div>
            <h1 id="fth">Family tree</h1>
            {data && (
              <p className="tree-stats">
                <span><b>{data.people.length}</b> people</span>
                <span><b>{withPhotos}</b> with photos</span>
                {data.synced ? <span>read from Gramps Web at {new Date(data.synced * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}</span> : null}
              </p>
            )}
          </div>
          <div className="tree-tools">
            <div className="seg" role="group" aria-label="How to show the tree">
              <button aria-pressed={view === "all"} onClick={() => show("all")}><Network size={14} aria-hidden />Everyone</button>
              <button aria-pressed={view === "one"} onClick={() => show("one")}><GitFork size={14} aria-hidden />Around one person</button>
            </div>
            {data && <div className="tree-find"><TreeSearch people={data.people} onPick={(p) => pick(p.id)} placeholder="Find someone" more={missing.data?.people} onMore={toMissing} /></div>}
            <MoreMenu busy={busy} ready={!!data?.ready} url={data?.url} onSync={sync} onText={() => setAsText(true)} />
          </div>
        </div>
        <details className="tree-how">
          <summary><CircleHelp size={15} aria-hidden />How it works<ChevronDown size={15} aria-hidden className="tree-how-chev" /></summary>
          <ul>
            <li>{view === "all" ? "Everyone, one generation per row. Click or tap someone to see them and their close family." : "The person in the middle with their parents, partners and children. Click someone to put them in the middle."}</li>
            <li>Drag to move, pinch or scroll to zoom. A <span className="tree-how-far">name ↗</span> beside a family is someone drawn far away: click it to go there.</li>
            <li>To link two people, turn on Edit and drag from the knob under one to the other (or to an empty spot, to add someone new). Nothing is saved before you check it.</li>
            <li>The tree is kept in Gramps Web. This page shows a copy, read again every 5 minutes.</li>
          </ul>
        </details>
        {asText && <TreeFile onClose={() => setAsText(false)} onDone={() => { void reload(); }} />}
        {data?.problem && <Problem text={`The last copy failed: ${data.problem}`} />}
        {problem && <Problem text={problem} />}
        {error ? <Problem text={error} /> : !data ? <Skeleton height={560} /> : data.people.length === 0 ? (
          <div className="empty">{data.ready ? "The family tree is empty, or not copied yet." : "photoindex has no account in the family tree yet."}</div>
        ) : (
          <div className={`tree-layout${full && view === "all" ? " full" : ""}${start ? " picked" : ""}`} ref={layoutRef}>
            {view === "all"
              ? <TreeCanvas tree={data} main={start} onPick={pick} onChanged={reload} draw={draw} setDraw={setDraw} full={full} onFull={toggleFull} />
              : <Chart people={data.people} families={data.families ?? []} main={start} onPick={pick} />}
            {start
              ? <Side id={start} url={data.url} onPick={pick} people={data.people} tree={data} onSaved={reload} onClose={() => pick("")} onDraw={data.ready ? (d) => { show("all"); setDraw(d); } : undefined} />
              : <aside className="tree-side tree-help">
                  <UserRound size={28} aria-hidden className="tree-help-icon" />
                  <b>Pick someone</b>
                  <p className="note">Click a card on the tree, or find them with the search: what the tree says about them shows here, with their photos and what you can change.</p>
                  <p className="note">The ones not linked to anyone yet are in rows under the tree.</p>
                </aside>}
          </div>
        )}
        {data && <TreeChecks ready={data.ready} onPick={pick} onChanged={reload} />}
        {data && missing.data && <NotInTree data={missing.data} tree={data} openKey={openKey} setOpenKey={setOpenKey}
          onChanged={async () => { await Promise.all([reload(), missing.reload()]); }} />}
      </section>
    </main>
  );
}

/** The chart draws one father and one mother each: the family someone was born in (else the first that raised
 * them), their children the ones born to them; whoever raised or adopted them is in the side panel. */
export function chartRels(people: TreePerson[], families: TreeFamily[]) {
  const known = new Set(people.map((p) => p.id));
  const has = (id: string) => !!id && known.has(id);
  const bornIn = new Map<string, TreeFamily>();
  for (const f of families) {
    for (const c of f.children) {
      if (!has(c)) continue;
      const birth = !f.kinds[c] || f.kinds[c] === "Birth";
      const before = bornIn.get(c);
      if (!before || (birth && before.kinds[c] && before.kinds[c] !== "Birth")) bornIn.set(c, f);
    }
  }
  const rels = new Map(people.map((p) => [p.id, { parents: [] as string[], spouses: [] as string[], children: [] as string[] }]));
  for (const [child, f] of bornIn) {
    for (const parent of [f.father, f.mother]) {
      if (!has(parent)) continue;
      rels.get(child)!.parents.push(parent);
      rels.get(parent)!.children.push(child);
    }
  }
  for (const f of families) {
    if (!has(f.father) || !has(f.mother) || f.father === f.mother) continue;
    const a = rels.get(f.father)!, b = rels.get(f.mother)!;
    if (!a.spouses.includes(f.mother)) a.spouses.push(f.mother);
    if (!b.spouses.includes(f.father)) b.spouses.push(f.father);
  }
  return rels;
}

function Chart({ people, families, main, onPick }: { people: TreePerson[]; families: TreeFamily[]; main: string; onPick: (id: string) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<ReturnType<typeof f3.createChart> | null>(null);
  const pickRef = useRef(onPick);
  pickRef.current = onPick;
  const data = useMemo(() => { const rels = chartRels(people, families); return people.map((p) => ({
    id: p.id,
    data: { gender: p.sex as "M" | "F", name: p.name, years: years(p), state: p.state, face: p.face ?? null },
    rels: rels.get(p.id)!,
  })); }, [people, families]);
  useEffect(() => {
    if (!box.current) return;
    box.current.innerHTML = "";
    const made = f3.createChart(box.current, data)
      .setTransitionTime(700)
      .setCardXSpacing(230)
      .setCardYSpacing(150)
      .setShowSiblingsOfMain(true);
    made.setCardHtml()
      .setCardInnerHtmlCreator((d) => {
        const p = d.data.data as unknown as { name?: string; years?: string; state?: string; face?: number | null };
        // The other parent of a family with one: a card the chart adds, not someone of the tree.
        if (!p.name) return `<div class="card-inner tree-card tree-card-unknown"><span class="tree-card-none" aria-hidden="true">?</span><span class="tree-card-text"><b>Not in the tree</b><span>the other parent</span></span></div>`;
        const mark = p.state === "unsure" ? `<span class="name-mark">spelling not sure</span>` : p.state === "temporary" ? `<span class="name-mark">for now</span>` : "";
        return `<div class="card-inner tree-card">
          ${p.face ? `<img src="${faceSrc(p.face)}" alt="">` : `<span class="tree-card-none" aria-hidden="true">${esc(initials(p.name))}</span>`}
          <span class="tree-card-text"><b>${esc(p.name)}</b><span>${esc(p.years ?? "") || "&nbsp;"}</span>${mark}</span>
        </div>`;
      })
      .setOnCardClick((_e: MouseEvent, d: { data: { id: string; data: { name?: string } } }) => { if (d.data.data.name) pickRef.current(d.data.id); });
    made.updateMainId(main);
    // A phone: the person in the middle at a size to read, not the whole tree shrunk to fit.
    made.updateTree({ initial: true });
    if (small()) made.updateTree({ tree_position: "main_to_middle", scale: 0.9, transition_time: 0 });
    chart.current = made;
    return () => { if (box.current) box.current.innerHTML = ""; chart.current = null; };
  }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const made = chart.current;
    if (!made || !main) return;
    if (made.getMainDatum()?.id === main) return;
    made.updateMainId(main);
    made.updateTree(small() ? { tree_position: "main_to_middle", scale: 0.9 } : {});
  }, [main]);
  return <div className="f3 tree-chart" ref={box} />;
}

/** What the tree says about the person in the middle, and their photos. */
function Side({ id, url, onPick, people, onDraw, onClose, tree, onSaved }: { id: string; url: string; onPick: (id: string) => void; people: TreePerson[]; onDraw?: (d: Draw) => void; onClose?: () => void; tree: TreeData; onSaved: () => Promise<unknown> | void }) {
  const { data, error, reload } = useData<TreeDetail>(id ? `/tree/${id}` : null, 300_000);
  const [editing, setEditing] = useState(false);
  const [fixing, setFixing] = useState<"" | "merge" | "delete">("");
  if (error) return <aside className="tree-side"><Problem text={error} /></aside>;
  if (!data || data.id !== id) return <aside className="tree-side"><Skeleton height={300} /></aside>;
  return (
    <aside className="tree-side" aria-label={data.name}>
      <span className="tree-grab" aria-hidden />
      {onClose && <button className="icon-btn tree-side-close" aria-label="Close (Escape)" title="Close (Escape)" onClick={onClose}><X size={18} /></button>}
      <TreeProfile p={data} people={people} onPick={onPick} url={url} />
      <div className="tree-side-end">
        {data.key
          ? <a className="btn primary" href={`#/people/${data.key}`}><Images size={16} aria-hidden />Their photos</a>
          : <span className="note"><UserRound size={14} aria-hidden /> No photos linked yet. On the People page, open their group of faces and link it to {data.id}.</span>}
        <div className="tree-acts">
          {tree.ready && <button className="btn small" onClick={() => setEditing(true)}><PenLine size={15} aria-hidden />Edit</button>}
          {onDraw && <button className="btn small" onClick={() => onDraw({ from: data.id, to: "" })}><Link2 size={15} aria-hidden />Link to…</button>}
          {onDraw && <button className="btn small" onClick={() => onDraw({ from: data.id })}><UserPlus size={15} aria-hidden />Add relative</button>}
        </div>
        {editing && (
          <Modal title={`Edit ${data.name}`} onClose={() => setEditing(false)} wide>
            <AddToTree tree={tree} edit={data.id} name={data.name} onCancel={() => setEditing(false)} onTreeChanged={async () => { await onSaved(); reload(); }}
              onDone={async () => { setEditing(false); await onSaved(); reload(); }} />
          </Modal>
        )}
        {tree.ready && (
          <details className="tree-fix">
            <summary>Fix a mistake<ChevronDown size={14} aria-hidden /></summary>
            <div>
              <button className="btn small ghost" onClick={() => setFixing("merge")}><GitMerge size={15} aria-hidden />Same person as…</button>
              <button className="btn small ghost danger-text" onClick={() => setFixing("delete")}><Trash2 size={15} aria-hidden />Delete from the tree</button>
            </div>
          </details>
        )}
        {fixing === "merge" && <MergeDialog tree={tree} person={data.id} onClose={() => setFixing("")}
          onDone={async (kept) => { setFixing(""); await onSaved(); onPick(kept); }} />}
        {fixing === "delete" && <DeleteDialog tree={tree} person={data.id} onClose={() => setFixing("")}
          onDone={async () => { setFixing(""); await onSaved(); onClose ? onClose() : onPick(""); }} />}
      </div>
    </aside>
  );
}


/** Refresh, the text file and Gramps Web: used now and then, out of the way. */
function MoreMenu({ busy, ready, url, onSync, onText }: { busy: boolean; ready: boolean; url?: string; onSync: () => void; onText: () => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => setOpen(false));
  const then = (f: () => void) => () => { setOpen(false); f(); };
  return (
    <div className="menu tree-menu" ref={box}>
      <button className="btn" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
        {busy ? <RefreshCw size={16} aria-hidden className="spin" /> : <Ellipsis size={16} aria-hidden />}More</button>
      {open && (
        <div role="menu">
          <button role="menuitem" className="btn ghost" onClick={then(onSync)} disabled={busy || !ready}><RefreshCw size={16} aria-hidden />
            <span><b>Refresh from Gramps Web</b><small>It is read every 5 minutes anyway</small></span></button>
          <button role="menuitem" className="btn ghost" onClick={then(onText)} disabled={!ready}><FileText size={16} aria-hidden />
            <span><b>As a text file</b><small>Change many people at once, then import it back</small></span></button>
          {url && <a role="menuitem" className="btn ghost" href={url} target="_blank" rel="noreferrer noopener" onClick={() => setOpen(false)}><ExternalLink size={16} aria-hidden />
            <span><b>Open Gramps Web</b><small>The family tree itself</small></span></a>}
        </div>
      )}
    </div>
  );
}
