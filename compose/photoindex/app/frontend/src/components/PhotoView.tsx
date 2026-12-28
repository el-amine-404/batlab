import { X } from "lucide-react";
import { useEffect, useState } from "react";

import { CopyPath, useCopyRoot } from "@/components/Actions";
import { Problem } from "@/components/ui";
import { ApiError, request } from "@/lib/api";
import { usePersisted } from "@/lib/hooks";

type InPhoto = { file_id: number; path: string; faces: { id: number; box: [number, number, number, number]; key: string; name: string }[] };

/** The whole photo a face comes from, to see who is with whom and where: each face found in it framed, the
 * one looked at in colour, with its name when known. A frame can be hidden (Faces), and a click on another
 * face opens its person. */
export function PhotoView({ fileId, faceId, onClose }: { fileId: number; faceId?: number; onClose: () => void }) {
  const [data, setData] = useState<InPhoto | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [boxes, setBoxes] = usePersisted("photo:boxes", "on", ["on", "off"] as const);
  const root = useCopyRoot();
  useEffect(() => {
    request<InPhoto>(`/photos/${fileId}/faces`).then(setData, (e) => setProblem(e instanceof ApiError ? e.message : "Something went wrong."));
  }, [fileId]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose]);
  const others = data?.faces.filter((f) => f.id !== faceId).length ?? 0;
  return (
    <div className="lightbox" role="dialog" aria-modal="true" aria-label="The whole photo" onClick={onClose}>
      <figure onClick={(e) => e.stopPropagation()}>
        <div className="photo-frame">
          <img src={`/api/v1/files/${fileId}/thumb.jpg?big=true`} alt="The whole photo" />
          {boxes === "on" && data?.faces.map((f) => {
            const [x1, y1, x2, y2] = f.box;
            const mine = f.id === faceId;
            const label = f.name || (mine ? "this face" : "?");
            const style = { left: `${x1 * 100}%`, top: `${y1 * 100}%`, width: `${(x2 - x1) * 100}%`, height: `${(y2 - y1) * 100}%` };
            return f.key && !mine
              ? <a key={f.id} className="face-box" style={style} href={`#/people/${f.key}`} onClick={onClose} title={f.name ? `Open ${f.name}` : "Open this face's group"}><span>{label}</span></a>
              : <span key={f.id} className={`face-box${mine ? " mine" : ""}`} style={style}><span>{label}</span></span>;
          })}
        </div>
        <figcaption>
          {data && <span className="sub mono" title={root ? `${root}/${data.path}` : data.path}>{data.path}</span>}
          {data && <CopyPath path={data.path} root={root} />}
          {data && <span className="sub">{data.faces.length === 1 ? "1 face found" : `${data.faces.length} faces found`}{others ? `, ${others} besides this one: click one to open it` : ""}</span>}
          <label className="photo-toggle"><input type="checkbox" checked={boxes === "on"} onChange={(e) => setBoxes(e.target.checked ? "on" : "off")} />Frame the faces</label>
        </figcaption>
        {problem && <Problem text={problem} />}
        <button className="close" aria-label="Close" onClick={onClose}><X size={20} /></button>
      </figure>
    </div>
  );
}
