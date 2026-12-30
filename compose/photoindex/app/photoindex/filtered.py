"""Photos changed by a filter or effect (an app's outline, sketch or neon look): found from their small picture,
or said by hand.

A filtered photo's faces are still faces of someone, and are named like any other. But they are drawn
differently, so a face description from one looks little like that person's usual faces: such faces are
grouped only among themselves, and never used to suggest who a face in a normal photo is.

Found: a photo that is mostly black, almost without colour, crossed by thin bright lines (an outline filter).
Black frames and night photos are mostly black too, but have no such lines. What is found is a guess, shown
as such; a word by hand wins (filtered, or not), and is in the history.

A filtered photo taken in the same second as a normal one is most likely a copy of it: the two are put side
by side under Duplicates (kind filtered-copy), where one is chosen as for any copies.

Nothing here writes to a photo: there is no standard tag for "a filter was used"."""

import os

import numpy as np
from PIL import Image

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS photo_filter (
    file_id     INTEGER PRIMARY KEY,
    found       INTEGER NOT NULL DEFAULT 0,  -- the small picture looks filtered
    by_hand     INTEGER,                     -- said by someone: 1 filtered, 0 not; wins over found
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT ''
);
"""
KIND = "filtered-copy"
SAME = {"photo_filter": 3}  # the history compares these rows on their first three columns
EXPLAIN = ("A filter or effect changed how this photo looks (like in Snapchat or Instagram: outlines, colours, a "
           "changed face), so the person may look different here.")


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)


def looks_filtered(path):
    """Whether a small picture looks like an outline filter: mostly black (60 %), almost no colour, and bright
    lines (most bright pixels with two dark neighbours or more, and a strong change from pixel to pixel)."""
    with Image.open(path) as image:
        image.draft("RGB", (180, 180))
        rgb = np.asarray(image.convert("RGB").resize((96, 96)), np.float32)
    top, low = rgb.max(2), rgb.min(2)
    light = rgb.mean(2)
    colour = float(np.where(top > 0, (top - low) / np.maximum(top, 1), 0).mean())
    if (light < 40).mean() <= 0.6 or colour >= 0.12:
        return False
    with Image.open(path) as image:
        image.draft("L", (180, 180))
        grey = np.asarray(image.convert("L").resize((128, 128)), np.float32)
    change = float(np.abs(np.diff(grey, axis=1)).mean() + np.abs(np.diff(grey, axis=0)).mean())
    bright = grey > 90
    if bright.mean() <= 0.005 or change < 12:
        return False
    around = (np.roll(bright, 1, 0).astype(int) + np.roll(bright, -1, 0) + np.roll(bright, 1, 1) + np.roll(bright, -1, 1))
    return float(((around <= 2) & bright).sum() / bright.sum()) >= 0.6


def detect(connection, cache, gate=None, should_stop=None):
    """Looks at every photo not looked at yet (its small picture made): {looked, found}."""
    ensure(connection)
    rows = [r[0] for r in connection.execute(
        "SELECT f.id FROM files f WHERE f.present = 1 AND f.kind = 'photo' "
        "AND NOT EXISTS (SELECT 1 FROM photo_filter p WHERE p.file_id = f.id) ORDER BY f.id")]
    looked = found = 0
    batch = []
    for file_id in rows:
        if should_stop and should_stop():
            break
        if gate and looked % 500 == 0:
            gate.wait(should_stop)
        path = os.path.join(cache, f"{file_id}.jpg")
        if not os.path.isfile(path):
            continue
        try:
            yes = looks_filtered(path)
        except OSError:
            continue
        looked += 1
        found += yes
        batch.append((file_id, int(yes), db.now()))
        if len(batch) >= 500:
            _keep(connection, batch)
            batch = []
    _keep(connection, batch)
    pairs = pair(connection)
    return {"looked": looked, "found": found, "copies": pairs}


def _keep(connection, batch):
    if batch:
        with db.transaction(connection):
            connection.executemany("INSERT OR IGNORE INTO photo_filter (file_id, found, at) VALUES (?, ?, ?)", batch)


FILTERED = "COALESCE(pf.by_hand, pf.found) = 1"


def ids(connection):
    """Every filtered photo's id."""
    ensure(connection)
    return {r[0] for r in connection.execute(f"SELECT file_id FROM photo_filter pf WHERE {FILTERED}")}


def pair(connection):
    """Each filtered photo with the normal photos taken in the same second, as copies under Duplicates (made
    again each time: a word by hand changes them). Returns how many pairs."""
    # From the few filtered photos to the others (MATERIALIZED, CROSS JOIN: in this order). Left to choose, SQLite
    # went through every file for every file (25,000 x 25,000): minutes at 400 % CPU, and the site stopped answering.
    rows = connection.execute(f"""
        WITH flt AS MATERIALIZED (
            SELECT pf.file_id, m.date_taken FROM photo_filter pf
            JOIN meta m ON m.file_id = pf.file_id JOIN files f ON f.id = pf.file_id AND f.present = 1
            WHERE {FILTERED} AND length(m.date_taken) >= 19 AND substr(m.date_taken, 12, 8) != '00:00:00')
        SELECT flt.file_id AS filtered, m2.file_id AS normal FROM flt
        CROSS JOIN meta m2 ON m2.date_taken = flt.date_taken AND m2.file_id != flt.file_id
        CROSS JOIN files f2 ON f2.id = m2.file_id AND f2.present = 1 AND f2.kind = 'photo'
        WHERE NOT EXISTS (SELECT 1 FROM photo_filter p2 WHERE p2.file_id = m2.file_id
                          AND COALESCE(p2.by_hand, p2.found) = 1)""").fetchall()
    at = db.now()
    with db.transaction(connection):
        connection.execute("DELETE FROM similar WHERE kind = ?", (KIND,))
        connection.executemany("INSERT OR IGNORE INTO similar (a, b, kind, score, detail, at) VALUES (?, ?, ?, 1, ?, ?)",
                               [(min(r[0], r[1]), max(r[0], r[1]), KIND, "taken in the same second", at) for r in rows])
    return len(rows)


def of_photo(connection, file_id):
    """{filtered, found, by_hand} for one photo."""
    ensure(connection)
    row = connection.execute("SELECT found, by_hand FROM photo_filter WHERE file_id = ?", (int(file_id),)).fetchone()
    if not row:
        return {"filtered": False, "found": False, "by_hand": None}
    return {"filtered": bool(row["by_hand"] if row["by_hand"] is not None else row["found"]), "found": bool(row["found"]),
            "by_hand": row["by_hand"]}


# ---- the history's part ----------------------------------------------------------------------------------------


def snap(connection, files, places):
    from . import people
    ensure(connection)
    return {"photo_filter": sorted(people._rows(connection, "SELECT file_id, found, by_hand, at, by_whom FROM photo_filter "
                                                            "WHERE file_id IN ({})", sorted({int(f) for f in files})))}


def put_back(connection, before, files, places):
    if "photo_filter" not in before:
        return
    connection.executemany("DELETE FROM photo_filter WHERE file_id = ?", [(int(f),) for f in files])
    connection.executemany("INSERT INTO photo_filter (file_id, found, by_hand, at, by_whom) VALUES (?, ?, ?, ?, ?)",
                           before["photo_filter"])


def say(connection, file_id, filtered, by):
    """Said by hand: this photo is filtered (True) or not (False). One change in the history."""
    from . import people
    ensure(connection)
    row = connection.execute("SELECT path FROM files WHERE id = ? AND present = 1 AND kind = 'photo'", (int(file_id),)).fetchone()
    if not row:
        raise people.Refused("That photo is gone: reload the page.")
    name = row["path"].rsplit("/", 1)[-1]
    with db.transaction(connection):
        before = people._snap(connection, [], [], [int(file_id)], [])
        connection.execute("INSERT INTO photo_filter (file_id, found, by_hand, at, by_whom) VALUES (?, 0, ?, ?, ?) "
                           "ON CONFLICT(file_id) DO UPDATE SET by_hand = excluded.by_hand, at = excluded.at, "
                           "by_whom = excluded.by_whom", (int(file_id), int(bool(filtered)), db.now(), by))
        key = people._record(connection, f"Marked {name} {'a filtered photo' if filtered else 'not filtered'}", by, [], [],
                             before, key="", files=[int(file_id)], places=[])
    # The pairs under Duplicates follow (pair): the caller has them made, aside on the web (guard.later).
    return key
