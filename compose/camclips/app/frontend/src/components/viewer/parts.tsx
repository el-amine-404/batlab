/** Small pieces the viewer is made of. */
import { X } from "lucide-react";
import { type ButtonHTMLAttributes, type ReactNode, useEffect, useRef, useState } from "react";

import { dayParts, fromMs } from "@/lib/time";

export function Icon({ of: Of, className = "" }: { of: typeof X; className?: string }) {
  return <Of className={`i ${className}`} aria-hidden />;
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { tip?: string; on?: boolean };

/** A button with its short explanation on hover; `on`: pressed or not. */
export function Btn({ tip, on, className, children, ...rest }: ButtonProps) {
  return (
    <button type="button" data-tip={tip} aria-label={rest["aria-label"] ?? (className?.includes("ic") ? tip : undefined)}
            aria-pressed={on} className={className} {...rest}>
      {children}
    </button>
  );
}

/** The hover texts of every [data-tip], in one place; above dialogs too (popover). */
export function Tips() {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const tip = box.current!;
    const hide = () => tip.matches(":popover-open") && tip.hidePopover();
    const over = (event: PointerEvent) => {
      const target = (event.target as Element).closest?.<HTMLElement>("[data-tip]");
      hide();
      if (!target || event.pointerType === "touch" || target.getAttribute("aria-expanded") === "true") return;
      tip.textContent = target.dataset.tip ?? "";
      tip.showPopover();
      const r = target.getBoundingClientRect();
      const { offsetWidth: w, offsetHeight: h } = tip;
      tip.style.left = `${Math.max(6, Math.min(window.innerWidth - w - 6, r.x + r.width / 2 - w / 2))}px`;
      tip.style.top = `${r.bottom + h + 12 < window.innerHeight ? r.bottom + 7 : r.y - h - 7}px`;
    };
    document.addEventListener("pointerover", over);
    document.addEventListener("pointerdown", hide);
    return () => {
      document.removeEventListener("pointerover", over);
      document.removeEventListener("pointerdown", hide);
    };
  }, []);
  return <div ref={box} className="tip" role="tooltip" popover="manual" />;
}

/** A button that opens a small menu above or under it; a click elsewhere or Escape closes it. */
export function Menu({ button, tip, className = "", children }: {
  button: ReactNode;
  tip: string;
  className?: string;
  children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (event: PointerEvent) => !root.current?.contains(event.target as Node) && setOpen(false);
    const key = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false);
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", key);
    };
  }, [open]);
  return (
    <div className={`mw ${className}`} ref={root}>
      <button type="button" className="pop" data-tip={tip} aria-label={tip} aria-expanded={open} onClick={() => setOpen(!open)}>{button}</button>
      {open && <div className="menu">{children(() => setOpen(false))}</div>}
    </div>
  );
}

/** The short messages, above whatever window is open. */
function messagesOnTop(): void {
  const messages = document.getElementById("messages");
  if (messages?.matches(":popover-open")) messages.hidePopover();
  messages?.showPopover();
}

export function Modal({ title, className = "", onClose, children }: { title: string; className?: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = box.current!;
    if (!dialog.open) dialog.showModal();
    messagesOnTop();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={box} className={className} aria-label={title} onCancel={(e) => { e.preventDefault(); onClose(); }}
            onPointerDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="db">
        <div className="dh"><h2>{title}</h2><button type="button" className="ic" aria-label="Close" onClick={onClose}><Icon of={X} /></button></div>
        {children}
      </div>
    </dialog>
  );
}

/** Choices side by side, one of them pressed. */
export function Seg({ label, names, value, onChange }: { label: string; names: string[]; value: number; onChange: (n: number) => void }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {names.map((name, n) => <button key={name} type="button" aria-pressed={n === value} onClick={() => onChange(n)}>{name}</button>)}
    </div>
  );
}

export type Choice = { value: string; name: string; aside?: string; size: string; about: string };

/** A list of qualities, one chosen, with what it means under it. */
export function Choices({ name, label, choices, value, onChange, explained = false }: {
  name: string;
  label: string;
  /** Every choice says what it is, not only the chosen one. */
  explained?: boolean;
  choices: Choice[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <fieldset className="qs">
      <legend>{label}</legend>
      {choices.map((c) => (
        <label key={c.value}>
          <input type="radio" name={name} checked={c.value === value} onChange={() => onChange(c.value)} />
          <span>{c.name}{c.aside && <i> {c.aside}</i>}</span>
          <em>{c.size}</em>
          {(explained || c.value === value) && <small>{c.about}</small>}
        </label>
      ))}
    </fieldset>
  );
}

export function Switch({ label, on, onChange }: { label: string; on: boolean; onChange: (on: boolean) => void }) {
  return <label className="sw"><span>{label}</span><input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} /></label>;
}

export const NAMED_NOTE = (named: boolean) =>
  named ? "The file says when and which camera."
        : "Private: the file itself says nothing. The date the DVR prints on the picture stays visible.";

/** "Wed 23 Dec" */
export function dayText(ms: number): string {
  const { weekday, day, month } = dayParts(fromMs(ms).slice(0, 10));
  return `${weekday} ${day} ${month}`;
}

export const timeText = (ms: number, seconds = true) => fromMs(ms).slice(11, seconds ? 19 : 16);

/** "1:35", "2:15:00" */
export function lengthText(ms: number): string {
  const s = Math.round(ms / 1000);
  const two = (n: number) => String(n).padStart(2, "0");
  return s >= 3600 ? `${Math.floor(s / 3600)}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}` : `${Math.floor(s / 60)}:${two(s % 60)}`;
}

/** Megabytes, as people read them. */
export function sizeText(mb: number): string {
  if (mb >= 1000) return `${(mb / 1000).toFixed(1)} GB`;
  return mb >= 1 ? `${Math.round(mb)} MB` : `${Math.max(1, Math.round(mb * 1000))} KB`;
}
