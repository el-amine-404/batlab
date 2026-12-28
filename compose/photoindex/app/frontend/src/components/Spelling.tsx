import { ExternalLink, Plus, Search, SpellCheck, X } from "lucide-react";
import { useMemo, useState } from "react";

/** Where a spelling is looked up. Each opens in a new tab: the name leaves only when one is clicked. */
const ENGINES: { name: string; url: (q: string) => string; about: string }[] = [
  { name: "Google", url: (q) => `https://www.google.com/search?q=${encodeURIComponent(`"${q}"`)}`, about: "the exact spelling, in quotes" },
  { name: "Bing", url: (q) => `https://www.bing.com/search?q=${encodeURIComponent(`"${q}"`)}`, about: "the exact spelling, in quotes" },
  { name: "DuckDuckGo", url: (q) => `https://duckduckgo.com/?q=${encodeURIComponent(`"${q}"`)}`, about: "the exact spelling, in quotes" },
  { name: "Facebook", url: (q) => `https://www.facebook.com/search/people/?q=${encodeURIComponent(q)}`, about: "people of that name (signed in to Facebook)" },
  { name: "Instagram", url: (q) => `https://www.google.com/search?q=${encodeURIComponent(`site:instagram.com "${q}"`)}`, about: "Instagram profiles, through Google" },
  { name: "LinkedIn", url: (q) => `https://www.linkedin.com/search/results/people/?keywords=${encodeURIComponent(q)}`, about: "people of that name (signed in to LinkedIn)" },
];

const MOST = 18;

/** One word, written the other usual ways a Moroccan name is put in Latin letters: one change at a time. */
function wordVariants(word: string): string[] {
  const w = word.toLowerCase();
  const out = new Set<string>();
  const swap = (from: RegExp, to: string) => { const v = w.replace(from, to); if (v !== w) out.add(v); };
  swap(/([bcdfghjklmnpqrstvwxz])\1/, "$1"); // Bennani: Benani
  const single = w.match(/[aeiou]([js])[aeiou]/); // Yousef: Youssef
  if (single && !/([bcdfghjklmnpqrstvwxz])\1/.test(w)) out.add(w.replace(single[0], single[0][0] + single[1] + single[1] + single[0][2]));
  swap(/ou/, "u");
  if (!w.includes("ou")) swap(/(^|[^o])u/, "$1ou");
  swap(/ch/, "sh");
  swap(/sh/, "ch");
  swap(/dj/, "j");
  swap(/k(?!h)/, "q");
  swap(/q/, "k");
  if (w.length > 3 && /[bcdfghjklmnpqrstvwxz]$/.test(w)) out.add(`${w}e`); // Hicham: Hichame
  swap(/([bcdfghjklmnpqrstvwxz])e$/, "$1");
  swap(/i$/, "y");
  swap(/y$/, "i");
  swap(/^el(?=[a-z]{3})/, "el "); // Elamrani: El Amrani
  if (w === "el") out.add("al");
  if (w === "al") out.add("el");
  out.delete(w);
  return [...out];
}

const title = (w: string) => w.split(" ").map((p) => (p ? p[0].toUpperCase() + p.slice(1) : p)).join(" ");

/** The name as it is, then each other spelling with one word changed one way. */
export function spellings(name: string): string[] {
  const base = name.replace(/\*/g, "").replace(/\s+/g, " ").trim();
  if (!base) return [];
  const words = base.split(" ");
  const out = [base];
  words.forEach((word, i) => {
    if (/\d/.test(word)) return; // 3amti: a word for now, not a spelling
    for (const v of wordVariants(word)) out.push([...words.slice(0, i), title(v), ...words.slice(i + 1)].join(" "));
  });
  // El Amrani: Elamrani
  const el = words.findIndex((w, i) => /^(el|al)$/i.test(w) && i < words.length - 1);
  if (el >= 0) out.push([...words.slice(0, el), title(words[el].toLowerCase() + words[el + 1].toLowerCase()), ...words.slice(el + 2)].join(" "));
  const seen = new Set<string>();
  return out.filter((s) => { const k = s.toLowerCase(); if (seen.has(k)) return false; seen.add(k); return true; }).slice(0, MOST);
}

/** Look a name up on the web, in its other usual spellings, and keep the right one. */
export function SpellingCheck({ name, onUse, linkedTo, treeUrl, busy }: {
  name: string; onUse?: (spelling: string) => void; linkedTo?: string; treeUrl?: string; busy?: boolean;
}) {
  const [own, setOwn] = useState<string[]>([]);
  const [typed, setTyped] = useState("");
  const [dropped, setDropped] = useState<string[]>([]);
  const made = useMemo(() => spellings(name), [name]);
  const list = [...made, ...own.filter((o) => !made.some((m) => m.toLowerCase() === o.toLowerCase()))].filter((s) => !dropped.includes(s));
  const current = name.replace(/\*/g, "").replace(/\s+/g, " ").trim().toLowerCase();
  const add = () => {
    const s = typed.replace(/\*/g, "").replace(/\s+/g, " ").trim();
    if (s && !list.some((x) => x.toLowerCase() === s.toLowerCase())) setOwn([...own, s]);
    setDropped(dropped.filter((d) => d.toLowerCase() !== s.toLowerCase()));
    setTyped("");
  };
  if (!name.trim()) return null;
  return (
    <details className="spelling">
      <summary><SpellCheck size={16} aria-hidden /> <b>Check the spelling on the web</b> <span className="sub">{name.includes("*") ? "the * says you aren't sure of it: " : ""}{list.length === 1 ? "1 way" : `${list.length} ways`} to write it</span></summary>
      <p className="note">Each button opens the search in a new tab, for that spelling. The name goes to that site only when you click, from this browser.
        A cousin's own Facebook, Instagram or LinkedIn shows the spelling they use: a search engine also finds strangers of a like name.</p>
      <ul className="spelling-list">
        {list.map((s) => (
          <li key={s}>
            <span className="spelling-name">{s}{s.toLowerCase() === current && <span className="sub"> · as named now</span>}</span>
            <span className="spelling-engines">
              {ENGINES.map((e) => (
                <a key={e.name} className="btn small ghost" href={e.url(s)} target="_blank" rel="noopener noreferrer" title={`${e.name}: ${e.about}`}>
                  {e.name}<ExternalLink size={12} aria-hidden />
                </a>
              ))}
            </span>
            <span className="spelling-end">
              {onUse && !linkedTo && (s.toLowerCase() !== current
                ? <button className="btn small" disabled={busy} onClick={() => onUse(s)}>Use this spelling</button>
                : name.includes("*") && <button className="btn small" disabled={busy} onClick={() => onUse(s)} title="Saves the name without the *">It's right: drop the *</button>)}
              {s !== made[0] && <button className="icon-btn" aria-label={`Leave out ${s}`} title="Leave out" onClick={() => setDropped([...dropped, s])}><X size={14} /></button>}
            </span>
          </li>
        ))}
      </ul>
      <form className="spelling-add" onSubmit={(e) => { e.preventDefault(); add(); }}>
        <Search size={15} aria-hidden />
        <input value={typed} onChange={(e) => setTyped(e.target.value)} maxLength={120} placeholder="Another spelling to try" aria-label="Another spelling to try" />
        <button className="btn small" disabled={!typed.trim()}><Plus size={14} aria-hidden />Add</button>
      </form>
      {linkedTo && <p className="note">{name} is linked to the family tree, which holds the name: to change the spelling, change it in {treeUrl ? <a href={treeUrl} target="_blank" rel="noopener noreferrer">Gramps Web ({linkedTo})</a> : <>Gramps Web ({linkedTo})</>}, and this page follows within 5 minutes.</p>}
    </details>
  );
}
