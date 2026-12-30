import { ChevronLeft, ChevronRight } from "lucide-react";

import { fmt } from "@/lib/hooks";

/** Page numbers: the first, the last, and two on each side of the current one, with … between. */
function numbers(page: number, pages: number): (number | "gap")[] {
  const wanted = new Set([0, pages - 1, page - 2, page - 1, page, page + 1, page + 2].filter((n) => n >= 0 && n < pages));
  const out: (number | "gap")[] = [];
  let last = -1;
  for (const n of [...wanted].sort((a, b) => a - b)) {
    if (n - last === 2) out.push(n - 1);
    else if (n - last > 2) out.push("gap");
    out.push(n);
    last = n;
  }
  return out;
}

/** Pages of a list: page counts from 0; shows "1–48 of 654", the page buttons and, with sizes, how many per page. */
export function Pager({ page, size, total, onPage, label, sizes, onSize, unit = "per page" }: {
  page: number; size: number; total: number; onPage: (page: number) => void; label: string;
  sizes?: readonly number[]; onSize?: (size: number) => void; unit?: string;
}) {
  const pages = Math.max(1, Math.ceil(total / size));
  if (pages <= 1 && (!sizes || total <= sizes[0])) return null;
  const first = page * size + 1;
  const last = Math.min(total, (page + 1) * size);
  return (
    <nav className="pager" aria-label={label}>
      <span className="pager-count">{fmt(first)}–{fmt(last)} of {fmt(total)}</span>
      <button className="icon-btn" onClick={() => onPage(page - 1)} disabled={page === 0} aria-label="Page before"><ChevronLeft size={16} /></button>
      {numbers(page, pages).map((n, i) => n === "gap"
        ? <span key={`gap${i}`} className="pager-gap" aria-hidden>…</span>
        : <button key={n} className={`pager-n${n === page ? " on" : ""}`} onClick={() => onPage(n)} aria-current={n === page ? "page" : undefined}
            aria-label={`Page ${n + 1}`}>{n + 1}</button>)}
      <button className="icon-btn" onClick={() => onPage(page + 1)} disabled={page >= pages - 1} aria-label="Page after"><ChevronRight size={16} /></button>
      {sizes && onSize && (
        <label className="pager-size">
          <select value={size} onChange={(e) => onSize(Number(e.target.value))} aria-label={`How many ${unit}`}>
            {sizes.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          {unit}
        </label>
      )}
    </nav>
  );
}
