"""The numbers behind the dashboard and `photoindex status`."""

import json


def _pct(part, whole):
    return round(100 * part / whole, 1) if whole else 0.0


def library(connection):
    one = lambda sql, *args: connection.execute(sql, args).fetchone()[0]  # noqa: E731
    media = "present = 1 AND kind IN ('photo', 'video')"
    files = one("SELECT COUNT(*) FROM files WHERE present = 1")
    size = one("SELECT COALESCE(SUM(size), 0) FROM files WHERE present = 1")
    hashed = one("SELECT COUNT(*) FROM files WHERE present = 1 AND hash_stamp IS NOT NULL")
    hashed_bytes = one("SELECT COALESCE(SUM(size), 0) FROM files WHERE present = 1 AND hash_stamp IS NOT NULL")
    media_count = one(f"SELECT COUNT(*) FROM files WHERE {media}")
    read = one(f"SELECT COUNT(*) FROM files WHERE {media} AND meta_stamp IS NOT NULL")
    # A photo has a location or a date when it or its sidecar has one (Immich reads the sidecar first).
    effective = """
        SELECT f.id,
               MAX(COALESCE(sm.gps_lat, m.gps_lat)) AS lat,
               MAX(COALESCE(sm.gps_error_m, m.gps_error_m)) AS err,
               MAX(COALESCE(sm.date_taken, m.date_taken)) AS taken
        FROM files f LEFT JOIN meta m ON m.file_id = f.id
        LEFT JOIN files s ON s.sidecar_of = f.id AND s.present = 1 AND s.ext = 'xmp'
        LEFT JOIN meta sm ON sm.file_id = s.id
        WHERE f.present = 1 AND f.kind IN ('photo', 'video') AND f.meta_stamp IS NOT NULL
        GROUP BY f.id"""
    with_gps = one(f"SELECT COUNT(*) FROM ({effective}) WHERE lat IS NOT NULL")
    approximate = one(f"SELECT COUNT(*) FROM ({effective}) WHERE lat IS NOT NULL AND err >= 1000")
    with_date = one(f"SELECT COUNT(*) FROM ({effective}) WHERE taken IS NOT NULL")
    exact_groups = one("SELECT COUNT(*) FROM (SELECT blake3 FROM files WHERE present = 1 AND kind IN "
                       "('photo', 'video') AND blake3 IS NOT NULL GROUP BY blake3 HAVING COUNT(*) > 1)")
    exact_extra = one("SELECT COALESCE(SUM(n - 1), 0) FROM (SELECT COUNT(*) AS n FROM files WHERE present = 1 AND "
                      "kind IN ('photo', 'video') AND blake3 IS NOT NULL GROUP BY blake3 HAVING n > 1)")
    same_picture = one("SELECT COALESCE(SUM(n - 1), 0) FROM (SELECT COUNT(*) AS n FROM files WHERE present = 1 AND "
                       "data_md5 IS NOT NULL GROUP BY data_md5 HAVING n > 1)")
    verified_30 = one("SELECT COUNT(*) FROM files WHERE present = 1 AND verified_at >= datetime('now', '-30 days')")
    by_kind = {row["kind"]: {"files": row["n"], "bytes": row["bytes"]} for row in connection.execute(
        "SELECT kind, COUNT(*) AS n, SUM(size) AS bytes FROM files WHERE present = 1 GROUP BY kind")}
    by_theme = [{"theme": row["theme"], "files": row["n"], "bytes": row["bytes"], "gps": row["gps"]}
                for row in connection.execute(
        "SELECT CASE WHEN instr(f.path, '/') > 0 THEN substr(f.path, 1, instr(f.path, '/') - 1) ELSE '' END AS theme, "
        "COUNT(*) AS n, SUM(f.size) AS bytes, SUM(m.gps_lat IS NOT NULL) AS gps "
        "FROM files f LEFT JOIN meta m ON m.file_id = f.id WHERE f.present = 1 AND f.kind IN ('photo', 'video') "
        "GROUP BY theme ORDER BY theme")]
    problems = {
        "rot": one("SELECT COUNT(*) FROM events WHERE kind = 'rot'"),
        "unstable": one("SELECT COUNT(*) FROM events WHERE kind = 'unstable'"),
        "unreadable_tags": one("SELECT COUNT(*) FROM files WHERE present = 1 AND meta_error IS NOT NULL"),
        "hash_errors": one("SELECT COUNT(*) FROM files WHERE present = 1 AND hash_error IS NOT NULL"),
    }
    return {
        "files": files, "bytes": size, "media": media_count, "by_kind": by_kind, "by_theme": by_theme,
        "hashed": {"files": hashed, "bytes": hashed_bytes, "pct_files": _pct(hashed, files),
                   "pct_bytes": _pct(hashed_bytes, size)},
        "tags_read": {"files": read, "pct": _pct(read, media_count)},
        "gps": {"files": with_gps, "approximate": approximate, "pct": _pct(with_gps, read)},
        "date": {"files": with_date, "pct": _pct(with_date, read)},
        "duplicates": {"exact_groups": exact_groups, "exact_extra_copies": exact_extra,
                       "same_picture_extra_copies": same_picture},
        "verified_30_days": {"files": verified_30, "pct": _pct(verified_30, files)},
        "problems": problems,
    }


def last_runs(connection, limit=5):
    return [dict(row) | {"detail": json.loads(row["detail"]) if row["detail"] else None}
            for row in connection.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,))]


def recent_events(connection, limit=50):
    return [dict(row) for row in connection.execute(
        "SELECT at, kind, path, old_path, detail FROM events WHERE kind != 'new' ORDER BY id DESC LIMIT ?", (limit,))]
