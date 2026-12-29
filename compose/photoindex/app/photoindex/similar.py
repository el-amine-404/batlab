"""Duplicates and look-alikes, rebuilt each run from the hashes and the
fingerprints (seconds for the whole library). Only candidates: nothing is
ever deleted from here.

Kinds, strongest first:
- exact: the same bytes (BLAKE3).
- same-picture: the same picture data, other tags (data_md5).
- copy: looks the same (SSCD) AND taken at the same second, or one of them has
  no date (WhatsApp and many apps drop it). Two pieces of evidence: the
  benchmark showed no picture method alone tells a copy from a burst shot.
- similar-shot: looks the same, taken within a minute of each other (bursts).
- look-alike: looks the same, taken at different times (a print photographed
  twice, the same view on another day).
- video-copy / video-overlap: most, or part, of one video's keyframes are in
  the other (a re-encoded copy, a cut, a video joined from others)."""

import collections
import datetime
import json

import numpy as np

from . import db

LOOKS_SAME = 0.592  # SSCD cosine: no false match among 19,900 pairs of different photos (2026-12-26)
PER_PHOTO = 20
VIDEO_COPY, VIDEO_OVERLAP = 0.6, 0.2
BLOCK = 2048


def _when(text):
    if not text:
        return None
    try:
        return datetime.datetime.strptime(str(text)[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def _vectors(rows):
    return np.stack([np.frombuffer(row["sscd"], np.float16).astype(np.float32) for row in rows]) if rows else None


def photo_pairs(connection):
    rows = connection.execute("""
        SELECT f.id, fp.sscd,
               COALESCE((SELECT m2.date_taken FROM files s JOIN meta m2 ON m2.file_id = s.id
                         WHERE s.sidecar_of = f.id AND s.present = 1 AND s.ext = 'xmp' AND m2.date_taken IS NOT NULL
                         LIMIT 1), m.date_taken) AS taken
        FROM files f JOIN fingerprints fp ON fp.file_id = f.id AND fp.t = -1
        LEFT JOIN meta m ON m.file_id = f.id
        WHERE f.present = 1 AND f.kind = 'photo'""").fetchall()
    vectors = _vectors(rows)
    pairs = []
    if vectors is None:
        return pairs
    when = [_when(row["taken"]) for row in rows]
    for start in range(0, len(rows), BLOCK):
        scores = vectors[start:start + BLOCK] @ vectors.T
        for offset, line in enumerate(scores):
            i = start + offset
            line[: i + 1] = -1
            hits = np.nonzero(line >= LOOKS_SAME)[0]
            for j in hits[np.argsort(-line[hits])][:PER_PHOTO]:
                a, b = when[i], when[j]
                if a is None or b is None or a == b:
                    kind = "copy"
                elif abs((a - b).total_seconds()) <= 60:
                    kind = "similar-shot"
                else:
                    kind = "look-alike"
                pairs.append((rows[i]["id"], rows[int(j)]["id"], kind, float(line[j]),
                              json.dumps({"taken": [str(a) if a else None, str(b) if b else None]})))
    return pairs


def video_pairs(connection):
    rows = connection.execute("SELECT fp.file_id, fp.sscd FROM fingerprints fp JOIN files f ON f.id = fp.file_id "
                              "WHERE f.present = 1 AND f.kind = 'video' ORDER BY fp.file_id, fp.t").fetchall()
    if not rows:
        return []
    vectors = _vectors(rows)
    owner = np.array([row["file_id"] for row in rows])
    frames = collections.Counter(owner.tolist())
    matched = collections.defaultdict(set)
    for start in range(0, len(rows), BLOCK):
        scores = vectors[start:start + BLOCK] @ vectors.T
        for offset, line in enumerate(scores):
            i = start + offset
            for j in np.nonzero(line >= LOOKS_SAME)[0]:
                if owner[j] != owner[i]:
                    matched[(owner[i], owner[j])].add(i)
    pairs = []
    for (a, b), hits in matched.items():
        if a >= b:
            continue
        share = max(len(hits) / frames[a], len(matched.get((b, a), ())) / frames[b])
        if share >= VIDEO_OVERLAP:
            kind = "video-copy" if share >= VIDEO_COPY else "video-overlap"
            pairs.append((int(a), int(b), kind, round(share, 3),
                          json.dumps({"frames": [frames[a], frames[b]]})))
    return pairs


def hash_pairs(connection):
    pairs = []
    for column, kind in (("blake3", "exact"), ("data_md5", "same-picture")):
        groups = connection.execute(
            f"SELECT group_concat(id) AS ids FROM files WHERE present = 1 AND kind IN ('photo', 'video') "
            f"AND {column} IS NOT NULL GROUP BY {column} HAVING COUNT(*) > 1").fetchall()
        for group in groups:
            ids = sorted(int(x) for x in group["ids"].split(","))
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    pairs.append((a, b, kind, 1.0, None))
    return pairs


def signature(connection):
    """What the lists are made from: the files there (and their times), their fingerprints and their tags."""
    files = connection.execute("SELECT COUNT(*), COALESCE(MAX(id), 0), COALESCE(SUM(mtime_ns % 1000003), 0) "
                               "FROM files WHERE present = 1").fetchone()
    prints = connection.execute("SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM fingerprints").fetchone()
    tags = connection.execute("SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM meta").fetchone()
    return ":".join(str(x) for x in (*files, *prints, *tags))


def rebuild(connection, force=False):
    """Every pair of copies again (about 10 minutes for the whole library), unless nothing it reads changed
    since the last time: then {"unchanged": 1}."""
    sign = signature(connection)
    if not force and db.same_input(connection, "similar", sign):
        return collections.Counter({"unchanged": 1})
    found = {}
    for a, b, kind, score, detail in hash_pairs(connection) + photo_pairs(connection) + video_pairs(connection):
        key = (min(a, b), max(a, b))
        if key not in found:  # the first, strongest kind wins
            found[key] = (kind, score, detail)
    at = db.now()
    with db.transaction(connection):
        connection.execute("DELETE FROM similar WHERE kind != 'filtered-copy'")  # filtered.py's own
        connection.executemany("INSERT OR REPLACE INTO similar (a, b, kind, score, detail, at) VALUES (?, ?, ?, ?, ?, ?)",
                               [(a, b, kind, score, detail, at) for (a, b), (kind, score, detail) in found.items()])
        db.remember_input(connection, "similar", sign)
    return collections.Counter(kind for kind, _, _ in found.values())
