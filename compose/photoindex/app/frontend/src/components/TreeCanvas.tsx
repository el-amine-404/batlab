import {
  Background, BaseEdge, ConnectionMode, Controls, EdgeLabelRenderer, Handle, MiniMap, Panel, Position, ReactFlow, ReactFlowProvider,
  getSmoothStepPath, useConnection, useNodesState, useReactFlow,
  type Connection, type Edge, type EdgeProps, type FinalConnectionState, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { ArrowUpRight, Check, CircleHelp, LayoutGrid, Rows3, Heart, Images, Info, Maximize2, Minimize2, PenLine, Plus, Scissors, Tags, TriangleAlert, UserPlus, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Avatar, years, type TreeData, type TreeFamily, type TreePerson } from "@/components/TreeBits";
import { AddToTree, ICON, type Relation } from "@/components/TreeForm";
import { LinkDialog, Modal, type Plan } from "@/components/TreeLink";

export { Modal };
import { ApiError, post } from "@/lib/api";

// The whole family tree on one canvas: everyone, by generation, the lines between them named. With Edit on, a
// line drawn from the knob under someone to another person links the two (after a check, as the form does);
// drawn to an empty spot, it adds someone new related to them. Lines are not taken away here: in Gramps Web.

const W = 196, H = 58, DOT = 18;
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

type PersonData = { p: TreePerson; on: boolean; dim: boolean; editing: boolean; far?: string };
type JumpData = { text: string; title: string; to: string; dim: boolean };
type JumpNode = Node<JumpData, "jump">;
type FamilyData = { f: TreeFamily; on: boolean; dim: boolean };
type LabelData = { label: string; show: boolean; on: boolean; end: "source" | "target"; person?: string; family?: string; bus?: number; sdx?: number; tdx?: number };
type MissingData = { f: TreeFamily; slot: "father" | "mother"; dim: boolean; canAdd: boolean; onAdd: () => void };
type MissingNode = Node<MissingData, "missing">;
type PersonNode = Node<PersonData, "person">;
type FamilyNode = Node<FamilyData, "family">;
type GenNode = Node<{ g: Generation; width: number }, "gen">;
type Shown = PersonNode | FamilyNode | MissingNode | GenNode | JumpNode | Node<{ text: string }, "note">;
type Line = Edge<LabelData, "line">;

const couple = (type: string, sex: string) =>
  type === "Unmarried" || type === "Civil Union" ? "partner" : sex === "F" ? "wife" : sex === "M" ? "husband" : "husband or wife";
const offspring = (sex: string, kind?: string) =>
  `${kind && kind !== "Birth" ? `${kind.toLowerCase()} ` : ""}${sex === "F" ? "daughter" : sex === "M" ? "son" : "child"}`;

// A line longer than this across the canvas (someone married into a branch far away) is drawn only while one
// of its two is picked; else a link beside the family says who it is, and a mark on their card that it is far.
const FAR = 1200;
const GAP_COUPLE = 22, GAP_SIB = 26, GAP_GROUP = 60, GAP_TREE = 120, ROW = H + 124, GUTTER = 130;
// Between two rows each family has its own height (a lane) for its across line, so no two lines run on one
// another: lanes LANE apart, at most LANES a side of the family dot (more wrap round, rarely).
const LANE = 8, LANES = 5;
const born = (p?: TreePerson) => p?.birth_year ?? 9999;

type Block = { members: string[]; groups: { f: TreeFamily; kids: Block[] }[] };
type Missing = { id: string; f: TreeFamily; slot: "father" | "mother" };
export type Generation = { n: number; y: number; from: number | null; to: number | null };

/** Where everyone goes, as a family tree is drawn by hand: each generation a row; a couple side by side (a card
 * for a parent not known); their children in a row under them, oldest first, each child's own family under that
 * child, so a branch never crosses another. Someone married in is beside their partner. People with no relation
 * in the tree are in rows under it. */
function layout(people: TreePerson[], families: TreeFamily[]) {
  const known = new Map(people.map((p) => [p.id, p]));
  const has = (id: string) => !!id && known.has(id);
  const used = families.filter((f) => [f.father, f.mother, ...f.children].filter(has).length >= 2);
  const asParent = new Map<string, TreeFamily[]>(), asChild = new Map<string, TreeFamily[]>();
  for (const f of used) {
    for (const parent of [f.father, f.mother]) if (has(parent)) asParent.set(parent, [...(asParent.get(parent) ?? []), f]);
    for (const child of f.children) if (has(child)) asChild.set(child, [...(asChild.get(child) ?? []), f]);
  }
  const linked = new Set(used.flatMap((f) => [f.father, f.mother, ...f.children]).filter(has));

  // Generations: a child one row under their parents, a couple on one row (pushed down, never up, to agree).
  // Families that married across generations (a man and his wife's aunt's line) can't all agree so: then a
  // child is only somewhere under their parents (loose), and parents come down to just above their children,
  // a couple side by side where that still holds. A family that can't agree even so (someone the child of their
  // own brother, or of their grandchild) would push for ever: it is left out of the rows, and said (conflicts),
  // so that its wrong line can be taken away.
  const gen = new Map<string, number>();
  const g = (id: string) => gen.get(id) ?? 0;
  const conflicts: TreeFamily[] = [];
  const settle = (fams: TreeFamily[], loose: boolean) => {
    gen.clear();
    for (const id of linked) gen.set(id, 0);
    for (let round = 0; round < linked.size + 2; round++) {
      let moved = false;
      for (const f of fams) {
        const parents = [f.father, f.mother].filter(has), kids = f.children.filter(has);
        const row = loose && parents.length ? Math.max(...parents.map(g))
          : Math.max(...parents.map(g), ...kids.map((k) => g(k) - 1), parents.length ? 0 : -Infinity);
        if (!loose) for (const p of parents) if (g(p) < row) { gen.set(p, row); moved = true; }
        for (const k of kids) if (g(k) < row + 1) { gen.set(k, row + 1); moved = true; }
      }
      if (!moved) return true;
    }
    return false;
  };
  const lower = (fams: TreeFamily[]) => {
    const kidsOf = new Map<string, string[]>(), partnersOf = new Map<string, string[]>();
    for (const f of fams) {
      const parents = [f.father, f.mother].filter(has), kids = f.children.filter(has);
      for (const p of parents) {
        kidsOf.set(p, [...(kidsOf.get(p) ?? []), ...kids]);
        partnersOf.set(p, [...(partnersOf.get(p) ?? []), ...parents.filter((o) => o !== p)]);
      }
    }
    for (let round = 0; round < linked.size + 2; round++) {
      let moved = false;
      for (const [p, kids] of kidsOf) {
        const to = kids.length ? Math.min(...kids.map(g)) - 1 : Math.max(g(p), ...(partnersOf.get(p) ?? []).map(g));
        if (to > g(p)) { gen.set(p, to); moved = true; }
      }
      if (!moved) return;
    }
  };
  if (!settle(used, false)) {
    if (settle(used, true)) lower(used);
    else {
      // Oldest families first (F0001, F0002…): the one that makes it loop is the newer line, most likely the slip.
      const kept: TreeFamily[] = [];
      for (const f of [...used].sort((a, b) => a.id.localeCompare(b.id, undefined, { numeric: true }))) {
        if (settle([...kept, f], true)) kept.push(f);
        else conflicts.push(f);
      }
      settle(kept, true);
      lower(kept);
    }
  }
  const lowest = Math.min(0, ...gen.values());
  for (const [id, v] of gen) gen.set(id, v - lowest);

  const placed = new Set<string>(), usedFam = new Set<string>(), missing: Missing[] = [], missingGen = new Map<string, number>();
  const build = (first: string[], start: TreeFamily[]): Block => {
    const members = [...first];
    first.forEach((m) => placed.add(m));
    const queue = [...start, ...first.flatMap((m) => asParent.get(m) ?? [])];
    const groups: Block["groups"] = [];
    for (let i = 0; i < queue.length; i++) {
      const f = queue[i];
      if (usedFam.has(f.id)) continue;
      usedFam.add(f.id);
      for (const slot of ["father", "mother"] as const) {
        const id = f[slot];
        if (has(id)) {
          if (placed.has(id)) continue;
          placed.add(id);
          // The partner of the first family left of the one the block is for, the next ones right.
          if (groups.length === 0 && slot === "father") members.unshift(id); else members.push(id);
          queue.push(...(asParent.get(id) ?? []));
        } else if (f.children.some(has)) {
          const mid = `missing:${slot}:${f.id}`;
          missing.push({ id: mid, f, slot });
          missingGen.set(mid, Math.max(...f.children.filter(has).map((c) => g(c) - 1), ...[f.father, f.mother].filter(has).map(g)));
          if (slot === "father") members.unshift(mid); else members.push(mid);
        }
      }
      groups.push({ f, kids: [] });
    }
    for (const group of groups) {
      const kids = group.f.children.filter((c) => has(c) && !placed.has(c)).sort((a, b) => born(known.get(a)) - born(known.get(b)) || known.get(a)!.name.localeCompare(known.get(b)!.name));
      for (const c of kids) if (!placed.has(c)) group.kids.push(build([c], []));
    }
    return { members, groups };
  };
  // The oldest first, and the biggest family: the tree grows from them; anyone not reached starts a tree of their own.
  const size = (id: string) => (asParent.get(id) ?? []).reduce((n, f) => n + f.children.length, 0);
  const roots = [...linked].filter((id) => !(asChild.get(id) ?? []).some((f) => has(f.father) || has(f.mother)))
    .sort((a, b) => g(a) - g(b) || size(b) - size(a) || born(known.get(a)) - born(known.get(b)));
  const trees: Block[] = [];
  for (const r of roots) {
    if (placed.has(r)) continue;
    // Brothers and sisters whose parents are not in the tree: their family, both parents not known, above them.
    const orphan = (asChild.get(r) ?? []).find((f) => !usedFam.has(f.id));
    trees.push(orphan ? build([], [orphan]) : build([r], []));
  }
  for (const id of linked) if (!placed.has(id)) trees.push(build([id], []));

  // Each branch is put as close to the one before as their rows allow (a tidy tree): a branch is only as wide,
  // row by row, as the people in that row, so a small family tucks in under a wide one's empty side.
  const rowOf = (id: string) => (id.startsWith("missing:") ? missingGen.get(id) ?? 0 : g(id));
  type Laid = { pos: Map<string, number>; cont: Map<number, [number, number]> };
  const widen = (cont: Laid["cont"], row: number, l: number, r: number) => {
    const e = cont.get(row);
    cont.set(row, e ? [Math.min(e[0], l), Math.max(e[1], r)] : [l, r]);
  };
  // The shift that puts `next` right of `laid` with `gap` between them in every row both have.
  const beside = (laid: Laid, next: Laid, gap: number) => {
    let shift = -Infinity;
    for (const [row, [l]] of next.cont) { const e = laid.cont.get(row); if (e) shift = Math.max(shift, e[1] + gap - l); }
    if (shift === -Infinity) {
      const right = Math.max(...[...laid.cont.values()].map((v) => v[1])), left = Math.min(...[...next.cont.values()].map((v) => v[0]));
      shift = right + gap - left;
    }
    return shift;
  };
  const join = (into: Laid, add: Laid, shift: number) => {
    for (const [id, x] of add.pos) into.pos.set(id, x + shift);
    for (const [row, [l, r]] of add.cont) widen(into.cont, row, l + shift, r + shift);
  };
  const lay = (b: Block): Laid => {
    const out: Laid = { pos: new Map(), cont: new Map() };
    let kidsL = Infinity, kidsR = -Infinity, any = false;
    for (const group of b.groups) {
      group.kids.forEach((k, i) => {
        const sub = lay(k);
        const shift = any ? beside(out, sub, i === 0 ? GAP_GROUP : GAP_SIB) : 0;
        join(out, sub, shift);
        any = true;
        for (const m of k.members) { const x = out.pos.get(m)!; kidsL = Math.min(kidsL, x); kidsR = Math.max(kidsR, x + W); }
      });
    }
    const bw = b.members.length * W + Math.max(0, b.members.length - 1) * GAP_COUPLE;
    let start = any ? (kidsL + kidsR) / 2 - bw / 2 : 0;
    // A couple whose row their children's branch already uses there (married across generations): beside it.
    for (let tries = 0; tries < 50; tries++) {
      const clash = b.members.map((m, i) => ({ row: rowOf(m), x: start + i * (W + GAP_COUPLE) }))
        .map(({ row, x }) => { const e = out.cont.get(row); return e && x < e[1] + GAP_SIB && e[0] - GAP_SIB < x + W ? e[1] + GAP_SIB - x : 0; });
      const push = Math.max(0, ...clash);
      if (!push) break;
      start += push;
    }
    b.members.forEach((m, i) => {
      const x = start + i * (W + GAP_COUPLE);
      out.pos.set(m, x);
      widen(out.cont, rowOf(m), x, x + W);
    });
    return out;
  };
  const all: Laid = { pos: new Map(), cont: new Map() };
  trees.forEach((t, i) => { const laid = lay(t); join(all, laid, i ? beside(all, laid, GAP_TREE) : 0); });
  const minX = Math.min(0, ...[...all.cont.values()].map((v) => v[0]));
  const at: Record<string, { x: number; y: number }> = {};
  // Parents not known of the eldest are a row above the first generation: all rows go down one then.
  const shift = -Math.min(0, ...missingGen.values());
  for (const [id, x] of all.pos) at[id] = { x: GUTTER + x - minX, y: (rowOf(id) + shift) * ROW };
  const left = Math.max(0, ...[...all.cont.values()].map((v) => v[1])) - minX + GAP_TREE;

  // Each family's dot: under the middle of its two parents, halfway to the children's row.
  for (const f of used) {
    const ends = (["father", "mother"] as const).map((slot) => at[has(f[slot]) ? f[slot] : `missing:${slot}:${f.id}`]).filter(Boolean);
    const kids = f.children.filter(has).map((c) => at[c]).filter(Boolean);
    const xs = ends.length ? ends : kids;
    const x = xs.reduce((n, p) => n + p.x + W / 2, 0) / Math.max(1, xs.length);
    const y = ends.length ? Math.max(...ends.map((p) => p.y)) + H + (ROW - H) / 2 : Math.min(...kids.map((p) => p.y)) - (ROW - H) / 2;
    at[`fam:${f.id}`] = { x: x - DOT / 2, y: y - DOT / 2 };
  }

  const rows = Math.max(-1, ...[...linked].map(g)) + shift;
  const right = Math.max(GUTTER + left - GAP_TREE, 900);
  const generations: Generation[] = Array.from({ length: rows + 1 }, (_, n) => {
    const years = [...linked].filter((id) => g(id) + shift === n).map((id) => known.get(id)!.birth_year).filter((y): y is number => !!y);
    return { n, y: n * ROW, from: years.length ? Math.min(...years) : null, to: years.length ? Math.max(...years) : null };
  });
  const alone = people.filter((p) => !linked.has(p.id)).sort((a, b) => a.name.localeCompare(b.name));
  const columns = Math.max(4, Math.floor((right - GUTTER) / (W + 20)));
  const top = (rows + 1) * ROW + 40;
  alone.forEach((p, i) => { at[p.id] = { x: GUTTER + (i % columns) * (W + 20), y: top + Math.floor(i / columns) * (H + 20) }; });
  return { at, used, missing, generations, width: right + 40, alone: alone.length, aloneTop: top - 40, conflicts };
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
      {data.far && <span className="fc-far" title={data.far} aria-label={data.far}><ArrowUpRight size={11} aria-hidden /></span>}
      <span className="fc-text">
        <b>{p.name}</b>
        <span>{years(p) || p.id}{p.key ? <Images size={11} aria-label="has photos" /> : null}</span>
      </span>
      <Handle type="source" position={Position.Bottom} className="fc-out" isConnectable={editing} title={`Draw a line from ${p.name}`}>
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

/** A band behind one generation, its number and the years they were born, on the left. */
function GenBand({ data }: NodeProps<GenNode>) {
  const { g, width } = data;
  const years = g.from ? (g.from === g.to ? `born ${g.from}` : `born ${g.from}–${g.to}`) : "";
  return (
    <div className={`fc-gen${g.n % 2 ? " odd" : ""}`} style={{ width }}>
      <span><b>Generation {g.n + 1}</b>{years && <small>{years}</small>}</span>
    </div>
  );
}

/** Someone of this family drawn far away: their name, a click goes to them (and draws the line). */
function JumpChip({ data }: NodeProps<JumpNode>) {
  return <div className={`fc-jump${data.dim ? " dim" : ""}`} title={data.title}><span>{data.text}</span><ArrowUpRight size={12} aria-hidden /></div>;
}

function NoteNode({ data }: NodeProps<Node<{ text: string }, "note">>) {
  return <div className="fc-note">{data.text}</div>;
}

/** Down from one end to the family's own height (its lane), across, and down to the other end, round corners. */
function lanePath(sx: number, sy: number, tx: number, ty: number, bus: number) {
  if (Math.abs(tx - sx) < 1) return `M${sx},${sy} L${tx},${ty}`;
  const r = Math.min(8, Math.abs(tx - sx) / 2, Math.abs(bus - sy), Math.abs(ty - bus));
  const dir = tx > sx ? 1 : -1;
  return `M${sx},${sy} L${sx},${bus - r} Q${sx},${bus} ${sx + dir * r},${bus} L${tx - dir * r},${bus} Q${tx},${bus} ${tx},${bus + r} L${tx},${ty}`;
}

function NamedLine({ id, sourceX: sx0, sourceY, targetX: tx0, targetY, sourcePosition, targetPosition, data }: EdgeProps<Line>) {
  const sourceX = sx0 + (data?.sdx ?? 0), targetX = tx0 + (data?.tdx ?? 0);
  // On its lane while the lane is between its two ends; else (a card moved by hand) the usual step line.
  const onLane = data?.bus !== undefined && data.bus > sourceY && data.bus < targetY;
  const path = onLane ? lanePath(sourceX, sourceY, targetX, targetY, data!.bus!)
    : getSmoothStepPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, borderRadius: 10 })[0];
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

const nodeTypes = { person: PersonCard, family: FamilyDot, missing: MissingCard, gen: GenBand, note: NoteNode, jump: JumpChip };
const edgeTypes = { line: NamedLine };

/** A line being made: from someone to someone (to "" asks who), or with no one at the end, someone new. */
export type Draw = { from: string; to?: string; guess?: Relation; preset?: Relation; title?: string };

type CanvasProps = { tree: TreeData; main: string; onPick: (id: string) => void; onChanged: () => Promise<void> | void; draw: Draw | null; setDraw: (d: Draw | null) => void; full?: boolean; onFull?: () => void };

export function TreeCanvas(props: CanvasProps) {
  return <ReactFlowProvider><Canvas {...props} /></ReactFlowProvider>;
}

function Canvas({ tree, main, onPick, onChanged, draw, setDraw, full, onFull }: CanvasProps) {
  const families = tree.families ?? [];
  const byId = useMemo(() => new Map(tree.people.map((p) => [p.id, p])), [tree.people]);
  const placed = useMemo(() => layout(tree.people, families), [tree.people, families]); // eslint-disable-line react-hooks/exhaustive-deps
  // The lines too long to draw all the time: person and family, each end's words.
  const far = useMemo(() => {
    const lines: { id: string; person: string; family: TreeFamily; word: string; as: "parent" | "child" }[] = [];
    for (const f of placed.used) {
      const dot = placed.at[`fam:${f.id}`];
      if (!dot) continue;
      const away = (id: string) => !!placed.at[id] && Math.abs(placed.at[id].x + W / 2 - dot.x - DOT / 2) > FAR;
      for (const parent of [f.father, f.mother]) {
        const p = byId.get(parent);
        if (p && away(parent)) lines.push({ id: `${parent}>${f.id}`, person: parent, family: f, as: "parent", word: f.father && f.mother ? couple(f.type, p.sex) : p.sex === "F" ? "mother" : "father" });
      }
      for (const child of f.children) {
        const c = byId.get(child);
        if (c && away(child)) lines.push({ id: `${f.id}>${child}`, person: child, family: f, as: "child", word: offspring(c.sex, f.kinds[child]) });
      }
    }
    return lines;
  }, [placed, byId]);
  const farIds = useMemo(() => new Set(far.map((l) => l.id)), [far]);
  // Each family's two across lines (parents to the dot, the dot to the children) at their own height: families
  // whose lines would share a stretch of the same band get different lanes (greedy, left to right). Someone in
  // more than one family leaves (or enters) their card at a different point for each.
  const routes = useMemo(() => {
    const centre = (id: string) => (placed.at[id] ? placed.at[id].x + W / 2 : null);
    const up = new Map<string, number>(), down = new Map<string, number>(), dx = new Map<string, number>();
    const spread = (list: Map<string, string[]>) => {
      for (const [person, fams] of list) {
        const sorted = [...fams].sort((a, b) => (placed.at[`fam:${a}`]?.x ?? 0) - (placed.at[`fam:${b}`]?.x ?? 0));
        sorted.forEach((f, i) => dx.set(`${person}|${f}`, (i - (sorted.length - 1) / 2) * 16));
      }
    };
    const asParent = new Map<string, string[]>(), asChild = new Map<string, string[]>();
    for (const f of placed.used) {
      for (const p of [f.father, f.mother]) if (placed.at[p]) asParent.set(p, [...(asParent.get(p) ?? []), f.id]);
      for (const c of f.children) if (placed.at[c]) asChild.set(c, [...(asChild.get(c) ?? []), f.id]);
    }
    spread(asParent); spread(asChild);
    const lanes = (side: "up" | "down") => {
      const bands = new Map<number, { f: string; l: number; r: number }[]>();
      for (const f of placed.used) {
        const dot = placed.at[`fam:${f.id}`];
        if (!dot) continue;
        const ends = (side === "up" ? [f.father, f.mother] : f.children)
          .filter((id) => !farIds.has(side === "up" ? `${id}>${f.id}` : `${f.id}>${id}`))
          .map((id) => { const c = centre(id); return c === null ? null : c + (dx.get(`${id}|${f.id}`) ?? 0); })
          .filter((x): x is number => x !== null);
        if (!ends.length) continue;
        const xs = [...ends, dot.x + DOT / 2];
        const band = Math.round(dot.y);
        bands.set(band, [...(bands.get(band) ?? []), { f: f.id, l: Math.min(...xs), r: Math.max(...xs) }]);
      }
      const out = side === "up" ? up : down;
      for (const [band, list] of bands) {
        const lastRight: number[] = [];
        for (const it of list.sort((a, b) => a.l - b.l)) {
          let lane = lastRight.findIndex((r) => r < it.l - 12);
          if (lane < 0) lane = lastRight.length;
          lastRight[lane] = it.r;
          const k = lane % LANES;
          out.set(it.f, side === "up" ? band - 10 - k * LANE : band + DOT + 10 + k * LANE);
        }
      }
    };
    lanes("up"); lanes("down");
    return { up, down, dx };
  }, [placed, farIds]);
  const [editing, setEditing] = useState(false);
  const [named, setNamed] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [cut, setCut] = useState<{ person: string; family: string } | null>(null);
  const flow = useReactFlow();
  const wrap = useRef<HTMLDivElement>(null);
  // Opened on someone (#/tree/I0003): straight to them, not first the whole tree shrunk to fit.
  const openedOn = useRef(main).current;
  const [nodes, setNodes, onNodesChange] = useNodesState<Shown>([]);

  // Cards moved by hand stay where they were put (also when the tree is read again), until "Tidy up".
  const moved = useRef(new Set<string>());
  const [showGen, setShowGen] = useState(() => localStorage.getItem("tree-generations") !== "off");
  const arrange = useCallback((tidy: boolean) => {
    if (tidy) moved.current.clear();
    setNodes((before) => {
      const was = new Map(before.map((n) => [n.id, n.position]));
      const keep = (id: string, pos: { x: number; y: number }) => (moved.current.has(id) && was.get(id)) || pos;
      return build(keep);
    });
    if (tidy) window.setTimeout(() => flow.fitView({ padding: 0.08, maxZoom: 1, minZoom: 0.5, duration: 400 }), 30);
  }, [placed, tree.people]); // eslint-disable-line react-hooks/exhaustive-deps
  const build = (keep: (id: string, pos: { x: number; y: number }) => { x: number; y: number }) => {
    const made: Shown[] = [];
    for (const gn of placed.generations) made.push({ id: `gen:${gn.n}`, type: "gen", position: { x: 0, y: gn.y - 20 }, data: { g: gn, width: placed.width }, selectable: false, draggable: false, focusable: false, zIndex: -1, width: placed.width, height: H + 40 });
    for (const p of tree.people) made.push({ id: p.id, type: "person", position: keep(p.id, placed.at[p.id]), data: { p, on: false, dim: false, editing: false }, width: W, height: H });
    for (const f of placed.used) made.push({ id: `fam:${f.id}`, type: "family", position: placed.at[`fam:${f.id}`], data: { f, on: false, dim: false }, width: DOT, height: DOT, selectable: false, draggable: false, focusable: false });
    for (const m of placed.missing) made.push({ id: m.id, type: "missing", position: keep(m.id, placed.at[m.id]), data: { f: m.f, slot: m.slot, dim: false, canAdd: false, onAdd: () => {} }, width: W, height: H, selectable: false, focusable: false });
    // Each link at the first free spot right of its family's dot (cards, dots and links taken before it avoided).
    const taken = made.filter((n) => n.type !== "gen").map((n) => ({ x: n.position.x, y: n.position.y, w: n.width ?? W, h: n.height ?? H }));
    const free = (r: { x: number; y: number; w: number; h: number }) => !taken.some((t) => r.x < t.x + t.w + 4 && t.x < r.x + r.w + 4 && r.y < t.y + t.h + 2 && t.y < r.y + r.h + 2);
    for (const l of far) {
      const dot = placed.at[`fam:${l.family.id}`];
      let spot = { x: dot.x + DOT + 8, y: dot.y - 2, w: 170, h: 22 };
      search: for (const dy of [-2, -28, 24]) for (let dx = DOT + 8; dx < 1400; dx += 24) {
        const r = { x: dot.x + dx, y: dot.y + dy, w: 170, h: 22 };
        if (free(r)) { spot = r; break search; }
      }
      taken.push(spot);
      const name = byId.get(l.person)!.name;
      const others = [l.family.father, l.family.mother, ...l.family.children].filter((x) => x && x !== l.person && byId.has(x)).map((x) => byId.get(x)!.name);
      made.push({ id: `jump:${l.id}`, type: "jump", position: { x: spot.x, y: spot.y }, width: 170, height: 22, selectable: false, draggable: false,
        data: { text: `${l.word}: ${name}`, title: `${name}, ${l.word} in this family (${others.join(", ")}), is drawn far away with their own family: click to go there`, to: l.person, dim: false } });
    }
    if (placed.alone) made.push({ id: "note:alone", type: "note", position: { x: 130, y: placed.aloneTop }, data: { text: `Not linked to anyone yet (${placed.alone}): turn on Edit and draw a line from them` }, selectable: false, draggable: false, focusable: false });
    return made;
  };
  useEffect(() => { arrange(false); }, [arrange]);
  const changes = (list: Parameters<typeof onNodesChange>[0]) => {
    for (const c of list) if (c.type === "position" && c.dragging) moved.current.add(c.id);
    onNodesChange(list);
  };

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
      const mine = far.filter((l) => l.person === n.id);
      const farText = mine.length ? `${mine.map((l) => l.as === "child" ? "Their parents" : `Their ${l.word === "wife" ? "husband" : l.word === "husband" ? "wife" : "family"}`).join(", ")} drawn far away: click them to see the line` : undefined;
      return { ...n, selected: n.id === main, data: { ...d, editing, far: farText, on: n.id === main, dim: !!near && !near.people.has(n.id) } };
    }
    if (n.type === "jump") {
      const d = n.data as JumpData;
      return { ...n, data: { ...d, dim: !!near && !near.people.has(d.to) } };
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
    if (n.type === "gen") return { ...n, hidden: !showGen };
    return n;
  }), [nodes, main, near, editing, byId, tree.ready, setDraw, showGen, far]);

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
        if (farIds.has(`${parent}>${f.id}`) && !on) continue;
        out.push({ id: `${parent}>${f.id}`, source: parent, target: `fam:${f.id}`, type: "line", data: { label, on, show: named || on, end: "source", person: parent, family: f.id, bus: routes.up.get(f.id), sdx: routes.dx.get(`${parent}|${f.id}`) } });
      }
      for (const child of f.children) {
        const c = byId.get(child);
        if (!c) continue;
        // Seen from a child: the others are brothers and sisters, "foster brother" when either of the two was
        // raised in this family (not born in it), as Gramps says (Foster, Adopted…).
        const raised = [f.kinds[child], f.kinds[main]].find((k) => k && k !== "Birth");
        const sibling = c.sex === "F" ? "sister" : c.sex === "M" ? "brother" : "brother or sister";
        const label = asChild && child !== main ? `${raised ? `${raised.toLowerCase()} ` : ""}${sibling}` : offspring(c.sex, f.kinds[child]);
        if (farIds.has(`${f.id}>${child}`) && !on) continue;
        out.push({ id: `${f.id}>${child}`, source: `fam:${f.id}`, target: child, type: "line", data: { label, on, show: named || on, end: "target", person: child, family: f.id, bus: routes.down.get(f.id), tdx: routes.dx.get(`${child}|${f.id}`) } });
      }
    }
    for (const m of placed.missing) out.push({ id: `${m.id}>`, source: m.id, target: `fam:${m.f.id}`, type: "line", className: "fc-line-missing", data: { label: "", on: false, show: false, end: "source" } });
    return out;
  }, [placed, byId, near, main, named, farIds, routes]);

  // Opened with nobody picked: on the last one picked here, else on the one with the most relations, at a size
  // to read (the whole tree shrunk to fit is lines only).
  useEffect(() => {
    if (openedOn || !tree.people.length) return;
    const last = localStorage.getItem("tree-last") ?? "";
    const links = (p: TreePerson) => p.parents.length + p.spouses.length + p.children.length;
    const home = placed.at[last] ? last : [...tree.people].filter((p) => placed.at[p.id]).sort((a, b) => links(b) - links(a))[0]?.id;
    if (!home) return;
    const { x, y } = placed.at[home];
    window.setTimeout(() => flow.setCenter(x + W / 2, y + H / 2, { zoom: 0.7, duration: 0 }), 60);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Picked from the search or the side: brought to the middle, at a size to read.
  const last = useRef("");
  useEffect(() => {
    if (!main || main === last.current || !placed.at[main]) return;
    last.current = main;
    const { x, y } = placed.at[main];
    // A phone: the panel opens as a sheet over the lower part, so the person goes in the upper part, the canvas
    // brought to the top of the screen.
    const narrow = window.matchMedia("(max-width: 900px)").matches;
    if (narrow) wrap.current?.scrollIntoView({ block: "start", behavior: openedOn === main ? "auto" : "smooth" });
    const zoom = Math.max(flow.getZoom(), 0.85);
    const lift = narrow ? (wrap.current?.clientHeight ?? 500) * 0.27 / zoom : 0;
    window.setTimeout(() => flow.setCenter(x + W / 2, y + H / 2 + lift, { zoom, duration: openedOn === main ? 0 : 450 }), 120);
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
    <div ref={wrap} className={`fc-wrap${editing ? " editing" : ""}`} onKeyDown={(e) => { if (e.key !== "Escape" || draw || cut) return; if (full && onFull) onFull(); else if (main) onPick(""); }}>
      <ReactFlow<Shown, Line>
        nodes={shown} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes} onNodesChange={changes}
        onNodeClick={(_e, n) => { if (n.type === "person") onPick(n.id); else if (n.type === "jump") onPick((n.data as JumpData).to); }} onPaneClick={() => { setSaved(null); onPick(""); }}
        onEdgeClick={(_e, edge) => { if (editing && edge.data?.person && edge.data.family) setCut({ person: edge.data.person, family: edge.data.family }); }}
        onConnect={connect} onConnectEnd={ended} connectionMode={ConnectionMode.Strict} connectionRadius={36}
        nodesConnectable={editing} edgesFocusable={false} elementsSelectable fitView={false} fitViewOptions={{ padding: 0.08, maxZoom: 1, minZoom: 0.5 }}
        minZoom={0.15} maxZoom={2} proOptions={{ hideAttribution: true }} forceColorMode={document.documentElement.dataset.theme === "dark" ? "dark" : "light"}
        deleteKeyCode={null} selectionKeyCode={null} multiSelectionKeyCode={null}
      >
        <Background gap={22} size={1} />
        <Controls showInteractive={false} position="bottom-left" />
        <MiniMap pannable zoomable position="bottom-right" nodeStrokeWidth={2} className="fc-minimap"
          nodeColor={(n) => (n.type === "family" ? "transparent" : n.id === main ? "var(--acc)" : (n.data as PersonData).p?.sex === "F" ? "#c86f97" : (n.data as PersonData).p?.sex === "M" ? "#4f8fd6" : "#8a8f98")} />
        <Panel position="top-left" className="fc-tools">
          <button className={`btn small${editing ? " primary" : ""}`} aria-pressed={editing} onClick={() => setEditing(!editing)} disabled={!tree.ready} title="Draw lines to link people" aria-label={editing ? "Editing: on" : "Edit"}>
            <PenLine size={14} aria-hidden /><span className="lbl">{editing ? "Editing: on" : "Edit"}</span></button>
          <button className="btn small" onClick={() => setDraw({ from: "" })} disabled={!tree.ready} title="Add someone" aria-label="Add someone"><UserPlus size={14} aria-hidden /><span className="lbl">Add someone</span></button>
          <button className={`btn small${named ? " primary" : ""}`} aria-pressed={named} onClick={() => setNamed(!named)} title="Name every line" aria-label="Name every line"><Tags size={14} aria-hidden /><span className="lbl">Name every line</span></button>
          <button className={`btn small${showGen ? " primary" : ""}`} aria-pressed={showGen} onClick={() => { setShowGen(!showGen); localStorage.setItem("tree-generations", showGen ? "off" : "on"); }} title="Show the generations" aria-label="Generations"><Rows3 size={14} aria-hidden /><span className="lbl">Generations</span></button>
          <button className="btn small" onClick={() => arrange(true)} title="Put everyone back in order: cards moved by hand go back" aria-label="Tidy up"><LayoutGrid size={14} aria-hidden /><span className="lbl">Tidy up</span></button>
          {onFull && <button className={`btn small${full ? " primary" : ""}`} aria-pressed={!!full} onClick={onFull} title={full ? "Back to the page (Escape)" : "The tree on the whole screen"} aria-label={full ? "Exit full screen" : "Full screen"}>
            {full ? <Minimize2 size={14} aria-hidden /> : <Maximize2 size={14} aria-hidden />}<span className="lbl">{full ? "Exit full screen" : "Full screen"}</span></button>}
          {editing && (
            <p className="fc-hint">
              <Info size={14} aria-hidden /><span>Drag from the <span className="fc-knob" aria-hidden><Plus size={9} /></span> under someone to another person to link them, or to an empty spot to add someone new. Click a line to take it away. Nothing is saved before you check it.</span>
            </p>
          )}
        </Panel>
        {placed.conflicts.length > 0 && (
          <Panel position="top-center" className="fc-conflict" role="alert">
            <TriangleAlert size={15} aria-hidden />
            <span>{placed.conflicts.map((f) => {
              const name = (id: string) => tree.people.find((p) => p.id === id)?.name ?? id;
              const parents = [f.father, f.mother].filter((id) => id && tree.people.some((p) => p.id === id)).map(name);
              const kids = f.children.filter((id) => tree.people.some((p) => p.id === id)).map(name);
              return <span key={f.id}>{kids.join(", ")} can't be the child of {parents.join(" and ")} ({f.id}): one is already the other's brother, sister or descendant. </span>;
            })}Turn on Edit and click the wrong line to take it away.</span>
          </Panel>
        )}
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
