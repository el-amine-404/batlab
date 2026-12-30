"""The trash: photos and videos taken out of sight (blurry, black, not wanted), never deleted here.

  - Put in the trash: the file is no longer shown anywhere (Photos, Overview, the map, the timeline,
    Duplicates); it stays on disk, untouched, and is listed on the Trash page. One change in the History:
    Undo puts it back, as does Restore on the Trash page.
  - Emptying the trash marks what is in it to be deleted: nothing is deleted then either. Step 7 (the photo
    tools, once the plan is agreed) deletes those files and their sidecars from the library; until it does,
    each can still be restored. photoindex reads the library only: it can't delete a file.

trash_set: file_id, when and by whom; emptied_at, when the trash was emptied (to delete in step 7); deleted_at,
when step 7 said it was deleted.
"""

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS trash_set (
    file_id     INTEGER PRIMARY KEY,
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    emptied_at  TEXT,
    deleted_at  TEXT
);
"""
TABLES = {"trash_set": "file_id, at, by_whom, emptied_at, deleted_at"}
SAME = {"trash_set": 4}  # the history compares these rows on file, time, who and whether emptied
# The files the pages show: none in the trash (dashboard.ROWS and the other lists use this).
HIDDEN = "SELECT file_id FROM trash_set"


def ensure(connection):
    connection.execute(SCHEMA)  # one statement: also inside a change's transaction (the History snaps it)


def put(connection, file_ids, by):
    """Into the trash: out of sight at once, on disk as they are. One change in the History."""
    from . import dashboard, fixes, people
    ensure(connection)
    with db.transaction(connection):
        file_ids, known = fixes._ids(connection, file_ids)
        before = people._snap(connection, [], [], file_ids, [])
        now = db.now()
        connection.executemany("INSERT OR IGNORE INTO trash_set (file_id, at, by_whom) VALUES (?, ?, ?)", [(f, now, by) for f in file_ids])
        what = fixes._what(known, file_ids, "Put {} in the trash", "Put {} photos ({} and others) in the trash")
        key = people._record(connection, what, by, [], [], before, key="", files=file_ids, places=[])
    dashboard.forget(file_ids)
    return key


def restore(connection, file_ids, by):
    """Out of the trash, shown again where they were (even after emptying, until step 7 deleted them)."""
    from . import dashboard, fixes, people
    ensure(connection)
    with db.transaction(connection):
        ids = sorted({int(f) for f in file_ids})[:fixes.MOST]
        known = {r[0]: r[1] for r in people._rows(connection, "SELECT f.id, f.path FROM trash_set t JOIN files f ON f.id = t.file_id "
                                                          "WHERE t.deleted_at IS NULL AND t.file_id IN ({})", ids)}
        if not known:
            raise people.Refused("None of those is in the trash.")
        ids = sorted(known)
        before = people._snap(connection, [], [], ids, [])
        connection.executemany("DELETE FROM trash_set WHERE file_id = ?", [(f,) for f in ids])
        what = fixes._what(known, ids, "Took {} out of the trash", "Took {} photos ({} and others) out of the trash")
        key = people._record(connection, what, by, [], [], before, key="", files=ids, places=[])
    dashboard.forget(ids)
    return key


def empty(connection, by):
    """Every file in the trash marked to be deleted in step 7 (nothing deleted here). One change in the History."""
    from . import people
    ensure(connection)
    with db.transaction(connection):
        ids = [r[0] for r in connection.execute("SELECT file_id FROM trash_set WHERE emptied_at IS NULL AND deleted_at IS NULL")]
        if not ids:
            raise people.Refused("The trash is empty.")
        before = people._snap(connection, [], [], ids, [])
        connection.execute("UPDATE trash_set SET emptied_at = ? WHERE emptied_at IS NULL AND deleted_at IS NULL", (db.now(),))
        what = "Emptied the trash: 1 file to delete in step 7" if len(ids) == 1 else f"Emptied the trash: {len(ids):,} files to delete in step 7"
        key = people._record(connection, what, by, [], [], before, key="", files=ids, places=[])
    return key


def listing(connection):
    """What is in the trash, the last put in first: {files: [{id, path, name, kind, size, at, by, emptied}], count, bytes,
    to_delete}."""
    ensure(connection)
    rows = connection.execute(
        "SELECT f.id, f.path, f.kind, f.size, t.at, t.by_whom, t.emptied_at FROM trash_set t JOIN files f ON f.id = t.file_id "
        "WHERE t.deleted_at IS NULL AND f.present = 1 ORDER BY t.at DESC, f.path").fetchall()
    files = [{"id": r[0], "path": r[1], "name": r[1].rsplit("/", 1)[-1], "kind": r[2], "size": r[3], "at": r[4], "by": r[5],
              "emptied": bool(r[6])} for r in rows]
    return {"files": files, "count": len(files), "bytes": sum(f["size"] for f in files),
            "to_delete": sum(1 for f in files if f["emptied"])}


def pending(connection):
    """The files to delete in step 7 (the trash emptied), with their paths: [{path}]."""
    ensure(connection)
    return [{"path": r[0]} for r in connection.execute(
        "SELECT f.path FROM trash_set t JOIN files f ON f.id = t.file_id AND f.present = 1 "
        "WHERE t.emptied_at IS NOT NULL AND t.deleted_at IS NULL ORDER BY f.path")]


def snap(connection, files, places):
    from . import people
    ensure(connection)
    ids = sorted({int(f) for f in files})
    return {table: sorted(people._rows(connection, f"SELECT {columns} FROM {table} WHERE file_id IN ({{}})", ids))
            for table, columns in TABLES.items()}


def put_back(connection, before, files, places):
    for table, columns in TABLES.items():
        if table not in before:
            continue
        connection.executemany(f"DELETE FROM {table} WHERE file_id = ?", [(int(f),) for f in files])
        marks = ", ".join("?" for _ in columns.split(","))
        connection.executemany(f"INSERT INTO {table} ({columns}) VALUES ({marks})", before[table])
