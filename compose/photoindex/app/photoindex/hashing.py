"""Two hashes per file.

- blake3 of the whole file: exact copies, and bit rot (the scrub).
- data_md5, exiftool's ImageDataHash (MD5) of the picture or video data only,
  the same hash photo-tools checks after every write: it stays the same when
  tags change, so it follows a photo through edits, renames and moves.

A file is hashed only if its stamp is the same before and after reading;
otherwise it was being written and is left for the next run."""

import os

import blake3

from . import db

CHUNK = 8 << 20


def blake3_of(path, drop_cache=False):
    """BLAKE3 of the file. drop_cache asks the kernel to forget the file's
    pages first, so the bytes come from the disk, not from memory."""
    hasher = blake3.blake3()
    with open(path, "rb") as file:
        if drop_cache:
            os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        while chunk := file.read(CHUNK):
            hasher.update(chunk)
        if drop_cache:
            os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    return hasher.hexdigest()


def data_md5_of(exiftool, path):
    result = exiftool.run(["-api", "ImageHashType=MD5", "-ImageDataHash", path])
    if not result:
        return None, "exiftool returned nothing"
    item = result[0]
    if "Error" in item:
        return None, str(item["Error"])
    return item.get("ImageDataHash"), None


def current_stamp(path):
    info = os.stat(path)
    return db.stamp(info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino)


def pending(connection):
    """Files to hash, photos and small files first so the counts move early;
    the big videos come last."""
    rows = connection.execute(
        "SELECT * FROM files WHERE present = 1 ORDER BY CASE kind WHEN 'video' THEN 1 ELSE 0 END, size").fetchall()
    return [row for row in rows if row["hash_stamp"] != db.row_stamp(row)]


def hash_files(connection, exiftool, root, gate=None, progress=None, should_stop=None):
    rows = pending(connection)
    total_bytes = sum(row["size"] for row in rows)
    done = done_bytes = 0
    counts = {"hashed": 0, "skipped": 0, "failed": 0, "data_changed": 0, "copies_of_gone": 0}
    for row in rows:
        if should_stop and should_stop():
            break
        if gate:
            gate.wait(should_stop)
        if progress and done:
            progress(done, len(rows), done_bytes, total_bytes)
        done += 1
        done_bytes += row["size"]
        path = os.path.join(root, row["path"])
        try:
            before = current_stamp(path)
            if before != db.row_stamp(row):
                counts["skipped"] += 1
                continue
            data, data_error = (data_md5_of(exiftool, path) if row["kind"] in ("photo", "video") else (None, None))
            whole = blake3_of(path)
            after = current_stamp(path)
        except OSError as error:
            connection.execute("UPDATE files SET hash_error = ? WHERE id = ?", (str(error)[:500], row["id"]))
            counts["failed"] += 1
            continue
        if after != before:
            counts["skipped"] += 1
            continue
        at = db.now()
        with db.transaction(connection):
            if row["data_md5"] and data and data != row["data_md5"]:
                db.event(connection, "data-changed", row["id"], row["path"],
                         detail=f"{row['data_md5']} -> {data}", at=at)
                counts["data_changed"] += 1
            if not row["blake3"]:
                twin = connection.execute(
                    "SELECT id, path FROM files WHERE present = 0 AND blake3 = ? ORDER BY gone_at DESC LIMIT 1",
                    (whole,)).fetchone()
                if twin:
                    db.event(connection, "moved", row["id"], row["path"], old_path=twin["path"],
                             detail="same content as a file that went away", at=at)
                    counts["copies_of_gone"] += 1
            connection.execute(
                "UPDATE files SET blake3 = ?, data_md5 = ?, hash_stamp = ?, hashed_at = ?, verified_at = ?, "
                "hash_error = ? WHERE id = ?", (whole, data, before, at, at, data_error, row["id"]))
        counts["hashed"] += 1
    if progress:
        progress(done, len(rows), done_bytes, total_bytes)
    return counts
