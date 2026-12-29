import { Check, ExternalLink, EyeOff, ImageOff, Plus, RotateCcw, ScanFace, UserX, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { CopyPath, useCopyRoot } from "@/components/Actions";
import { faceSrc } from "@/components/TreeBits";
import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { usePersisted } from "@/lib/hooks";

type Box = [number, number, number, number];
type Face = { id: number; box: Box; key: string; name: string; source: string; group: number };
type InPhoto = { file_id: number; path: string; faces: Face[] };
type Named = { key: string; name: string; faces: number[] };
type Look = { face: { box: Box; score: number; picture: string } | null; same: { id: number; name: string } | null; like: { key: string; name: string; score: number }[] };
type Kind = "face" | "unseen";
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const ADDED: Record<string, string> = { hand: "drawn by hand", maybe: "from the maybe list", unseen: "face not visible" };
const place = (b: Box) => ({ left: `${b[0] * 100}%`, top: `${b[1] * 100}%`, width: `${(b[2] - b[0]) * 100}%`, height: `${(b[3] - b[1]) * 100}%` });

/** The whole photo a face comes from, to see who is with whom and where: each face found in it framed, the
 * one looked at in colour, with its name when known. A frame can be hidden (Faces). A click on a face says
 * who it is (search, or someone new), or that it isn't a face (a statue, a poster, the TV), or not them. A face the finder missed can be added: a box drawn round it is looked at closely,
 * and what is found is shown before anything is kept; so can someone whose face can't be seen, by name. */
export function PhotoView({ fileId, faceId, mark, onClose, onChanged }: { fileId: number; faceId?: number; mark?: Box; onClose: () => void; onChanged?: () => void }) {
  const [data, setData] = useState<InPhoto | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [boxes, setBoxes] = usePersisted("photo:boxes", "on", ["on", "off"] as const);
  const [drawing, setDrawing] = useState<Kind | null>(null);
  const [drawn, setDrawn] = useState<{ box: Box; kind: Kind } | null>(null);
  const [found, setFound] = useState<Box | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [picked, setPicked] = useState<number | null>(null);
  const root = useCopyRoot();
  const load = useCallback(() => {
    request<InPhoto>(`/photos/${fileId}/faces`).then(setData, (e) => setProblem(said(e)));
  }, [fileId]);
  useEffect(load, [load]);
  const busy = drawing !== null || drawn !== null || picked !== null;
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (busy) { setDrawing(null); setDrawn(null); setPicked(null); } else onClose();
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose, busy]);
  useEffect(() => { if (!drawn) setFound(null); }, [drawn]);
  const start = (kind: Kind) => { setDrawn(null); setPicked(null); setNote(null); setDrawing(drawing === kind ? null : kind); };
  const takeAway = async (id: number) => {
    if (!confirm("Take this face off the photo? (It can be undone in History.)")) return;
    try {
      await post(`/faces/${id}/remove`, {});
      setNote("Taken off the photo. History can undo it.");
      load();
      onChanged?.();
    } catch (e) { setProblem(said(e)); }
  };
  const others = faceId === undefined ? 0 : data?.faces.filter((f) => f.id !== faceId).length ?? 0;
  return (
    <div className="lightbox" role="dialog" aria-modal="true" aria-label="The whole photo" onClick={() => { if (!busy) onClose(); }}>
      <figure onClick={(e) => e.stopPropagation()}>
        <div className="photo-frame">
          <img src={`/api/v1/files/${fileId}/thumb.jpg?big=true`} alt="The whole photo" draggable={false} />
          {boxes === "on" && data?.faces.map((f) => {
            const mine = f.id === faceId;
            const label = f.name || (mine ? "this face" : "?");
            const cls = `face-box${mine ? " mine" : ""}${f.source === "unseen" ? " unseen" : ""}`;
            const added = ADDED[f.source] ? ` (added: ${ADDED[f.source]})` : "";
            return (
              <span key={f.id} className={`face-box-wrap${picked === f.id ? " picked" : ""}`} style={place(f.box)}>
                <button type="button" className={cls} disabled={drawing !== null || drawn !== null}
                  onClick={() => { setNote(null); setPicked(picked === f.id ? null : f.id); }}
                  title={(f.name ? `${f.name}: name it, or not them` : "Who is it? Name it, or not a face") + added}><span>{label}</span></button>
                {f.source && !busy && <button className="face-box-x" aria-label="Take this face off the photo" title="Take this face off the photo" onClick={() => takeAway(f.id)}><X size={12} /></button>}
              </span>
            );
          })}
          {drawing && <DrawLayer kind={drawing} onDrawn={(box) => { setDrawn({ box, kind: drawing }); setDrawing(null); }} />}
          {drawn && <span className="face-box drawn" style={place(drawn.box)} />}
          {found && <span className="face-box found" style={place(found)} />}
          {mark && <span className="face-box maybe" style={place(mark)} title="The maybe face" />}
        </div>
        <figcaption>
          {data && <span className="sub mono" title={root ? `${root}/${data.path}` : data.path}>{data.path}</span>}
          {data && <CopyPath path={data.path} root={root} />}
          {data && <span className="sub">{data.faces.length === 1 ? "1 face found" : `${data.faces.length} faces found`}{others ? `, ${others} besides this one` : ""}{data.faces.length ? ". Click a face to name it, or to say it isn't one" : ""}</span>}
          <span className="photo-add">
            <button className={`btn small${drawing === "face" ? " primary" : ""}`} onClick={() => start("face")} aria-pressed={drawing === "face"}
              title="A face that wasn't found: draw a box round it"><ScanFace size={14} aria-hidden />Add a face</button>
            <button className={`btn small${drawing === "unseen" ? " primary" : ""}`} onClick={() => start("unseen")} aria-pressed={drawing === "unseen"}
              title="Someone in the photo whose face can't be seen (back turned, blurred): a box and their name"><EyeOff size={14} aria-hidden />Someone, face not visible</button>
          </span>
          <label className="photo-toggle"><input type="checkbox" checked={boxes === "on"} onChange={(e) => setBoxes(e.target.checked ? "on" : "off")} />Frame the faces</label>
        </figcaption>
        {drawing && <p className="photo-hint">{drawing === "face" ? "Drag a box round the face. Roughly is enough: the face in it is found exactly, and shown before anything is kept." : "Drag a box round the person, then say who it is."} Escape to stop.</p>}
        {drawn && <AddPanel key={drawn.box.join()} fileId={fileId} box={drawn.box} kind={drawn.kind} onFound={setFound}
          onAgain={() => { const k = drawn.kind; setDrawn(null); setDrawing(k); }} onCancel={() => setDrawn(null)}
          onSaved={(text) => { setDrawn(null); setNote(text); load(); onChanged?.(); }} />}
        {picked !== null && data?.faces.find((f) => f.id === picked) && <FacePanel key={picked} face={data.faces.find((f) => f.id === picked)!}
          onOpen={onClose} onCancel={() => setPicked(null)}
          onSaved={(text) => { setPicked(null); setNote(text); load(); onChanged?.(); }} />}
        {note && <p className="photo-note" role="status"><Check size={14} aria-hidden />{note}<button className="icon-btn" aria-label="Close" onClick={() => setNote(null)}><X size={14} /></button></p>}
        {problem && <Problem text={problem} />}
        <button className="close" aria-label="Close" onClick={onClose}><X size={20} /></button>
      </figure>
    </div>
  );
}

function DrawLayer({ kind, onDrawn }: { kind: Kind; onDrawn: (box: Box) => void }) {
  const layer = useRef<HTMLDivElement>(null);
  const [start, setStart] = useState<[number, number] | null>(null);
  const [now, setNow] = useState<[number, number] | null>(null);
  const at = (e: React.PointerEvent): [number, number] => {
    const r = layer.current!.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
  };
  const box: Box | null = start && now ? [Math.min(start[0], now[0]), Math.min(start[1], now[1]), Math.max(start[0], now[0]), Math.max(start[1], now[1])] : null;
  return (
    <div ref={layer} className={`draw-layer ${kind}`} aria-label="Drag a box on the photo"
      onPointerDown={(e) => { e.preventDefault(); layer.current?.setPointerCapture(e.pointerId); const p = at(e); setStart(p); setNow(p); }}
      onPointerMove={(e) => { if (start) setNow(at(e)); }}
      onPointerUp={() => {
        if (box && box[2] - box[0] > 0.01 && box[3] - box[1] > 0.01) onDrawn(box);
        setStart(null); setNow(null);
      }}>
      {box && <span className="face-box drawn" style={place(box)} />}
    </div>
  );
}

function AddPanel({ fileId, box, kind, onFound, onAgain, onCancel, onSaved }: {
  fileId: number; box: Box; kind: Kind; onFound: (b: Box | null) => void; onAgain: () => void; onCancel: () => void; onSaved: (text: string) => void;
}) {
  const [look, setLook] = useState<Look | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [named, setNamed] = useState<Named[] | null>(null);
  const [who, setWho] = useState<{ key?: string; name: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    request<{ people: Named[] }>("/people").then((d) => setNamed(d.people.filter((p) => p.name)), () => setNamed([]));
    if (kind === "face") post<Look>(`/photos/${fileId}/faces/look`, { box }).then((l) => { setLook(l); onFound(l.face && !l.same ? l.face.box : null); }, (e) => setProblem(said(e)));
  }, [fileId, box, kind]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = async () => {
    setBusy(true);
    try {
      await post(`/photos/${fileId}/faces`, { box, kind, person: who?.key, name: who && !who.key ? who.name : undefined });
      onSaved(`${kind === "face" ? "Face added" : "Added"}${who ? `: ${who.name}` : ""}. History can undo it.`);
    } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  const found = look?.face;
  const ready = kind === "unseen" ? !!who : !!found && !look?.same;
  return (
    <div className="add-face" role="region" aria-label={kind === "face" ? "The face found in the box" : "Who is in the box"}>
      {kind === "face" && !look && !problem && <p className="sub">Looking closely at the box…</p>}
      {kind === "face" && look && !found && <p><b>No face found in that box.</b> <span className="sub">Draw it again round the face, a little bigger.</span></p>}
      {kind === "face" && look?.same && <p><b>That face is there already</b>{look.same.name ? `: ${look.same.name}` : " (not named yet)"}. <span className="sub">Nothing to add.</span></p>}
      {found && !look?.same && (
        <div className="add-face-found">
          <img src={found.picture} alt="The face found" width={96} height={96} />
          <div>
            <b>This face was found in the box</b> <span className="sub">(framed in green on the photo).</span>
            <p className="sub">The finder is {Math.round(found.score * 100)}% sure of it; by itself it keeps faces from 50%. Not the right face? Draw again.</p>
          </div>
        </div>
      )}
      {(kind === "unseen" || (found && !look?.same)) && <WhoPicker named={named} like={look?.like ?? []} who={who} setWho={setWho} required={kind === "unseen"} />}
      {problem && <Problem text={problem} />}
      <div className="add-face-do">
        <button className="btn primary small" onClick={save} disabled={!ready || busy}><Plus size={14} aria-hidden />{busy ? "Saving…" : who ? `Save as ${who.name}` : "Save the face"}</button>
        <button className="btn small" onClick={onAgain} disabled={busy}><RotateCcw size={14} aria-hidden />Draw again</button>
        <button className="btn small ghost" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </div>
  );
}

type Done = { key: string; change: number | null; what: string };

/** A face of the photo: who it is (only this face, or its whole group), or not them, or not a face at all. */
function FacePanel({ face, onOpen, onCancel, onSaved }: { face: Face; onOpen: () => void; onCancel: () => void; onSaved: (text: string) => void }) {
  const [named, setNamed] = useState<Named[] | null>(null);
  const [like, setLike] = useState<Look["like"]>([]);
  const [who, setWho] = useState<{ key?: string; name: string } | null>(null);
  const [whole, setWhole] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const here = useRef<HTMLDivElement>(null);
  useEffect(() => { here.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, []);
  useEffect(() => {
    request<{ people: Named[] }>("/people").then((d) => setNamed(d.people.filter((p) => p.name)), () => setNamed([]));
    request<Look["like"]>(`/faces/${face.id}/like`).then(setLike, () => setLike([]));
  }, [face.id]);
  const group = face.key.startsWith("g") && face.group > 1 ? face.group : 0;
  const act = async (work: () => Promise<Done>) => {
    setBusy(true); setProblem(null);
    try {
      const out = await work();
      onSaved(`${out.what || "Done"}. History can undo it.`);
    } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  const save = () => act(() => {
    if (!who) throw new Error();
    if (whole && group) {
      return who.key
        ? post<Done>("/people-merge", { keys: [face.key, who.key], into: who.key })
        : request<Done>(`/people/${face.key}`, { method: "PUT", body: JSON.stringify({ name: who.name })});
    }
    return post<Done>(`/faces/${face.id}/who`, who.key ? { person: who.key } : { name: who.name });
  });
  const notFace = () => act(() => post<Done>(`/faces/${face.id}/remove`, {}));
  const notThem = () => act(() => post<Done>(`/people/${face.key}/remove`, { faces: [face.id] }));
  return (
    <div ref={here} className="add-face" role="region" aria-label="This face">
      <div className="add-face-found">
        <img src={faceSrc(face.id)} alt="The face" width={96} height={96} />
        <div>
          <b>{face.name ? face.name : "Not named yet"}</b>
          <p className="sub">{face.name ? "Not them? Say who it is, or Not " + face.name + "." : group ? `In a group of ${group} faces alike, not named yet.` : "In no group yet."}</p>
          {face.key && <a className="btn small ghost" href={`#/people/${face.key}`} onClick={onOpen}><ExternalLink size={14} aria-hidden />{face.name ? `Open ${face.name}` : "Open its group"}</a>}
        </div>
      </div>
      <WhoPicker named={named} like={like} who={who} setWho={setWho} required />
      {who && group > 0 && (
        <fieldset className="add-face-scope">
          <label><input type="radio" checked={!whole} onChange={() => setWhole(false)} />Only this face</label>
          <label><input type="radio" checked={whole} onChange={() => setWhole(true)} />This face and the {group - 1} others of its group</label>
        </fieldset>
      )}
      {problem && <Problem text={problem} />}
      <div className="add-face-do">
        <button className="btn primary small" onClick={save} disabled={!who || busy}><Check size={14} aria-hidden />{busy ? "Saving…" : who ? `It is ${who.name}` : "Pick who it is"}</button>
        {face.name && <button className="btn small" onClick={notThem} disabled={busy} title={`This face isn't ${face.name}: taken from them, and not suggested to them again`}><UserX size={14} aria-hidden />Not {face.name}</button>}
        <button className="btn small" onClick={notFace} disabled={busy} title="Not a face, or not one to name: a statue, a poster or painting, someone on TV, an animal. It goes from the photo and the groups."><ImageOff size={14} aria-hidden />Not a face</button>
        <button className="btn small ghost" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </div>
  );
}

function WhoPicker({ named, like, who, setWho, required }: {
  named: Named[] | null; like: Look["like"]; who: { key?: string; name: string } | null; setWho: (w: { key?: string; name: string } | null) => void; required: boolean;
}) {
  const [text, setText] = useState("");
  const typed = text.trim().replace(/\s+/g, " ");
  const shown = typed ? (named ?? []).filter((p) => p.name.toLowerCase().includes(typed.toLowerCase())).slice(0, 8) : [];
  const exact = (named ?? []).some((p) => p.name.toLowerCase() === typed.toLowerCase());
  if (who) return <p className="add-face-who">Who: <b>{who.name}</b>{who.key ? "" : " (someone new)"} <button className="btn small ghost" onClick={() => setWho(null)}>Change</button></p>;
  return (
    <div className="add-face-pick">
      <label className="sub" htmlFor="add-face-name">{required ? "Who is it?" : "Who is it? Or leave it: the face joins the group of faces like it."}</label>
      {like.length > 0 && (
        <div className="add-face-like">
          {like.map((l) => {
            const p = named?.find((n) => n.key === l.key);
            return <button key={l.key} className="btn small" onClick={() => setWho({ key: l.key, name: l.name })} title={`${Math.round(l.score * 100)}% alike, by the closest of their faces`}>
              {p?.faces[0] !== undefined && <img src={faceSrc(p.faces[0])} alt="" width={22} height={22} />}Looks like {l.name}</button>;
          })}
        </div>
      )}
      <input id="add-face-name" value={text} onChange={(e) => setText(e.target.value)} maxLength={120} placeholder="Search a name, or type a new one" autoComplete="off" />
      {typed && (
        <ul className="name-list in-pop" role="listbox">
          {shown.map((p) => (
            <li key={p.key} role="option" aria-selected={false}>
              <button type="button" onClick={() => setWho({ key: p.key, name: p.name })}>
                {p.faces[0] !== undefined && <img src={faceSrc(p.faces[0])} alt="" width={28} height={28} />}<span><b>{p.name}</b></span>
              </button>
            </li>
          ))}
          {!exact && <li><button type="button" onClick={() => setWho({ name: typed })}><Plus size={14} aria-hidden /><span><b>Someone new: “{typed}”</b></span></button></li>}
        </ul>
      )}
    </div>
  );
}
