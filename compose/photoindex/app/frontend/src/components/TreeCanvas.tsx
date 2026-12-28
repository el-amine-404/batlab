import {
  Background, BaseEdge, ConnectionMode, Controls, EdgeLabelRenderer, Handle, MiniMap, Panel, Position, ReactFlow, ReactFlowProvider,
  getSmoothStepPath, useConnection, useNodesState, useReactFlow,
  type Connection, type Edge, type EdgeProps, type FinalConnectionState, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import dagre from "@dagrejs/dagre";
import { ArrowLeftRight, Check, CircleHelp, Heart, Images, Info, PenLine, Plus, Scissors, Tags, TriangleAlert, UserPlus, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Avatar, TreeSearch, years, type TreeData, type TreeFamily, type TreePerson } from "@/components/TreeBits";
import { AddToTree, ICON, KINDS, TYPES, words, type Relation } from "@/components/TreeForm";
import { ApiError, post } from "@/lib/api";

// The whole family tree on one canvas: everyone, by generation, the lines between them named. With Edit on, a
// line drawn from the knob under someone to another person links the two (after a check, as the form does);
// drawn to an empty spot, it adds someone new related to them. Lines are not taken away here: in Gramps Web.

const W = 196, H = 58, DOT = 18;
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

type PersonData = { p: TreePerson; on: boolean; dim: boolean; editing: boolean };
type FamilyData = { f: TreeFamily; on: boolean; dim: boolean };
type LabelData = { label: string; show: boolean; on: boolean; end: "source" | "target"; person?: string; family?: string };
type MissingData = { f: TreeFamily; slot: "father" | "mother"; dim: boolean; canAdd: boolean; onAdd: () => void };
type MissingNode = Node<MissingData, "missing">;
type PersonNode = Node<PersonData, "person">;
type FamilyNode = Node<FamilyData, "family">;
type Shown = PersonNode | FamilyNode | MissingNode | Node<{ text: string }, "note">;
type Line = Edge<LabelData, "line">;

const couple = (type: string, sex: string) =>
  type === "Unmarried" || type === "Civil Union" ? "partner" : sex === "F" ? "wife" : sex === "M" ? "husband" : "husband or wife";
const offspring = (sex: string, kind?: string) =>
  `${kind && kind !== "Birth" ? `${kind.toLowerCase()} ` : ""}${sex === "F" ? "daughter" : sex === "M" ? "son" : "child"}`;

/** Where everyone goes: dagre by generation (parents, a dot for their family, their children); people with no
 * relation in the tree in rows under it, so no one is left out. */
function layout(people: TreePerson[], families: TreeFamily[]) {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "TB", nodesep: 26, ranksep: 46, marginx: 30, marginy: 30 });
  g.setDefaultEdgeLabel(() => ({}));
  const known = new Set(people.map((p) => p.id));
  const used = families.filter((f) => [f.father, f.mother, ...f.children].filter((id) => id && known.has(id)).length >= 2);
  const linked = new Set(used.flatMap((f) => [f.father, f.mother, ...f.children]).filter((id) => id && known.has(id)));
  for (const id of linked) g.setNode(id, { width: W, height: H });
  // A family with children and a parent not known: a card in that parent's place, so the couple still reads as one.
  const missing: { id: string; f: TreeFamily; slot: "father" | "mother" }[] = [];
  for (const f of used) {
    g.setNode(`fam:${f.id}`, { width: DOT, height: DOT });
    if (f.children.some((c) => known.has(c))) for (const slot of ["father", "mother"] as const) {
      if (f[slot] && known.has(f[slot])) continue;
      const id = `missing:${slot}:${f.id}`;
      missing.push({ id, f, slot });
      g.setNode(id, { width: W, height: H });
      g.setEdge(id, `fam:${f.id}`, { weight: 3, minlen: 1 });
    }
    for (const parent of [f.father, f.mother]) if (parent && known.has(parent)) g.setEdge(parent, `fam:${f.id}`, { weight: 3, minlen: 1 });
    for (const child of f.children) if (known.has(child)) g.setEdge(`fam:${f.id}`, child, { weight: 2, minlen: 1 });
  }
  dagre.layout(g);
  const at: Record<string, { x: number; y: number }> = {};
  let right = 0, bottom = 0;
  for (const id of g.nodes()) {
    const n = g.node(id);
    const w = id.startsWith("fam:") ? DOT : W, h = id.startsWith("fam:") ? DOT : H; // people and missing cards: W x H
    at[id] = { x: n.x - w / 2, y: n.y - h / 2 };
    right = Math.max(right, n.x + w / 2);
    bottom = Math.max(bottom, n.y + h / 2);
  }
  const alone = people.filter((p) => !linked.has(p.id)).sort((a, b) => a.name.localeCompare(b.name));
  const columns = Math.max(4, Math.floor(Math.max(right, 900) / (W + 20)));
  const top = (linked.size ? bottom : 0) + 90;
  alone.forEach((p, i) => { at[p.id] = { x: 30 + (i % columns) * (W + 20), y: top + Math.floor(i / columns) * (H + 20) }; });
  return { at, used, missing, alone: alone.length, aloneTop: top - 40 };
}

function PersonCard({ id, data }: NodeProps<PersonNode>) {
  const { p, on, dim, editing } = data;
  const connection = useConnection();
  // While a line is being drawn, the whole card takes it (not only a small dot).
  const target = connection.inProgress && connection.fromNode.id !== id;
  return (
    <div className={`fc-person sex-${p.sex}${on ? " on" : ""}${dim ? " dim" : ""}${target ? " drop" : ""}`} title={p.hint || p.id}>
      <Handle type="target" position={Position.Top} className={target ? "fc-in full" : "fc-in"} isConnectableStart={false} isConnectable={editing} />
      <Avatar face={p.face} name={p.name} sex={p.sex} size={38} />
      <span className="fc-text">
        <b>{p.name}</b>
        <span>{years(p) || p.id}{p.key ? <Images size={11} aria-label="has photos" /> : null}</span>
      </span>
      <Handle type="source" position={Position.Bottom} className="fc-out" isConnectable={editing} aria-label={`Draw a line from ${p.name}`}>
        {editing && <Plus size={11} aria-hidden />}
      </Handle>
    </div>
  );
}

function FamilyDot({ data }: NodeProps<FamilyNode>) {
  const married = data.f.type === "Married" || data.f.type === "Civil Union";
  return (
    <div className={`fc-family${data.on ? " on" : ""}${data.dim ? " dim" : ""}`} title={`${data.f.type || "Couple"}, ${data.f.id}`}>
      <Handle type="target" position={Position.Top} isConnectable={false} />
      {married ? <Heart size={10} aria-hidden /> : null}
      <Handle type="source" position={Position.Bottom} isConnectable={false} />
    </div>
  );
}

function MissingCard({ data }: NodeProps<MissingNode>) {
  const word = data.slot === "father" ? "Father" : "Mother";
  return (
    <div className={`fc-person fc-missing${data.dim ? " dim" : ""}`} title={`${word} not in the tree yet (family ${data.f.id})`}>
      <Handle type="target" position={Position.Top} isConnectable={false} />
      <span className="fc-missing-face" aria-hidden><CircleHelp size={20} /></span>
      <span className="fc-text"><b>{word} not known</b>
        {data.canAdd ? <button className="fc-missing-add nodrag" onClick={(e) => { e.stopPropagation(); data.onAdd(); }}>Add {data.slot === "father" ? "him" : "her"}</button> : <span>not in the tree yet</span>}
      </span>
      <Handle type="source" position={Position.Bottom} isConnectable={false} />
    </div>
  );
}

function NoteNode({ data }: NodeProps<Node<{ text: string }, "note">>) {
  return <div className="fc-note">{data.text}</div>;
}

function NamedLine({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data }: EdgeProps<Line>) {
  const [path] = getSmoothStepPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, borderRadius: 10 });
  const x = data?.end === "target" ? targetX : sourceX;
  const y = data?.end === "target" ? targetY - 15 : sourceY + 15;
  return (
    <>
      <BaseEdge id={id} path={path} className={`fc-line${data?.on ? " on" : ""}`} />
      {data?.show && (
        <EdgeLabelRenderer>
          <div className={`fc-label${data.on ? " on" : ""}`} style={{ transform: `translate(-50%, -50%) translate(${x}px, ${y}px)` }}>{data.label}</div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

const nodeTypes = { person: PersonCard, family: FamilyDot, missing: MissingCard, note: NoteNode };
const edgeTypes = { line: NamedLine };

/** A line being made: from someone to someone (to "" asks who), or with no one at the end, someone new. */
export type Draw = { from: string; to?: string; guess?: Relation; preset?: Relation; title?: string };

export function TreeCanvas(props: { tree: TreeData; main: string; onPick: (id: string) => void; onChanged: () => Promise<void> | void; draw: Draw | null; setDraw: (d: Draw | null) => void }) {
  return <ReactFlowProvider><Canvas {...props} /></ReactFlowProvider>;
}

function Canvas({ tree, main, onPick, onChanged, draw, setDraw }: { tree: TreeData; main: string; onPick: (id: string) => void; onChanged: () => Promise<void> | void; draw: Draw | null; setDraw: (d: Draw | null) => void }) {
  const families = tree.families ?? [];
  const byId = useMemo(() => new Map(tree.people.map((p) => [p.id, p])), [tree.people]);
  const placed = useMemo(() => layout(tree.people, families), [tree.people, families]); // eslint-disable-line react-hooks/exhaustive-deps
  const [editing, setEditing] = useState(false);
  const [named, setNamed] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [cut, setCut] = useState<{ person: string; family: string } | null>(null);
  const flow = useReactFlow();
  // Opened on someone (#/tree/I0003): straight to them, not first the whole tree shrunk to fit.
  const openedOn = useRef(main).current;
  const [nodes, setNodes, onNodesChange] = useNodesState<Shown>([]);

  // Anyone drawn where the layout put them (again after each copy: a card moved by hand goes back).
  useEffect(() => {
    const made: Shown[] = [];
    for (const p of tree.people) made.push({ id: p.id, type: "person", position: placed.at[p.id], data: { p, on: false, dim: false, editing: false }, width: W, height: H });
    for (const f of placed.used) made.push({ id: `fam:${f.id}`, type: "family", position: placed.at[`fam:${f.id}`], data: { f, on: false, dim: false }, width: DOT, height: DOT, selectable: false, draggable: false, focusable: false });
    for (const m of placed.missing) made.push({ id: m.id, type: "missing", position: placed.at[m.id], data: { f: m.f, slot: m.slot, dim: false, canAdd: false, onAdd: () => {} }, width: W, height: H, selectable: false, focusable: false });
    if (placed.alone) made.push({ id: "note:alone", type: "note", position: { x: 30, y: placed.aloneTop }, data: { text: `Not linked to anyone yet (${placed.alone}): turn on Edit and draw a line from them` }, selectable: false, draggable: false, focusable: false });
    setNodes(made);
  }, [placed, tree.people, setNodes]);

  // The person picked, their family close around them, and the lines between them named from where they stand.
  const near = useMemo(() => {
    const p = byId.get(main);
    if (!p) return null;
    const mine = families.filter((f) => f.father === main || f.mother === main || f.children.includes(main));
    const people = new Set([main, ...mine.flatMap((f) => [f.father, f.mother, ...f.children]).filter(Boolean)]);
    return { p, families: new Set(mine.map((f) => f.id)), people };
  }, [byId, families, main]);

  const shown = useMemo(() => nodes.map((n) => {
    if (n.type === "person") {
      const d = n.data as PersonData;
      return { ...n, selected: n.id === main, data: { ...d, editing, on: n.id === main, dim: !!near && !near.people.has(n.id) } };
    }
    if (n.type === "family") {
      const d = n.data as FamilyData;
      return { ...n, data: { ...d, on: !!near?.families.has(d.f.id), dim: !!near && !near.families.has(d.f.id) } };
    }
    if (n.type === "missing") {
      const d = n.data as MissingData;
      const known = d.f[d.slot === "father" ? "mother" : "father"];
      const kids = d.f.children.map((c) => byId.get(c)?.name).filter(Boolean) as string[];
      const onAdd = () => setDraw(known
        ? { from: known, preset: "spouse", title: `Add the ${d.slot} of ${kids.join(" and ")}` }
        : { from: d.f.children[0], preset: "child", title: `Add the ${d.slot} of ${kids.join(" and ")}` });
      return { ...n, data: { ...d, dim: !!near && !near.families.has(d.f.id), canAdd: tree.ready, onAdd } };
    }
    return n;
  }), [nodes, main, near, editing, byId, tree.ready, setDraw]);

  const edges = useMemo(() => {
    const out: Line[] = [];
    for (const f of placed.used) {
      const on = !!near?.families.has(f.id);
      const asChild = on && f.children.includes(main);
      for (const parent of [f.father, f.mother]) {
        const p = parent && byId.get(parent);
        if (!p) continue;
        // Seen from their child, a parent is father or mother; seen from anyone else, husband or wife.
        // Seen from their child, or alone in their family (no partner known): father or mother.
        const parentWord = p.sex === "F" ? "mother" : p.sex === "M" ? "father" : "parent";
        const label = asChild || !(f.father && f.mother) ? parentWord : couple(f.type, p.sex);
        out.push({ id: `${parent}>${f.id}`, source: parent, target: `fam:${f.id}`, type: "line", data: { label, on, show: named || on, end: "source", person: parent, family: f.id } });
      }
      for (const child of f.children) {
        const c = byId.get(child);
        if (!c) continue;
        const label = asChild && child !== main ? (c.sex === "F" ? "sister" : c.sex === "M" ? "brother" : "brother or sister") : offspring(c.sex, f.kinds[child]);
        out.push({ id: `${f.id}>${child}`, source: `fam:${f.id}`, target: child, type: "line", data: { label, on, show: named || on, end: "target", person: child, family: f.id } });
      }
    }
    for (const m of placed.missing) out.push({ id: `${m.id}>`, source: m.id, target: `fam:${m.f.id}`, type: "line", className: "fc-line-missing", data: { label: "", on: false, show: false, end: "source" } });
    return out;
  }, [placed, byId, near, main, named]);

  // Picked from the search or the side: brought to the middle, at a size to read.
  const last = useRef("");
  useEffect(() => {
    if (!main || main === last.current || !placed.at[main]) return;
    last.current = main;
    const { x, y } = placed.at[main];
    window.setTimeout(() => flow.setCenter(x + W / 2, y + H / 2, { zoom: Math.max(flow.getZoom(), 0.85), duration: openedOn === main ? 0 : 450 }), 120);
  }, [main, placed, flow]);

  const connect = (c: Connection) => {
    if (!c.source || !c.target || c.source === c.target || c.target.startsWith("fam:")) return;
    const a = placed.at[c.source], b = placed.at[c.target];
    // A first guess from where the two are: the other lower down, their child; higher up, their parent.
    const guess: Relation = !a || !b || Math.abs(a.y - b.y) < H ? "spouse" : b.y > a.y ? "parent" : "child";
    setDraw({ from: c.source, to: c.target, guess });
  };
  const ended = (_e: MouseEvent | TouchEvent, state: FinalConnectionState) => {
    if (!state.isValid && state.fromNode && !state.toNode && !state.fromNode.id.startsWith("fam:")) setDraw({ from: state.fromNode.id });
  };

  const done = async (text: string, select?: string) => {
    setDraw(null);
    setSaved(text);
    await onChanged();
    if (select) onPick(select);
  };

  return (
    <div className={`fc-wrap${editing ? " editing" : ""}`} onKeyDown={(e) => { if (e.key === "Escape" && main && !draw && !cut) onPick(""); }}>
      <ReactFlow<Shown, Line>
        nodes={shown} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes} onNodesChange={onNodesChange}
        onNodeClick={(_e, n) => n.type === "person" && onPick(n.id)} onPaneClick={() => { setSaved(null); onPick(""); }}
        onEdgeClick={(_e, edge) => { if (editing && edge.data?.person && edge.data.family) setCut({ person: edge.data.person, family: edge.data.family }); }}
        onConnect={connect} onConnectEnd={ended} connectionMode={ConnectionMode.Strict} connectionRadius={36}
        nodesConnectable={editing} edgesFocusable={false} elementsSelectable fitView={!openedOn} fitViewOptions={{ padding: 0.08, maxZoom: 1 }}
        minZoom={0.15} maxZoom={2} proOptions={{ hideAttribution: true }} forceColorMode={matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"}
        deleteKeyCode={null} selectionKeyCode={null} multiSelectionKeyCode={null}
      >
        <Background gap={22} size={1} />
        <Controls showInteractive={false} position="bottom-left" />
        <MiniMap pannable zoomable position="bottom-right" nodeStrokeWidth={2} className="fc-minimap"
          nodeColor={(n) => (n.type === "family" ? "transparent" : n.id === main ? "var(--acc)" : (n.data as PersonData).p?.sex === "F" ? "#c86f97" : (n.data as PersonData).p?.sex === "M" ? "#4f8fd6" : "#8a8f98")} />
        <Panel position="top-left" className="fc-tools">
          <button className={`btn small${editing ? " primary" : ""}`} aria-pressed={editing} onClick={() => setEditing(!editing)} disabled={!tree.ready}>
            <PenLine size={14} aria-hidden />{editing ? "Editing: on" : "Edit"}</button>
          <button className="btn small" onClick={() => setDraw({ from: "" })} disabled={!tree.ready}><UserPlus size={14} aria-hidden />Add someone</button>
          <button className={`btn small${named ? " primary" : ""}`} aria-pressed={named} onClick={() => setNamed(!named)}><Tags size={14} aria-hidden />Name every line</button>
          {editing && (
            <p className="fc-hint">
              <Info size={14} aria-hidden /><span>Drag from the <span className="fc-knob" aria-hidden><Plus size={9} /></span> under someone to another person to link them, or to an empty spot to add someone new. Click a line to take it away. Nothing is saved before you check it.</span>
            </p>
          )}
        </Panel>
        {saved ? <Panel position="bottom-center" className="fc-saved" role="status"><Check size={14} aria-hidden />{saved}<button className="icon-btn" aria-label="Close" onClick={() => setSaved(null)}><X size={14} /></button></Panel> : null}
      </ReactFlow>
      {draw && draw.to !== undefined && byId.get(draw.from) && (
        <LinkDialog tree={tree} from={byId.get(draw.from)!} to={byId.get(draw.to)} guess={draw.guess} onClose={() => setDraw(null)} onSaved={(t) => done(t, draw.from)} />
      )}
      {draw && draw.to === undefined && (
        <NewDialog tree={tree} from={byId.get(draw.from)} preset={draw.preset} title={draw.title} onClose={() => setDraw(null)} onSaved={(t, id) => done(t, id)} />
      )}
      {cut && byId.get(cut.person) && (
        <CutDialog person={byId.get(cut.person)!} family={cut.family} onClose={() => setCut(null)} onSaved={(t) => { setCut(null); done(t, cut.person); }} />
      )}
    </div>
  );
}

/** A dialog over the page: Escape or the cross closes it. */
function Modal({ title, onClose, wide, children }: { title: string; onClose: () => void; wide?: boolean; children: React.ReactNode }) {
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

type Plan = { steps: string[]; warnings: string[]; done: boolean; changed?: boolean; question: { text: string; options: { value: string; label: string }[]; link: number } | null };

/** Two people of the tree: what one is to the other, checked against the tree, then saved. */
function LinkDialog({ tree, from, to, guess, onClose, onSaved }: { tree: TreeData; from: TreePerson; to?: TreePerson; guess?: Relation; onClose: () => void; onSaved: (text: string) => void }) {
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

/** Someone new: first what they are to the person the line came from, then the add form with that filled in. */
function NewDialog({ tree, from, preset, title, onClose, onSaved }: { tree: TreeData; from?: TreePerson; preset?: Relation; title?: string; onClose: () => void; onSaved: (text: string, id: string) => void }) {
  const [relation, setRelation] = useState<Relation | null>(preset ?? null);
  const asked = !!from && relation === null;
  // The new person is the child, parent… of the first: words for "their child" read from the first one.
  const TO_NEW: [Relation, string][] = [["child", "Their child"], ["parent", "Their father or mother"], ["spouse", "Their husband or wife"], ["sibling", "Their brother or sister"]];
  return (
    <Modal title={title ?? (from ? `Someone new, related to ${from.name}` : "Add someone to the family tree")} onClose={onClose} wide>
      {asked ? (
        <div className="fc-new">
          <p>Who is the new person to <b>{from!.name}</b>?</p>
          <div className="fc-new-options">
            {TO_NEW.map(([r, label]) => {
              const Icon = ICON[r];
              return <button key={r} className="btn" onClick={() => setRelation(r)}><Icon size={16} aria-hidden />{label}</button>;
            })}
          </div>
        </div>
      ) : (
        <AddToTree tree={tree} onCancel={onClose}
          relate={from && relation ? { relation, of: [{ id: from.id, name: from.name, sex: from.sex, birth_year: from.birth_year, hint: from.hint, state: from.state }] } : undefined}
          onDone={(id) => onSaved(`Added ${id} to the family tree.`, id)} />
      )}
    </Modal>
  );
}

/** Taking a line away: someone out of one family (no longer the child, or the partner, there). Said first. */
function CutDialog({ person, family, onClose, onSaved }: { person: TreePerson; family: string; onClose: () => void; onSaved: (text: string) => void }) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const send = async (confirm: boolean) => {
    setBusy(true);
    setProblem(null);
    try {
      const answer = await post<Plan>("/tree-unlink", { person: person.id, family, confirm, seen: plan?.steps });
      if (answer.done) { onSaved(answer.steps.join(" ")); return; }
      setPlan(answer);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  useEffect(() => { send(false); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Modal title="Take this line away" onClose={onClose}>
      <div className="fc-link">
        {problem && <p className="tf-error" role="alert"><TriangleAlert size={15} aria-hidden />{problem}</p>}
        {!plan && !problem && <p className="note">Checking…</p>}
        {plan && (
          <div className="tf-plan" aria-live="polite">
            {plan.changed && <p className="tf-warn"><TriangleAlert size={15} aria-hidden />The family tree changed since you looked: this is what it would do now. Check it again.</p>}
            <b>This is what will change</b>
            <ul>{plan.steps.map((s) => <li key={s}>{s}</li>)}</ul>
            <p className="note">Nobody is deleted, only this link. It can be undone in Gramps Web (Revisions), or by drawing the line again.</p>
          </div>
        )}
        <div className="fc-actions">
          {plan && <button className="btn danger" disabled={busy} onClick={() => send(true)}><Scissors size={16} aria-hidden />{busy ? "Saving…" : "Take it away"}</button>}
          <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
        </div>
      </div>
    </Modal>
  );
}
