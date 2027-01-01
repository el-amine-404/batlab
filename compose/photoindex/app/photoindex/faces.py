"""Faces for the page: the clearest ones (big, sure, one a photo), and each
one's crop, cut from its photo the first time it is asked for and kept in
/config/cache/faces (a few KB each). Photos only: a video's face would need
its frame decoded again."""

import concurrent.futures
import io
import json
import math
import os
import subprocess

from PIL import Image

from . import media

SIZE = 192
# A face turned more than this (lying down, a photo held upside down) is cut turned back upright: the
# recognition already does so (models.Faces aligns on the landmarks), the picture too.
UPRIGHT_FROM = 30
CROPS = "3"  # settings 'face_crops': how the crops kept were cut (3: upright by eyes to mouth)


def _points(landmarks):
    try:
        points = json.loads(landmarks) if isinstance(landmarks, str) else landmarks
        return [(float(x), float(y)) for x, y in points[:5]] if points and len(points) >= 5 else None
    except (TypeError, ValueError):
        return None


def roll(landmarks, width, height):
    """How far the face is turned, in degrees (0: upright, ±180: upside down), from the line between the eyes
    and the mouth, which points down in an upright face. Not from the eyes alone: seen from the side, the two
    eyes are nearly one point and their line says nothing. 0 when unknown."""
    points = _points(landmarks)
    if not points:
        return 0.0
    (lx, ly), (rx, ry), _, (ax, ay), (bx, by) = points
    dx, dy = ((ax + bx) - (lx + rx)) / 2 * width, ((ay + by) - (ly + ry)) / 2 * height
    if not dx and not dy:
        return 0.0
    return (math.degrees(math.atan2(dy, dx)) - 90 + 180) % 360 - 180


def _eye_roll(landmarks, width, height):
    """The turn as crops 2 measured it, from the eyes alone: those crops are cut again."""
    points = _points(landmarks)
    if not points:
        return 0.0
    (lx, ly), (rx, ry) = points[:2]
    return math.degrees(math.atan2((ry - ly) * height, (rx - lx) * width))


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
    """The face's JPEG, or None when there is no such face. A video's face is cut from the frame it was found in
    (that second, at the size the finder saw it: media.keyframes), None when that frame can't be read."""
    path = os.path.join(cache, f"{int(face_id)}.jpg")
    if os.path.isfile(path):
        with open(path, "rb") as file:
            return file.read()
    row = connection.execute("SELECT fa.x1, fa.y1, fa.x2, fa.y2, fa.landmarks, fa.t, f.path, f.kind FROM faces fa "
                             "JOIN files f ON f.id = fa.file_id WHERE fa.id = ? AND f.present = 1 "
                             "AND ((f.kind = 'photo' AND fa.t = -1) OR fa.t >= 0)", (int(face_id),)).fetchone()
    if not row:
        return None
    source = os.path.join(library, row["path"])
    if row["t"] >= 0:
        try:
            image = media.frame(source, row["t"], first=False)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            return None
    else:
        image = media.photo(source)
    return _cut(image, row, path)


def _cut(image, row, path):
    """Cuts one face (row: its box, 0-1 of the picture) from the opened photo and keeps it at path."""
    width, height = image.size
    x1, y1, x2, y2 = row["x1"] * width, row["y1"] * height, row["x2"] * width, row["y2"] * height
    side = max(x2 - x1, y2 - y1) * 1.5
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    turn = roll(row["landmarks"], width, height) if "landmarks" in row.keys() else 0.0
    if abs(turn) > UPRIGHT_FROM:
        # A wider square, turned about the face's middle, then its centre: no corner comes out empty.
        reach = side * 0.75
        wide = image.crop((int(cx - reach), int(cy - reach), int(cx + reach), int(cy + reach)))
        turned = wide.convert("RGB").rotate(turn, resample=Image.BICUBIC)
        middle = turned.size[0] / 2
        face = turned.crop((int(middle - side / 2), int(middle - side / 2), int(middle + side / 2),
                            int(middle + side / 2))).resize((SIZE, SIZE), Image.LANCZOS)
    else:
        box = [int(max(0, cx - side / 2)), int(max(0, cy - side / 2)), int(min(width, cx + side / 2)),
               int(min(height, cy + side / 2))]
        face = image.crop(box).resize((SIZE, SIZE), Image.LANCZOS)
    buffer = io.BytesIO()
    face.convert("RGB").save(buffer, "JPEG", quality=85)
    data = buffer.getvalue()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".part"
    with open(temporary, "wb") as file:
        file.write(data)
    os.replace(temporary, path)
    return data


def turn_back_upright(connection, cache, log=None):
    """Once: the crops of turned faces, and those turned by the eyes alone (crops 2), are thrown away to be cut
    again."""
    row = connection.execute("SELECT value FROM settings WHERE key = 'face_crops'").fetchone()
    if row and row["value"] == CROPS:
        return 0
    gone = 0
    for r in connection.execute("SELECT fa.id, fa.landmarks, p.width, p.height FROM faces fa "
                                "LEFT JOIN pictures p ON p.file_id = fa.file_id WHERE fa.t = -1 AND fa.landmarks IS NOT NULL"):
        size = (r["landmarks"], r["width"] or 1, r["height"] or 1)
        if abs(roll(*size)) > UPRIGHT_FROM or abs(_eye_roll(*size)) > 25:
            try:
                os.remove(os.path.join(cache, f"{r['id']}.jpg"))
                gone += 1
            except FileNotFoundError:
                pass
    connection.execute("INSERT OR REPLACE INTO settings VALUES ('face_crops', ?)", (CROPS,))
    if log and gone:
        log.info("face pictures: %d turned faces to cut again upright", gone)
    return gone


def prepare_crops(connection, library, cache, gate=None, progress=None, should_stop=None, log=None, workers=3):
    """Cuts every face the People page shows (grouped or named) that has no picture yet, each photo read once
    for all its faces, so the page never waits for the disk (0.8 s a photo on lab2 when cut on demand)."""
    turn_back_upright(connection, cache, log)
    rows = connection.execute("""
        SELECT fa.id, fa.file_id, fa.x1, fa.y1, fa.x2, fa.y2, fa.landmarks, f.path FROM faces fa JOIN files f ON f.id = fa.file_id
        WHERE f.present = 1 AND f.kind = 'photo' AND fa.t = -1
          AND (fa.person_id IS NOT NULL OR fa.id IN (SELECT face_id FROM face_groups))
        ORDER BY fa.file_id""").fetchall()
    total = len(rows)
    by_file = {}
    for r in rows:
        if not os.path.isfile(os.path.join(cache, f"{r['id']}.jpg")):
            by_file.setdefault(r["file_id"], []).append(r)
    had = total - sum(len(v) for v in by_file.values())
    if progress:
        progress.phase("faces", total)
        progress(had, total, force=True)
    made = failed = 0
    done = had

    def work(faces_of_file):
        image = media.photo(os.path.join(library, faces_of_file[0]["path"]))
        for r in faces_of_file:
            _cut(image, r, os.path.join(cache, f"{r['id']}.jpg"))
        return len(faces_of_file)

    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        waiting = list(by_file.values())
        running = set()
        while waiting or running:
            while waiting and len(running) < workers * 2 and not (should_stop and should_stop()):
                if gate:
                    gate.wait(should_stop)
                group = waiting.pop(0)
                future = pool.submit(work, group)
                future.size = len(group)
                future.file_id = group[0]["file_id"]
                running.add(future)
            if not running:
                break
            finished, running = concurrent.futures.wait(running, return_when=concurrent.futures.FIRST_COMPLETED)
            for future in finished:
                try:
                    made += future.result()
                except Exception as error:  # a photo that can't be read: noted, and the page tries again later
                    failed += future.size
                    if log:
                        log.warning("no face pictures for file %s: %s", future.file_id, error)
                done += future.size
            if progress:
                progress(done, total)
    return {"made": made, "failed": failed, "had": had}


THUMB = 360


BIG = 1280
HUGE = 2560  # to zoom into a whole photo


def thumbnail(connection, library, cache, file_id, big=False):
    """A photo's or video's JPEG, 360 px on its long side (1280 px with big, to compare copies), cut once and
    kept; None when there is no such file."""
    side = HUGE if big == "huge" else BIG if big else THUMB
    path = os.path.join(cache, "huge" if big == "huge" else "big" if big else "", f"{int(file_id)}.jpg")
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


def turned(data, quarters, kind, **options):
    """An image's bytes turned by quarters to the right, saved as kind (JPEG, WEBP)."""
    picture = Image.open(io.BytesIO(data))
    if quarters:
        picture = picture.rotate(-90 * quarters, expand=True)
    out = io.BytesIO()
    picture.convert("RGB").save(out, kind, **options)
    return out.getvalue()


def small_webp(cache, file_id, data, quarters=0):
    """The small picture as WebP (a third smaller than the JPEG), turned as asked: made once from the JPEG and
    kept beside it, made again when the JPEG is newer."""
    path = os.path.join(cache, "webp", f"{int(file_id)}-{int(quarters)}.webp")
    try:
        if os.path.getmtime(path) >= os.path.getmtime(os.path.join(cache, f"{int(file_id)}.jpg")):
            with open(path, "rb") as file:
                return file.read()
    except OSError:
        pass
    out = turned(data, quarters, "WEBP", quality=78, method=4)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "wb") as file:
        file.write(out)
    os.replace(path + ".part", path)
    return out


def _folder_bytes(folder, end):
    try:
        with os.scandir(folder) as found:
            return sum(e.stat().st_size for e in found if e.name.endswith(end) and e.is_file())
    except OSError:
        return 0


def webp_status(connection, cache):
    """How many photos and videos have their small WebP picture, how many are waiting, and how much room the
    WebP pictures take: {made, waiting, total, bytes, folder}."""
    ids = [r[0] for r in connection.execute("SELECT id FROM files WHERE present = 1 AND kind IN ('photo', 'video')")]
    folder = os.path.join(cache, "webp")
    have = set(os.listdir(folder)) if os.path.isdir(folder) else set()
    made = sum(1 for i in ids if f"{i}-0.webp" in have)
    return {"made": made, "waiting": len(ids) - made, "total": len(ids), "bytes": _folder_bytes(folder, ".webp"), "folder": folder}


def prepare_thumbnails(connection, library, cache, gate=None, progress=None, should_stop=None, log=None):
    """Cuts the small picture of every photo and video that has none yet (the JPEG and its WebP), so the page never
    waits for the disk. A file that can't be read is counted and skipped; the page tries it again when someone looks."""
    rows = [r["id"] for r in connection.execute("SELECT id FROM files WHERE present = 1 AND kind IN ('photo', 'video') ORDER BY id")]
    webp = set(os.listdir(os.path.join(cache, "webp"))) if os.path.isdir(os.path.join(cache, "webp")) else set()
    waiting = [i for i in rows if f"{i}-0.webp" not in webp or not os.path.isfile(os.path.join(cache, f"{i}.jpg"))]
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
            data = thumbnail(connection, library, cache, file_id)
            if data:
                small_webp(cache, file_id, data)
            made += 1
        except Exception as error:  # a broken file: noted, and the run goes on
            failed += 1
            if log:
                log.warning("no small picture for file %s: %s", file_id, error)
        if progress:
            progress(had + done, len(rows))
    return {"made": made, "failed": failed, "had": had}
