"""Which way up each photo is, and the ones turned wrong: turned by itself when two checks agree, else asked.

The turn model: SigLIP 2's description of the photo turned 0, 1, 2 and 3 quarters (models.Looks), each given to a
4-way logistic regression trained on the library (its photos as shown taken as upright, the 194 turned by hand
as their turn says) that says how far each view is from upright; the four views together say how the photo is
shown. Tried on whole folders left out of the training (2027-01-01): the 194 turned by hand got the right turn
99 % of the time, 177 of them at 99.5 % sure or more, none the wrong way; of the upright photos it called turned,
most were sideways indeed (nobody had turned them yet).

A person lying down seen from above, a baby in bed, a table or a ceiling have no real top: how the file has it is
kept. SigLIP 2's words tell them (the upright view closer to "a selfie of a person lying in bed", "a photo taken
from above looking down"… than to "a person standing", "a street with buildings"…: lying > 0); they are never
said to be turned. The faces' old guess (browse.py) called all of them turned.

Turned by itself ("sure"): the model 99 % sure or more, not lying, and Qwen3-VL (on the laptop, shown the four
views) choosing the same one. Turned once (turn_auto): undone by hand, it is never turned again. "maybe": the model
90 % sure or more of a turn without both, to look at with the turn it would make. The guesses made on lab2 for new
photos have no Qwen3-VL answer: at most "maybe"."""

import json
import os
import time

import numpy as np

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS turn_guess (
    file_id  INTEGER PRIMARY KEY,
    md5      TEXT NOT NULL,      -- the file's data_md5 when guessed: another one is guessed again
    p        TEXT NOT NULL,      -- JSON [4]: how sure it is shown upright, turned 1, 2, 3 quarters clockwise from upright
    lying    REAL NOT NULL,      -- > 0: lying down or seen from above (no real top)
    llm      INTEGER,            -- Qwen3-VL: quarters clockwise to stand upright (0-3), -1: no real top; NULL: not asked
    at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS turn_auto (
    file_id  INTEGER PRIMARY KEY, -- turned by itself once: never again, even when undone by hand
    quarters INTEGER NOT NULL,
    at       TEXT NOT NULL
);
"""
SURE, MAYBE, LYING = 0.99, 0.9, 0.0
BY = "photoindex (two checks agree)"
LYING_WORDS = ["a selfie of a person lying in bed", "a person lying down on a pillow", "a baby lying on a bed",
               "a photo taken from above looking down", "a person sleeping", "a person lying on the beach",
               "a photo of the ceiling", "a photo of the floor"]
UPRIGHT_WORDS = ["a person standing", "people sitting on a sofa", "a street with buildings", "a selfie of a person standing",
                 "a group photo of people standing", "a landscape with the sky"]


def ensure(connection):
    connection.executescript(SCHEMA)


def fix_of(p):
    """Quarters clockwise that stand it upright, from p (p[k]: shown = upright turned k quarters clockwise)."""
    return (4 - int(np.argmax(p))) % 4


def verdict(p, lying, llm):
    """("up" | "lying" | "maybe" | "sure", quarters clockwise to stand it upright)."""
    k = int(np.argmax(p))
    if k == 0 or p[k] < MAYBE:
        return "up", 0
    if lying > LYING:
        return "lying", 0
    fix = (4 - k) % 4
    if p[k] >= SURE and llm is not None and llm == fix:
        return "sure", fix
    return "maybe", fix


def verdicts(connection):
    """{file_id: (verdict, quarters)} of the photos guessed as they are now."""
    ensure(connection)
    out = {}
    for file_id, p, lying, llm in connection.execute(
            "SELECT g.file_id, g.p, g.lying, g.llm FROM turn_guess g JOIN files f ON f.id = g.file_id "
            "WHERE f.present = 1 AND f.data_md5 = g.md5"):
        out[file_id] = verdict(json.loads(p), lying, llm)
    return out


def store(connection, rows):
    """rows: [(file_id, md5, p[4], lying, llm or None)]."""
    ensure(connection)
    now = db.now()
    with db.transaction(connection):
        connection.executemany("INSERT OR REPLACE INTO turn_guess (file_id, md5, p, lying, llm, at) VALUES (?, ?, ?, ?, ?, ?)",
                               [(int(f), m, json.dumps([round(float(x), 5) for x in p]), float(ly), None if llm is None else int(llm), now)
                                for f, m, p, ly, llm in rows])


def turn_sure(connection, by=BY):
    """Turns the sure ones never turned by itself before and with no turn set here: one change per turn (History
    undoes it). Returns {turned, changes}."""
    from . import fixes
    ensure(connection)
    fixes.ensure(connection)
    done = {r[0] for r in connection.execute("SELECT file_id FROM turn_auto")}
    hand = {r[0] for r in connection.execute("SELECT file_id FROM turn_set")}
    todo = {}
    for file_id, (v, q) in verdicts(connection).items():
        if v == "sure" and file_id not in done and file_id not in hand:
            todo.setdefault(q, []).append(file_id)
    changes = []
    for q, ids in sorted(todo.items()):
        for start in range(0, len(ids), 2000):
            part = ids[start:start + 2000]
            changes.append(fixes.set_turn(connection, part, q, by, relative=False))
            now = db.now()
            with db.transaction(connection):
                connection.executemany("INSERT OR REPLACE INTO turn_auto (file_id, quarters, at) VALUES (?, ?, ?)", [(f, q, now) for f in part])
    return {"turned": sum(len(v) for v in todo.values()), "changes": [c.change for c in changes]}


def turned_by_itself(connection):
    """{file_id: quarters} turned by itself and still so (not undone, not turned again by hand)."""
    ensure(connection)
    return dict(connection.execute(
        "SELECT a.file_id, a.quarters FROM turn_auto a JOIN turn_set t ON t.file_id = a.file_id "
        "WHERE t.quarters = a.quarters AND t.by_whom = ?", (BY,)).fetchall())


# ---- the model, on lab2 for new photos -----------------------------------------------------------------------------

MODEL = "turn.npz"  # in the models folder: W [768, 4], b [4], lying [8, 768], upright [6, 768] (the words, described)


class Model:
    def __init__(self, folder):
        path = os.path.join(folder, MODEL)
        if not os.path.isfile(path):
            from . import models
            raise models.Missing(f"{MODEL} is not in {folder}")
        z = np.load(path)
        self.W, self.b, self.lying_words, self.upright_words = z["W"], z["b"], z["lying"], z["upright"]

    def guess(self, views):
        """views: [4, 768] (the photo turned 0-3 quarters clockwise) -> (p[4], lying)."""
        z = views @ self.W + self.b
        z = z - z.max(1, keepdims=True)
        logp = z - np.log(np.exp(z).sum(1, keepdims=True))
        s = sum(np.roll(logp[q], -q) for q in range(4))
        s = np.exp(s - s.max())
        p = s / s.sum()
        up = views[(4 - int(np.argmax(p))) % 4]
        lying = float((up @ self.lying_words.T).max() - (up @ self.upright_words.T).max())
        return p, lying


def pending(connection, cache):
    ensure(connection)
    rows = connection.execute(
        "SELECT f.id, f.data_md5 FROM files f LEFT JOIN turn_guess g ON g.file_id = f.id "
        "WHERE f.present = 1 AND f.kind = 'photo' AND f.data_md5 IS NOT NULL AND (g.file_id IS NULL OR g.md5 != f.data_md5) "
        "ORDER BY f.id").fetchall()
    return [(r[0], r[1]) for r in rows if os.path.isfile(os.path.join(cache, f"{r[0]}.jpg"))]


def guess_new(connection, cache, looks, model, gate=None, should_stop=None, progress=None, log=None, most=2000):
    """Guesses the photos new or changed since (4 descriptions each, from the small picture), pausing when hot."""
    from PIL import Image
    todo = pending(connection, cache)[:most]
    if progress:
        progress.phase("turns", len(todo))
    started, rows, failed, done = time.monotonic(), [], 0, 0
    for n, (file_id, md5) in enumerate(todo):
        if should_stop and should_stop():
            break
        if gate:
            gate.wait(should_stop)
        try:
            with Image.open(os.path.join(cache, f"{file_id}.jpg")) as image:
                im = image.convert("RGB")
        except OSError:
            failed += 1
            continue
        views = looks.describe([im.rotate(-90 * q, expand=True) for q in range(4)])
        p, lying = model.guess(views)
        rows.append((file_id, md5, p, lying, None))
        done += 1
        if len(rows) >= 64:
            store(connection, rows)
            rows = []
        if progress:
            progress(n + 1, len(todo))
    store(connection, rows)
    out = {"guessed": done, "failed": failed, "left": len(todo) - done - failed, "seconds": round(time.monotonic() - started)}
    if log:
        log.info("turns: %s", out)
    return out
