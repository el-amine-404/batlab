import "@/styles/photos.css";
import { Check, Play, RotateCcw, Trash2 } from "lucide-react";
import { useMemo, useRef, useState } from "react";

import { Problem, Skeleton } from "@/components/ui";
import { Toast, type Toasted } from "@/components/Toast";
import { ApiError, post } from "@/lib/api";
import { fmt, useData } from "@/lib/hooks";
import { usePickGestures } from "@/lib/pickGestures";

type InTrash = { id: number; path: string; name: string; kind: string; size: number; at: string; by: string; emptied: boolean };
type Listing = { files: InTrash[]; count: number; bytes: number; to_delete: number };

const size = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e6 ? `${Math.round(b / 1e6)} MB` : `${Math.round(b / 1e3)} kB`);
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** The trash: the photos and videos put in it, shown nowhere else. Restore puts them back where they were.
 * Emptying it only marks them to be deleted: step 7 deletes the files (and their sidecars) from the library, and
 * until then each can still be restored. */
export function TrashPage() {
  const list = useData<Listing>("/trash");
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [note, setNote] = useState<Toasted | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [area, setArea] = useState<HTMLElement | null>(null);
  const anchor = useRef<number | null>(null);
  const files = list.data?.files ?? [];
  const ids = useMemo(() => files.map((f) => f.id), [files]);
  const pick = usePickGestures({ box: area, ids, picked, setPicked, anchor });
  const act = async (path: string, body: object) => {
    setBusy(true); setProblem(null);
    try {
      const out = await post<{ what: string; change?: number | null }>(path, body);
      setNote({ text: `${out.what}.`, change: out.change }); setPicked(new Set()); list.reload();
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const restore = (which: number[]) => act("/trash/restore", { files: which });
  const empty = () => {
    const n = files.filter((f) => !f.emptied).length;
    if (!window.confirm(`Empty the trash? The ${fmt(n)} ${n === 1 ? "file" : "files"} in it will be deleted from the library in step 7 (with their sidecars). Until then each can still be restored here.`)) return;
    void act("/trash/empty", {});
  };
  const d = list.data;
  const waiting = files.filter((f) => !f.emptied).length;
  return (
    <main className="wrap" id="trash">
      <section className="card">
        <div className="head"><div>
          <h2>Trash</h2>
          <div className="sub">Photos and videos put here are shown nowhere else (Photos, the map, the timeline, Duplicates); the files are untouched. Restore puts them back where they were. Emptying the trash deletes nothing yet: the files are deleted from the library in step 7, and until then each can still be restored.</div>
        </div></div>
        {d && d.count > 0 && <div className="row trash-bar">
          <span className="sub"><b>{fmt(d.count)}</b> {d.count === 1 ? "file" : "files"}, {size(d.bytes)}{d.to_delete ? ` · ${fmt(d.to_delete)} to delete in step 7` : ""}</span>
          <span className="row trash-acts">
            <button type="button" className="btn small" disabled={busy || !picked.size} onClick={() => restore([...picked])}><RotateCcw size={15} aria-hidden />Restore {picked.size ? fmt(picked.size) : ""} picked</button>
            <button type="button" className="btn small" disabled={busy} onClick={() => restore(ids)}><RotateCcw size={15} aria-hidden />Restore all</button>
            <button type="button" className="btn small danger" disabled={busy || !waiting} onClick={empty} title="Marks them to be deleted in step 7; nothing is deleted now"><Trash2 size={15} aria-hidden />Empty the trash</button>
          </span>
        </div>}
        {problem && <Problem text={problem} />}
      </section>
      {list.error ? <Problem text={list.error} /> : !d ? <Skeleton height={300} /> : !d.count ? (
        <section className="card"><div className="empty">The trash is empty. Pick photos on the Photos page and press Delete to put them here.</div></section>
      ) : (
        <section className="card">
          <ul ref={setArea} className={`photo-grid${picked.size ? " photos-picking" : ""}`}>
            {files.map((f) => {
              const on = picked.has(f.id);
              return (
                <li key={f.id} data-pick-id={f.id} className={on ? "picked" : undefined}>
                  <div className="photo-wrap">
                    <button type="button" className="photo-cell" onClick={(e) => pick(f.id, { shift: e.shiftKey })} onMouseDown={(e) => { if (e.shiftKey) e.preventDefault(); }}
                      title={`${f.path}\nPut in the trash ${f.at.slice(0, 16).replace("T", " ")}${f.by ? ` by ${f.by}` : ""}${f.emptied ? "\nTo delete in step 7" : ""}`}>
                      <img src={`/api/v1/files/${f.id}/thumb.jpg`} alt="" loading="lazy" decoding="async" draggable={false} width={180} height={180} />
                      {f.kind === "video" && <span className="photo-video" aria-label="Video"><Play size={10} fill="currentColor" aria-hidden />Video</span>}
                    </button>
                    <button type="button" className="pick-box" role="checkbox" aria-checked={on} onClick={(e) => pick(f.id, { shift: e.shiftKey })}
                      aria-label={`Pick ${f.name}`}><span className="pick-dot">{on && <Check size={14} strokeWidth={3} aria-hidden />}</span></button>
                  </div>
                  <div className="photo-info">
                    <span className="photo-name" title={f.path}>{f.name}</span>
                    {f.emptied && <span className="photo-marks"><span className="trash-gone">To delete</span></span>}
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      )}
      <Toast toast={note} above={false} onClose={() => setNote(null)} onUndone={() => { void list.reload(); }} />
    </main>
  );
}
