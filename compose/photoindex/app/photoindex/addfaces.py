"""Faces the finder missed, added by people (people.add_face keeps them, with the history).

  - Drawn by hand: a box drawn roughly around a face is looked at closely (a crop around it, made bigger, and
    the finder told to take less sure faces): the face found in it, nearest its middle, is shown before it is
    kept. Nothing like a face in the box: nothing is kept.
  - The maybe list: the faces the finder saw but wasn't sure enough of (under its 0.5), kept aside in
    face_maybes with a small picture each, for people to say face or not. Tried on one folder at a time.
  - Someone whose face can't be seen (back turned, too blurred): a box with a name, no face description, so
    never grouped.

Nothing here writes to a photo.
"""

import base64
import io
import json
import os
import threading

import numpy as np
from PIL import Image

from . import db, media, models, people

SCHEMA = """
CREATE TABLE IF NOT EXISTS face_maybes (
    id          INTEGER PRIMARY KEY,
    file_id     INTEGER NOT NULL REFERENCES files(id),
    x1 REAL, y1 REAL, x2 REAL, y2 REAL,
    landmarks   TEXT,
    score       REAL,
    size_px     INTEGER,
    vector      BLOB,
    picture     BLOB,
    answer      TEXT NOT NULL DEFAULT '',   -- '' not asked yet; face; no
    face_id     INTEGER,                    -- the face it became
    at          TEXT,
    by_whom     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS face_maybes_file ON face_maybes(file_id);
"""

LOOSE = 0.2       # a drawn box: the finder takes faces this sure
MAYBE = 0.3       # the maybe list: from this sure ...
SURE = 0.5        # ... to what the finder keeps by itself (models.Faces)
MAYBE_MIN_PX = 30
SAME = 0.4        # a face overlapping one already there this much (IoU) is that one: the finder's own line
                  # (models.Faces); two faces cheek to cheek overlap by about a third


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)


class Finder:
    """The face models, loaded once on first use (about 300 MB), one picture at a time."""

    def __init__(self, folder, threads=2):
        self.folder, self.threads = folder, threads
        self.lock = threading.Lock()
        self.faces = None

    def get(self):
        if self.faces is None:
            self.faces = models.Faces(self.folder, self.threads)
        return self.faces


def iou(a, b):
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = w * h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _picture(image, box, side=160):
    """A small square JPEG of the box and a little around it."""
    width, height = image.size
    x1, y1, x2, y2 = box[0] * width, box[1] * height, box[2] * width, box[3] * height
    half = max(x2 - x1, y2 - y1) * 0.75
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    crop = image.crop((int(max(0, cx - half)), int(max(0, cy - half)), int(min(width, cx + half)), int(min(height, cy + half))))
    crop = crop.convert("RGB").resize((side, side), Image.LANCZOS)
    buffer = io.BytesIO()
    crop.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()


def _visible(connection, file_id):
    """The faces shown on a photo now: [(id, box, name)]."""
    return [(r["id"], (r["x1"], r["y1"], r["x2"], r["y2"]), r["name"] or "") for r in connection.execute(
        "SELECT fa.id, fa.x1, fa.y1, fa.x2, fa.y2, p.name FROM faces fa LEFT JOIN people p ON p.id = fa.person_id "
        "WHERE fa.file_id = ? AND fa.t = -1 AND NOT EXISTS "
        "(SELECT 1 FROM face_marks m WHERE m.face_id = fa.id AND m.person_id = 0)", (int(file_id),))]


def _open(connection, library, file_id):
    row = connection.execute("SELECT path FROM files WHERE id = ? AND present = 1 AND kind = 'photo'",
                             (int(file_id),)).fetchone()
    if not row:
        raise people.Refused("No such photo.")
    return media.photo(os.path.join(library, row["path"]))


def _clean_box(box):
    try:
        x1, y1, x2, y2 = (min(1.0, max(0.0, float(v))) for v in box)
    except (TypeError, ValueError):
        raise people.Refused("box: four numbers, 0-1 of the photo.") from None
    if x2 - x1 < 0.005 or y2 - y1 < 0.005:
        raise people.Refused("The box is too small: draw it around the face.")
    return x1, y1, x2, y2


def look(connection, library, finder, file_id, box):
    """What the finder sees in a box drawn on a photo: {face: {box, landmarks, score, size_px, vector} or None,
    same: the face already there it is, or None}."""
    x1, y1, x2, y2 = _clean_box(box)
    image = _open(connection, library, file_id)
    width, height = image.size
    bgr = np.asarray(image)[:, :, ::-1].copy()
    # The box and a third of it around, at least 96 px: the finder needs a little of the head around a face.
    bw, bh = (x2 - x1) * width, (y2 - y1) * height
    pad = max(bw, bh) / 3
    cx1, cy1 = int(max(0, x1 * width - pad)), int(max(0, y1 * height - pad))
    cx2, cy2 = int(min(width, x2 * width + pad)), int(min(height, y2 * height + pad))
    if cx2 - cx1 < 96:
        cx1, cx2 = int(max(0, (cx1 + cx2) / 2 - 48)), int(min(width, (cx1 + cx2) / 2 + 48))
    if cy2 - cy1 < 96:
        cy1, cy2 = int(max(0, (cy1 + cy2) / 2 - 48)), int(min(height, (cy1 + cy2) / 2 + 48))
    crop = bgr[cy1:cy2, cx1:cx2].copy()
    with finder.lock:
        faces = finder.get()
        found = faces._detect(crop, threshold=LOOSE)
        best = None
        mx, my = (x1 + x2) / 2 * width, (y1 + y2) / 2 * height
        for b, points, score in found:
            fx, fy = cx1 + (b[0] + b[2]) / 2, cy1 + (b[1] + b[3]) / 2
            # The face's middle must be in the drawn box; of those, the nearest the box's middle, then the surest.
            if not (x1 * width <= fx <= x2 * width and y1 * height <= fy <= y2 * height):
                continue
            far = ((fx - mx) ** 2 + (fy - my) ** 2) ** 0.5 / max(bw, bh)
            rank = score - far
            if best is None or rank > best[0]:
                best = (rank, b, points, score)
        if best is None:
            return {"face": None, "same": None}
        _, b, points, score = best
        points = points + np.array([cx1, cy1], np.float32)
        vector = faces._describe(bgr, points)
    fb = [float((b[0] + cx1) / width), float((b[1] + cy1) / height), float((b[2] + cx1) / width),
          float((b[3] + cy1) / height)]
    face = {"box": fb, "landmarks": [[float(x / width), float(y / height)] for x, y in points], "score": float(score),
            "size_px": int(min(b[2] - b[0], b[3] - b[1])), "vector": vector, "picture": _picture(image, fb)}
    same = next(({"id": i, "name": n} for i, bx, n in _visible(connection, file_id) if iou(bx, fb) >= SAME), None)
    return {"face": face, "same": same}


def unseen(connection, library, file_id, box):
    """Someone in the photo whose face can't be seen: just the box."""
    x1, y1, x2, y2 = _clean_box(box)
    image = _open(connection, library, file_id)
    width, height = image.size
    return {"box": [x1, y1, x2, y2], "landmarks": None, "score": None, "vector": None,
            "size_px": int(min((x2 - x1) * width, (y2 - y1) * height))}


def shown(result):
    """A look's answer for the page: the picture as a data URL, no description."""
    face = result["face"]
    out = {"same": result["same"], "face": None}
    if face:
        out["face"] = {"box": [round(v, 4) for v in face["box"]], "score": round(face["score"], 2),
                       "picture": "data:image/jpeg;base64," + base64.b64encode(face["picture"]).decode()}
    return out


# ---- the maybe list ---------------------------------------------------------------------------------------


def scan(connection, library, finder, prefix, gate=None, should_stop=None, log=None):
    """Looks for the less sure faces in the photos whose path starts with prefix, and keeps those not already
    there (or already asked) in face_maybes. Returns counts."""
    ensure(connection)
    rows = connection.execute("SELECT id, path FROM files WHERE present = 1 AND kind = 'photo' AND path LIKE ? "
                              "ORDER BY path", (prefix.replace("%", "") + "%",)).fetchall()
    counts = {"photos": 0, "maybes": 0, "failed": 0}
    for row in rows:
        if should_stop and should_stop():
            break
        if gate:
            gate.wait(should_stop)
        try:
            image = media.photo(os.path.join(library, row["path"]))
        except Exception as error:
            counts["failed"] += 1
            if log:
                log.warning("maybe faces: can't read %s: %s", row["path"], error)
            continue
        width, height = image.size
        bgr = np.asarray(image)[:, :, ::-1].copy()
        have = [bx for _, bx, _ in _visible(connection, row["id"])] + [
            (r["x1"], r["y1"], r["x2"], r["y2"]) for r in connection.execute(
                "SELECT x1, y1, x2, y2 FROM face_maybes WHERE file_id = ?", (row["id"],))] + [
            (r["x1"], r["y1"], r["x2"], r["y2"]) for r in connection.execute(  # found ones taken away too
                "SELECT x1, y1, x2, y2 FROM faces WHERE file_id = ? AND t = -1", (row["id"],))]
        new = []
        with finder.lock:
            faces = finder.get()
            for b, points, score in faces._detect(bgr, threshold=MAYBE):
                size = min(b[2] - b[0], b[3] - b[1])
                box = (float(b[0] / width), float(b[1] / height), float(b[2] / width), float(b[3] / height))
                if score >= SURE or size < MAYBE_MIN_PX or any(iou(box, h) >= SAME for h in have + [n[0] for n in new]):
                    continue
                new.append((box, [[float(x / width), float(y / height)] for x, y in points], float(score), int(size),
                            faces._describe(bgr, points)))
        with db.transaction(connection):
            for box, landmarks, score, size, vector in new:
                connection.execute(
                    "INSERT INTO face_maybes (file_id, x1, y1, x2, y2, landmarks, score, size_px, vector, picture, at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (row["id"], *box, json.dumps(landmarks), score, size, vector.astype(np.float16).tobytes(),
                     _picture(image, box), db.now()))
        counts["photos"] += 1
        counts["maybes"] += len(new)
    if log:
        log.info("maybe faces in %s: %s", prefix, counts)
    return counts


def maybes(connection, answer="", limit=200):
    """The maybe faces with that answer ('' not asked yet), surest first."""
    ensure(connection)
    rows = connection.execute(
        "SELECT m.id, m.file_id, m.x1, m.y1, m.x2, m.y2, m.score, m.size_px, m.answer, m.face_id, f.path FROM face_maybes m "
        "JOIN files f ON f.id = m.file_id WHERE f.present = 1 AND m.answer = ? ORDER BY m.score DESC LIMIT ?",
        (answer, int(limit))).fetchall()
    total = {r[0]: r[1] for r in connection.execute("SELECT answer, COUNT(*) FROM face_maybes GROUP BY answer")}
    return {"maybes": [{"id": r["id"], "file_id": r["file_id"], "path": r["path"], "score": round(r["score"], 2),
                        "size_px": r["size_px"], "face_id": r["face_id"],
                        "box": [round(r[k], 4) for k in ("x1", "y1", "x2", "y2")]} for r in rows],
            "waiting": total.get("", 0), "faces": total.get("face", 0), "no": total.get("no", 0)}


def picture(connection, maybe_id):
    ensure(connection)
    row = connection.execute("SELECT picture FROM face_maybes WHERE id = ?", (int(maybe_id),)).fetchone()
    return row["picture"] if row else None


def answer(connection, maybe_id, said, by):
    """said: face (it becomes a face of the photo, in the history), no, or '' (asked again: a face it became is
    taken away, marked not a face, also in the history)."""
    ensure(connection)
    if said not in ("face", "no", ""):
        raise people.Refused("answer: face, no, or '' to ask again.")
    row = connection.execute("SELECT * FROM face_maybes WHERE id = ?", (int(maybe_id),)).fetchone()
    if not row:
        raise people.Refused("That maybe face is gone: reload the page.")
    change = None
    face_id = row["face_id"]
    if said == "face" and not face_id:
        vector = np.frombuffer(row["vector"], np.float16).astype(np.float32) if row["vector"] else None
        change = people.add_face(connection, row["file_id"], {
            "box": [row["x1"], row["y1"], row["x2"], row["y2"]], "landmarks": json.loads(row["landmarks"] or "null"),
            "score": row["score"], "size_px": row["size_px"], "vector": vector}, "maybe", by)
        face_id = change.face
    elif said != "face" and face_id:
        shown_now = not connection.execute("SELECT 1 FROM face_marks WHERE face_id = ? AND person_id = 0",
                                           (face_id,)).fetchone()
        if shown_now:
            change = people.remove(connection, f"f{face_id}", [face_id], by, not_a_face=True)
        face_id = None
    connection.execute("UPDATE face_maybes SET answer = ?, face_id = ?, at = ?, by_whom = ? WHERE id = ?",
                       (said, face_id, db.now(), by, row["id"]))
    return {"answer": said, "face_id": face_id, "change": getattr(change, "change", None)}
