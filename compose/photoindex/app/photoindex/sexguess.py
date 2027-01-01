"""Woman or man, for the people named here who are not in the family tree (friends, known figures), from their faces.

SigLIP 2 (models.Looks, models.Words) compares each face with "a photo of a man", "a photo of a boy", "a photo of
a woman", "a photo of a girl"; each face votes, and a person is said to be a woman or a man when 3 faces or more
vote and at least 80 % of them agree. Else: not sure, and the page asks. Tried on the 86 people of the family tree
whose sex the tree says (2027-01-01, their faces cut as here, at most 24 each): every one of the 65 said was right;
the ones it got wrong (small children, a person with one face) were all "not sure". Said by hand (people.sex) or
by the family tree, the guess is not used."""

import io
import time

import numpy as np

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS person_sex_guess (
    person_id INTEGER PRIMARY KEY,
    sex       TEXT NOT NULL,      -- M, F, or '' (not sure)
    vote      REAL NOT NULL,      -- the share of faces saying woman
    faces     INTEGER NOT NULL,
    stamp     TEXT NOT NULL,      -- the faces looked at: other faces, guessed again
    at        TEXT NOT NULL
);
"""
WORDS = ["a photo of a man", "a photo of a woman", "a photo of a boy", "a photo of a girl"]
MOST, MIN_FACES, AGREE, MIN_PX = 24, 3, 0.8, 60


def ensure(connection):
    connection.executescript(SCHEMA)


def verdict(votes):
    """votes: [True for woman] -> (sex, share saying woman)."""
    if not votes:
        return "", 0.0
    share = sum(votes) / len(votes)
    if len(votes) >= MIN_FACES and share >= AGREE:
        return "F", share
    if len(votes) >= MIN_FACES and share <= 1 - AGREE:
        return "M", share
    return "", share


def faces_of(connection, person_id):
    return [r[0] for r in connection.execute(
        "SELECT fa.id FROM faces fa JOIN files f ON f.id = fa.file_id WHERE fa.person_id = ? AND f.present = 1 "
        "AND f.kind = 'photo' AND fa.t = -1 AND fa.size_px >= ? ORDER BY fa.score * MIN(fa.size_px, 256) DESC LIMIT ?",
        (person_id, MIN_PX, MOST))]


def wanted(connection):
    """The people to guess: named, not linked to the tree, not said by hand, and whose faces changed since."""
    ensure(connection)
    from . import people
    people.ensure(connection)
    out = []
    for pid, stamp in connection.execute(
            "SELECT p.id, g.stamp FROM people p LEFT JOIN person_sex_guess g ON g.person_id = p.id "
            "WHERE p.name != '' AND p.gramps_id = '' AND p.sex = ''"):
        ids = faces_of(connection, pid)
        if ids and ",".join(map(str, ids)) != stamp:
            out.append((pid, ids))
    return out


class Judge:
    def __init__(self, looks, words):
        self.looks = looks
        self.text = words.describe(WORDS)

    def woman(self, images):
        v = self.looks.describe(images)
        s = v @ self.text.T
        return list(np.maximum(s[:, 1], s[:, 3]) > np.maximum(s[:, 0], s[:, 2]))


def guess(connection, library, cache, judge, gate=None, should_stop=None, log=None, only=None):
    """Guesses the people wanted (only: these person ids). Returns {guessed, said, seconds}."""
    from PIL import Image
    from . import faces
    started, guessed, said = time.monotonic(), 0, 0
    for pid, ids in wanted(connection):
        if only is not None and pid not in only:
            continue
        if should_stop and should_stop():
            break
        if gate:
            gate.wait(should_stop)
        images = []
        for face_id in ids:
            data = faces.crop(connection, library, cache, face_id)
            if data:
                with Image.open(io.BytesIO(data)) as image:
                    images.append(image.convert("RGB"))
        sex, share = verdict(judge.woman(images) if images else [])
        with db.transaction(connection):
            connection.execute("INSERT OR REPLACE INTO person_sex_guess (person_id, sex, vote, faces, stamp, at) VALUES (?, ?, ?, ?, ?, ?)",
                               (pid, sex, round(share, 3), len(images), ",".join(map(str, ids)), db.now()))
        guessed += 1
        said += bool(sex)
    out = {"guessed": guessed, "said": said, "seconds": round(time.monotonic() - started)}
    if log and guessed:
        log.info("sex guesses: %s", out)
    return out


def guesses(connection):
    """{person_id: (sex, share saying woman, faces)}"""
    ensure(connection)
    return {r[0]: (r[1], r[2], r[3]) for r in connection.execute("SELECT person_id, sex, vote, faces FROM person_sex_guess")}


def of_person(connection, person_id, gramps_sex=""):
    """What is known of one person: {sex: M|F|'', from: tree|hand|guess|'', guess: {sex, share, faces} or None}."""
    ensure(connection)
    row = connection.execute("SELECT sex FROM people WHERE id = ?", (person_id,)).fetchone()
    g = connection.execute("SELECT sex, vote, faces FROM person_sex_guess WHERE person_id = ?", (person_id,)).fetchone()
    said = {"sex": g[0], "share": g[1], "faces": g[2]} if g else None
    if gramps_sex in ("M", "F"):
        return {"sex": gramps_sex, "from": "tree", "guess": said}
    if row and row[0]:
        return {"sex": row[0], "from": "hand", "guess": said}
    if said and said["sex"]:
        return {"sex": said["sex"], "from": "guess", "guess": said}
    return {"sex": "", "from": "", "guess": said}

