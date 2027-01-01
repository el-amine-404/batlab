"""Where a photo was taken: its GPS as the file says it (meta, its sidecar's first), and a place set here for
it (put on the map, or a place or town searched), which wins until it is written into the file.

A place set here is kept apart (gps_set), never written over what was read from the file: what the file says
stays known, so the History can put it back, and the photo tools can write the new place in later
(EXIF GPSLatitude, GPSLongitude, GPSHPositioningError for how sure; step 7, after it is agreed). Once the
file says the same, the place set here is marked written.

Precision is the standard's: GPSHPositioningError, in metres (a few metres: exact; 1,000: a neighbourhood;
5,000: a town; 50,000: a region), what the Health page counts."""

import math
import sqlite3

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS gps_set (
    file_id     INTEGER PRIMARY KEY,
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    error_m     REAL NOT NULL,             -- how sure, in metres (GPSHPositioningError)
    how         TEXT NOT NULL,             -- HOW
    label       TEXT NOT NULL DEFAULT '',  -- the place or town searched, when it came from one
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    written_at  TEXT                       -- the file says the same since (written by the photo tools)
);
"""
HOW = {"map": "put on the map", "place": "a place searched", "folder": "with the other photos of its folder",
       "time": "from the photos of its folder taken near the same time (Fill the gaps)"}
# How sure, by what was given: a point on the map is as sure as the zoom it was put at; a place searched, the
# size of what it is.
EXACT_M, STREET_M, TOWN_M, REGION_M = 10, 100, 5000, 50000
SAME = {"gps_set": 6}

# Every place a photo was at, kept for good (the History keeps only its last 2,000 changes): what the file said
# first (camera), then each place set, taken back or put back by an undo, with who and when.
HISTORY = """
CREATE TABLE IF NOT EXISTS place_history (
    id          INTEGER PRIMARY KEY,
    file_id     INTEGER NOT NULL,
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    what        TEXT NOT NULL,             -- camera (what the file said), set, cleared (back to the file's), undone
    lat         REAL,
    lon         REAL,
    error_m     REAL,
    how         TEXT NOT NULL DEFAULT '',
    label       TEXT NOT NULL DEFAULT '',
    saved_id    INTEGER
);
CREATE INDEX IF NOT EXISTS place_history_file ON place_history(file_id, id);
"""


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)
        connection.executescript(HISTORY)
        if "saved_id" not in {r[1] for r in connection.execute("PRAGMA table_info(gps_set)")}:
            try:  # which of one's own places it was set from: public or private decides what step 7 writes
                connection.execute("ALTER TABLE gps_set ADD COLUMN saved_id INTEGER")
            except sqlite3.OperationalError as error:
                if "duplicate column" not in str(error):
                    raise


def _file_gps(connection, file_id):
    """What the file says: its sidecar's GPS first (written by a photo tool), else its own."""
    row = connection.execute("""
        SELECT m.gps_lat, m.gps_lon, m.gps_alt, m.gps_error_m, s.gps_lat AS side_lat, s.gps_lon AS side_lon,
               s.gps_alt AS side_alt, s.gps_error_m AS side_error
        FROM files f LEFT JOIN meta m ON m.file_id = f.id
        LEFT JOIN files x ON x.sidecar_of = f.id AND x.present = 1 AND lower(x.ext) = 'xmp'
        LEFT JOIN meta s ON s.file_id = x.id
        WHERE f.id = ? ORDER BY s.gps_lat IS NULL LIMIT 1""", (int(file_id),)).fetchone()
    if not row:
        return None
    if row["side_lat"] is not None:
        return {"lat": row["side_lat"], "lon": row["side_lon"], "alt": row["side_alt"], "error_m": row["side_error"],
                "from": "sidecar"}
    if row["gps_lat"] is not None:
        return {"lat": row["gps_lat"], "lon": row["gps_lon"], "alt": row["gps_alt"], "error_m": row["gps_error_m"],
                "from": "file"}
    return None


def position(connection, file_id):
    """Where the photo was taken, as known now: {lat, lon, alt, error_m, from: set | sidecar | file, how,
    label, at, by, written, file: what the file says}; None when nothing says."""
    ensure(connection)
    own = _file_gps(connection, file_id)
    row = connection.execute("SELECT * FROM gps_set WHERE file_id = ?", (int(file_id),)).fetchone()
    if row:
        return {"lat": row["lat"], "lon": row["lon"], "alt": None, "error_m": row["error_m"], "from": "set",
                "how": row["how"], "label": row["label"], "at": row["at"], "by": row["by_whom"],
                "written": bool(row["written_at"]), "file": own}
    return {**own, "file": own} if own else None


def folder_missing(connection, file_id):
    """The other photos and videos of this one's folder with no place at all (not in the file, not set here)."""
    row = connection.execute("SELECT path FROM files WHERE id = ?", (int(file_id),)).fetchone()
    if not row or "/" not in row["path"]:
        return []
    folder = row["path"].rsplit("/", 1)[0] + "/"
    out = []
    for r in connection.execute(
            "SELECT f.id FROM files f WHERE f.present = 1 AND f.kind IN ('photo', 'video') AND substr(f.path, 1, ?) = ? "
            "AND instr(substr(f.path, ? + 1), '/') = 0 AND f.id != ? "
            "AND NOT EXISTS (SELECT 1 FROM gps_set g WHERE g.file_id = f.id) ORDER BY f.path",
            (len(folder), folder, len(folder), int(file_id))):
        if _file_gps(connection, r[0]) is None:
            out.append(r[0])
    return out


# ---- each photo's own history of places ------------------------------------------------------------------------


def log(connection, file_ids, what, by):
    """Each photo's place now (set here, else the file's) into its history; the file's own first, once."""
    file_ids = [int(f) for f in file_ids]
    if not file_ids:
        return
    from . import people
    now = db.now()
    have = {r[0] for r in people._rows(connection, "SELECT DISTINCT file_id FROM place_history WHERE file_id IN ({})", file_ids)}
    rows = []
    for f in file_ids:
        own = _file_gps(connection, f)
        if f not in have:
            rows.append((f, now, "", "camera", *((own["lat"], own["lon"], own["error_m"]) if own else (None, None, None)), "", "", None))
    setr = {r[0]: r for r in people._rows(connection, "SELECT file_id, lat, lon, error_m, how, label, saved_id FROM gps_set WHERE file_id IN ({})", file_ids)}
    for f in file_ids:
        r = setr.get(f)
        if r:
            rows.append((f, now, by, what, r[1], r[2], r[3], r[4], r[5], r[6]))
        else:
            own = _file_gps(connection, f)
            rows.append((f, now, by, what, *((own["lat"], own["lon"], own["error_m"]) if own else (None, None, None)), "file", "", None))
    connection.executemany("INSERT INTO place_history (file_id, at, by_whom, what, lat, lon, error_m, how, label, saved_id) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)


def history(connection, file_id):
    """[{at, by, what, lat, lon, error_m, how, label, saved}] oldest first; [] when it was never changed here."""
    ensure(connection)
    return [{"at": r[0], "by": r[1], "what": r[2], "lat": r[3], "lon": r[4], "error_m": r[5], "how": r[6], "label": r[7], "saved": r[8]}
            for r in connection.execute("SELECT at, by_whom, what, lat, lon, error_m, how, label, saved_id FROM place_history "
                                        "WHERE file_id = ? ORDER BY id", (int(file_id),))]


# ---- the history's part ----------------------------------------------------------------------------------------


def snap(connection, files, places):
    from . import people
    ensure(connection)
    return {"gps_set": sorted(people._rows(connection, "SELECT file_id, lat, lon, error_m, how, label, at, by_whom, written_at, saved_id "
                                                       "FROM gps_set WHERE file_id IN ({})", sorted({int(f) for f in files})))}


def put_back(connection, before, files, places):
    if "gps_set" not in before:
        return
    connection.executemany("DELETE FROM gps_set WHERE file_id = ?", [(int(f),) for f in files])
    rows = [list(r) + [None] * (10 - len(r)) for r in before["gps_set"]]  # a change from before saved_id
    connection.executemany("INSERT INTO gps_set (file_id, lat, lon, error_m, how, label, at, by_whom, written_at, saved_id) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    log(connection, files, "undone", "")


# ---- changes ------------------------------------------------------------------------------------------------------


def _point(lat, lon, error_m):
    from .people import Refused
    try:
        lat, lon, error_m = float(lat), float(lon), float(error_m)
    except (TypeError, ValueError):
        raise Refused("A place is a latitude and a longitude.") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or not all(map(math.isfinite, (lat, lon, error_m))):
        raise Refused("That isn't a place on Earth.")
    if lat == 0 and lon == 0:
        raise Refused("0, 0 is in the sea: no place was given.")
    return round(lat, 7), round(lon, 7), min(max(error_m, 1.0), 500000.0)


def set_place(connection, file_ids, lat, lon, error_m, how, label, by, saved=None):
    """Where these photos were taken: one change in the history (undo puts back what was known before). saved: the
    place of one's own it is (its public or private decides what step 7 writes)."""
    from . import dashboard, people
    if how not in HOW:
        raise people.Refused("Unknown way of setting a place.")
    lat, lon, error_m = _point(lat, lon, error_m)
    label = " ".join(str(label or "").split())[:160]
    ensure(connection)
    file_ids = sorted({int(f) for f in file_ids})[:5000]
    if not file_ids:
        raise people.Refused("Pick the photos first.")
    with db.transaction(connection):
        known = {r[0]: r[1] for r in people._rows(connection, "SELECT id, path FROM files WHERE present = 1 "
                                                              "AND kind IN ('photo', 'video') AND id IN ({})", file_ids)}
        if len(known) != len(file_ids):
            raise people.Refused("A photo is gone: reload the page.")
        before = people._snap(connection, [], [], file_ids, [])
        now = db.now()
        saved = int(saved) if isinstance(saved, int) or (isinstance(saved, str) and saved.isdigit()) else None
        connection.executemany("INSERT OR REPLACE INTO gps_set (file_id, lat, lon, error_m, how, label, at, by_whom, saved_id) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               [(f, lat, lon, error_m, how, label, now, by, saved) for f in file_ids])
        first = known[file_ids[0]].rsplit("/", 1)[-1]
        where = label or f"{lat:.5f}, {lon:.5f}"
        what = (f"Set where {first} was taken: {where}" if len(file_ids) == 1
                else f"Set where {len(file_ids):,} photos were taken ({first} and others): {where}")
        key = people._record(connection, what, by, [], [], before, key="", files=file_ids, places=[])
        log(connection, file_ids, "set", by)
    dashboard.forget(file_ids)
    return key


def clear(connection, file_id, by):
    """Back to what the file says (or no place, if it says none)."""
    from . import dashboard, people
    ensure(connection)
    with db.transaction(connection):
        row = connection.execute("SELECT f.path FROM gps_set g JOIN files f ON f.id = g.file_id WHERE g.file_id = ?",
                                 (int(file_id),)).fetchone()
        if not row:
            raise people.Refused("No place was set here for this photo.")
        before = people._snap(connection, [], [], [int(file_id)], [])
        connection.execute("DELETE FROM gps_set WHERE file_id = ?", (int(file_id),))
        key = people._record(connection, f"Took back the place set for {row['path'].rsplit('/', 1)[-1]}", by, [], [],
                             before, key="", files=[int(file_id)], places=[])
        log(connection, [int(file_id)], "cleared", by)
    dashboard.forget([int(file_id)])
    return key


def check_written(connection):
    """Marks written the places the files now say (read again after the photo tools wrote them)."""
    ensure(connection)
    marked = 0
    for r in connection.execute("SELECT file_id, lat, lon FROM gps_set WHERE written_at IS NULL").fetchall():
        own = _file_gps(connection, r["file_id"])
        if own and abs(own["lat"] - r["lat"]) < 1e-5 and abs(own["lon"] - r["lon"]) < 1e-5:
            connection.execute("UPDATE gps_set SET written_at = ? WHERE file_id = ?", (db.now(), r["file_id"]))
            marked += 1
    return marked


def pending(connection):
    """The places set here not yet in their files, for the photo tools: [{path, lat, lon, error_m}]."""
    ensure(connection)
    return [{"path": r["path"], "lat": r["lat"], "lon": r["lon"], "error_m": r["error_m"]} for r in connection.execute(
        "SELECT f.path, g.lat, g.lon, g.error_m FROM gps_set g JOIN files f ON f.id = g.file_id AND f.present = 1 "
        "WHERE g.written_at IS NULL ORDER BY f.path")]


def writes(at, city="", country=""):
    """What step 7 writes into the file for a place set here: the standard EXIF GPS tags, nothing else (not who
    set it, nor when: that stays in photoindex's History). [{tag, value, means}]; [] when nothing is to write."""
    if not at or at.get("from") != "set" or at.get("written"):
        return []
    lat, lon, error_m = at["lat"], at["lon"], at["error_m"]
    return [{"tag": "GPSLatitude", "value": f"{abs(lat):.6f}", "means": "degrees from the equator"},
            {"tag": "GPSLatitudeRef", "value": "N" if lat >= 0 else "S", "means": "north or south of it"},
            {"tag": "GPSLongitude", "value": f"{abs(lon):.6f}", "means": "degrees from Greenwich"},
            {"tag": "GPSLongitudeRef", "value": "E" if lon >= 0 else "W", "means": "east or west of it"},
            {"tag": "GPSHPositioningError", "value": f"{error_m:.0f}",
             "means": "how far off it may be, in metres: photo apps read it as how sure the place is"}] + \
        ([{"tag": "LocationCreatedCity", "value": city, "means": "the town, as worked out here (IPTC)"}] if city else []) + \
        ([{"tag": "LocationCreatedCountryName", "value": country, "means": "the country (IPTC)"}] if country else [])


def describe(error_m):
    """How sure, in words."""
    if error_m is None:
        return "No precision given (most phones: a few metres)"
    if error_m < 50:
        return f"Exact (within {error_m:.0f} m)"
    if error_m < 1000:
        return f"Within about {error_m:.0f} m"
    return f"Within about {error_m / 1000:.0f} km"


def _letters(text):
    from . import dashboard
    return "".join(ch for ch in dashboard.plain_name(text) if ch.isalnum())


def without_town(name, city):
    """'Place Feddan, Testville' → 'Place Feddan': the town goes in City. A tail after a dash (' – ', ' - ') is
    the town too, as older names wrote it; a tail after a comma only when it is the town."""
    name = " ".join(str(name or "").split())
    for dash in (" – ", " — ", " - "):
        if dash in name:
            return name.rsplit(dash, 1)[0].strip()
    head, _, tail = name.rpartition(", ")
    if head and city and _letters(tail) == _letters(city):
        return head.strip()
    return name


def to_write(connection):
    """Where each photo set here was taken, as step 7 writes it: the point (EXIF GPS, GPSHPositioningError) and
    IPTC LocationCreated: City and CountryName from the point, and Sublocation, the place's own name, only when
    it is public. A place of one's own marked private (a home) gives no name; so does one forgotten since, or
    an older choice whose name says it is a home. A point put on the map has no name."""
    from . import dashboard, myplaces
    ensure(connection)
    myplaces.ensure(connection)
    mine = {r[0].lower(): bool(r[1]) for r in connection.execute("SELECT name, private FROM saved_places")}
    out = []
    for r in connection.execute("""
            SELECT f.path, g.lat, g.lon, g.error_m, g.how, g.label, g.saved_id, s.name AS saved_name, s.private
            FROM gps_set g JOIN files f ON f.id = g.file_id AND f.present = 1
            LEFT JOIN saved_places s ON s.id = g.saved_id
            WHERE g.written_at IS NULL ORDER BY f.path"""):
        town = dashboard.town_name(r["lat"], r["lon"]) or ""
        city, country = (town.rsplit(", ", 1) + [""])[:2] if town else ("", "")
        if r["saved_id"] is not None:
            label, private = (r["saved_name"] or "", True if r["private"] is None else bool(r["private"]))
        else:
            label = r["label"] if r["how"] != "map" else ""
            private = mine.get(label.lower(), myplaces.looks_private(label)) if label else False
        name = "" if private else without_town(label, city)
        if name.lower() in (city.lower(), town.lower()):
            name = ""
        out.append({"path": r["path"], "lat": r["lat"], "lon": r["lon"], "error_m": r["error_m"], "private": private,
                    "location_created": {"Sublocation": name, "City": city, "CountryName": country}})
    return out
