"""The index: one SQLite file. Rows are never removed: a file that goes away
keeps its row (present = 0) with its hashes, so a later copy of it can be
recognised and the history stays complete.

A file's stamp is size:mtime:ctime:inode. ctime moves on every write and
rename and cannot be set back, so a stamp that is still the same means the
file was not touched, even when a tool kept its modification time."""

import contextlib
import datetime
import os
import sqlite3

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS files (
    id          INTEGER PRIMARY KEY,
    path        TEXT NOT NULL,
    present     INTEGER NOT NULL DEFAULT 1,
    kind        TEXT NOT NULL,
    ext         TEXT NOT NULL,
    size        INTEGER NOT NULL,
    mtime_ns    INTEGER NOT NULL,
    ctime_ns    INTEGER NOT NULL,
    inode       INTEGER NOT NULL,
    dev         INTEGER NOT NULL,
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    gone_at     TEXT,
    sidecar_of  INTEGER REFERENCES files(id),
    meta_stamp  TEXT,
    meta_at     TEXT,
    meta_error  TEXT,
    blake3      TEXT,
    data_md5    TEXT,
    hash_stamp  TEXT,
    hashed_at   TEXT,
    verified_at TEXT,
    hash_error  TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS files_present_path ON files(path) WHERE present = 1;
CREATE INDEX IF NOT EXISTS files_inode ON files(dev, inode);
CREATE INDEX IF NOT EXISTS files_blake3 ON files(blake3);
CREATE INDEX IF NOT EXISTS files_data ON files(data_md5);
CREATE TABLE IF NOT EXISTS meta (
    file_id     INTEGER PRIMARY KEY REFERENCES files(id),
    mime        TEXT,
    width       INTEGER,
    height      INTEGER,
    duration_s  REAL,
    orientation INTEGER,
    rotation    INTEGER,
    date_taken  TEXT,
    date_offset TEXT,
    date_tag    TEXT,
    gps_lat     REAL,
    gps_lon     REAL,
    gps_alt     REAL,
    gps_error_m REAL,
    make        TEXT,
    model       TEXT,
    live_id     TEXT,
    people      TEXT,
    tags        TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id       INTEGER PRIMARY KEY,
    at       TEXT NOT NULL,
    file_id  INTEGER REFERENCES files(id),
    kind     TEXT NOT NULL,
    path     TEXT,
    old_path TEXT,
    detail   TEXT
);
CREATE INDEX IF NOT EXISTS events_at ON events(at);
CREATE INDEX IF NOT EXISTS events_kind ON events(kind);
CREATE TABLE IF NOT EXISTS pictures (
    file_id     INTEGER PRIMARY KEY REFERENCES files(id),
    data_md5    TEXT,
    width       INTEGER,
    height      INTEGER,
    frames      INTEGER,
    faces       INTEGER,
    at          TEXT,
    error       TEXT
);
CREATE TABLE IF NOT EXISTS fingerprints (
    file_id     INTEGER NOT NULL REFERENCES files(id),
    t           REAL NOT NULL DEFAULT -1,
    pdq         BLOB,
    pdq_quality INTEGER,
    pdq8        BLOB,
    sscd        BLOB,
    PRIMARY KEY (file_id, t)
);
CREATE TABLE IF NOT EXISTS faces (
    id          INTEGER PRIMARY KEY,
    file_id     INTEGER NOT NULL REFERENCES files(id),
    t           REAL NOT NULL DEFAULT -1,
    x1 REAL, y1 REAL, x2 REAL, y2 REAL,
    landmarks   TEXT,
    score       REAL,
    size_px     INTEGER,
    vector      BLOB,
    person_id   INTEGER,
    source      TEXT NOT NULL DEFAULT ''  -- '' found; hand: drawn; maybe: from the maybe list; unseen: no face to see
);
CREATE INDEX IF NOT EXISTS faces_file ON faces(file_id);
CREATE TABLE IF NOT EXISTS similar (
    a           INTEGER NOT NULL REFERENCES files(id),
    b           INTEGER NOT NULL REFERENCES files(id),
    kind        TEXT NOT NULL,
    score       REAL,
    detail      TEXT,
    at          TEXT,
    PRIMARY KEY (a, b)
);
CREATE INDEX IF NOT EXISTS similar_kind ON similar(kind);
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY,
    started     TEXT NOT NULL,
    finished    TEXT,
    status      TEXT NOT NULL,
    phase       TEXT,
    done        INTEGER DEFAULT 0,
    total       INTEGER DEFAULT 0,
    bytes_done  INTEGER DEFAULT 0,
    bytes_total INTEGER DEFAULT 0,
    paused      TEXT,
    detail      TEXT
);
-- Looked up inside other queries, once per row: without an index, each look reads the whole table.
CREATE INDEX IF NOT EXISTS files_sidecar ON files(sidecar_of) WHERE sidecar_of IS NOT NULL;
CREATE INDEX IF NOT EXISTS meta_taken ON meta(date_taken);
"""


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def stamp(size, mtime_ns, ctime_ns, inode):
    return f"{size}:{mtime_ns}:{ctime_ns}:{inode}"


def row_stamp(row):
    return stamp(row["size"], row["mtime_ns"], row["ctime_ns"], row["inode"])


def connect(path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    connection = sqlite3.connect(path, timeout=60, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(SCHEMA)
    if "source" not in {r[1] for r in connection.execute("PRAGMA table_info(faces)")}:
        try:
            connection.execute("ALTER TABLE faces ADD COLUMN source TEXT NOT NULL DEFAULT ''")
        except sqlite3.OperationalError as error:  # added meanwhile by another connection (the web, a run)
            if "duplicate column" not in str(error):
                raise
    found = connection.execute("SELECT value FROM settings WHERE key = 'schema_version'").fetchone()
    if found is None:
        connection.execute("INSERT INTO settings VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
    elif int(found["value"]) > SCHEMA_VERSION:
        raise RuntimeError(f"the index is schema {found['value']}, newer than this program ({SCHEMA_VERSION})")
    elif int(found["value"]) < SCHEMA_VERSION:
        connection.execute("UPDATE settings SET value = ? WHERE key = 'schema_version'", (str(SCHEMA_VERSION),))
    return connection


def same_input(connection, key, signature):
    """Whether a step already ran on exactly this input (its signature saved by remember_input)."""
    row = connection.execute("SELECT value FROM settings WHERE key = ?", (f"input:{key}",)).fetchone()
    return row is not None and row[0] == signature


def remember_input(connection, key, signature):
    connection.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (f"input:{key}", signature))


def analyze(connection):
    """What SQLite knows of the tables' sizes, made again (ANALYZE on a sample, a few ms): without it, it guesses,
    and once took an index on present = 1 for a narrow one and read every file for every file. After each nightly
    run and when the web starts."""
    connection.execute("PRAGMA analysis_limit=1000")
    connection.execute("ANALYZE")


@contextlib.contextmanager
def transaction(connection):
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")


def event(connection, kind, file_id=None, path=None, old_path=None, detail=None, at=None):
    connection.execute("INSERT INTO events (at, file_id, kind, path, old_path, detail) VALUES (?, ?, ?, ?, ?, ?)",
                       (at or now(), file_id, kind, path, old_path, detail))


def backup(connection, folder, keep=3):
    """A consistent copy of the index for restic, which may read the live file mid-write."""
    os.makedirs(folder, exist_ok=True)
    day = datetime.date.today().isoformat()
    target = os.path.join(folder, f"index-{day}.db")
    if os.path.exists(target):
        os.unlink(target)
    connection.execute("VACUUM INTO ?", (target,))
    copies = sorted(name for name in os.listdir(folder) if name.startswith("index-") and name.endswith(".db"))
    for name in copies[:-keep]:
        os.unlink(os.path.join(folder, name))
    return target
