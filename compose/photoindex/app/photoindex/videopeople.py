"""Who is likely in each video, from the faces named in the photos.

A video's faces (found in a few of its frames) have no picture of their own to name, so none is named. Each is
compared with every face named in the photos (filtered photos left out, as in people.look_alike): the person of
the most alike one, when it is at least ALIKE alike, is seen in that frame. A person seen in MIN_FRAMES frames or
more is likely in the video. Nothing is said until one answers: yes puts them in it (photo_people, as said by hand,
fixes.add_people: in the History), no keeps them from being suggested for it again (video_marks).

Measured on the library (2026-12-31): a named photo face matched so with the named faces of other folders is the
right person 99.9 % of the time; video frames, smaller and blurred, are not measured (none was named): an answer
decides. Made again in the nightly run when a face was named, taken or added since (signature)."""

import collections
import time

import numpy as np

from . import db

ALIKE = 0.6
MIN_FRAMES = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS video_likely (
    file_id INTEGER NOT NULL, person_id INTEGER NOT NULL, frames INTEGER NOT NULL, best REAL NOT NULL,
    PRIMARY KEY (file_id, person_id));
CREATE INDEX IF NOT EXISTS video_likely_person ON video_likely (person_id);
CREATE TABLE IF NOT EXISTS video_marks (
    file_id INTEGER NOT NULL, person_id INTEGER NOT NULL, at TEXT NOT NULL, by_whom TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (file_id, person_id));
"""


def ensure(connection):
    connection.executescript(SCHEMA)


def _signature(connection):
    named = connection.execute("SELECT COUNT(*), COALESCE(SUM(person_id), 0), COALESCE(MAX(id), 0) FROM faces "
                               "WHERE person_id IS NOT NULL").fetchone()
    faces = connection.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM faces").fetchone()
    marks = connection.execute("SELECT COUNT(*) FROM face_marks").fetchone()
    return f"{named[0]}:{named[1]}:{named[2]}:{faces[0]}:{faces[1]}:{marks[0]}"


def _vectors(rows):
    v = np.stack([np.frombuffer(r["vector"], np.float16) for r in rows]).astype(np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def refresh(connection, gate=None, should_stop=None, log=None, force=True):
    """Makes video_likely again. Returns counts, or None when stopped. force=False: nothing when no face was named,
    taken or added since the last time."""
    from . import filtered, people
    ensure(connection)
    filtered.ensure(connection)
    sign = _signature(connection)
    if not force and db.same_input(connection, "video_people", sign):
        return {"unchanged": 1}
    started = time.monotonic()
    named = connection.execute("""
        SELECT fa.person_id, fa.vector FROM faces fa JOIN files f ON f.id = fa.file_id
        WHERE f.present = 1 AND f.kind = 'photo' AND fa.t = -1 AND fa.person_id IS NOT NULL
          AND fa.vector IS NOT NULL AND length(fa.vector) = 1024
          AND NOT EXISTS (SELECT 1 FROM photo_filter pf WHERE pf.file_id = fa.file_id AND COALESCE(pf.by_hand, pf.found) = 1)
        """).fetchall()
    frames = connection.execute(f"""
        SELECT fa.file_id, fa.vector FROM faces fa JOIN files f ON f.id = fa.file_id
        WHERE f.present = 1 AND (f.kind = 'video' OR fa.t >= 0) AND fa.person_id IS NULL
          AND fa.vector IS NOT NULL AND length(fa.vector) = 1024
          AND NOT EXISTS (SELECT 1 FROM face_marks m WHERE m.face_id = fa.id AND m.person_id IN (0, {people.STRANGER}))
        """).fetchall()
    seen = collections.defaultdict(lambda: [0, 0.0])
    if named and frames:
        ref = _vectors(named)
        who = np.array([r["person_id"] for r in named])
        for start in range(0, len(frames), 1024):
            if gate:
                gate.wait(should_stop)
            if should_stop and should_stop():
                return None
            part = frames[start:start + 1024]
            sims = _vectors(part) @ ref.T
            best = sims.argmax(1)
            score = sims[np.arange(len(part)), best]
            for r, j, s in zip(part, best, score):
                if s >= ALIKE:
                    hit = seen[(r["file_id"], int(who[j]))]
                    hit[0] += 1
                    hit[1] = max(hit[1], float(s))
    rows = [(f, p, n, round(b, 3)) for (f, p), (n, b) in seen.items() if n >= MIN_FRAMES]
    with db.transaction(connection):
        connection.execute("DELETE FROM video_likely")
        connection.executemany("INSERT INTO video_likely (file_id, person_id, frames, best) VALUES (?, ?, ?, ?)", rows)
        db.remember_input(connection, "video_people", sign)
    out = {"videos": len({r[0] for r in rows}), "people": len({r[1] for r in rows}), "frames": len(frames),
           "seconds": round(time.monotonic() - started, 1)}
    if log:
        log.info("videos' people: %s", out)
    return out


_OPEN = """FROM video_likely v JOIN people p ON p.id = v.person_id JOIN files f ON f.id = v.file_id AND f.present = 1
    WHERE NOT EXISTS (SELECT 1 FROM photo_people x WHERE x.file_id = v.file_id AND x.person_id = v.person_id)
      AND NOT EXISTS (SELECT 1 FROM video_marks m WHERE m.file_id = v.file_id AND m.person_id = v.person_id)"""


def of_video(connection, file_id):
    """Who is likely in this video and not answered yet: [{key, name, frames, best}], the most frames first."""
    from . import fixes
    ensure(connection)
    fixes.ensure(connection)
    return [{"key": f"p{r[0]}", "name": r[1] or "", "frames": r[2], "best": r[3]} for r in connection.execute(
        f"SELECT v.person_id, p.name, v.frames, v.best {_OPEN} AND v.file_id = ? ORDER BY v.frames DESC, v.best DESC",
        (int(file_id),))]


def of_person(connection, person_id, limit=500):
    """The videos this person is likely in, not answered yet: {total, videos: [{file_id, name, frames, best}]}."""
    from . import fixes
    ensure(connection)
    fixes.ensure(connection)
    rows = connection.execute(
        f"SELECT v.file_id, f.path, v.frames, v.best {_OPEN} AND v.person_id = ? ORDER BY v.frames DESC, v.best DESC, f.path",
        (int(person_id),)).fetchall()
    return {"total": len(rows), "videos": [{"file_id": r[0], "name": r[1].rsplit("/", 1)[-1], "frames": r[2], "best": r[3]}
                                           for r in rows[:limit]]}


def counts(connection):
    """{person id: videos likely, not answered yet}."""
    from . import fixes
    ensure(connection)
    fixes.ensure(connection)
    return dict(connection.execute(f"SELECT v.person_id, COUNT(*) {_OPEN} GROUP BY v.person_id").fetchall())


def answer(connection, file_ids, person_key, yes, by):
    """yes: the person is in these videos (photo_people, one change in the History); no: not suggested for them
    again. Returns the History's change id (yes) or None."""
    from . import fixes, people
    if not (str(person_key)[:1] == "p" and str(person_key)[1:].isdigit()):
        raise people.Refused("Pick who it is.")
    ids = sorted({int(f) for f in file_ids})[:5000]
    if not ids:
        raise people.Refused("Tick the videos first.")
    if yes:
        return fixes.add_people(connection, ids, [person_key], by)
    ensure(connection)
    now = db.now()
    with db.transaction(connection):
        connection.executemany("INSERT OR REPLACE INTO video_marks (file_id, person_id, at, by_whom) VALUES (?, ?, ?, ?)",
                               [(f, int(person_key[1:]), now, by) for f in ids])
    return None
