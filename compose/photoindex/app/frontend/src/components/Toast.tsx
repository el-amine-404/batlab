import "@/styles/toast.css";
import { CheckCircle2, CircleAlert, Undo2, X } from "lucide-react";
import { useEffect, useState } from "react";

import { undoChange } from "@/components/History";
import { ApiError } from "@/lib/api";

export type Toasted = { text: string; change?: number | null; bad?: boolean; link?: { href: string; label: string } };

/** What was just done, at the bottom (above the pick bar when it is there): solid, one line or two, with Undo
 * when the change can be undone; it goes by itself after a while, or with ✕. */
export function Toast({ toast, above, onClose, onUndone }: { toast: Toasted | null; above: boolean; onClose: () => void; onUndone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [shown, setShown] = useState<Toasted | null>(toast);
  useEffect(() => { setShown(toast); setBusy(false); }, [toast]);
  useEffect(() => {
    if (!shown) return;
    const t = window.setTimeout(onClose, shown.change ? 10_000 : 6_000);
    return () => window.clearTimeout(t);
  }, [shown]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!shown) return null;
  const undo = async () => {
    if (!shown.change) return;
    setBusy(true);
    try {
      await undoChange(shown.change);
      onUndone();
      setShown({ text: "Undone." });
    } catch (e) {
      setShown({ text: e instanceof ApiError ? e.message : "It could not be undone.", bad: true });
    }
  };
  const Icon = shown.bad ? CircleAlert : CheckCircle2;
  return (
    <div className={`toast${above ? " above" : ""}${shown.bad ? " bad" : ""}`} role="status" aria-live="polite">
      <Icon size={18} aria-hidden className="toast-icon" />
      <span className="toast-text">{shown.text}</span>
      {shown.link && <a className="toast-undo" href={shown.link.href} onClick={onClose}>{shown.link.label}</a>}
      {shown.change ? <button type="button" className="toast-undo" onClick={undo} disabled={busy}><Undo2 size={15} aria-hidden />{busy ? "Undoing…" : "Undo"}</button> : null}
      <button type="button" className="toast-close" onClick={onClose} aria-label="Close"><X size={16} /></button>
    </div>
  );
}
