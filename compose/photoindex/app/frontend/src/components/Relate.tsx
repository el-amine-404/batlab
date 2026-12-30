import { useEffect, useState } from "react";

import { LinkDialog } from "@/components/TreeLink";
import type { TreeData } from "@/components/TreeBits";
import type { Relation } from "@/components/TreeForm";
import { request } from "@/lib/api";

// What a is to b (the tree's word) as the link dialog's choice, from a's side.
const AS: Record<string, Relation> = {
  father: "parent", mother: "parent", parent: "parent", son: "child", daughter: "child", child: "child",
  husband: "spouse", wife: "spouse", partner: "spouse", brother: "sibling", sister: "sibling", sibling: "sibling",
};

/** The family tree's own link dialog for two people of a photo (fetched when asked: the viewer doesn't carry
 * the tree's code): checked against the tree, a question when it isn't sure, then a confirm. */
export default function RelateDialog({ a, b, word, onClose, onSaved }: {
  a: string; b: string; word?: string; onClose: () => void; onSaved: (text: string) => void;
}) {
  const [tree, setTree] = useState<TreeData | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { request<TreeData>("/tree").then(setTree, () => setProblem("The family tree could not be read just now.")); }, []);
  if (problem) return <p className="note" role="alert">{problem}</p>;
  const from = tree?.people.find((p) => p.id === a);
  const to = tree?.people.find((p) => p.id === b);
  if (!tree || !from) return null;
  return <LinkDialog tree={tree} from={from} to={to} guess={word ? AS[word] : undefined} onClose={onClose} onSaved={onSaved} />;
}
