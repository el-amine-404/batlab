"""Bit rot: each night, files not touched since they were hashed are read
again from the disk (scrub_bytes a night, the longest unchecked first) and
their BLAKE3 compared with the stored one.

A file only counts as rotten on two pieces of evidence: two reads straight
from the disk that agree with each other and not with the stored hash, while
its stamp shows it was never written. Two reads that disagree with each other
mean the disk returns unstable data, which is reported on its own."""

import datetime
import os

from . import db, hashing


def candidates(connection, budget_bytes, min_age_days, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    cutoff = (now - datetime.timedelta(days=min_age_days)).isoformat(timespec="seconds")
    rows = connection.execute(
        "SELECT * FROM files WHERE present = 1 AND blake3 IS NOT NULL AND COALESCE(verified_at, hashed_at) <= ? "
        "ORDER BY COALESCE(verified_at, hashed_at), id", (cutoff,)).fetchall()
    chosen, total = [], 0
    for row in rows:
        if row["hash_stamp"] != db.row_stamp(row):
            continue
        if chosen and total + row["size"] > budget_bytes:
            break
        chosen.append(row)
        total += row["size"]
    return chosen


def scrub(connection, root, budget_bytes, min_age_days=7, gate=None, progress=None, should_stop=None,
          read=hashing.blake3_of, stamp_of=hashing.current_stamp):
    rows = candidates(connection, budget_bytes, min_age_days)
    counts = {"checked": 0, "rotten": 0, "unstable": 0, "changed": 0, "missing": 0}
    findings = []
    total_bytes = sum(row["size"] for row in rows)
    done_bytes = 0
    for index, row in enumerate(rows):
        if should_stop and should_stop():
            break
        if gate:
            gate.wait(should_stop)
        path = os.path.join(root, row["path"])
        try:
            if stamp_of(path) != row["hash_stamp"]:
                counts["changed"] += 1
                continue
            first = read(path, drop_cache=True)
            second = None if first == row["blake3"] else read(path, drop_cache=True)
            still = stamp_of(path) == row["hash_stamp"]
        except FileNotFoundError:
            counts["missing"] += 1
            continue
        except OSError as error:
            findings.append(("unreadable", row, str(error)))
            with db.transaction(connection):
                db.event(connection, "unreadable", row["id"], row["path"], detail=str(error)[:500])
            continue
        at = db.now()
        with db.transaction(connection):
            if first == row["blake3"]:
                connection.execute("UPDATE files SET verified_at = ? WHERE id = ?", (at, row["id"]))
                counts["checked"] += 1
            elif not still:
                counts["changed"] += 1
            elif first == second:
                db.event(connection, "rot", row["id"], row["path"], detail=f"stored {row['blake3']}, read {first}",
                         at=at)
                counts["rotten"] += 1
                findings.append(("rot", row, first))
            else:
                db.event(connection, "unstable", row["id"], row["path"],
                         detail=f"stored {row['blake3']}, reads {first} and {second}", at=at)
                counts["unstable"] += 1
                findings.append(("unstable", row, f"{first} / {second}"))
        done_bytes += row["size"]
        if progress:
            progress(index + 1, len(rows), done_bytes, total_bytes)
    return counts, findings
