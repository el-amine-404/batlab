"""The one SQLite database (state_dir/camclips.db, mode 600): the accounts
(batlab_common/accounts.py), the videos made, and the DVR's clock history.
One connection behind a lock; every query is tiny."""

import os
import sqlite3
import threading
from pathlib import Path

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS clips (
        id TEXT PRIMARY KEY,
        camera TEXT NOT NULL,
        file_name TEXT NOT NULL,
        start_at REAL NOT NULL,
        end_at REAL NOT NULL,
        duration REAL NOT NULL,
        size INTEGER NOT NULL,
        width INTEGER NOT NULL,
        height INTEGER NOT NULL,
        skipped REAL NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        created_by TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS clips_created ON clips (created_at)",
    # The DVR's offset from UTC, from a moment on (UTC seconds): its searches
    # and addresses are in its own wall clock, which camclips moves with
    # Morocco's (dvr.py, ClockKeeper). The first row starts at 0: what the DVR
    # said when camclips first asked, taken as true for everything before.
    """CREATE TABLE IF NOT EXISTS dvr_offsets (
        since REAL PRIMARY KEY,
        offset_seconds INTEGER NOT NULL
    )""",
)


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        self.path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        for pragma in ("journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=5000", "foreign_keys=ON"):
            self._conn.execute(f"PRAGMA {pragma}")
        with self._lock:
            for statement in SCHEMA:
                self._conn.execute(statement)

    def all(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    def run(self, sql: str, params: tuple = ()) -> int:
        with self._lock:
            return self._conn.execute(sql, params).rowcount

    def close(self) -> None:
        with self._lock:
            self._conn.close()
