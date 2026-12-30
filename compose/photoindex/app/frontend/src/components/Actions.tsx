import { Check, ChevronDown, Copy, Download } from "lucide-react";
import { useRef, useState, type ReactNode } from "react";

import { useData, useDismiss } from "@/lib/hooks";

/** The library as the laptop sees it, from the server: a path copied from the page opens in Dolphin. */
export function useCopyRoot() {
  return useData<{ copy_root: string }>("/settings", 3_600_000).data?.copy_root ?? "";
}

export function copyText(text: string) {
  // The page is served over plain http on the home network, where browsers refuse navigator.clipboard.
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  const ok = document.execCommand("copy");
  area.remove();
  return ok ? Promise.resolve() : Promise.reject(new Error("copy refused"));
}

/** A small button that copies a library path, as the laptop sees it, to the clipboard. */
export function CopyPath({ path, root }: { path: string; root: string }) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  const full = root ? `${root}/${path}` : path;
  const copy = async (e: React.MouseEvent) => {
    e.stopPropagation();
    try { await copyText(full); setState("done"); } catch { setState("failed"); }
    window.setTimeout(() => setState("idle"), 1600);
  };
  return (
    <button className="icon-btn" onClick={copy} title={state === "done" ? "Copied" : state === "failed" ? "Couldn't copy" : `Copy the path: ${full}`}
      aria-label={`Copy the path ${full}`}>
      {state === "done" ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />}
      <span className="visually-hidden" role="status">{state === "done" ? "Copied" : ""}</span>
    </button>
  );
}

/** A small button that copies a value (48.858370, 2.294481) to the clipboard. */
export function CopyValue({ text, label }: { text: string; label?: string }) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  const copy = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    try { await copyText(text); setState("done"); } catch { setState("failed"); }
    window.setTimeout(() => setState("idle"), 1600);
  };
  return (
    <button type="button" className="icon-btn copy-value" onClick={copy} title={state === "done" ? "Copied" : state === "failed" ? "Couldn't copy" : `Copy: ${text}`}
      aria-label={`Copy ${label ?? text}`}>
      {state === "done" ? <Check size={13} aria-hidden /> : <Copy size={13} aria-hidden />}
      <span className="visually-hidden" role="status">{state === "done" ? "Copied" : ""}</span>
    </button>
  );
}

export type DownloadChoice = { href: string; label: string; about: string; icon?: ReactNode };

/** One Download button; its menu lists the formats, so a new one is a line in the list. */
export function DownloadMenu({ choices, label = "Download" }: { choices: DownloadChoice[]; label?: string }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => setOpen(false));
  return (
    <div className="menu" ref={box}>
      <button aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Download size={16} aria-hidden />{label}<ChevronDown size={14} aria-hidden />
      </button>
      {open && (
        <div role="menu" className="dl-menu">
          {choices.map((c) => (
            <a key={c.href} role="menuitem" href={c.href} download onClick={() => setOpen(false)}>
              {c.icon}<span><b>{c.label}</b><small>{c.about}</small></span>
            </a>
          ))}
        </div>
      )}
    </div>
  );
}
