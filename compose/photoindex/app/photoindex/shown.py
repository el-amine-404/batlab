"""The places shown in photos, as people say them: the Eiffel Tower seen from a kilometre away, where the
photo's GPS says the Trocadéro. A place has a name and, to be written into the photo later, a town and a
country (IPTC Extension LocationShown: Sublocation, City, CountryName; the place it was taken is the GPS, kept
apart); a point of its own (lat, lon) is kept for later, to suggest it for photos taken near it.

Each label put on or taken off is a change of the history (people.py keeps it, with the photos and places it
touched), so it can be undone like a face named."""

import sqlite3

from . import db, people

SCHEMA = """
CREATE TABLE IF NOT EXISTS places (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    city        TEXT NOT NULL DEFAULT '',
    country     TEXT NOT NULL DEFAULT '',
    lat         REAL,
    lon         REAL,
    note        TEXT NOT NULL DEFAULT '',
    wikidata    TEXT NOT NULL DEFAULT '',     -- a known place: its Wikidata id (Q243), the name spelt as it is known
    created     TEXT NOT NULL,
    changed     TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS photo_places (
    file_id     INTEGER NOT NULL,
    place_id    INTEGER NOT NULL,
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (file_id, place_id)
);
CREATE INDEX IF NOT EXISTS photo_places_place ON photo_places(place_id);
"""
SAME = {"photo_places": 2}  # the history compares these rows on their first two columns (people._same)
COLUMNS = "id, name, city, country, lat, lon, note, wikidata, created, changed, by_whom"
Refused = people.Refused


def ensure(connection):
    people.ensure(connection)
    if not connection.in_transaction:
        connection.executescript(SCHEMA)
        have = {r[1] for r in connection.execute("PRAGMA table_info(places)")}
        if "wikidata" not in have:  # the first version had none
            try:
                connection.execute("ALTER TABLE places ADD COLUMN wikidata TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError as error:
                if "duplicate column" not in str(error):
                    raise


# ---- the history's part: the rows a change of places touches, and putting them back ---------------------------


def snap(connection, files, places):
    files, places = sorted({int(f) for f in files}), sorted({int(p) for p in places})
    rows = people._rows
    return {
        "places": sorted(rows(connection, f"SELECT {COLUMNS} FROM places WHERE id IN ({{}})", places)),
        "photo_places": sorted({tuple(r) for r in rows(connection, "SELECT file_id, place_id, at, by_whom FROM photo_places "
                                                                   "WHERE file_id IN ({})", files)
                                + rows(connection, "SELECT file_id, place_id, at, by_whom FROM photo_places "
                                                   "WHERE place_id IN ({})", places)}),
    }


def put_back(connection, before, files, places):
    connection.executemany("DELETE FROM photo_places WHERE file_id = ?", [(int(f),) for f in files])
    connection.executemany("DELETE FROM photo_places WHERE place_id = ?", [(int(p),) for p in places])
    connection.executemany("DELETE FROM places WHERE id = ?", [(int(p),) for p in places])
    rows = [r if len(r) == 11 else [*r[:7], "", *r[7:]] for r in before["places"]]  # kept before wikidata
    connection.executemany(f"INSERT INTO places ({COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    connection.executemany("INSERT OR REPLACE INTO photo_places (file_id, place_id, at, by_whom) VALUES (?, ?, ?, ?)",
                           before["photo_places"])


def _change(connection, what, by, files, places, work):
    """Runs work() in one change of the history, touching these photos and places."""
    with db.transaction(connection):
        before = people._snap(connection, [], [], files, places)
        out = work()
        key = people._record(connection, what() if callable(what) else what, by, [], [], before,
                             key="", files=sorted(files), places=sorted(places))
    return out, key


# ---- reading ----------------------------------------------------------------------------------------------------


def _card(r):
    return {"id": r["id"], "name": r["name"], "city": r["city"], "country": r["country"], "note": r["note"],
            "lat": r["lat"], "lon": r["lon"], "wikidata": r["wikidata"], "photos": r["photos"], "cover": r["cover"]}


def search(connection, text="", limit=50):
    """Places by name (or town, country), with how many photos show each, the most shown first."""
    words = [w for w in str(text).lower().split() if w][:6]
    where = " AND ".join("(lower(p.name || ' ' || p.city || ' ' || p.country) LIKE ? ESCAPE '\\')" for _ in words) or "1"
    args = ["%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for w in words]
    rows = connection.execute(f"""
        SELECT p.*, COUNT(pp.file_id) AS photos, MIN(pp.file_id) AS cover FROM places p
        LEFT JOIN photo_places pp ON pp.place_id = p.id AND EXISTS (SELECT 1 FROM files f WHERE f.id = pp.file_id AND f.present = 1)
        WHERE {where} GROUP BY p.id ORDER BY photos DESC, lower(p.name) LIMIT ?""", (*args, int(limit))).fetchall()
    return [_card(r) for r in rows]


def get(connection, place_id):
    r = connection.execute("""SELECT p.*, COUNT(pp.file_id) AS photos, MIN(pp.file_id) AS cover FROM places p
        LEFT JOIN photo_places pp ON pp.place_id = p.id WHERE p.id = ? GROUP BY p.id""", (int(place_id),)).fetchone()
    return _card(r) if r else None


def photos(connection, place_id, offset=0, limit=96):
    """The photos showing a place, in the library's order (folder, then name: the time taken)."""
    total = connection.execute("SELECT COUNT(*) FROM photo_places pp JOIN files f ON f.id = pp.file_id "
                               "WHERE pp.place_id = ? AND f.present = 1", (int(place_id),)).fetchone()[0]
    rows = connection.execute("SELECT f.id, f.path FROM photo_places pp JOIN files f ON f.id = pp.file_id "
                              "WHERE pp.place_id = ? AND f.present = 1 ORDER BY f.path LIMIT ? OFFSET ?",
                              (int(place_id), int(limit), int(offset))).fetchall()
    return {"total": total, "offset": offset, "photos": [{"file_id": r["id"], "path": r["path"]} for r in rows]}


def of_photo(connection, file_id):
    return [{"id": r["id"], "name": r["name"], "city": r["city"], "country": r["country"]} for r in connection.execute(
        "SELECT p.id, p.name, p.city, p.country FROM photo_places pp JOIN places p ON p.id = pp.place_id "
        "WHERE pp.file_id = ? ORDER BY pp.at", (int(file_id),))]


# ---- changing ---------------------------------------------------------------------------------------------------


def _text(value, most, what):
    value = " ".join(str(value or "").split())
    if len(value) > most:
        raise Refused(f"{what}: at most {most} characters.")
    return value


def _file(connection, file_id):
    row = connection.execute("SELECT path FROM files WHERE id = ? AND present = 1", (int(file_id),)).fetchone()
    if not row:
        raise Refused("That photo is gone: reload the page.")
    return row["path"].rsplit("/", 1)[-1]


def by_wikidata(connection, qids):
    """The places here that are these known places: {Q243: place id}."""
    qids = [q for q in qids if q]
    return {r["wikidata"]: r["id"] for r in connection.execute(
        f"SELECT id, wikidata FROM places WHERE wikidata IN ({','.join('?' * len(qids))})", qids)} if qids else {}


def by_name(connection, pairs):
    """The places here of these names and towns (a map's place has no Wikidata id): {(name, town) lowered: id}."""
    out = {}
    for name, city in pairs:
        row = connection.execute("SELECT id FROM places WHERE lower(name) = lower(?) AND lower(city) = lower(?)",
                                 (name, city)).fetchone()
        if row:
            out[(name.lower(), city.lower())] = row["id"] if hasattr(row, "keys") else row[0]
    return out


def label(connection, file_ids, by, place_id=None, name="", city="", country="", wikidata="", lat=None, lon=None):
    """Puts a place on photos: one there already (place_id), or a new one by name (refused when a place of
    that name and town is there: pick it), or a known place (wikidata: the one here for it, if there is one).
    Returns (place id, the change)."""
    wikidata = str(wikidata or "").strip()
    if wikidata and place_id is None:
        place_id = by_wikidata(connection, [wikidata]).get(wikidata)
    file_ids = sorted({int(f) for f in file_ids})[:2000]
    if not file_ids:
        raise Refused("Which photos?")
    first = _file(connection, file_ids[0])
    if place_id is None:
        name, city, country = _text(name, 120, "Name"), _text(city, 80, "Town"), _text(country, 80, "Country")
        if not name:
            raise Refused("Say what the place is called.")
        same = connection.execute("SELECT id FROM places WHERE name = ? COLLATE NOCASE AND city = ? COLLATE NOCASE",
                                  (name, city)).fetchone()
        if same:
            raise Refused(f"There is a place called {name}{' in ' + city if city else ''} already: pick it in the list.")
        new_id = (connection.execute("SELECT MAX(id) FROM places").fetchone()[0] or 0) + 1
        places = [new_id]
    else:
        row = connection.execute("SELECT name FROM places WHERE id = ?", (int(place_id),)).fetchone()
        if not row:
            raise Refused("That place is gone: reload the page.")
        name, places = row["name"], [int(place_id)]
    for f in file_ids[1:]:
        _file(connection, f)
    pid = places[0]

    def work():
        now = db.now()
        if place_id is None:
            connection.execute("INSERT INTO places (id, name, city, country, lat, lon, wikidata, created, changed, by_whom) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               (pid, name, city, country, float(lat) if lat is not None else None,
                                float(lon) if lon is not None else None, wikidata, now, now, by))
        connection.executemany("INSERT OR IGNORE INTO photo_places (file_id, place_id, at, by_whom) VALUES (?, ?, ?, ?)",
                               [(f, pid, now, by) for f in file_ids])
    where = first if len(file_ids) == 1 else f"{len(file_ids):,} photos"
    _, key = _change(connection, f"Place shown in {where}: {name}", by, file_ids, places, work)
    return pid, key


def unlabel(connection, file_id, place_id, by):
    name = connection.execute("SELECT name FROM places WHERE id = ?", (int(place_id),)).fetchone()
    if not name:
        raise Refused("That place is gone: reload the page.")
    photo = _file(connection, file_id)

    def work():
        connection.execute("DELETE FROM photo_places WHERE file_id = ? AND place_id = ?", (int(file_id), int(place_id)))
    return _change(connection, f"Took the place {name['name']} off {photo}", by, [int(file_id)], [int(place_id)], work)[1]


def edit(connection, place_id, by, name=None, city=None, country=None, note=None):
    """Renames a place, or says its town, country or a note."""
    row = connection.execute("SELECT * FROM places WHERE id = ?", (int(place_id),)).fetchone()
    if not row:
        raise Refused("That place is gone: reload the page.")
    new = {"name": _text(name, 120, "Name") if name is not None else row["name"],
           "city": _text(city, 80, "Town") if city is not None else row["city"],
           "country": _text(country, 80, "Country") if country is not None else row["country"],
           "note": str(note).strip()[:2000] if note is not None else row["note"]}
    if not new["name"]:
        raise Refused("A place needs a name.")
    same = connection.execute("SELECT id FROM places WHERE name = ? COLLATE NOCASE AND city = ? COLLATE NOCASE AND id != ?",
                              (new["name"], new["city"], int(place_id))).fetchone()
    if same:
        raise Refused(f"There is another place called {new['name']}{' in ' + new['city'] if new['city'] else ''}: "
                      "join them instead (put its photos on this one).")

    def work():
        connection.execute("UPDATE places SET name = ?, city = ?, country = ?, note = ?, changed = ?, by_whom = ? WHERE id = ?",
                           (new["name"], new["city"], new["country"], new["note"], db.now(), by, int(place_id)))
    what = (f"Renamed the place {row['name']} to {new['name']}" if new["name"] != row["name"]
            else f"Changed the place {row['name']}")
    return _change(connection, what, by, [], [int(place_id)], work)[1]


def join(connection, place_id, into, by):
    """Two places that are one (two spellings): the photos of place_id go to into, and place_id goes."""
    if int(place_id) == int(into):
        raise Refused("Pick another place.")
    a = connection.execute("SELECT name FROM places WHERE id = ?", (int(place_id),)).fetchone()
    b = connection.execute("SELECT name FROM places WHERE id = ?", (int(into),)).fetchone()
    if not a or not b:
        raise Refused("That place is gone: reload the page.")

    def work():
        connection.execute("UPDATE OR IGNORE photo_places SET place_id = ? WHERE place_id = ?", (int(into), int(place_id)))
        connection.execute("DELETE FROM photo_places WHERE place_id = ?", (int(place_id),))
        connection.execute("DELETE FROM places WHERE id = ?", (int(place_id),))
    return _change(connection, f"Joined the place {a['name']} into {b['name']}", by, [], [int(place_id), int(into)], work)[1]


def delete(connection, place_id, by):
    """A place shown in no photo (any more) goes from the list."""
    row = connection.execute("SELECT name FROM places WHERE id = ?", (int(place_id),)).fetchone()
    if not row:
        raise Refused("That place is gone: reload the page.")
    if connection.execute("SELECT 1 FROM photo_places WHERE place_id = ?", (int(place_id),)).fetchone():
        raise Refused("Photos still show it: take it off them first (or join it to another place).")

    def work():
        connection.execute("DELETE FROM places WHERE id = ?", (int(place_id),))
    return _change(connection, f"Deleted the place {row['name']}", by, [], [int(place_id)], work)[1]
