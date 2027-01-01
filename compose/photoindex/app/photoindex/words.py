"""Search by words: what a photo shows, found from a few words ("a birthday cake", "snow", "la plage"), all on lab2.

Each photo and video is described once by SigLIP 2's picture half (models.Looks, 768 numbers) from its small
picture (the 360 px one the page shows, faces.thumbnail: the library disk is not read again), and kept (looks).
The words are described by SigLIP 2's text half (TextLooks), which was trained with the picture half on the same
pairs: a photo and the words for it are close. The photos closest to the words come first. Nothing leaves lab2.

Made in the nightly run for the files new or changed (their data_md5), pausing when lab2 is hot."""

import os
import threading
import time

import numpy as np

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS looks (
    file_id INTEGER PRIMARY KEY,
    md5     TEXT NOT NULL,        -- the file's data_md5 when described: another one is described again
    vector  BLOB NOT NULL,        -- 768 float16, of length 1
    at      TEXT NOT NULL
);
"""
BATCH = 16
THREADS = 3  # of lab2's 12: it stays cool enough to go on, and the web stays quick meanwhile


def ensure(connection):
    connection.executescript(SCHEMA)


def pending(connection, cache):
    """The photos and videos to describe: with a small picture made, not described as they are now."""
    ensure(connection)
    rows = connection.execute(
        "SELECT f.id, f.data_md5 FROM files f LEFT JOIN looks l ON l.file_id = f.id "
        "WHERE f.present = 1 AND f.kind IN ('photo', 'video') AND f.data_md5 IS NOT NULL "
        "AND (l.file_id IS NULL OR l.md5 != f.data_md5) ORDER BY f.id").fetchall()
    return [(r[0], r[1]) for r in rows if os.path.isfile(os.path.join(cache, f"{r[0]}.jpg"))]


def describe(connection, cache, looks, gate=None, should_stop=None, progress=None, log=None):
    """Describes the pending ones (looks: models.Looks). Returns {described, failed, left, seconds}."""
    from PIL import Image
    todo = pending(connection, cache)
    if progress:
        progress.phase("looks", len(todo))
    started, done, failed, rows = time.monotonic(), 0, 0, []
    for start in range(0, len(todo), BATCH):
        if should_stop and should_stop():
            break
        if gate:
            gate.wait(should_stop)
        part, images = [], []
        for file_id, md5 in todo[start:start + BATCH]:
            try:
                with Image.open(os.path.join(cache, f"{file_id}.jpg")) as image:
                    images.append(image.convert("RGB"))
                part.append((file_id, md5))
            except OSError:
                failed += 1
        if images:
            vectors = looks.describe(images).astype(np.float16)
            now = db.now()
            rows += [(f, m, v.tobytes(), now) for (f, m), v in zip(part, vectors)]
            done += len(images)
        if len(rows) >= 256:
            _keep(connection, rows)
            rows = []
        if progress:
            progress(min(start + BATCH, len(todo)), len(todo))
    _keep(connection, rows)
    out = {"described": done, "failed": failed, "left": len(todo) - done - failed, "seconds": round(time.monotonic() - started)}
    if log:
        log.info("looks: %s", out)
    return out


def _keep(connection, rows):
    if rows:
        with db.transaction(connection):
            connection.executemany("INSERT OR REPLACE INTO looks (file_id, md5, vector, at) VALUES (?, ?, ?, ?)", rows)


# ---- finding ----------------------------------------------------------------------------------------------------
# How alike a photo and the words are: the cosine of their descriptions. Measured 2027-01-01 by eye on 3,232 of
# the library's photos, 14 searches (English, French, Arabic; README.md, Search by what photos show): from 0.10
# nearly all show it, 0.08 to 0.10 about 3 in 4, 0.065 to 0.08 about 4 in 10. Words for what no photo shows
# still find the closest look-alikes ("snow": white clouds), shown in that order.
LIKELY = 0.08       # shown
LOOSE = 0.065       # shown too when asked ("Show less alike ones too")
MOST = 2000         # at most this many, the closest first
# SigLIP 2's own sigmoid(SCALE * cosine + BIAS) (learnt with it): near 0 for most true matches of a family
# library, so the cut-offs above are measured, not taken from it.
SCALE, BIAS = 112.90117645263672, -16.77180290222168


def likelihood(cosine):
    return 1 / (1 + np.exp(-(SCALE * np.asarray(cosine, np.float64) + BIAS)))


class Vectors:
    """Every description kept, in one matrix, read once (25,000 files: 38 MB, 0.3 s) and again when it changed."""

    def __init__(self, connection):
        ensure(connection)
        rows = connection.execute("SELECT file_id, vector FROM looks ORDER BY file_id").fetchall()
        self.ids = np.array([r[0] for r in rows], np.int64)
        self.matrix = (np.frombuffer(b"".join(r[1] for r in rows), np.float16).reshape(len(rows), -1)
                       if rows else np.zeros((0, 768), np.float16))

    @staticmethod
    def version(connection):
        ensure(connection)
        return tuple(connection.execute("SELECT COUNT(*), MAX(at) FROM looks").fetchone())

    def closest(self, vector, least=LIKELY, most=MOST):
        """{file id: cosine} of those at least `least` alike, the closest `most`."""
        if not len(self.ids):
            return {}
        scores = self.matrix @ vector.astype(np.float16)
        keep = np.flatnonzero(scores >= least)
        if len(keep) > most:
            keep = keep[np.argpartition(-scores[keep], most - 1)[:most]]
        return {int(self.ids[i]): float(scores[i]) for i in keep}


class Found:
    """What a search by words found, for browse.find: key (to keep answers apart) and score {file id: cosine}."""

    def __init__(self, text, score, version):
        self.text, self.score = text, score
        self.key = (text, version)


def clean(text):
    return " ".join(str(text or "").split())[:200]


class Search:
    """The text half (models.Words), loaded when first asked and let go after IDLE_S unused; the words described
    are kept (the last 256), so paging and filtering cost only the matrix product (25,000 files: 5 ms)."""

    IDLE_S = 600

    def __init__(self, load_model, connect):
        self._load, self._connect = load_model, connect
        self._lock = threading.Lock()
        self._model, self._used = None, 0.0
        self._vectors, self._version, self._checked = None, None, 0.0
        self._texts = {}

    def _text_vector(self, text):
        with self._lock:
            if text in self._texts:
                return self._texts[text]
            if self._model is None:
                self._model = self._load()
                threading.Thread(target=self._let_go, daemon=True).start()
            self._used = time.time()
            vector = self._model.describe([text])[0]
            self._texts[text] = vector
            while len(self._texts) > 256:
                self._texts.pop(next(iter(self._texts)))
            return vector

    def warm(self):
        """Loads the model and the descriptions aside (a thread), if not loaded: the next search is quick."""
        def load():
            try:
                self._text_vector("a photo")
                self._matrix()
            except Exception:  # the model not there: the search says so when asked
                pass
        with self._lock:
            loaded = self._model is not None
        if not loaded:
            threading.Thread(target=load, daemon=True).start()

    def _matrix(self):
        with self._lock:
            if time.monotonic() - self._checked < 30 and self._vectors is not None:
                return self._vectors, self._version
        c = self._connect()
        try:
            version = Vectors.version(c)
            with self._lock:
                fresh = self._vectors is not None and version == self._version
            vectors = self._vectors if fresh else Vectors(c)
        finally:
            c.close()
        with self._lock:
            self._vectors, self._version, self._checked = vectors, version, time.monotonic()
        return vectors, version

    def find(self, text, least=LIKELY):
        text = clean(text)
        if not text:
            return None
        vectors, version = self._matrix()
        return Found(text, vectors.closest(self._text_vector(text), least), (version, least))

    def described(self):
        vectors, _ = self._matrix()
        return len(vectors.ids)

    def release(self):
        """Lets the model go if unused for IDLE_S; True once it is gone."""
        with self._lock:
            if self._model is not None and time.time() - self._used >= self.IDLE_S:
                self._model, self._texts = None, {}
            return self._model is None

    def _let_go(self):
        while not self.release():
            time.sleep(60)
