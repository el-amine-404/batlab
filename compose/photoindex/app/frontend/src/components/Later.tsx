import { Suspense, useEffect, useRef, useState, type ReactNode } from "react";

/** A part of a long page made only when it comes near the screen (or the menu goes to it, #id), so the first
 * screen is drawn without waiting for all the rest. Until then a box of about its height holds its place, so
 * nothing below jumps; it keeps the part's id, for the menu's links to find it. */
export function Later({ id, height, children }: { id?: string; height: number; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const asked = () => !!id && location.hash === `#${id}`;
  const [shown, setShown] = useState(asked);
  useEffect(() => {
    if (shown) return;
    const go = () => setShown(true);
    const onHash = () => { if (asked()) go(); };
    window.addEventListener("hashchange", onHash);
    if (!("IntersectionObserver" in window)) { go(); return; }
    const seen = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) go(); }, { rootMargin: "200px 0px" });
    if (box.current) seen.observe(box.current);
    return () => {
      window.removeEventListener("hashchange", onHash);
      seen.disconnect();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown]);
  // Gone to from the menu: the part, once made, is taller than its stand-in; go to where it really is.
  useEffect(() => {
    if (shown && asked()) requestAnimationFrame(() => document.getElementById(id!)?.scrollIntoView());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown]);
  const holder = <div ref={box} id={id} className="later" style={{ minHeight: height }} aria-busy="true" />;
  // A part whose code is fetched when needed (lazy) keeps the stand-in until it is there.
  if (shown) return <Suspense fallback={holder}>{children}</Suspense>;
  return holder;
}
