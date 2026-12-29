"""Fingerprints and faces of every photo and video, done again only when its
picture data changes (data_md5): tag edits, renames and moves keep them.

A photo gives one picture (t = -1); a video gives its keyframes (t = their
second). Each picture gets PDQ (256 bits, and its 8 turned and mirrored
forms) and SSCD (512 numbers); a photo and 8 frames of each video get faces (box, landmarks, ArcFace
vector). Vectors are stored as float16."""

import concurrent.futures
import json
import os

import numpy as np
import pdqhash

from . import changes, db, media


def pending(connection):
    """Files whose picture changed (or was never looked at), and files turned since (changes.py: only their
    fingerprint is made again, their faces were turned with them)."""
    changes.ensure(connection)
    return connection.execute(
        "SELECT f.*, (p.file_id IS NOT NULL AND p.data_md5 IS f.data_md5) AS turned_only FROM files f "
        "LEFT JOIN pictures p ON p.file_id = f.id "
        "WHERE f.present = 1 AND f.kind IN ('photo', 'video') AND f.data_md5 IS NOT NULL "
        "AND (p.file_id IS NULL OR p.data_md5 IS NOT f.data_md5 OR f.id IN (SELECT file_id FROM refingerprint)) "
        "ORDER BY CASE f.kind WHEN 'video' THEN 1 ELSE 0 END, f.size").fetchall()


VIDEO_FACE_FRAMES = 8


def face_frames(count):
    """Which pictures get faces looked for: all of a photo's (one), and at
    most 8 of a video's, spread over it (faces cost 5x a fingerprint)."""
    if count <= VIDEO_FACE_FRAMES:
        return set(range(count))
    return {round(i * (count - 1) / (VIDEO_FACE_FRAMES - 1)) for i in range(VIDEO_FACE_FRAMES)}


def pdq_of(image):
    pixels = np.asarray(image)
    hashes, quality = pdqhash.compute_dihedral(pixels)
    packed = [np.packbits(h.astype(np.uint8)).tobytes() for h in hashes]
    return packed[0], int(quality), b"".join(packed)


def f16(vector):
    return np.asarray(vector, np.float16).tobytes()


def _pictures(row, root):
    path = os.path.join(root, row["path"])
    if row["kind"] == "photo":
        return [(-1.0, media.photo(path))]
    return [(t if t is not None else float(i), image) for i, (t, image) in enumerate(media.keyframes(path))]


def process(connection, copies, faces, root, gate=None, progress=None, should_stop=None, workers=2):
    rows = pending(connection)
    counts = {"pictures": 0, "frames": 0, "faces": 0, "failed": 0}
    done = 0
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        futures = {}
        queue = iter(rows)

        def feed():
            row = next(queue, None)
            if row is not None:
                futures[pool.submit(_pictures, row, root)] = row

        for _ in range(workers * 2):
            feed()
        while futures:
            if should_stop and should_stop():
                for future in futures:
                    future.cancel()
                break
            if gate:
                gate.wait(should_stop)
            future = next(concurrent.futures.as_completed(futures))
            row = futures.pop(future)
            feed()
            done += 1
            try:
                pictures = future.result()
                looked = set() if row["turned_only"] else face_frames(len(pictures))
                results = [(t, image.size, pdq_of(image), copies.describe(image),
                            faces.find(image) if i in looked else [])
                           for i, (t, image) in enumerate(pictures)]
            except Exception as error:
                with db.transaction(connection):
                    connection.execute("INSERT OR REPLACE INTO pictures (file_id, data_md5, at, error) "
                                       "VALUES (?, ?, ?, ?)", (row["id"], row["data_md5"], db.now(),
                                                               f"{type(error).__name__}: {error}"[:500]))
                counts["failed"] += 1
                continue
            if row["turned_only"]:
                _store_fingerprints(connection, row, results)
            else:
                _store(connection, row, results)
            counts["pictures"] += 1
            counts["frames"] += len(results)
            counts["faces"] += sum(len(found) for *_, found in results)
            if progress:
                progress(done, len(rows))
    return counts


def _store_fingerprints(connection, row, results):
    with db.transaction(connection):
        connection.execute("DELETE FROM fingerprints WHERE file_id = ?", (row["id"],))
        for t, _, (pdq, quality, pdq8), vector, _found in results:
            connection.execute("INSERT INTO fingerprints (file_id, t, pdq, pdq_quality, pdq8, sscd) "
                               "VALUES (?, ?, ?, ?, ?, ?)", (row["id"], t, pdq, quality, pdq8, f16(vector)))
        connection.execute("DELETE FROM refingerprint WHERE file_id = ?", (row["id"],))


def _store(connection, row, results):
    size = results[0][1] if results else (None, None)
    with db.transaction(connection):
        changes.stale(connection, row["id"])  # the picture changed: its thumbnails and face pictures too
        connection.execute("DELETE FROM refingerprint WHERE file_id = ?", (row["id"],))
        connection.execute("DELETE FROM fingerprints WHERE file_id = ?", (row["id"],))
        # Faces people added (drawn by hand, taken from the maybe list) stay: the finder didn't find them before.
        connection.execute("DELETE FROM faces WHERE file_id = ? AND person_id IS NULL AND COALESCE(source, '') = ''",
                           (row["id"],))
        for t, _, (pdq, quality, pdq8), vector, found in results:
            connection.execute("INSERT INTO fingerprints (file_id, t, pdq, pdq_quality, pdq8, sscd) "
                               "VALUES (?, ?, ?, ?, ?, ?)", (row["id"], t, pdq, quality, pdq8, f16(vector)))
            for face in found:
                connection.execute(
                    "INSERT INTO faces (file_id, t, x1, y1, x2, y2, landmarks, score, size_px, vector) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (row["id"], t, *face["box"], json.dumps(face["landmarks"]), face["score"], face["size_px"],
                     f16(face["vector"])))
        connection.execute(
            "INSERT OR REPLACE INTO pictures (file_id, data_md5, width, height, frames, faces, at, error) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
            (row["id"], row["data_md5"], size[0], size[1], len(results),
             sum(len(found) for *_, found in results), db.now()))
