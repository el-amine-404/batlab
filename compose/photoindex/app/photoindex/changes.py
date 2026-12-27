"""Files someone just edited (the photo tools in Dolphin say which), read again within a minute instead of at
the next night's run, and what an edit makes stale.

- The tools send the paths after each write: one request per action, however many files. Asked again before
  it was read (a second edit), a path stays queued once; it is read as it is then, so the last edit wins.
- The queue waits for QUIET seconds without a new request (an edit of a whole folder comes in parts), but
  never longer than PATIENCE. It is read under the run's lock, so never while a night's run works; a run
  reads every changed file itself, so it empties the queue of what it saw.
- Reading again is what a run does for a changed file: its row (size, times, inode), its tags, its data hash,
  for the file and its sidecars. Paths the index doesn't know (new, moved) wait for the night's scan, which
  sees the whole library and can tell a move from a new file.
- When a photo is turned (its orientation or rotation changed), the faces found in it are turned with it, so
  their names and groups stay; its thumbnails and face pictures are made again, and its fingerprint is made
  again at the next run (copies are found by how a photo looks). A date or a place doesn't change the picture,
  so nothing else is redone for it.
"""

import fcntl
import json
import logging
import os
import threading
import time

from . import db, exif, hashing, metadata, thermal

log = logging.getLogger("photoindex")

QUIET = 10
PATIENCE = 120
MAX_PATHS = 5000

SCHEMA = """
CREATE TABLE IF NOT EXISTS change_queue (
    path     TEXT PRIMARY KEY,
    asked_at REAL NOT NULL,
    by_whom  TEXT
);
CREATE TABLE IF NOT EXISTS stale_pictures (file_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS refingerprint (file_id INTEGER PRIMARY KEY, at TEXT);
"""


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)


class Refused(ValueError):
    pass


# ---- turning ---------------------------------------------------------------------------------------------

# Where a point (0-1 of the stored picture) is shown, for each EXIF orientation (as Pillow's exif_transpose).
SHOWN = {
    1: lambda x, y: (x, y), 2: lambda x, y: (1 - x, y), 3: lambda x, y: (1 - x, 1 - y), 4: lambda x, y: (x, 1 - y),
    5: lambda x, y: (y, x), 6: lambda x, y: (1 - y, x), 7: lambda x, y: (1 - y, 1 - x), 8: lambda x, y: (y, 1 - x),
}
STORED = {1: SHOWN[1], 2: SHOWN[2], 3: SHOWN[3], 4: SHOWN[4], 5: SHOWN[5], 6: SHOWN[8], 7: SHOWN[7], 8: SHOWN[6]}
ROTATION = {0: 1, 90: 6, 180: 3, 270: 8}


def turn_of(kind, orientation, rotation):
    """The orientation a file is shown with: a photo's EXIF orientation (the photo tools keep a HEIC's in step with
    its container), a video's track rotation."""
    if kind == "video":
        return ROTATION.get(int(rotation or 0) % 360, 1)
    return orientation if orientation in SHOWN else 1


def moved_point(old, new, x, y):
    """A point as shown with orientation old, where it is shown with orientation new."""
    return SHOWN[new](*STORED[old](x, y))


def reorient(connection, file_id, old, new):
    """Turns the faces of a file from orientation old to new, and marks its pictures and fingerprint to be made
    again. Inside the caller's transaction."""
    for face in connection.execute("SELECT id, x1, y1, x2, y2, landmarks FROM faces WHERE file_id = ?",
                                   (file_id,)).fetchall():
        a = moved_point(old, new, face["x1"], face["y1"])
        b = moved_point(old, new, face["x2"], face["y2"])
        points = json.loads(face["landmarks"] or "[]")
        points = [list(moved_point(old, new, x, y)) for x, y in points]
        connection.execute("UPDATE faces SET x1 = ?, y1 = ?, x2 = ?, y2 = ?, landmarks = ? WHERE id = ?",
                           (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]), json.dumps(points),
                            face["id"]))
    connection.execute("UPDATE pictures SET width = height, height = width WHERE file_id = ? AND ? != ?",
                       (file_id, (old >= 5), (new >= 5)))
    connection.execute("INSERT OR REPLACE INTO refingerprint (file_id, at) VALUES (?, ?)", (file_id, db.now()))
    stale(connection, file_id)


def stale(connection, file_id):
    connection.execute("INSERT OR IGNORE INTO stale_pictures (file_id) VALUES (?)", (file_id,))


def clear_stale(connection, thumb_cache, face_cache):
    """Deletes the kept thumbnails and face pictures of the files marked stale; they are made again when next
    needed (the page, or the run's steps). Returns how many files."""
    ensure(connection)
    ids = [r[0] for r in connection.execute("SELECT file_id FROM stale_pictures")]
    for file_id in ids:
        paths = [os.path.join(thumb_cache, f"{file_id}.jpg"), os.path.join(thumb_cache, "big", f"{file_id}.jpg")]
        paths += [os.path.join(face_cache, f"{r[0]}.jpg")
                  for r in connection.execute("SELECT id FROM faces WHERE file_id = ?", (file_id,))]
        for path in paths:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
    if ids:
        with db.transaction(connection):
            connection.executemany("DELETE FROM stale_pictures WHERE file_id = ?", [(i,) for i in ids])
    return len(ids)


# ---- the queue -------------------------------------------------------------------------------------------

def clean_path(text):
    """A path relative to the library, or None: no absolute path, no '..', no empty part."""
    if not isinstance(text, str) or not text or len(text) > 1000 or "\x00" in text:
        return None
    path = os.path.normpath(text.strip().lstrip("/"))
    if path in (".", "") or path.startswith("..") or os.path.isabs(path):
        return None
    return path


def ask(connection, paths, by):
    """Queues paths (relative to the library) to be read again. Returns what was queued and what was not."""
    ensure(connection)
    if not isinstance(paths, list) or not paths:
        raise Refused("Give the edited files as a list of paths in the library.")
    if len(paths) > MAX_PATHS:
        raise Refused(f"At most {MAX_PATHS} paths at once: send the rest in another request.")
    good, bad = [], []
    for text in paths:
        path = clean_path(text)
        (good if path else bad).append(path or str(text)[:200])
    now = time.time()
    with db.transaction(connection):
        connection.executemany("INSERT INTO change_queue (path, asked_at, by_whom) VALUES (?, ?, ?) "
                               "ON CONFLICT(path) DO UPDATE SET asked_at = excluded.asked_at, by_whom = excluded.by_whom",
                               [(p, now, by) for p in dict.fromkeys(good)])
    return {"queued": len(set(good)), "refused": bad[:20]}


def waiting(connection):
    ensure(connection)
    row = connection.execute("SELECT COUNT(*), MIN(asked_at), MAX(asked_at) FROM change_queue").fetchone()
    last = connection.execute("SELECT value FROM settings WHERE key = 'changes_read'").fetchone()
    return {"waiting": row[0], "oldest": row[1], "newest": row[2], "last": json.loads(last[0]) if last else None}


def due(connection, now=None):
    """Whether the queue is ready: QUIET seconds without a new path, or one waiting longer than PATIENCE."""
    state = waiting(connection)
    if not state["waiting"]:
        return False
    now = time.time() if now is None else now
    return now - state["newest"] >= QUIET or now - state["oldest"] >= PATIENCE


def read_again(connection, library, thumb_cache, face_cache, gate=None, tool=None):
    """Reads the queued files again (their rows, tags, data hashes) and clears the pictures their edits made
    stale. Returns the counts. The caller holds the run's lock."""
    ensure(connection)
    started = time.time()
    queued = [r[0] for r in connection.execute("SELECT path FROM change_queue WHERE asked_at <= ?", (started,))]
    counts = {"asked": len(queued), "changed": 0, "same": 0, "unknown": 0}
    if not queued:
        return counts
    rows = {}
    for start in range(0, len(queued), 500):
        part = queued[start:start + 500]
        marks = ",".join("?" * len(part))
        for r in connection.execute(f"SELECT * FROM files WHERE present = 1 AND path IN ({marks})", part):
            rows[r["path"]] = r
        for r in connection.execute(
                f"SELECT * FROM files WHERE present = 1 AND kind = 'sidecar' AND sidecar_of IN "
                f"(SELECT id FROM files WHERE path IN ({marks}))", part):
            rows[r["path"]] = r
    at = db.now()
    with db.transaction(connection):
        for path in sorted(rows):
            row = rows[path]
            try:
                info = os.stat(os.path.join(library, path))
            except OSError:
                counts["unknown"] += 1  # gone or moved: the night's scan tells which
                continue
            values = (info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino, info.st_dev)
            if (row["size"], row["mtime_ns"], row["ctime_ns"], row["inode"], row["dev"]) == values:
                counts["same"] += 1
                continue
            connection.execute("UPDATE files SET size=?, mtime_ns=?, ctime_ns=?, inode=?, dev=? WHERE id=?",
                               (*values, row["id"]))
            db.event(connection, "changed", row["id"], path, detail="edited", at=at)
            counts["changed"] += 1
    counts["unknown"] += sum(1 for p in queued if p not in rows)
    if counts["changed"]:
        own = tool is None
        tool = tool or exif.ExifTool()
        try:
            if own:
                tool.__enter__()
            counts["tags"] = metadata.read(connection, tool, library, gate=gate)
            counts["hash"] = hashing.hash_files(connection, tool, library, gate)
        finally:
            if own:
                tool.__exit__(None, None, None)
    counts["pictures"] = clear_stale(connection, thumb_cache, face_cache)
    with db.transaction(connection):
        connection.execute("DELETE FROM change_queue WHERE asked_at <= ?", (started,))
        connection.execute("INSERT OR REPLACE INTO settings VALUES ('changes_read', ?)",
                           (json.dumps({"at": at, "seconds": round(time.time() - started, 1), **counts}),))
    return counts


def seen_by_run(connection, started_at):
    """A run read every changed file it found: the paths asked before it started are done."""
    ensure(connection)
    with db.transaction(connection):
        connection.execute("DELETE FROM change_queue WHERE asked_at <= ?", (started_at,))


def loop(settings, stop, on_done=None, every=3.0):
    """The server's thread: reads the queue when due, under the run's lock (never beside a run)."""
    connection = db.connect(settings.database)
    ensure(connection)
    gate = thermal.Gate(settings.temperature_file or None, settings.pause_at, settings.resume_at)
    try:
        while not stop.wait(every):
            try:
                if not due(connection):
                    continue
                os.makedirs(os.path.dirname(settings.lock), exist_ok=True)
                with open(settings.lock, "w") as lock:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue  # a run works: it reads the changed files itself
                    counts = read_again(connection, settings.library, settings.thumb_cache, settings.face_cache, gate)
                log.info("edited files read again: %s", counts)
                if on_done:
                    on_done()
            except Exception:
                log.exception("reading edited files failed")
                stop.wait(60)
    finally:
        connection.close()


def start(settings, stop, on_done=None):
    thread = threading.Thread(target=loop, args=(settings, stop, on_done), name="changes", daemon=True)
    thread.start()
    return thread
