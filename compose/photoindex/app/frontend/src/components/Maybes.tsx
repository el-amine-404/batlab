import { Check, ImageOff, Maximize2, RotateCcw, ScanFace } from "lucide-react";
import { Crumbs } from "@/components/Crumbs";
import { useState } from "react";

import { PhotoView } from "@/components/LazyPhotoView";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { fmt, useData } from "@/lib/hooks";

type Maybe = { id: number; file_id: number; path: string; score: number; size_px: number; face_id: number | null; box: [number, number, number, number] };
type List = { maybes: Maybe[]; waiting: number; faces: number; no: number };
type Answer = "" | "face" | "no";
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** The faces the finder saw but wasn't sure of (under its 50%), for a person to say: a face, or not. A face
 * joins the photo's faces (and the groups, at the next grouping); each answer can be changed. */
export function Maybes() {
  const [tab, setTab] = useState<Answer>("");
  const { data, error, reload } = useData<List>(`/maybes?answer=${tab}&limit=300`, 300_000);
  const [busy, setBusy] = useState<number | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [last, setLast] = useState<{ id: number; text: string } | null>(null);
  const [whole, setWhole] = useState<Maybe | null>(null);
  const answer = async (m: Maybe, to: Answer) => {
    setBusy(m.id);
    setProblem(null);
    try {
      await post(`/maybes/${m.id}`, { answer: to });
      setLast(to ? { id: m.id, text: to === "face" ? "Kept as a face." : "Marked not a face." } : null);
      await reload();
    } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  const undo = async () => {
    if (!last) return;
    try { await post(`/maybes/${last.id}`, { answer: "" }); setLast(null); await reload(); } catch (e) { setProblem(said(e)); }
  };
  return (
    <section className="card" aria-labelledby="mbh">
      <div className="head">
        <div>
          <Crumbs items={[{ label: "People", href: "#/people" }, { label: "Maybe a face?" }]} />
          <h1 id="mbh" style={{ fontSize: 22, margin: 0 }}>Maybe a face?</h1>
          <div className="sub" style={{ maxWidth: "75ch" }}>
            The finder saw these but wasn't sure enough to keep them (it keeps faces by itself from 50% sure): faces turned aside or half hidden, and things that only look like faces.
            Say which are faces: those join their photo's faces, and the groups at the next grouping. An answer can be changed in the other tabs.
          </div>
        </div>
      </div>
      <div className="seg" role="group" aria-label="Which ones">
        <button aria-pressed={tab === ""} onClick={() => setTab("")}>To answer{data ? ` (${fmt(data.waiting)})` : ""}</button>
        <button aria-pressed={tab === "face"} onClick={() => setTab("face")}>Faces{data ? ` (${fmt(data.faces)})` : ""}</button>
        <button aria-pressed={tab === "no"} onClick={() => setTab("no")}>Not faces{data ? ` (${fmt(data.no)})` : ""}</button>
      </div>
      {last && <p className="note" role="status"><Check size={14} aria-hidden />{last.text} <button className="btn small ghost" onClick={undo}><RotateCcw size={14} aria-hidden />Undo</button></p>}
      {problem && <Problem text={problem} />}
      {error ? <Problem text={error} /> : !data ? <Skeleton height={300} /> : data.maybes.length === 0 ? (
        <div className="empty">{tab === "" ? "Nothing to answer. The maybe faces are looked for one folder at a time." : "None yet."}</div>
      ) : (
        <div className="maybes">
          {data.maybes.map((m) => (
            <figure key={m.id} className="maybe">
              <img src={`/api/v1/maybes/${m.id}.jpg`} alt="" width={160} height={160} loading="lazy" />
              <figcaption>
                <span className="sub" title={m.path}>{Math.round(m.score * 100)}% sure · {m.path.split("/").pop()}</span>
                <span className="maybe-do">
                  {tab !== "face" && <button className="btn small primary" onClick={() => answer(m, "face")} disabled={busy === m.id}><ScanFace size={14} aria-hidden />Face</button>}
                  {tab !== "no" && <button className="btn small" onClick={() => answer(m, "no")} disabled={busy === m.id}><ImageOff size={14} aria-hidden />Not a face</button>}
                  {tab !== "" && <button className="btn small ghost" onClick={() => answer(m, "")} disabled={busy === m.id}><RotateCcw size={14} aria-hidden />Ask again</button>}
                  <button className="icon-btn" aria-label="See the whole photo" title="See the whole photo" onClick={() => setWhole(m)}><Maximize2 size={14} /></button>
                </span>
              </figcaption>
            </figure>
          ))}
        </div>
      )}
      {whole && <PhotoView fileId={whole.file_id} faceId={whole.face_id ?? undefined} mark={whole.face_id ? undefined : whole.box} onClose={() => setWhole(null)} onChanged={reload} />}
    </section>
  );
}
