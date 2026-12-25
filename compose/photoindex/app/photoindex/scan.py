"""The nightly comparison of the library with the index: new files, changed
files, moves and deletions, from a listing and one stat per file (seconds for
the whole library). Contents are read later, only for files that changed."""

import collections
import os

from . import db, kinds


class Refused(RuntimeError):
    """The library does not look like itself (an unmounted disk, a wrong
    path): nothing was recorded, so no file is marked as deleted by mistake."""


def walk(root):
    """{relative path: os.stat_result} of every regular file under root.
    Hidden names (".something") are tools' leftovers and are skipped."""
    found = {}
    errors = []

    def failed(error):
        errors.append(error)

    for folder, dirs, files in os.walk(root, onerror=failed):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in files:
            if name.startswith("."):
                continue
            path = os.path.join(folder, name)
            try:
                info = os.lstat(path)
            except OSError as error:
                errors.append(error)
                continue
            if os.path.stat.S_ISREG(info.st_mode):
                found[os.path.relpath(path, root)] = info
    if errors:
        raise Refused(f"{len(errors)} folders or files could not be read, first: {errors[0]}")
    return found


def _stat_values(info):
    return {"size": info.st_size, "mtime_ns": info.st_mtime_ns, "ctime_ns": info.st_ctime_ns,
            "inode": info.st_ino, "dev": info.st_dev}


def reconcile(connection, root, gone_ratio_limit=0.2, listing=None):
    """Bring the index in line with the files under root. Returns the counts
    of each kind of change. Refused when root is missing or empty, or when
    more than gone_ratio_limit of the known files would vanish at once."""
    if not os.path.isdir(root):
        raise Refused(f"{root} is not a folder")
    files = walk(root) if listing is None else listing
    rows = {row["path"]: row for row in connection.execute("SELECT * FROM files WHERE present = 1")}
    if rows and not files:
        raise Refused(f"{root} is empty but the index knows {len(rows)} files")
    vanished = [path for path in rows if path not in files]
    by_inode = {(rows[path]["dev"], rows[path]["inode"]): rows[path] for path in vanished}
    moves = {}
    for path, info in files.items():
        if path in rows:
            continue
        moved = by_inode.get((info.st_dev, info.st_ino))
        if moved is not None and moved["size"] == info.st_size and moved["path"] not in moves.values():
            moves[path] = moved["path"]
    gone = [path for path in vanished if path not in set(moves.values())]
    if rows and len(gone) > gone_ratio_limit * len(rows):
        raise Refused(f"{len(gone)} of {len(rows)} files would be gone at once")

    at = db.now()
    counts = collections.Counter()
    with db.transaction(connection):
        for path, info in files.items():
            values = _stat_values(info)
            row = rows.get(path)
            if row is not None:
                if all(row[key] == value for key, value in values.items()):
                    continue
                changed = [key for key, value in values.items() if row[key] != value]
                connection.execute("UPDATE files SET size=?, mtime_ns=?, ctime_ns=?, inode=?, dev=? WHERE id=?",
                                   (*values.values(), row["id"]))
                db.event(connection, "changed", row["id"], path, detail=",".join(changed), at=at)
                counts["changed"] += 1
                continue
            if path in moves:
                moved = rows[moves[path]]
                connection.execute("UPDATE files SET path=?, kind=?, ext=?, size=?, mtime_ns=?, ctime_ns=?, inode=?, "
                                   "dev=? WHERE id=?", (path, kinds.kind_of(path), kinds.extension(path),
                                                         *values.values(), moved["id"]))
                db.event(connection, "moved", moved["id"], path, old_path=moved["path"], at=at)
                counts["moved"] += 1
                continue
            cursor = connection.execute(
                "INSERT INTO files (path, kind, ext, size, mtime_ns, ctime_ns, inode, dev, first_seen, last_seen) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (path, kinds.kind_of(path), kinds.extension(path), *values.values(), at, at))
            db.event(connection, "new", cursor.lastrowid, path, at=at)
            counts["new"] += 1
        for path in gone:
            row = rows[path]
            connection.execute("UPDATE files SET present = 0, gone_at = ?, sidecar_of = NULL WHERE id = ?",
                               (at, row["id"]))
            connection.execute("UPDATE files SET sidecar_of = NULL WHERE sidecar_of = ?", (row["id"],))
            db.event(connection, "gone", row["id"], path, at=at)
            counts["gone"] += 1
        connection.execute("UPDATE files SET last_seen = ? WHERE present = 1", (at,))
        link_sidecars(connection)
    counts["files"] = len(files)
    return counts


def link_sidecars(connection):
    """Point every present sidecar at the photo or video it belongs to."""
    media = collections.defaultdict(dict)
    ids = {}
    for row in connection.execute("SELECT id, path FROM files WHERE present = 1 AND kind IN ('photo', 'video')"):
        folder, name = os.path.split(row["path"])
        media[folder][name.lower()] = row["path"]
        ids[row["path"]] = row["id"]
    for row in connection.execute("SELECT id, path, sidecar_of FROM files WHERE present = 1 AND kind = 'sidecar'"):
        owner = kinds.sidecar_owner(row["path"], media)
        owner_id = ids.get(owner)
        if owner_id != row["sidecar_of"]:
            connection.execute("UPDATE files SET sidecar_of = ? WHERE id = ?", (owner_id, row["id"]))
