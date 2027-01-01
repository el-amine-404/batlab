"""People: the faces grouped by person, and what the family says about them.

Grouping (cluster) runs on the faces' 512-number descriptions (ArcFace, models.Faces): each face is linked to
its 20 most alike faces when they are alike enough (cosine SIMILAR), and Chinese whispers splits that graph
into groups: each face takes, again and again, the group its links weigh most toward. It doesn't chain two
people through one blurred face as plain linking would. Faces from photos only, 40 px or more: smaller
ones and faces in videos have no crop to show yet.

The groups are a guess and are made again from scratch each time. What people decide is kept apart and wins:
  - faces.person_id: this face is that person (set when a group is named, merged or confirmed);
  - face_marks: this face is not that person, or is not a face at all.
A group most of whose named faces are one person shows under that person, its other faces as suggestions.

Nothing here writes to a photo. Names go into the photos' tags later, through the photo tools (core.py),
after the plan is shown and agreed.
"""

import json
import re
import sqlite3
import random
import time
import zlib

import numpy as np

from . import db
from .tree import NOT_KNOWN, proper

SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL DEFAULT '',
    gramps_id   TEXT NOT NULL DEFAULT '',
    created     TEXT NOT NULL,
    changed     TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS face_groups (
    face_id     INTEGER PRIMARY KEY,
    grp         INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS face_groups_grp ON face_groups(grp);
CREATE TABLE IF NOT EXISTS face_marks (
    face_id     INTEGER NOT NULL,
    person_id   INTEGER NOT NULL DEFAULT 0,  -- 0: not a face at all; -1: not sure who; -2: not family; else: not this person
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (face_id, person_id)
);
CREATE INDEX IF NOT EXISTS face_marks_person ON face_marks(person_id);
CREATE INDEX IF NOT EXISTS faces_person ON faces(person_id);
-- Who someone is to the family, besides the tree: a friend of someone, met in 2015 ...
CREATE TABLE IF NOT EXISTS person_ties (
    person_id   INTEGER NOT NULL,
    rel         TEXT NOT NULL,                -- TIES: friend_of, ...
    to_gramps   TEXT NOT NULL DEFAULT '',     -- someone of the family tree (kept when photos are joined)
    to_person   INTEGER NOT NULL DEFAULT 0,   -- or someone here not in the tree
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (person_id, rel, to_gramps, to_person)
);
CREATE INDEX IF NOT EXISTS person_ties_to ON person_ties(to_person);
CREATE TABLE IF NOT EXISTS people_changes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    what        TEXT NOT NULL,
    people      TEXT NOT NULL,          -- json: the people ids it touched
    faces       TEXT NOT NULL,          -- json: the face ids it touched
    before      BLOB NOT NULL,          -- zlib json: those rows before
    after       BLOB NOT NULL,          -- zlib json: and after
    undone_at   TEXT,
    undone_by   TEXT,
    undoes      INTEGER                 -- this change undid that one
);
"""
# Added since the first version: a column each, added where missing (ensure).
COLUMNS = {
    "people": [("kind", "TEXT NOT NULL DEFAULT ''"),   # KINDS
               ("note", "TEXT NOT NULL DEFAULT ''"),   # how they are known: how and where met
               ("met", "TEXT NOT NULL DEFAULT ''"),    # when first met, as said: 2015, summer 2019
               ("sex", "TEXT NOT NULL DEFAULT ''")],   # said here (not in the tree): M, F; '' not said (sexguess.py guesses)
    "people_changes": [("files", "TEXT"), ("places", "TEXT")],  # json: the photos and places a change touched
}
# Who someone is. Family: of the family (in the tree, or to be); a friend; a known figure (met, or seen in
# person). Only family goes to the family tree; every kind is named in the photos.
KINDS = {"": "Not said", "family": "Family", "friend": "Friend", "figure": "Known figure"}
NOT_TREE = ("friend", "figure")
TIES = {"friend_of": "Friend of", "met_through": "Met through"}  # schema.org: knows (with how, in the note)
PEOPLE_COLUMNS = "id, name, gramps_id, created, changed, by_whom, kind, note, met, sex"
SEXES = {"": "Not said", "F": "Woman", "M": "Man"}

MIN_PX = 40
MIN_SCORE = 0.6
NEIGHBOURS = 20
SIMILAR = 0.5
ROUNDS = 25
UNSURE = -1  # face_marks: who this is isn't known yet
STRANGER = -2  # face_marks: someone not of the family (in the background): not to be named
KEEP_CHANGES = 2000  # the history keeps the last so many changes


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)
        for table, columns in COLUMNS.items():
            have = {r[1] for r in connection.execute(f"PRAGMA table_info({table})")}
            for name, kind in columns:
                if name not in have:
                    try:
                        connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                    except sqlite3.OperationalError as error:  # added meanwhile by another connection
                        if "duplicate column" not in str(error):
                            raise
        # The other parts of a change (photos' places, filters, GPS set here): their tables too.
        from . import circles, filtered, fixes, links, shown, taken
        connection.executescript(shown.SCHEMA)
        filtered.ensure(connection)
        fixes.ensure(connection)
        taken.ensure(connection)
        circles.ensure(connection)
        links.ensure(connection)


def _usable(connection):
    return connection.execute(f"""
        SELECT fa.id, fa.vector, fa.file_id FROM faces fa JOIN files f ON f.id = fa.file_id
        WHERE f.present = 1 AND f.kind = 'photo' AND fa.t = -1 AND fa.vector IS NOT NULL
          AND (fa.size_px >= {MIN_PX} AND fa.score >= {MIN_SCORE} OR fa.source IN ('hand', 'maybe'))
          AND NOT EXISTS (SELECT 1 FROM face_marks m WHERE m.face_id = fa.id AND m.person_id = 0)
        ORDER BY fa.id""").fetchall()


def links(vectors, gate=None, should_stop=None, chunk=1024, neighbours=NEIGHBOURS, similar=SIMILAR):
    """For each face, its most alike faces above `similar`: [(i, j, weight)], each pair once."""
    count = len(vectors)
    out = {}
    k = min(neighbours + 1, count)
    for start in range(0, count, chunk):
        if gate:
            gate.wait(should_stop)
        if should_stop and should_stop():
            return None
        block = vectors[start:start + chunk] @ vectors.T
        top = np.argpartition(-block, k - 1, axis=1)[:, :k]
        for row, near in enumerate(top):
            i = start + row
            for j in near:
                w = float(block[row, j])
                if j != i and w >= similar:
                    a, b = (i, int(j)) if i < j else (int(j), i)
                    out[(a, b)] = w
    return [(a, b, w) for (a, b), w in out.items()]


def whispers(count, edges, rounds=ROUNDS, seed=7):
    """Chinese whispers: a group label for each of `count` nodes."""
    near = [[] for _ in range(count)]
    for a, b, w in edges:
        near[a].append((b, w))
        near[b].append((a, w))
    label = list(range(count))
    order = list(range(count))
    shuffle = random.Random(seed).shuffle
    for _ in range(rounds):
        shuffle(order)
        changed = 0
        for i in order:
            if not near[i]:
                continue
            weight = {}
            for j, w in near[i]:
                weight[label[j]] = weight.get(label[j], 0.0) + w
            best = max(weight.items(), key=lambda x: (x[1], -x[0]))[0]
            if best != label[i]:
                label[i] = best
                changed += 1
        if not changed:
            break
    return label


def signature(connection):
    faces = connection.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM faces").fetchone()
    marks = connection.execute("SELECT COUNT(*) FROM face_marks WHERE person_id = 0").fetchone()
    from . import filtered
    apart = sorted(filtered.ids(connection))
    return f"{faces[0]}:{faces[1]}:{marks[0]}:{zlib.crc32(','.join(map(str, apart)).encode())}"


def cluster(connection, gate=None, should_stop=None, log=None, force=True):
    """Groups every usable face again and replaces face_groups. Returns counts, or None when stopped. In the
    nightly build (force=False) nothing is done when no face came or went since the last grouping."""
    ensure(connection)
    sign = signature(connection)
    if not force and db.same_input(connection, "people", sign):
        return {"unchanged": 1}
    started = time.monotonic()
    # A description that isn't 512 half floats (a broken write) is left out rather than stopping the grouping.
    rows = [r for r in _usable(connection) if len(r["vector"]) == 1024]
    if not rows:
        with db.transaction(connection):
            connection.execute("DELETE FROM face_groups")
        return {"faces": 0, "groups": 0, "alone": 0, "seconds": 0}
    ids = [r["id"] for r in rows]
    vectors = np.stack([np.frombuffer(r["vector"], np.float16) for r in rows]).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    # Faces of filtered photos are linked only among themselves: drawn otherwise, they would join wrong groups.
    from . import filtered
    apart = filtered.ids(connection)
    side = np.array([r["file_id"] in apart for r in rows])
    edges = []
    for chosen in (np.flatnonzero(~side), np.flatnonzero(side)):
        if len(chosen) < 2:
            continue
        part = links(vectors[chosen], gate, should_stop)
        if part is None:
            return None
        edges += [(int(chosen[a]), int(chosen[b]), w) for a, b, w in part]
    label = whispers(len(ids), edges)
    sizes = {}
    for x in label:
        sizes[x] = sizes.get(x, 0) + 1
    # Group numbers by size, biggest first, so they read the same from one run to the next where nothing moved.
    rank = {g: n for n, (g, _) in enumerate(sorted(sizes.items(), key=lambda x: (-x[1], x[0])), 1)}
    with db.transaction(connection):
        connection.execute("DELETE FROM face_groups")
        connection.executemany("INSERT INTO face_groups (face_id, grp) VALUES (?, ?)",
                               [(face, rank[x]) for face, x in zip(ids, label)])
        db.remember_input(connection, "people", sign)
    result = {"faces": len(ids), "groups": sum(1 for n in sizes.values() if n >= 2),
              "alone": sum(1 for n in sizes.values() if n == 1), "links": len(edges),
              "seconds": round(time.monotonic() - started, 1)}
    if log:
        log.info("people: %s", result)
    return result


# ---- what the page shows --------------------------------------------------------------------------------


def _state(connection):
    """Each group's faces and named faces, every person's faces, and the marks (ensure() first: it can't run
    inside a transaction)."""
    groups = {}
    for r in connection.execute("SELECT g.grp, g.face_id, fa.person_id FROM face_groups g JOIN faces fa ON fa.id = g.face_id "
                                "ORDER BY fa.score * MIN(fa.size_px, 256) DESC"):
        groups.setdefault(r["grp"], []).append((r["face_id"], r["person_id"]))
    named = {}
    for r in connection.execute("SELECT id, person_id FROM faces WHERE person_id IS NOT NULL "
                                "ORDER BY score * MIN(size_px, 256) DESC"):
        named.setdefault(r["person_id"], []).append(r["id"])
    rejected = {(r["face_id"], r["person_id"]) for r in connection.execute("SELECT face_id, person_id FROM face_marks")}
    not_face = {f for f, p in rejected if p in (0, STRANGER)}  # neither is to be named
    people = {r["id"]: dict(r) for r in connection.execute("SELECT id, name, gramps_id, kind FROM people")}
    return groups, named, rejected, not_face, people


def _owner(members):
    """The person most of a group's named faces are, if any."""
    count = {}
    for _, person in members:
        if person:
            count[person] = count.get(person, 0) + 1
    if not count:
        return None
    person, n = max(count.items(), key=lambda x: x[1])
    return person if n * 2 >= sum(count.values()) else None


def overview(connection):
    """Every person (named faces and suggestions) and every unnamed group of two or more."""
    groups, named, rejected, not_face, people = _state(connection)
    suggested = {}
    unnamed, aside = [], []
    for grp, members in groups.items():
        owner = _owner(members)
        loose = [f for f, p in members if p is None and f not in not_face]
        if owner:
            suggested.setdefault(owner, []).extend(f for f in loose if (f, owner) not in rejected)
        elif len(loose) >= 2:
            card = {"key": f"g{grp}", "name": "", "gramps_id": "", "named": 0, "suggested": len(loose),
                    "faces": loose[:8]}
            (aside if all((f, UNSURE) in rejected for f in loose) else unnamed).append(card)
    persons = []
    for pid, person in people.items():
        mine = named.get(pid, [])
        extra = suggested.get(pid, [])
        if not mine and not extra:
            continue
        persons.append({"key": f"p{pid}", "name": person["name"], "gramps_id": person["gramps_id"], "kind": person["kind"],
                        "named": len(mine),
                        "suggested": len(extra), "faces": (mine + extra)[:8]})
    persons.sort(key=lambda p: (p["name"] == "", -(p["named"] + p["suggested"])))
    # For sorting and filtering the list: when each was named and last changed, and whose friend they are.
    stamps = {r[0]: (r[1], r[2]) for r in connection.execute("SELECT id, created, changed FROM people")}
    by_gramps = {p["gramps_id"]: f"p{pid}" for pid, p in people.items() if p["gramps_id"]}
    friend_of = {}
    for r in connection.execute("SELECT person_id, to_gramps, to_person FROM person_ties WHERE rel = 'friend_of'"):
        to = f"p{r[2]}" if r[2] else by_gramps.get(r[1], "")
        if to:
            friend_of.setdefault(f"p{r[0]}", []).append(to)
    for card in persons:
        card["created"], card["changed"] = stamps.get(int(card["key"][1:]), ("", ""))
        card["friend_of"] = friend_of.get(card["key"], [])
    unnamed.sort(key=lambda g: -g["suggested"])
    aside.sort(key=lambda g: -g["suggested"])
    paths = _paths(connection, [f for card in persons + unnamed + aside for f in card["faces"][:4]])
    for card in persons + unnamed + aside:
        card["paths"] = [paths.get(f, (None, ""))[1] for f in card["faces"][:4]]
    alone = sum(1 for members in groups.values() if len(members) == 1 and members[0][1] is None)
    found = connection.execute(f"""
        SELECT COUNT(*), COALESCE(SUM(fa.t >= 0 OR f.kind = 'video'), 0),
               COALESCE(SUM(fa.t = -1 AND f.kind = 'photo' AND (fa.size_px < {MIN_PX} OR fa.score < {MIN_SCORE})), 0)
        FROM faces fa JOIN files f ON f.id = fa.file_id WHERE f.present = 1""").fetchone()
    strangers = connection.execute("SELECT COUNT(*) FROM face_marks WHERE person_id = ?", (STRANGER,)).fetchone()[0]
    return {"people": persons, "groups": unnamed, "aside": aside, "alone": alone, "strangers": strangers,
            "found": found[0], "in_videos": found[1], "too_small": found[2],
            "faces": sum(len(m) for m in groups.values()), "named": sum(len(v) for v in named.values())}


def faces_of(connection, key, offset=0, limit=96):
    """One person's or group's faces: named first, then suggested."""
    groups, named, rejected, not_face, people = _state(connection)
    if key.startswith("p"):
        pid = int(key[1:])
        mine = named.get(pid, [])
        extra = [f for members in groups.values() if _owner(members) == pid
                 for f, p in members if p is None and f not in not_face and (f, pid) not in rejected]
        rows = [(f, True) for f in mine] + [(f, False) for f in extra]
        person = people.get(pid, {"name": "", "gramps_id": "", "kind": ""})
        row = connection.execute("SELECT changed, by_whom, note, met FROM people WHERE id = ?", (pid,)).fetchone()
        person = {**person, "changed": row["changed"] if row else "", "by": row["by_whom"] if row else "",
                  "note": row["note"] if row else "", "met": row["met"] if row else ""}
        aside = False
    else:
        members = groups.get(int(key[1:]), [])
        rows = [(f, False) for f, p in members if p is None and f not in not_face]
        person = {"name": "", "gramps_id": "", "changed": "", "by": "", "kind": "", "note": "", "met": ""}
        aside = bool(rows) and all((f, UNSURE) in rejected for f, _ in rows)
    page = rows[offset:offset + limit]
    files = _paths(connection, [f for f, _ in page])
    from . import filtered
    apart = filtered.ids(connection)
    return {"key": key, "name": person["name"], "gramps_id": person["gramps_id"], "total": len(rows), "offset": offset,
            "aside": aside, "changed": person["changed"], "by": person["by"],
            "kind": person["kind"], "note": person["note"], "met": person["met"],
            "named": sum(1 for _, n in rows if n),
            "faces": [{"id": f, "file_id": files.get(f, (None, None))[0], "path": files.get(f, (None, None))[1], "named": n,
                       "filtered": files.get(f, (None, None))[0] in apart} for f, n in page]}


def in_photo(connection, file_id):
    """One photo and every face in it: where (box, 0-1 of the picture as shown) and who, as far as known."""
    row = connection.execute("SELECT id, path, kind FROM files WHERE id = ? AND present = 1 AND kind IN ('photo', 'video')",
                             (int(file_id),)).fetchone()
    if not row:
        return None
    groups = {r["face_id"]: r["grp"] for r in connection.execute(
        "SELECT g.face_id, g.grp FROM face_groups g JOIN faces fa ON fa.id = g.face_id WHERE fa.file_id = ?", (row["id"],))}
    sizes = {r[0]: r[1] for r in connection.execute(
        "SELECT g.grp, COUNT(*) FROM face_groups g JOIN faces fa ON fa.id = g.face_id WHERE fa.person_id IS NULL "
        "AND g.grp IN (SELECT g2.grp FROM face_groups g2 JOIN faces f2 ON f2.id = g2.face_id WHERE f2.file_id = ?) "
        "AND NOT EXISTS (SELECT 1 FROM face_marks m WHERE m.face_id = fa.id AND m.person_id IN (0, ?)) GROUP BY g.grp",
        (row["id"], STRANGER))}
    strangers = {r[0] for r in connection.execute(
        "SELECT m.face_id FROM face_marks m JOIN faces fa ON fa.id = m.face_id WHERE fa.file_id = ? AND m.person_id = ?",
        (row["id"], STRANGER))}
    out = []
    # Faces marked not a face (found by mistake, or taken away) aren't shown.
    for f in connection.execute("SELECT fa.id, fa.x1, fa.y1, fa.x2, fa.y2, fa.person_id, fa.source, p.name FROM faces fa "
                                "LEFT JOIN people p ON p.id = fa.person_id WHERE fa.file_id = ? AND fa.t = -1 "
                                "AND NOT EXISTS (SELECT 1 FROM face_marks m WHERE m.face_id = fa.id AND m.person_id = 0) "
                                "ORDER BY fa.x1", (row["id"],)):
        key = f"p{f['person_id']}" if f["person_id"] else (f"g{groups[f['id']]}" if f["id"] in groups else "")
        out.append({"id": f["id"], "box": [round(f[k], 4) for k in ("x1", "y1", "x2", "y2")], "key": key,
                    "name": f["name"] or "", "source": f["source"], "stranger": f["id"] in strangers,
                    "group": sizes.get(groups[f["id"]], 0) if key.startswith("g") and f["id"] not in strangers else 0})
    # Its shape as shown (turned upright), so the page keeps the room before the picture comes.
    size = connection.execute("SELECT width, height, orientation, rotation, duration_s FROM meta WHERE file_id = ?",
                              (row["id"],)).fetchone()
    width, height = (size["width"], size["height"]) if size and size["width"] and size["height"] else (None, None)
    if width and (size["orientation"] in (5, 6, 7, 8) or (row["kind"] == "video" and abs(size["rotation"] or 0) % 180 == 90)):
        width, height = height, width
    from . import filtered, fixes, taken
    at = taken.position(connection, row["id"])
    # Turned here: the page shows the picture turned (and the boxes with it); its shape follows.
    turn = fixes.turns(connection, [row["id"]]).get(row["id"], 0)
    if width and turn % 2:
        width, height = height, width
    said = [{"key": f"p{r[0]}", "name": r[1] or ""} for r in connection.execute(
        "SELECT p.id, p.name FROM photo_people x JOIN people p ON p.id = x.person_id WHERE x.file_id = ? ORDER BY x.at",
        (row["id"],))]
    return {"file_id": row["id"], "path": row["path"], "kind": row["kind"], "faces": out, "width": width, "height": height,
            "turn": turn, "said": said,
            "duration": size["duration_s"] if size else None,
            "filter": filtered.of_photo(connection, row["id"]),
            "gps": {"from": at["from"], "error_m": at["error_m"]} if at else None}


def near(connection, file_id):
    """The photos before and after this one in its folder (by name: the library's names begin with the time
    taken), and where it is among them."""
    row = connection.execute("SELECT path FROM files WHERE id = ? AND present = 1", (int(file_id),)).fetchone()
    if not row:
        return None
    folder = row["path"].rsplit("/", 1)[0] + "/" if "/" in row["path"] else ""
    inside = ("present = 1 AND kind IN ('photo', 'video') AND substr(path, 1, ?) = ? AND instr(substr(path, ? + 1), '/') = 0")
    args = (len(folder), folder, len(folder))

    def one(sql, *more):
        r = connection.execute(f"SELECT id FROM files WHERE {inside} AND {sql}", args + more).fetchone()
        return r[0] if r else None
    total = connection.execute(f"SELECT COUNT(*) FROM files WHERE {inside}", args).fetchone()[0]
    at = connection.execute(f"SELECT COUNT(*) FROM files WHERE {inside} AND path <= ?", args + (row["path"],)).fetchone()[0]
    return {"folder": folder.rstrip("/"), "at": at, "total": total,
            "prev": one("path < ? ORDER BY path DESC LIMIT 1", row["path"]),
            "next": one("path > ? ORDER BY path LIMIT 1", row["path"])}


def group_of(connection, face_id):
    """A face and the others of its group still to name (no one's, not marked not a face or not family): its
    group's key and their ids, the face first; ("", [face_id]) for a face in no group."""
    row = connection.execute("SELECT grp FROM face_groups WHERE face_id = ?", (int(face_id),)).fetchone()
    if not row:
        return "", [int(face_id)]
    others = [r[0] for r in connection.execute(
        "SELECT g.face_id FROM face_groups g JOIN faces fa ON fa.id = g.face_id WHERE g.grp = ? AND fa.person_id IS NULL "
        "AND g.face_id != ? AND NOT EXISTS (SELECT 1 FROM face_marks m WHERE m.face_id = g.face_id AND m.person_id IN (0, ?))",
        (row["grp"], int(face_id), STRANGER))]
    return f"g{row['grp']}", [int(face_id)] + others


def _paths(connection, face_ids):
    """face id: (file id, path in the library)."""
    if not face_ids:
        return {}
    return {r["id"]: (r["file_id"], r["path"]) for r in connection.execute(
        f"SELECT fa.id, fa.file_id, f.path FROM faces fa JOIN files f ON f.id = fa.file_id "
        f"WHERE fa.id IN ({','.join('?' * len(face_ids))})", face_ids)}


# ---- what people decide ------------------------------------------------------------------------------------


class Refused(ValueError):
    pass


def _clean(text, most):
    text = " ".join((text or "").split())
    if len(text) > most:
        raise Refused(f"At most {most} characters.")
    return text


def _person_for(connection, key, by):
    """The person behind a key; a group becomes a new person holding its faces."""
    if key.startswith("p"):
        pid = int(key[1:])
        if not connection.execute("SELECT 1 FROM people WHERE id = ?", (pid,)).fetchone():
            raise Refused("That person is gone: reload the page.")
        return pid
    if key.startswith("f"):  # one face, added by hand: a new person holding it
        face = connection.execute("SELECT person_id FROM faces WHERE id = ?", (int(key[1:]),)).fetchone()
        if not face:
            raise Refused("That face is gone: reload the page.")
        if face["person_id"]:
            raise Refused("That face is named already: reload the page.")
        now = db.now()
        pid = connection.execute("INSERT INTO people (created, changed, by_whom) VALUES (?, ?, ?)", (now, now, by)).lastrowid
        connection.execute("UPDATE faces SET person_id = ? WHERE id = ?", (pid, int(key[1:])))
        return pid
    groups, _, rejected, not_face, _ = _state(connection)
    members = groups.get(int(key[1:]))
    if not members:
        raise Refused("That group is gone: the faces were grouped again. Reload the page.")
    now = db.now()
    pid = connection.execute("INSERT INTO people (created, changed, by_whom) VALUES (?, ?, ?)", (now, now, by)).lastrowid
    connection.executemany("UPDATE faces SET person_id = ? WHERE id = ? AND person_id IS NULL",
                           [(pid, f) for f, p in members if p is None and f not in not_face])
    return pid



# ---- the history: every change kept, and undone on request -------------------------------------------------
#
# Each change keeps the rows it touched (people, the faces' person, the marks) as they were before and after.
# Undo puts the before back, but only while those rows are still as the change left them: a later change to
# the same people is undone first, so an undo never throws away something done since. An undo is itself a
# change, and can be undone. A join of 6,000 faces keeps about 40 KB.


class Key(str):
    """A person's or group's key, and the change that made it (its id in the history, or None, and what it did)."""
    change = None
    what = ""


def _scope(connection, keys=(), face_ids=()):
    """The people and faces a change to these keys can touch: a person's faces, a group's faces nobody is named
    for, the faces given; and the id the next new person gets."""
    people, faces = set(), {int(f) for f in face_ids}
    for key in keys:
        if key.startswith("p"):
            people.add(int(key[1:]))
            faces.update(r[0] for r in connection.execute("SELECT id FROM faces WHERE person_id = ?", (int(key[1:]),)))
        elif key.startswith("f"):
            faces.add(int(key[1:]))
        else:
            faces.update(r[0] for r in connection.execute(
                "SELECT g.face_id FROM face_groups g JOIN faces fa ON fa.id = g.face_id "
                "WHERE g.grp = ? AND fa.person_id IS NULL", (int(key[1:]),)))
    # A person made by the change gets the next id (an INTEGER PRIMARY KEY): before, it had nothing.
    people.add((connection.execute("SELECT MAX(id) FROM people").fetchone()[0] or 0) + 1)
    return sorted(people), sorted(faces)


def _rows(connection, sql, ids):
    out = []
    for i in range(0, len(ids), 900):
        part = ids[i:i + 900]
        out += [list(r) for r in connection.execute(sql.format(",".join("?" * len(part))), part)]
    return out


def _snap(connection, people, faces, files=None, places=None):
    """The rows a change can touch. Photos and places only when given (a change of places)."""
    out = {
        "people": sorted(_rows(connection, f"SELECT {PEOPLE_COLUMNS} FROM people WHERE id IN ({{}})", people)),
        "ties": sorted(_rows(connection, "SELECT person_id, rel, to_gramps, to_person, at, by_whom FROM person_ties "
                                         "WHERE person_id IN ({})", people)
                       + _rows(connection, "SELECT person_id, rel, to_gramps, to_person, at, by_whom FROM person_ties "
                                           "WHERE to_person IN ({}) AND person_id NOT IN (" + ",".join(str(int(p)) for p in people) + ")",
                               people)),
        "faces": sorted(_rows(connection, "SELECT id, person_id FROM faces WHERE id IN ({})", faces)),
        "marks": sorted(_rows(connection, "SELECT face_id, person_id, at, by_whom FROM face_marks WHERE face_id IN ({})",
                              faces) + _rows(connection, "SELECT face_id, person_id, at, by_whom FROM face_marks "
                                                         "WHERE person_id IN ({})", people)),
    }
    for part in _person_parts():
        out.update(part.snap_people(connection, people))
    if files is not None or places is not None:
        for part in _parts():
            out.update(part.snap(connection, files or [], places or []))
    return out


def _parts():
    """What else a change can touch, besides people and faces (photos' places, filters, GPS): each module has
    snap(), put_back() and SAME, the rows compared (on their first n columns) to tell whether undo is safe."""
    from . import filtered, fixes, shown, taken, trash
    return (shown, filtered, taken, fixes, trash)


def _person_parts():
    """What a person has besides their row (circles, links): each with snap_people(), put_back_people(),
    same_people() and move()."""
    from . import circles, links
    return (circles, links)


def _same(now, then):
    """The rows are as the change left them. A linked person's name follows the family tree: not compared.
    A change from before a table or column was kept is compared on what it kept."""
    width = min([len(r) for r in then["people"]] or [9])

    def people(snap):
        return [(r[0], r[2], "" if r[2] else r[1], *r[6:width]) for r in snap["people"]]

    def marks(snap):
        return sorted({tuple(m[:2]) for m in snap["marks"]})

    def rest(snap, key, n):
        return sorted({tuple(r[:n]) for r in snap.get(key, [])})
    return (people(now) == people(then) and now["faces"] == then["faces"] and marks(now) == marks(then)
            and ("ties" not in then or rest(now, "ties", 4) == rest(then, "ties", 4))
            and ("places" not in then or now.get("places") == then["places"])
            and all(part.same_people(now, then) for part in _person_parts())
            and all(key not in then or rest(now, key, n) == rest(then, key, n)
                    for part in _parts() for key, n in getattr(part, "SAME", {}).items()))


def _pack(snap):
    return zlib.compress(json.dumps(snap, separators=(",", ":")).encode(), 6)


def _unpack(blob):
    return json.loads(zlib.decompress(blob))


def _record(connection, what, by, people, faces, before, key=None, undoes=None, files=None, places=None):
    after = _snap(connection, people, faces, files, places)
    if after == before:
        return Key(key) if key is not None else None
    change = connection.execute(
        "INSERT INTO people_changes (at, by_whom, what, people, faces, before, after, undoes, files, places) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (db.now(), by, what, json.dumps(people), json.dumps(faces), _pack(before), _pack(after), undoes,
         json.dumps(files) if files is not None else None, json.dumps(places) if places is not None else None)).lastrowid
    connection.execute("DELETE FROM people_changes WHERE id <= ?", (change - KEEP_CHANGES,))
    out = Key(key if key is not None else "")
    out.change, out.what = change, what
    return out


def _who(connection, key):
    """'Anna Test (12 faces)' or 'a group of 40 faces', for the history."""
    if key.startswith("f"):
        return "a face added by hand"
    if key.startswith("p"):
        row = connection.execute("SELECT name FROM people WHERE id = ?", (int(key[1:]),)).fetchone()
        n = connection.execute("SELECT COUNT(*) FROM faces WHERE person_id = ?", (int(key[1:]),)).fetchone()[0]
        return f"{(row and row[0]) or 'someone not named'} ({n:,} face{'s' if n != 1 else ''})"
    n = connection.execute("SELECT COUNT(*) FROM face_groups g JOIN faces fa ON fa.id = g.face_id "
                           "WHERE g.grp = ? AND fa.person_id IS NULL", (int(key[1:]),)).fetchone()[0]
    return f"a group of {n:,} faces"


def history(connection, limit=50):
    """The last changes, newest first."""
    rows = connection.execute("SELECT id, at, by_whom, what, undone_at, undone_by, undoes FROM people_changes "
                              "ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [{"id": r["id"], "at": r["at"], "by": r["by_whom"], "what": r["what"], "undone_at": r["undone_at"],
             "undone_by": r["undone_by"], "undoes": r["undoes"]} for r in rows]


def undo(connection, change_id, by):
    """Puts back what a change found. Refused when what it touched was changed since: that is undone first."""
    with db.transaction(connection):
        row = connection.execute("SELECT * FROM people_changes WHERE id = ?", (int(change_id),)).fetchone()
        if not row:
            raise Refused("That change is too old: the history keeps the last 2,000.")
        if row["undone_at"]:
            raise Refused(f"Already undone, {row['undone_at'][:16].replace('T', ' ')} by {row['undone_by'] or 'someone'}.")
        people, faces = json.loads(row["people"]), json.loads(row["faces"])
        files = json.loads(row["files"]) if row["files"] else None
        places = json.loads(row["places"]) if row["places"] else None
        now = _snap(connection, people, faces, files, places)
        if not _same(now, _unpack(row["after"])):
            def touches(r):
                return (set(json.loads(r["people"])) & set(people) or set(json.loads(r["faces"])) & set(faces)
                        or set(json.loads(r["files"] or "[]")) & set(files or [])
                        or set(json.loads(r["places"] or "[]")) & set(places or []))
            later = [r for r in connection.execute(
                "SELECT id, what, people, faces, files, places FROM people_changes WHERE id > ? AND undone_at IS NULL "
                "ORDER BY id DESC", (row["id"],)) if touches(r)]
            raise Refused(f"Changed since: undo “{later[0]['what']}” first." if later else
                          "Changed since (the faces were found again in a changed photo): it can't be undone.")
        before = _unpack(row["before"])
        # A change from before kinds and notes: what it kept is put back, a person's kind and note as they are.
        # A change kept before a column was added: that column as it is now.
        width = len(PEOPLE_COLUMNS.split(","))
        kept = {r[0]: r[6:] for r in now["people"]}
        rows = [list(r) + list(kept.get(r[0], [""] * (width - 6)))[len(r) - 6:] if len(r) < width else r for r in before["people"]]
        connection.executemany("DELETE FROM people WHERE id = ?", [(p,) for p in people])
        connection.executemany(f"INSERT INTO people ({PEOPLE_COLUMNS}) VALUES ({', '.join('?' * width)})", rows)
        if "ties" in before:
            connection.executemany("DELETE FROM person_ties WHERE person_id = ?", [(p,) for p in people])
            connection.executemany("DELETE FROM person_ties WHERE to_person = ?", [(p,) for p in people])
            connection.executemany("INSERT OR REPLACE INTO person_ties (person_id, rel, to_gramps, to_person, at, by_whom) "
                                   "VALUES (?, ?, ?, ?, ?, ?)", before["ties"])
        for part in _person_parts():
            part.put_back_people(connection, before, people)
        if files is not None or places is not None:
            for part in _parts():
                part.put_back(connection, before, files or [], places or [])
        connection.executemany("UPDATE faces SET person_id = ? WHERE id = ?", [(p, f) for f, p in before["faces"]])
        connection.executemany("DELETE FROM face_marks WHERE face_id = ?", [(f,) for f in faces])
        connection.executemany("DELETE FROM face_marks WHERE person_id = ?", [(p,) for p in people])
        connection.executemany("INSERT OR REPLACE INTO face_marks (face_id, person_id, at, by_whom) VALUES (?, ?, ?, ?)",
                               before["marks"])
        connection.execute("UPDATE people_changes SET undone_at = ?, undone_by = ? WHERE id = ?", (db.now(), by, row["id"]))
        if row["undoes"]:  # undoing an undo: the change it undid is back
            connection.execute("UPDATE people_changes SET undone_at = NULL, undone_by = NULL WHERE id = ?", (row["undoes"],))
        done = _record(connection, f"Undid: {row['what']}", by, people, faces, now, undoes=row["id"], files=files, places=places)
    if files:
        from . import dashboard
        dashboard.forget(files)  # their place, date or turn as it was
    return {"undone": row["id"], "change": done.change if done is not None else None, "what": row["what"]}


def tidy_names(connection):
    """The names not written the usual way, and how they would be: [{key, name, proper}]. Linked people are
    named by the family tree: left out."""
    return [{"key": f"p{r['id']}", "name": r["name"], "proper": proper(r["name"])}
            for r in connection.execute("SELECT id, name FROM people WHERE name != '' AND gramps_id = '' ORDER BY name")
            if proper(r["name"]) != r["name"]]


def tidy(connection, by):
    """Writes every name the usual way, in one change (one Undo)."""
    with db.transaction(connection):
        rows = tidy_names(connection)
        if not rows:
            return {"changed": 0, "change": None}
        people, faces = _scope(connection, [r["key"] for r in rows])
        before = _snap(connection, people, faces)
        now = db.now()
        connection.executemany("UPDATE people SET name = ?, changed = ?, by_whom = ? WHERE id = ?",
                               [(r["proper"], now, by, int(r["key"][1:])) for r in rows])
        done = _record(connection, f"Wrote {len(rows)} name{'s' if len(rows) != 1 else ''} the usual way "
                                   f"(e.g. {rows[0]['name']} → {rows[0]['proper']})", by, people, faces, before, key="")
    return {"changed": len(rows), "change": done.change}


def rename_many(connection, rows, by, what):
    """rows: [(id, name as read, new name)], in one change (one Undo). A name changed meanwhile is refused, not
    written over."""
    with db.transaction(connection):
        for pid, old, _new in rows:
            row = connection.execute("SELECT name FROM people WHERE id = ?", (pid,)).fetchone()
            if not row or row["name"] != old:
                raise Refused(f"{old} was changed meanwhile: reload and check again.")
        people, faces = _scope(connection, [f"p{pid}" for pid, _, _ in rows])
        before = _snap(connection, people, faces)
        now = db.now()
        connection.executemany("UPDATE people SET name = ?, changed = ?, by_whom = ? WHERE id = ?",
                               [(new, now, by, pid) for pid, _, new in rows])
        done = _record(connection, what, by, people, faces, before, key="")
    return {"changed": len(rows), "change": done.change}


class Sure(Refused):
    """Asks first: the page shows the question and sends sure=True."""


def _free_not_known(connection, new_name, key):
    """Someone known only by who they are (Karim's friend (name not known)) is many people: the second is
    Karim's friend 2 (name not known), then 3… the first number no one else has. A real name is left as it is."""
    if not new_name.endswith(NOT_KNOWN):
        return new_name
    bare = re.sub(r" \d+$", "", new_name[:-len(NOT_KNOWN)].strip())
    taken = {r["name"].lower() for r in connection.execute("SELECT id, name FROM people WHERE substr(name, 1, ?) = ? COLLATE NOCASE",
                                                           (len(bare), bare)) if f"p{r['id']}" != key}
    if new_name.lower() not in taken:
        return new_name
    n = 2
    while f"{bare} {n} {NOT_KNOWN}".lower() in taken:
        n += 1
    return f"{bare} {n} {NOT_KNOWN}"


def name(connection, key, new_name, gramps_id, by, tree_name=None, expect=None):
    """Names a person or a group (which then becomes a person with all its faces), and links them to the
    family tree by their Gramps id. A linked person is named as the tree names them (tree_name). A name is
    written the usual way (tree.proper: Lina El Amrani). expect: the person's 'changed' as the page read
    it; changed since (another tab, someone else), it is refused rather than written over. Returns the
    person's key."""
    gramps_id = _clean(gramps_id, 40)
    new_name = _clean(tree_name if gramps_id and tree_name else proper(_clean(new_name, 120)), 120)
    with db.transaction(connection):
        if expect is not None and key.startswith("p"):
            row = connection.execute("SELECT changed, by_whom FROM people WHERE id = ?", (int(key[1:]),)).fetchone()
            if row and row["changed"] != expect:
                raise Refused(f"Changed meanwhile ({row['changed'][11:16]} UTC, by {row['by_whom'] or 'someone'}): "
                              "reload the page to see it, then change it again if needed.")
        if gramps_id and key.startswith("p"):
            kind = connection.execute("SELECT kind FROM people WHERE id = ?", (int(key[1:]),)).fetchone()
            if kind and kind["kind"] in NOT_TREE:
                raise Refused(f"A {KINDS[kind['kind']].lower()} isn't in the family tree: make them family first "
                              "(Who they are), then link them.")
        if gramps_id:
            linked = connection.execute("SELECT id, name FROM people WHERE gramps_id = ?", (gramps_id,)).fetchall()
            if any(f"p{r['id']}" != key for r in linked):
                raise Refused(f"{linked[0]['name'] or 'Someone'} is already linked to {gramps_id} in the family tree: "
                              "join this group to them instead.")
        new_name = _free_not_known(connection, new_name, key)
        same = connection.execute("SELECT id, gramps_id FROM people WHERE name = ? COLLATE NOCASE AND name != ''",
                                  (new_name,)).fetchall() if new_name else []
        # Two people of one name are two only when the family tree says so: each linked to their own person
        # there (two cousins named alike). Otherwise it was always one person named twice by mistake.
        if any(f"p{r['id']}" != key and not (gramps_id and r["gramps_id"] and r["gramps_id"] != gramps_id)
               for r in same):
            raise Refused(f"There is already a person called {new_name}. The same person: join this group to them "
                          "(pick their name in the list). Someone else of the same name: link each of them to their "
                          "own person in the family tree, and they are told apart.")
        people, faces = _scope(connection, [key])
        before = _snap(connection, people, faces)
        old = connection.execute("SELECT name, gramps_id FROM people WHERE id = ?", (int(key[1:]),)).fetchone() \
            if key.startswith("p") else None
        who = _who(connection, key)
        pid = _person_for(connection, key, by)
        connection.execute("UPDATE people SET name = ?, gramps_id = ?, changed = ?, by_whom = ? WHERE id = ?",
                           (new_name, gramps_id, db.now(), by, pid))
        if old is None:
            what = (f"Named {who} “{new_name}”" if new_name else f"Made {who} a person") + \
                (f", linked to {gramps_id}" if gramps_id else "")
        elif old["gramps_id"] != gramps_id:
            what = (f"Linked {old['name'] or 'someone'} to {gramps_id} in the family tree" if gramps_id
                    else f"Unlinked {old['name'] or 'someone'} from {old['gramps_id']} in the family tree")
        else:
            what = f"Renamed {old['name'] or 'someone'} to {new_name or '(no name)'}"
        return _record(connection, what, by, people, faces, before, key=f"p{pid}")


def _tie_to(connection, to):
    """('I0012', 0) for someone of the tree, ('', 12) for someone here only; to: I0012, or p12."""
    to = str(to or "").strip()
    if to.startswith("p") and to[1:].isdigit():
        row = connection.execute("SELECT id, gramps_id FROM people WHERE id = ?", (int(to[1:]),)).fetchone()
        if not row:
            raise Refused("That person is gone: reload the page.")
        return (row["gramps_id"], 0) if row["gramps_id"] else ("", row["id"])
    if to and to[0] == "I":
        return (to, 0)
    raise Refused("Who: someone of the family tree (I0012) or a person here (p12).")


def ties_of(connection, pid, known=None):
    """A person's ties ({rel, to, name, key}), and the people tied to them ({rel, key, name, kind}): a family
    person's friends. known: the family tree (tree.Tree), for the names of people of the tree."""
    row = connection.execute("SELECT gramps_id FROM people WHERE id = ?", (pid,)).fetchone()
    here = {r["gramps_id"]: r for r in connection.execute("SELECT id, name, gramps_id FROM people WHERE gramps_id != ''")}

    def who(gramps, person):
        if gramps:
            p = known.get(gramps) if known else None
            mine = here.get(gramps)
            return {"to": gramps, "key": f"p{mine['id']}" if mine else "",
                    "name": (known.name(p) if p else "") or (mine["name"] if mine else gramps)}
        r = connection.execute("SELECT name FROM people WHERE id = ?", (person,)).fetchone()
        return {"to": f"p{person}", "key": f"p{person}", "name": (r and r["name"]) or "someone not named"}
    mine = [{"rel": t["rel"], **who(t["to_gramps"], t["to_person"])} for t in connection.execute(
        "SELECT rel, to_gramps, to_person FROM person_ties WHERE person_id = ? ORDER BY at", (pid,))]
    gramps = row["gramps_id"] if row else ""
    theirs = [{"rel": t["rel"], "key": f"p{t['id']}", "name": t["name"] or "someone not named", "kind": t["kind"]}
              for t in connection.execute(
                  "SELECT t.rel, p.id, p.name, p.kind FROM person_ties t JOIN people p ON p.id = t.person_id "
                  "WHERE t.to_person = ? OR (t.to_gramps != '' AND t.to_gramps = ?) ORDER BY p.name", (pid, gramps))]
    return mine, theirs


def set_about(connection, key, by, kind=None, note=None, met=None, ties=None, expect=None, sex=None):
    """Who someone is: their kind (KINDS), a note (how and where met), when met, their sex (SEXES; the family
    tree's for someone linked to it) and their ties ([{rel, to}], to: I0012 or p12): a friend of these people.
    What is None is left as it is."""
    if kind is not None and kind not in KINDS:
        raise Refused(f"Kind: one of {', '.join(k for k in KINDS if k)}.")
    if sex is not None and sex not in SEXES:
        raise Refused("Sex: F (woman), M (man) or '' (not said).")
    if note is not None:  # lines kept, spaces in them tidied
        note = "\n".join(" ".join(line.split()) for line in str(note).replace("\r\n", "\n").split("\n")).strip()
        if len(note) > 4000:
            raise Refused("A note of at most 4,000 characters.")
    met = _clean(met, 60) if met is not None else None
    with db.transaction(connection):
        if expect is not None and key.startswith("p"):
            row = connection.execute("SELECT changed, by_whom FROM people WHERE id = ?", (int(key[1:]),)).fetchone()
            if row and row["changed"] != expect:
                raise Refused(f"Changed meanwhile ({row['changed'][11:16]} UTC, by {row['by_whom'] or 'someone'}): "
                              "reload the page to see it, then change it again if needed.")
        people, faces = _scope(connection, [key])
        before = _snap(connection, people, faces)
        pid = _person_for(connection, key, by)
        row = connection.execute("SELECT name, gramps_id, kind, note, met, sex FROM people WHERE id = ?", (pid,)).fetchone()
        new_kind = row["kind"] if kind is None else kind
        if sex is not None and sex != row["sex"] and row["gramps_id"]:
            raise Refused(f"{row['name'] or 'They'} are in the family tree: their sex is the tree's (change it there).")
        if new_kind in NOT_TREE and row["gramps_id"]:
            raise Refused(f"{row['name'] or 'They'} are linked to the family tree ({row['gramps_id']}): someone of the "
                          f"tree is family. Unlink them first to make them a {KINDS[new_kind].lower()}.")
        said = []
        if kind is not None and kind != row["kind"]:
            said.append(f"a {KINDS[kind].lower()}" if kind else "kind not said")
        if note is not None and note != row["note"]:
            said.append("note changed")
        if met is not None and met != row["met"]:
            said.append(f"met {met}" if met else "when met cleared")
        if sex is not None and sex != row["sex"]:
            said.append(SEXES[sex].lower() if sex else "sex not said")
        connection.execute("UPDATE people SET kind = ?, note = ?, met = ?, sex = ?, changed = ?, by_whom = ? WHERE id = ?",
                           (new_kind, row["note"] if note is None else note, row["met"] if met is None else met,
                            row["sex"] if sex is None else sex, db.now(), by, pid))
        if ties is not None or new_kind != "friend":
            wanted = []
            for t in ties or []:
                rel = str(t.get("rel") or "")
                if rel not in TIES:
                    raise Refused(f"Tie: one of {', '.join(TIES)}.")
                if rel == "friend_of" and new_kind != "friend":
                    raise Refused("Only a friend is a friend of someone: make them a friend first.")
                gramps, person = _tie_to(connection, t.get("to"))
                if person == pid or (gramps and gramps == row["gramps_id"]):
                    raise Refused("Someone can't be their own friend.")
                wanted.append((rel, gramps, person))
            if ties is None:  # no longer a friend: no longer a friend of anyone
                wanted = [(r["rel"], r["to_gramps"], r["to_person"]) for r in connection.execute(
                    "SELECT rel, to_gramps, to_person FROM person_ties WHERE person_id = ? AND rel != 'friend_of'", (pid,))]
            had = {(r["rel"], r["to_gramps"], r["to_person"]) for r in connection.execute(
                "SELECT rel, to_gramps, to_person FROM person_ties WHERE person_id = ?", (pid,))}
            if set(wanted) != had:
                connection.execute("DELETE FROM person_ties WHERE person_id = ?", (pid,))
                now = db.now()
                connection.executemany("INSERT OR IGNORE INTO person_ties (person_id, rel, to_gramps, to_person, at, by_whom) "
                                       "VALUES (?, ?, ?, ?, ?, ?)", [(pid, *w, now, by) for w in wanted])
                said.append(f"{TIES['friend_of'].lower()} {len(wanted)}" if wanted else "ties cleared")
        what = f"{row['name'] or 'Someone not named'}: " + (", ".join(said) if said else "nothing changed")
        return _record(connection, what, by, people, faces, before, key=f"p{pid}")


def set_aside(connection, key, by, back=False):
    """Don't know who this is (yet): the group's faces go to the Not sure list, out of the way; back=True puts
    them back. Kept as marks on the faces, so it holds when the faces are grouped again."""
    if not key.startswith("g"):
        raise Refused("Only a group not named yet can be put aside.")
    groups, _, _, not_face, _ = _state(connection)
    members = groups.get(int(key[1:]))
    if not members:
        raise Refused("That group is gone: the faces were grouped again. Reload the page.")
    loose = [f for f, p in members if p is None and f not in not_face]
    with db.transaction(connection):
        people, faces = _scope(connection, (), loose)
        before = _snap(connection, people, faces)
        if back:
            connection.executemany("DELETE FROM face_marks WHERE face_id = ? AND person_id = ?",
                                   [(f, UNSURE) for f in loose])
        else:
            now = db.now()
            connection.executemany("INSERT OR REPLACE INTO face_marks (face_id, person_id, at, by_whom) VALUES (?, ?, ?, ?)",
                                   [(f, UNSURE, now, by) for f in loose])
        what = f"Put back a group of {len(loose):,} faces" if back else f"Put aside a group of {len(loose):,} faces: not sure who"
        return _record(connection, what, by, people, faces, before, key=key)


def confirm(connection, key, by):
    """Makes every suggested face of a person theirs."""
    if not key.startswith("p"):
        return name(connection, key, "", "", by)
    page = faces_of(connection, key, 0, 10**9)
    new = [f["id"] for f in page["faces"] if not f["named"]]
    with db.transaction(connection):
        pid = int(key[1:])
        people, faces = _scope(connection, [key], new)
        before = _snap(connection, people, faces)
        connection.executemany("UPDATE faces SET person_id = ? WHERE id = ? AND person_id IS NULL",
                               [(pid, f) for f in new])
        connection.execute("UPDATE people SET changed = ?, by_whom = ? WHERE id = ?", (db.now(), by, pid))
        return _record(connection, f"Took the {len(new):,} suggested faces as {page['name'] or 'this person'}", by,
                       people, faces, before, key=key)


def merge(connection, keys, into, by, sure=False):
    """Puts the faces of every key into one person (into: one of the keys). Two people both named already are
    joined only when sure: mostly that is a slip, two people made one."""
    if into not in keys or len(set(keys)) < 2:
        raise Refused("Pick two or more, and which one they become.")
    with db.transaction(connection):
        named = connection.execute(
            f"SELECT id, name FROM people WHERE name != '' AND id IN ({','.join('?' * len(keys))})",
            [int(k[1:]) if k.startswith("p") else -1 for k in keys]).fetchall()
        if len(named) >= 2 and not sure:
            kept = next((r["name"] for r in named if f"p{r['id']}" == into), named[0]["name"])
            raise Sure(f"{' and '.join(_who(connection, f'p{r[0]}') for r in named)} are two people named already. "
                       f"Joined, they become one person, {kept}, and the other name goes. "
                       "Join them only if they are the same person (you can undo it in the history).")
        people, faces = _scope(connection, keys)
        before = _snap(connection, people, faces)
        whos = [_who(connection, k) for k in keys if k != into]
        target_who = _who(connection, into)
        target = _person_for(connection, into, by)
        for key in set(keys) - {into}:
            source = _person_for(connection, key, by)
            if source == target:
                continue
            connection.execute("UPDATE faces SET person_id = ? WHERE person_id = ?", (target, source))
            connection.execute("UPDATE OR IGNORE face_marks SET person_id = ? WHERE person_id = ?", (target, source))
            connection.execute("DELETE FROM face_marks WHERE person_id = ?", (source,))
            old = connection.execute("SELECT name, gramps_id, kind, note, met, sex FROM people WHERE id = ?", (source,)).fetchone()
            kept = connection.execute("SELECT name, gramps_id, kind, note, met, sex FROM people WHERE id = ?", (target,)).fetchone()
            # A name, family tree id, kind or when met only the merged one had is kept; both notes are.
            note = "\n\n".join(n for n in (kept["note"], old["note"]) if n) if kept["note"] != old["note"] else kept["note"]
            connection.execute("UPDATE people SET name = ?, gramps_id = ?, kind = ?, note = ?, met = ?, sex = ?, changed = ?, by_whom = ? "
                               "WHERE id = ?", (kept["name"] or old["name"], kept["gramps_id"] or old["gramps_id"],
                                                kept["kind"] or old["kind"], note, kept["met"] or old["met"], kept["sex"] or old["sex"],
                                                db.now(), by, target))
            connection.execute("UPDATE OR IGNORE person_ties SET person_id = ? WHERE person_id = ?", (target, source))
            connection.execute("UPDATE OR IGNORE person_ties SET to_person = ? WHERE to_person = ?", (target, source))
            connection.execute("DELETE FROM person_ties WHERE person_id = ? OR to_person = ?", (source, source))
            connection.execute("DELETE FROM person_ties WHERE person_id = ? AND to_person = ?", (target, target))
            for part in _person_parts():
                part.move(connection, source, target)
            connection.execute("DELETE FROM people WHERE id = ?", (source,))
        return _record(connection, f"Joined {', '.join(whos)} into {target_who}", by, people, faces, before,
                       key=f"p{target}")


def remove(connection, key, face_ids, by, not_a_face=False):
    """Takes faces out of a person or group: not this person, or not a face at all."""
    face_ids = [int(f) for f in face_ids][:2000]
    with db.transaction(connection):
        people, faces = _scope(connection, [] if not_a_face else [key], face_ids)
        before = _snap(connection, people, faces)
        who = _who(connection, key)
        pid = 0 if not_a_face else _person_for(connection, key, by)
        now = db.now()
        for f in face_ids:
            connection.execute("UPDATE faces SET person_id = NULL WHERE id = ? AND (person_id = ? OR ?)",
                               (f, pid, 1 if not_a_face else 0))
            connection.execute("INSERT OR REPLACE INTO face_marks (face_id, person_id, at, by_whom) VALUES (?, ?, ?, ?)",
                               (f, pid, now, by))
        n = f"{len(face_ids):,} face{'s' if len(face_ids) != 1 else ''}"
        what = f"Marked {n} not a face" if not_a_face else f"Took {n} out of {who}: not them"
        return _record(connection, what, by, people, faces, before,
                       key=key if not_a_face or key.startswith("p") else f"p{pid}")


def from_tree(connection, gramps_id, by):
    """The person here for someone of the family tree: the one linked to them, or a new one with the tree's name,
    linked (one change in the history). For naming a face as someone the tree has and the photos don't yet."""
    from . import tree
    gramps_id = str(gramps_id or "")
    with db.transaction(connection):
        row = connection.execute("SELECT id FROM people WHERE gramps_id = ?", (gramps_id,)).fetchone()
        if row:
            return Key(f"p{row['id']}")
        known = tree.Tree(connection).get(gramps_id)
        if not known:
            raise Refused("That person is not in the family tree any more: reload the page.")
        name = proper(_clean(tree.Tree(connection).name(known), 120))
        taken = connection.execute("SELECT id, gramps_id FROM people WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
        if taken and not taken["gramps_id"]:
            raise Refused(f"There is already a person called {name} here, not linked to the tree: link them on the "
                          "Family tree page (Named in photos, not in the tree yet), then name the face.")
        # Its id known first: the history's "before" holds no one there, so Undo takes the new person away again.
        pid = connection.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM people").fetchone()[0]
        before = _snap(connection, [pid], [])
        now = db.now()
        connection.execute("INSERT INTO people (id, name, gramps_id, created, changed, by_whom) VALUES (?, ?, ?, ?, ?, ?)",
                           (pid, name if not taken else f"{name} ({gramps_id})", gramps_id, now, now, by))
        return _record(connection, f"Added {name} from the family tree", by, [pid], [], before, key=f"p{pid}")


def set_face(connection, face_id, person, by, new_name=""):
    """One face is this person: person = their key (p12), or new_name for someone new. Taken from whoever it
    was given to (marked not them, so it isn't suggested to them again), and out of the not-sure list."""
    return set_faces(connection, [face_id], person, by, new_name)


def set_faces(connection, face_ids, person, by, new_name=""):
    """These faces are this person (set_face for several: the faces of one person in a video), one change."""
    face_ids = sorted({int(f) for f in face_ids})[:2000]
    new_name = proper(_clean(new_name, 120)) if not person else ""
    if not person and not new_name:
        raise Refused("Say who it is.")
    if not face_ids:
        raise Refused("Pick the faces first.")
    with db.transaction(connection):
        rows = _rows(connection, "SELECT fa.id, fa.person_id, f.path FROM faces fa JOIN files f ON f.id = fa.file_id "
                                 "WHERE fa.id IN ({})", face_ids)
        if len(rows) != len(face_ids):
            raise Refused("That face is gone: reload the page." if len(face_ids) == 1 else "A face is gone: reload the page.")
        if new_name and connection.execute("SELECT 1 FROM people WHERE name = ? COLLATE NOCASE", (new_name,)).fetchone():
            raise Refused(f"There is already a person called {new_name}: pick them in the list.")
        olds = {r[1] for r in rows if r[1]}
        if person and all(r[1] == int(person[1:]) for r in rows):
            raise Refused("That face is theirs already." if len(rows) == 1 else "Those faces are theirs already.")
        people, faces = _scope(connection, [], face_ids)
        people = sorted(set(people) | olds | ({int(person[1:])} if person else set()))
        before = _snap(connection, people, faces)
        old_names = {r[0]: r[1] for r in _rows(connection, "SELECT id, name FROM people WHERE id IN ({})", sorted(olds))} if olds else {}
        now = db.now()
        if person:
            target = _person_for(connection, person, by)
        else:
            target = connection.execute("INSERT INTO people (name, gramps_id, created, changed, by_whom) "
                                        "VALUES (?, '', ?, ?, ?)", (new_name, now, now, by)).lastrowid
        for face_id, old, _path in rows:
            if old == target:
                continue
            connection.execute("UPDATE faces SET person_id = ? WHERE id = ?", (target, face_id))
            connection.execute("DELETE FROM face_marks WHERE face_id = ? AND person_id IN (?, ?, ?, 0)",
                               (face_id, target, UNSURE, STRANGER))
            if old:
                connection.execute("INSERT OR REPLACE INTO face_marks (face_id, person_id, at, by_whom) VALUES (?, ?, ?, ?)",
                                   (face_id, old, now, by))
        connection.execute("UPDATE people SET changed = ?, by_whom = ? WHERE id = ?", (now, by, target))
        who = connection.execute("SELECT name FROM people WHERE id = ?", (target,)).fetchone()["name"] or "someone not named"
        file = ", ".join(sorted({r[2].rsplit("/", 1)[-1] for r in rows}))
        n = "a face" if len(rows) == 1 else f"{len(rows):,} faces"
        old_who = " and ".join(sorted(old_names[o] or "someone not named" for o in olds)) if olds else ""
        what = (f"Moved {n} in {file} from {old_who} to {who}" if olds else f"Named {n} in {file}: {who}")
        return _record(connection, what, by, people, faces, before, key=f"p{target}")


def not_family(connection, key, face_ids, by):
    """Someone not of the family (in the background, a stranger): kept as a face on its photo, but out of the
    groups and people to name, and given to no one."""
    face_ids = [int(f) for f in face_ids][:2000]
    if not face_ids:
        raise Refused("Pick the faces first.")
    with db.transaction(connection):
        people, faces = _scope(connection, [], face_ids)
        people = sorted(set(people) | {r[0] for r in _rows(connection, "SELECT DISTINCT person_id FROM faces "
                                                                       "WHERE person_id IS NOT NULL AND id IN ({})", face_ids)})
        before = _snap(connection, people, faces)
        now = db.now()
        for f in face_ids:
            connection.execute("UPDATE faces SET person_id = NULL WHERE id = ?", (f,))
            connection.execute("DELETE FROM face_marks WHERE face_id = ? AND person_id = ?", (f, UNSURE))
            connection.execute("INSERT OR REPLACE INTO face_marks (face_id, person_id, at, by_whom) VALUES (?, ?, ?, ?)",
                               (f, STRANGER, now, by))
        n = f"{len(face_ids):,} face{'s' if len(face_ids) != 1 else ''}"
        return _record(connection, f"Marked {n} not family (someone in the background)", by, people, faces, before, key=key)


def group_faces(connection, key):
    """A group's faces still to name: nobody's, not marked not a face or not family."""
    if not (key.startswith("g") and key[1:].isdigit()):
        raise Refused("Only a group not named yet can be marked so at once.")
    return [r[0] for r in connection.execute(
        "SELECT g.face_id FROM face_groups g JOIN faces fa ON fa.id = g.face_id WHERE g.grp = ? AND fa.person_id IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM face_marks m WHERE m.face_id = g.face_id AND m.person_id IN (0, ?))", (int(key[1:]), STRANGER))]


SOURCES = {"hand": "a face drawn by hand", "maybe": "a face from the maybe list", "unseen": "someone whose face can't be seen",
           "box": "a face kept as drawn (the finder can't see it)"}


def add_face(connection, file_id, face, source, by, person=None):
    """A face people add to a photo: face = {box, landmarks, score, size_px, vector} (landmarks and vector None
    for someone whose face can't be seen); person: the key of who it is (p12), when known. One change in the
    history: undone, the face is marked not a face, so it goes from the photo and from the groups."""
    if source not in SOURCES:
        raise Refused("Unknown kind of face.")
    with db.transaction(connection):
        name = connection.execute("SELECT path FROM files WHERE id = ?", (int(file_id),)).fetchone()
        if not name:
            raise Refused("That photo is gone: reload the page.")
        vector = face.get("vector")
        face_id = connection.execute(
            "INSERT INTO faces (file_id, t, x1, y1, x2, y2, landmarks, score, size_px, vector, source) "
            "VALUES (?, -1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (int(file_id), *[float(v) for v in face["box"]],
             json.dumps(face["landmarks"]) if face.get("landmarks") else None, face.get("score"),
             int(face.get("size_px") or 0), vector.astype(np.float16).tobytes() if vector is not None else None,
             source)).lastrowid
        # Before: the face there but marked not a face, which is what an undo puts back.
        now = db.now()
        connection.execute("INSERT INTO face_marks (face_id, person_id, at, by_whom) VALUES (?, 0, ?, ?)", (face_id, now, by))
        keys = [person] if person else []
        people, faces = _scope(connection, keys, [face_id])
        before = _snap(connection, people, faces)
        connection.execute("DELETE FROM face_marks WHERE face_id = ? AND person_id = 0", (face_id,))
        what = f"Added {SOURCES[source]} in {name['path'].rsplit('/', 1)[-1]}"
        if person:
            pid = _person_for(connection, person, by)
            connection.execute("UPDATE faces SET person_id = ? WHERE id = ?", (pid, face_id))
            connection.execute("UPDATE people SET changed = ?, by_whom = ? WHERE id = ?", (now, by, pid))
            who = connection.execute("SELECT name FROM people WHERE id = ?", (pid,)).fetchone()["name"]
            what += f": {who or 'someone not named'}"
        out = _record(connection, what, by, people, faces, before, key=f"f{face_id}")
    out.face = face_id
    return out


def look_alike(connection, vector, limit=3, least=0.4):
    """The named people this face description is most like: [{key, name, score}] (the best of their faces)."""
    from . import filtered
    filtered.ensure(connection)
    # Faces of filtered photos are never used to suggest someone: drawn otherwise, they would mislead.
    rows = connection.execute("SELECT fa.person_id, fa.vector, p.name FROM faces fa JOIN people p ON p.id = fa.person_id "
                              "WHERE fa.vector IS NOT NULL AND length(fa.vector) = 1024 AND NOT EXISTS "
                              "(SELECT 1 FROM photo_filter pf WHERE pf.file_id = fa.file_id "
                              "AND COALESCE(pf.by_hand, pf.found) = 1)").fetchall()
    if not rows or vector is None:
        return []
    vectors = np.stack([np.frombuffer(r["vector"], np.float16) for r in rows]).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    scores = vectors @ (vector / np.linalg.norm(vector)).astype(np.float32)
    best = {}
    for r, sc in zip(rows, scores):
        pid = r["person_id"]
        if sc >= least and sc > best.get(pid, (0, ""))[0]:
            best[pid] = (float(sc), r["name"])
    ranked = sorted(best.items(), key=lambda x: -x[1][0])[:limit]
    return [{"key": f"p{pid}", "name": name, "score": round(sc, 2)} for pid, (sc, name) in ranked]
