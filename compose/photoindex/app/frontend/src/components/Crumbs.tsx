import "@/styles/crumbs.css";
import { ChevronRight } from "lucide-react";

export type Crumb = { label: string; href?: string };

/** Where a page is: Organizations › NASA › Testville office. Each step a link but the last (this page), which is
 * marked as the current page; long names are cut short, the whole name in the hover. */
export function Crumbs({ items }: { items: Crumb[] }) {
  return (
    <nav className="crumbs" aria-label="Breadcrumb">
      <ol>
        {items.map((c, i) => {
          const last = i === items.length - 1;
          return (
            <li key={`${i}-${c.label}`}>
              {i > 0 && <ChevronRight size={14} aria-hidden className="crumbs-sep" />}
              {last || !c.href ? <span aria-current={last ? "page" : undefined} title={c.label}>{c.label}</span>
                : <a href={c.href} title={c.label}>{c.label}</a>}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
