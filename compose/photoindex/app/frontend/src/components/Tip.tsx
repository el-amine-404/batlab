import "@/styles/tip.css";
import { Info } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";

// On a phone the whole width (less a margin), to read it at ease; elsewhere a card of 320 px.
const boxWidth = () => (window.innerWidth <= 600 ? window.innerWidth - 24 : Math.min(320, window.innerWidth - 16));

/** A small (i) that says what something means: shown on hover or focus with a mouse, and on a tap on a phone
 * (where nothing hovers). A tap elsewhere, or Escape, closes it. The text stays in the page for screen readers. */
export function Tip({ text, label, size = 14 }: { text: ReactNode; label?: string; size?: number }) {
  const [open, setOpen] = useState(false);
  const [side, setSide] = useState<{ left: number; top: number; up: boolean } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const box = useRef<HTMLSpanElement>(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => {
      if (e instanceof KeyboardEvent) { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); } return; }
      if (!button.current?.contains(e.target as Node) && !box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", away, true);
    document.addEventListener("keydown", away, true);
    // It follows its (i) when the page or a panel scrolls.
    const follow = () => place();
    window.addEventListener("scroll", follow, true);
    window.addEventListener("resize", follow);
    return () => {
      document.removeEventListener("pointerdown", away, true); document.removeEventListener("keydown", away, true);
      window.removeEventListener("scroll", follow, true); window.removeEventListener("resize", follow);
    };
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  // Kept in the window: under the (i), or over it near the bottom; never past the sides.
  const place = () => {
    if (!button.current) return;
    const r = button.current.getBoundingClientRect();
    const width = boxWidth();
    const left = Math.max(8, Math.min(window.innerWidth - width - 8, r.left + r.width / 2 - width / 2));
    const up = r.bottom > window.innerHeight * 0.65;
    setSide({ left, top: up ? r.top - 6 : r.bottom + 6, up });
  };
  useLayoutEffect(() => { if (open) place(); else setSide(null); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <span className="tip" onMouseEnter={(e) => { if (e.nativeEvent instanceof PointerEvent && e.nativeEvent.pointerType === "mouse") setOpen(true); }}
      onMouseLeave={(e) => { if (e.nativeEvent instanceof PointerEvent && e.nativeEvent.pointerType === "mouse") setOpen(false); }}>
      <button ref={button} type="button" className="tip-btn" aria-label={label ? `What “${label}” means` : "What it means"} aria-expanded={open}
        aria-describedby={open ? id : undefined} onClick={(e) => { e.preventDefault(); e.stopPropagation(); setOpen(!open); }}>
        <Info size={size} aria-hidden />
      </button>
      {open && side && (
        <span ref={box} id={id} role="tooltip" className={`tip-box${side.up ? " up" : ""}`}
          style={{ left: side.left, top: side.top, width: boxWidth() }}>{text}</span>
      )}
    </span>
  );
}

/** A label with its (i): "Latitude (i)". */
export function Term({ children, tip }: { children: ReactNode; tip: ReactNode }) {
  return <span className="term">{children}<Tip text={tip} label={typeof children === "string" ? children : undefined} size={13} /></span>;
}
