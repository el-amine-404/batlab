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
SAME = 0.45  # two faces of one video this alike are one person (measured: 0.2 % of two faces in one frame, two people, reach 0.5)
GUESS_FROM = 0.4  # a guess shown under a video's face, with how alike: one picks, nothing is named by itself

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


_NAMED = """
        SELECT fa.person_id, fa.vector FROM faces fa JOIN files f ON f.id = fa.file_id
        WHERE f.present = 1 AND f.kind = 'photo' AND fa.t = -1 AND fa.person_id IS NOT NULL
          AND fa.vector IS NOT NULL AND length(fa.vector) = 1024
          AND NOT EXISTS (SELECT 1 FROM photo_filter pf WHERE pf.file_id = fa.file_id AND COALESCE(pf.by_hand, pf.found) = 1)
        """
_kept = {"sign": None, "value": None}


def _references(connection):
    """(vectors, starts, person ids) of the faces named in the photos, sorted by person (starts: where each
    person's begin), read again only after a change of names (the History) or of the filtered photos (0.4 s for
    26,000 faces, about 100 MB kept)."""
    from . import filtered
    filtered.ensure(connection)
    sign = connection.execute("SELECT (SELECT COALESCE(MAX(id), 0) FROM people_changes), (SELECT COALESCE(MAX(id), 0) FROM faces), "
                              "(SELECT COUNT(*) FROM photo_filter), (SELECT COALESCE(MAX(rowid), 0) FROM photo_filter)").fetchone()
    sign = (connection.execute("PRAGMA database_list").fetchone()[2], *sign)  # the file too: tests open many
    if _kept["sign"] != sign:
        named = sorted(connection.execute(_NAMED).fetchall(), key=lambda r: r["person_id"])
        if named:
            who = np.array([r["person_id"] for r in named])
            starts = np.flatnonzero(np.r_[True, who[1:] != who[:-1]])
            _kept["value"] = (_vectors(named), starts, who[starts])
        else:
            _kept["value"] = None
        _kept["sign"] = sign
    return _kept["value"]


def faces_in(connection, file_id):
    """A video's faces, one row per person: the faces alike enough (SAME) found in different frames are one,
    the faces named to one person are one. Each: {faces (ids, the biggest first), cover, at (seconds), key, name,
    stranger, like: the people named in the photos it is most like, [{key, name, score}], best 3 from
    GUESS_FROM}. None when there is no such video."""
    from . import people
    row = connection.execute("SELECT id FROM files WHERE id = ? AND present = 1 AND kind = 'video'", (int(file_id),)).fetchone()
    if not row:
        return None
    rows = connection.execute(f"""
        SELECT fa.id, fa.t, fa.vector, fa.person_id, fa.size_px, p.name,
               EXISTS (SELECT 1 FROM face_marks m WHERE m.face_id = fa.id AND m.person_id = {people.STRANGER}) AS stranger
        FROM faces fa LEFT JOIN people p ON p.id = fa.person_id
        WHERE fa.file_id = ? AND fa.t >= 0
          AND NOT EXISTS (SELECT 1 FROM face_marks m WHERE m.face_id = fa.id AND m.person_id = 0)
        ORDER BY fa.t, fa.x1 LIMIT 600""", (row["id"],)).fetchall()
    rows = [r for r in rows if r["vector"] and len(r["vector"]) == 1024]
    if not rows:
        return []
    vectors = _vectors(rows)
    alike = vectors @ vectors.T
    tracks, of_person = [], {}
    for i, r in enumerate(rows):
        if r["person_id"]:
            if r["person_id"] not in of_person:
                of_person[r["person_id"]] = len(tracks)
                tracks.append([])
            tracks[of_person[r["person_id"]]].append(i)
            continue
        # The most alike row not named yet, with no face in this same frame (two faces of one frame: two people).
        best, score = None, SAME
        for k, members in enumerate(tracks):
            if rows[members[0]]["person_id"] or any(rows[m]["t"] == r["t"] for m in members):
                continue
            s = max(alike[i, m] for m in members)
            if s >= score:
                best, score = k, s
        if best is None:
            tracks.append([i])
        else:
            tracks[best].append(i)
    refs = _references(connection)
    sims = vectors @ refs[0].T if refs is not None else None
    names = {}
    out = []
    for members in tracks:
        first = rows[members[0]]
        like = []
        if refs is not None and not first["person_id"]:
            column = sims[members].max(0)  # each named face: how alike its closest face here is
            best = np.maximum.reduceat(column, refs[1])  # each person: their most alike face
            top = [(int(refs[2][j]), float(best[j])) for j in np.argsort(-best)[:3] if best[j] >= GUESS_FROM]
            for pid, _ in top:
                if pid not in names:
                    found = connection.execute("SELECT name FROM people WHERE id = ?", (pid,)).fetchone()
                    names[pid] = found["name"] if found else ""
            like = [{"key": f"p{pid}", "name": names[pid], "score": round(score, 2)} for pid, score in top if names[pid]]
        ordered = sorted(members, key=lambda m: -(rows[m]["size_px"] or 0))
        out.append({"faces": [rows[m]["id"] for m in ordered], "cover": rows[ordered[0]]["id"],
                    "at": sorted({rows[m]["t"] for m in members}),
                    "key": f"p{first['person_id']}" if first["person_id"] else "", "name": first["name"] or "",
                    "stranger": all(rows[m]["stranger"] for m in members), "like": like})
    # The named first, then those seen in the most frames.
    out.sort(key=lambda x: (not x["key"], x["stranger"], -len(x["at"]), x["at"][0]))
    return out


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
    named = connection.execute(_NAMED).fetchall()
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
      AND NOT EXISTS (SELECT 1 FROM faces n WHERE n.file_id = v.file_id AND n.person_id = v.person_id)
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
