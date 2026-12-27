"""Faces for the page: the clearest ones (big, sure, one a photo), and each
one's crop, cut from its photo the first time it is asked for and kept in
/config/cache/faces (a few KB each). Photos only: a video's face would need
its frame decoded again."""

import io
import os

from PIL import Image

from . import media

SIZE = 192


def best(connection, limit=36):
    rows = connection.execute("""
        SELECT fa.id, fa.file_id, fa.score, fa.size_px, f.path
        FROM faces fa JOIN files f ON f.id = fa.file_id
        WHERE f.present = 1 AND f.kind = 'photo' AND fa.t = -1 AND fa.size_px >= 64 AND fa.score >= 0.7
        ORDER BY fa.score * MIN(fa.size_px, 256) DESC LIMIT ?""", (limit * 4,)).fetchall()
    seen, out = set(), []
    for row in rows:
        if row["file_id"] in seen:
            continue
        seen.add(row["file_id"])
        out.append({"id": row["id"], "folder": os.path.dirname(row["path"]), "score": round(row["score"], 2)})
        if len(out) == limit:
            break
    return out


def crop(connection, library, cache, face_id):
    """The face's JPEG, or None when there is no such face (or not in a photo)."""
    path = os.path.join(cache, f"{int(face_id)}.jpg")
    if os.path.isfile(path):
        with open(path, "rb") as file:
            return file.read()
    row = connection.execute("SELECT fa.x1, fa.y1, fa.x2, fa.y2, f.path FROM faces fa JOIN files f ON f.id = fa.file_id "
                             "WHERE fa.id = ? AND f.present = 1 AND f.kind = 'photo' AND fa.t = -1",
                             (int(face_id),)).fetchone()
    if not row:
        return None
    image = media.photo(os.path.join(library, row["path"]))
    width, height = image.size
    x1, y1, x2, y2 = row["x1"] * width, row["y1"] * height, row["x2"] * width, row["y2"] * height
    side = max(x2 - x1, y2 - y1) * 1.5
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    box = [int(max(0, cx - side / 2)), int(max(0, cy - side / 2)), int(min(width, cx + side / 2)),
           int(min(height, cy + side / 2))]
    face = image.crop(box).resize((SIZE, SIZE), Image.LANCZOS)
    buffer = io.BytesIO()
    face.save(buffer, "JPEG", quality=85)
    data = buffer.getvalue()
    os.makedirs(cache, exist_ok=True)
    temporary = path + ".part"
    with open(temporary, "wb") as file:
        file.write(data)
    os.replace(temporary, path)
    return data


THUMB = 360


BIG = 1280


def thumbnail(connection, library, cache, file_id, big=False):
    """A photo's or video's JPEG, 360 px on its long side (1280 px with big, to compare copies), cut once and
    kept; None when there is no such file."""
    side = BIG if big else THUMB
    path = os.path.join(cache, "big" if big else "", f"{int(file_id)}.jpg")
    if os.path.isfile(path):
        with open(path, "rb") as file:
            return file.read()
    row = connection.execute("SELECT path, kind FROM files WHERE id = ? AND present = 1 AND kind IN ('photo', 'video')",
                             (int(file_id),)).fetchone()
    if not row:
        return None
    source = os.path.join(library, row["path"])
    if row["kind"] == "photo":
        image = media.photo(source, long_side=side * 2)
    else:
        image = media.frame(source, 1.0, short_side=side if big else 480)
    image.thumbnail((side, side), Image.LANCZOS)
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "JPEG", quality=85 if big else 82)
    data = buffer.getvalue()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".part"
    with open(temporary, "wb") as file:
        file.write(data)
    os.replace(temporary, path)
    return data


def prepare_thumbnails(connection, library, cache, gate=None, progress=None, should_stop=None, log=None):
    """Cuts the small picture of every photo and video that has none yet, so the page never waits for the disk.
    A file that can't be read is counted and skipped; the page tries it again when someone looks."""
    rows = [r["id"] for r in connection.execute("SELECT id FROM files WHERE present = 1 AND kind IN ('photo', 'video') ORDER BY id")]
    waiting = [i for i in rows if not os.path.isfile(os.path.join(cache, f"{i}.jpg"))]
    made = failed = 0
    had = len(rows) - len(waiting)
    # Counted over every file, those already made included, so the page doesn't seem to start again from 0.
    if progress:
        progress.phase("thumbs", len(rows))
        progress(had, len(rows), force=True)
    for done, file_id in enumerate(waiting, 1):
        if should_stop and should_stop():
            break
        if gate:
            gate.wait(should_stop)
        try:
            thumbnail(connection, library, cache, file_id)
            made += 1
        except Exception as error:  # a broken file: noted, and the run goes on
            failed += 1
            if log:
                log.warning("no small picture for file %s: %s", file_id, error)
        if progress:
            progress(had + done, len(rows))
    return {"made": made, "failed": failed, "had": had}
