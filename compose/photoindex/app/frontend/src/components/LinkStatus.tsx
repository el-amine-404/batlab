import { useEffect, useState } from "react";

import { LINK, RETRY, type LinkState } from "@/lib/api";

const SAID: Record<Exclude<LinkState, "ok">, string> = {
  busy: "lab2 is busy right now. Trying again by itself…",
  down: "Can't reach lab2. Trying again by itself…",
  offline: "You're offline. The page updates when you're back.",
};

/** A line at the bottom while lab2 is busy or away (lib/api.ts says when), gone when an answer comes. */
export function LinkStatus() {
  const [state, setState] = useState<LinkState>("ok");
  useEffect(() => {
    const changed = (e: Event) => setState((e as CustomEvent<{ state: LinkState }>).detail.state);
    const offline = () => setState("offline");
    window.addEventListener(LINK, changed);
    window.addEventListener("offline", offline);
    return () => { window.removeEventListener(LINK, changed); window.removeEventListener("offline", offline); };
  }, []);
  if (state === "ok") return null;
  return (
    <div className={`link-status ${state}`} role="status" aria-live="polite">
      <span>{SAID[state]}</span>
      {state !== "offline" && (
        <button type="button" className="btn small" onClick={() => window.dispatchEvent(new Event(RETRY))}>Try now</button>
      )}
    </div>
  );
}
