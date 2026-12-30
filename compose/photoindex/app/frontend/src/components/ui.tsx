import "@/styles/ui.css";
import { useLayoutEffect, useRef } from "react";

import { fmt, reduceMotion } from "@/lib/hooks";

/** A number that counts up the first time it is shown. Each step is written into its text, not drawn again
 * by React: a page of them stays smooth. */
export function Count({ value, digits = 0, className }: { value: number | undefined; digits?: number; className?: string }) {
  const box = useRef<HTMLSpanElement>(null);
  const started = useRef(false);
  // The text is only ever written here (React leaves the span empty), so the two never disagree.
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    if (value === undefined) { el.textContent = "–"; return; }
    if (started.current || reduceMotion()) { el.textContent = fmt(value, digits); return; }
    started.current = true;
    const t0 = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const x = Math.min(1, (now - t0) / 1400);
      el.textContent = fmt(value * (1 - (1 - x) ** 4), digits);
      if (x < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(frame); el.textContent = fmt(value, digits); };
  }, [value, digits]);
  return <span ref={box} className={`n ${className ?? ""}`} />;
}

export function Skeleton({ height }: { height: number }) {
  return <div className="skeleton" style={{ height }} aria-hidden />;
}

export function Problem({ text }: { text: string }) {
  return <div className="empty problem" role="alert">{text}</div>;
}
