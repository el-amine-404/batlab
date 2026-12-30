import { Network } from "lucide-react";
import { useState } from "react";

import { LinkDialog } from "@/components/TreeLink";
import type { TreeData } from "@/components/TreeBits";
import { request } from "@/lib/api";

export type InTree = { key: string; name: string; gramps: string | null };

/** How two people of a photo are related, said here and saved in the family tree (the tree page's own dialog:
 * checked against the tree, a question when it isn't sure, then a confirm). Only people linked to the tree. */
export default function Relate({ people, onSaved }: { people: InTree[]; onSaved: (text: string) => void }) {
  const linked = people.filter((p) => p.gramps);
  const [pair, setPair] = useState<string[]>(linked.slice(0, 2).map((p) => p.key));
  const [tree, setTree] = useState<TreeData | null>(null);
  const [open, setOpen] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const loose = people.filter((p) => !p.gramps);
  const toggle = (k: string) => setPair(pair.includes(k) ? pair.filter((x) => x !== k) : [...pair.slice(-1), k]);
  const start = async () => {
    setProblem(null);
    try { setTree(await request<TreeData>("/tree")); setOpen(true); } catch { setProblem("The family tree could not be read just now."); }
  };
  const [a, b] = pair.map((k) => linked.find((p) => p.key === k)?.gramps).map((id) => tree?.people.find((p) => p.id === id));
  return (
    <div className="relate">
      <span className="sub">Pick two:</span>
      {linked.map((p) => (
        <button key={p.key} type="button" className={`fchip${pair.includes(p.key) ? " on" : ""}`} aria-pressed={pair.includes(p.key)} onClick={() => toggle(p.key)}>{p.name}</button>
      ))}
      <button type="button" className="btn small" disabled={pair.length !== 2} onClick={() => void start()}><Network size={14} aria-hidden />Say how they're related</button>
      {loose.length > 0 && <p className="note">Not in the family tree yet, so not here: {loose.map((p) => p.name).join(", ")}. Link them on the Family tree page first.</p>}
      {problem && <p className="note">{problem}</p>}
      {open && tree && a && (
        <LinkDialog tree={tree} from={a} to={b} onClose={() => setOpen(false)} onSaved={(t) => { setOpen(false); onSaved(t); }} />
      )}
    </div>
  );
}
