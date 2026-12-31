"""Places of one's own (home, the grandparents' house, a mosque the map doesn't name), and points pasted.

  - Saved places: a name and a point, kept here (saved_places), found by typing their name the next time a
    photo's place is set, so "House …" is one click.
  - Public or private: a public place (a square, a beach, a park) has its name written into the photos (step 7,
    IPTC LocationCreated: Sublocation); a private one (a home) only its town and country. A new place is private
    when its name says it is a home (House, home, maison, dar, villa, apartment, بيت…); it can be changed.
  - A point pasted: the coordinates in what was pasted are read. Plain numbers (48.858370, 2.294481, or in
    degrees, minutes and seconds), and the links of map sites: Google Maps (…/@48.85,2.29,17z, …!3d48.85!4d2.29,
    ?q=48.85,2.29), OpenStreetMap (?mlat=…&mlon=…, #map=17/48.85/2.29), Apple Maps (?ll= or ?q=), geo: links.
    A short link (maps.app.goo.gl/…, goo.gl/maps/…) holds no point: it is opened once at Google (only that
    link is sent) to read where it leads.
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from . import db, placetypes

SCHEMA = """
CREATE TABLE IF NOT EXISTS saved_places (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    error_m     REAL NOT NULL DEFAULT 10,
    used        INTEGER NOT NULL DEFAULT 0,  -- how many times it was set
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT ''
);
"""
SHORT = re.compile(r"^https?://(maps\.app\.goo\.gl|goo\.gl/maps|g\.co/kgs|maps\.google\.[a-z.]+/\?cid)", re.I)
NUMBER = r"[-+]?\d{1,3}(?:\.\d+)?"
PAIR = re.compile(rf"(?<![\d.])({NUMBER})\s*[,; ]\s*({NUMBER})(?![\d.])")
DMS = re.compile(r"(\d{1,3})\s*°\s*(\d{1,2})\s*['′]\s*(\d{1,2}(?:\.\d+)?)\s*(?:\"|″|'')?\s*([NSEW])", re.I)
TIMEOUT = 8
HOME_WORDS = re.compile(r"\b(house|home|maison|dar|chez|villa|appart\w*|apartment|flat|farm|ferme|family|famille|grand\w*)\b"
                        r"|بيت|دار|منزل|شقة", re.I)


def looks_private(name):
    """A home, by its name: the default, which can be changed."""
    return bool(HOME_WORDS.search(str(name or "")))


class Problem(Exception):
    """Said to the page: why the point couldn't be read."""


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)
        columns = {r[1] for r in connection.execute("PRAGMA table_info(saved_places)")}
        if "note" not in columns:
            connection.execute("ALTER TABLE saved_places ADD COLUMN note TEXT NOT NULL DEFAULT ''")
        if "private" not in columns:
            connection.execute("ALTER TABLE saved_places ADD COLUMN private INTEGER NOT NULL DEFAULT 0")
            homes = [(r[0],) for r in connection.execute("SELECT id, name FROM saved_places") if looks_private(r[1])]
            connection.executemany("UPDATE saved_places SET private = 1 WHERE id = ?", homes)
        # Its kind (placetypes.KINDS: home, nature, …), what is said of it (JSON), and whether its name follows its
        # kind's rule (auto_name) or was given by hand. Older places have no kind until one is chosen.
        if "kind" not in columns:
            connection.execute("ALTER TABLE saved_places ADD COLUMN kind TEXT NOT NULL DEFAULT ''")
            connection.execute("ALTER TABLE saved_places ADD COLUMN details TEXT NOT NULL DEFAULT '{}'")
            connection.execute("ALTER TABLE saved_places ADD COLUMN auto_name INTEGER NOT NULL DEFAULT 0")
        # How far round its point a photo is at it (found.radius_of: its precision, 40 m at least, when not set):
        # a phone's fix wanders round a house, the photos of one home are not at one point.
        if "radius_m" not in columns:
            connection.execute("ALTER TABLE saved_places ADD COLUMN radius_m REAL")
        connection.execute("CREATE TABLE IF NOT EXISTS found_dismissed (lat REAL NOT NULL, lon REAL NOT NULL, at TEXT NOT NULL, "
                           "by_whom TEXT NOT NULL DEFAULT '', PRIMARY KEY (lat, lon))")


def _ok(lat, lon):
    lat, lon = float(lat), float(lon)
    if -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0):
        return round(lat, 7), round(lon, 7)
    return None


def from_text(text):
    """The point in a pasted text or link: (lat, lon), or None when there is none in it (a short link holds
    none: see resolve)."""
    text = str(text or "").strip()
    if not text:
        return None
    url = urllib.parse.unquote_plus(text) if "://" in text else urllib.parse.unquote(text)
    # Google: the place's own point (!3d…!4d…) first: the @… after it is the map's middle, which can be a
    # little off when the map was moved.
    for pattern in (r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", r"@(-?\d+\.\d+),(-?\d+\.\d+)",
                    r"[?&](?:q|ll|sll|daddr|destination|query|center)=(-?\d+\.\d+),\s*(-?\d+\.\d+)",
                    r"[?&]mlat=(-?\d+\.\d+)&mlon=(-?\d+\.\d+)", r"#map=\d+(?:\.\d+)?/(-?\d+\.\d+)/(-?\d+\.\d+)",
                    r"^geo:(-?\d+\.\d+),(-?\d+\.\d+)",
                    # Google's search for a point (what a short link to dropped pin leads to): /maps/search/lat, lon
                    r"/maps/(?:search|place|dir)/(-?\d+\.\d+),\s*(-?\d+\.\d+)"):
        match = re.search(pattern, url)
        if match and _ok(match[1], match[2]):
            return _ok(match[1], match[2])
    found = DMS.findall(url)
    if len(found) >= 2:
        values = {}
        for d, m, s, hemi in found[:2]:
            value = int(d) + int(m) / 60 + float(s) / 3600
            hemi = hemi.upper()
            values["lat" if hemi in "NS" else "lon"] = -value if hemi in "SW" else value
        if "lat" in values and "lon" in values and _ok(values["lat"], values["lon"]):
            return _ok(values["lat"], values["lon"])
    if "://" not in text:
        match = PAIR.search(text)
        if match and "." in match[1] + match[2] and _ok(match[1], match[2]):
            return _ok(match[1], match[2])
    return None


class _Stay(urllib.request.HTTPRedirectHandler):
    """Follows redirects, keeping each address seen, and stops before the page itself is fetched."""

    def __init__(self):
        self.seen = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.seen.append(newurl)
        if from_text(newurl) or "consent." in newurl:
            raise _Found(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _Found(Exception):
    def __init__(self, url):
        self.url = url


def resolve(text, opener=None):
    """(lat, lon, where it led) for a short map link, opened once at the map site; Problem when it can't be
    read (not a map link, nothing in where it leads, no internet)."""
    text = str(text or "").strip()
    if not SHORT.match(text):
        raise Problem("That isn't a map link with a point in it: paste the link of a place (Share, then Copy link), or its coordinates.")
    stay = _Stay()
    open_ = opener or urllib.request.build_opener(stay).open
    led = text
    try:
        request = urllib.request.Request(text, method="GET", headers={"User-Agent": "Mozilla/5.0 (photoindex)"})
        with open_(request, timeout=TIMEOUT) as response:
            led = response.geturl()
            body = response.read(200_000).decode("utf-8", "replace")
    except _Found as found:
        led, body = found.url, ""
    except urllib.error.HTTPError as error:
        raise Problem(f"The map site answered {error.code}: the link may be wrong or expired.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise Problem(f"Couldn't reach the map site (is the internet down on lab2?): {getattr(error, 'reason', error)}.") from None
    # A cookie page first (consent.google.com/…?continue=<the place's link>): the link is in it.
    point = from_text(led)
    if not point and "continue=" in led:
        point = from_text(urllib.parse.parse_qs(urllib.parse.urlparse(led).query).get("continue", [""])[0])
    if not point and body:
        match = re.search(r"@(-?\d+\.\d+),(-?\d+\.\d+)", body) or re.search(r"\[null,null,(-?\d+\.\d+),(-?\d+\.\d+)\]", body)
        point = _ok(match[1], match[2]) if match and _ok(match[1], match[2]) else None
    if not point:
        raise Problem("The link opened, but no point was found where it leads: open it in the browser and copy the coordinates (right click on the map, or the numbers in Share).")
    return (*point, led)


# ---- saved places ----------------------------------------------------------------------------------------------


def _plain(text):
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def search(connection, text="", limit=8):
    """Saved places whose name has every word typed (all when nothing typed), the most used first."""
    ensure(connection)
    words = _plain(text).split()
    rows = connection.execute("SELECT id, name, lat, lon, error_m, used, note, private, kind, details, auto_name, radius_m FROM saved_places "
                              "ORDER BY used DESC, name").fetchall()
    out = []
    for r in rows:
        details = _details(r[9])
        if not all(w in _plain(" ".join([r[1], r[6], *details.values()])) for w in words):
            continue
        spec = placetypes.KINDS.get(r[8])
        out.append({"id": r[0], "name": r[1], "lat": r[2], "lon": r[3], "error_m": r[4], "used": r[5], "note": r[6], "private": bool(r[7]),
                    "kind": r[8], "details": details, "auto_name": bool(r[10]), "icon": spec.icon_for(details) if spec else "map-pin",
                    "group": spec.group if spec else "", "suggested": placetypes.name(r[8], details) if spec else "",
                    "radius_m": r[11]})
    return out[:limit]


def _details(text):
    try:
        value = json.loads(text or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def unique_name(connection, wanted, details, place_id=None):
    """A kind's name, made different from the other places': with its first year (since, year), else a number."""
    def taken(name):
        return connection.execute("SELECT 1 FROM saved_places WHERE lower(name) = lower(?) AND id IS NOT ?", (name, place_id)).fetchone()
    if not taken(wanted):
        return wanted
    year = details.get("since") or details.get("year")
    if year and not taken(f"{wanted} ({year})"):
        return f"{wanted} ({year})"
    n = 2
    while taken(f"{wanted} ({n})"):
        n += 1
    return f"{wanted} ({n})"


def save(connection, name, lat, lon, error_m, by, private=None, only_new=False, kind="", details=None, auto_name=False, radius_m=None):
    """A place of one's own, or a new point for one of that name (only_new: refused instead, so a place made
    from the Places page never moves another). private: None for what its name says (or its kind).
    kind and details: what it is (placetypes); auto_name: its name made by its kind's rule (a clash gets its year)."""
    from .people import Refused
    ensure(connection)
    kind = kind if kind in placetypes.KINDS else ""
    details = placetypes.clean(kind, details) if kind else {}
    if kind and auto_name:
        name = placetypes.name(kind, details)
        if private is None:
            private = placetypes.private(kind, details)
    auto_name = bool(kind and auto_name)
    name = " ".join(str(name or "").split())[:80]
    if not name:
        raise Refused("Give it a name: House …, the grandparents' house.")
    try:
        point = _ok(lat, lon)
    except (TypeError, ValueError):
        point = None
    if not point:
        raise Refused("That isn't a place on Earth.")
    error_m = min(max(float(error_m or 10), 1.0), 50000.0)
    with db.transaction(connection):
        if auto_name:
            name = unique_name(connection, name, details)
        row = connection.execute("SELECT id FROM saved_places WHERE lower(name) = lower(?)", (name,)).fetchone()
        if row and only_new:
            raise Refused(f"There is already a place named {name}: give this one another name, or open that one to move it.")
        if row:
            connection.execute("UPDATE saved_places SET lat = ?, lon = ?, error_m = ?, at = ?, by_whom = ? WHERE id = ?",
                               (*point, error_m, db.now(), by, row[0]))
            return {"id": row[0], "name": name, "updated": True}
        new = connection.execute("INSERT INTO saved_places (name, lat, lon, error_m, at, by_whom, private, kind, details, auto_name) "
                                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                 (name, *point, error_m, db.now(), by, int(looks_private(name) if private is None else bool(private)),
                                  kind, json.dumps(details, ensure_ascii=False), int(auto_name))).lastrowid
        if radius_m is not None:
            connection.execute("UPDATE saved_places SET radius_m = ? WHERE id = ?", (min(max(float(radius_m), 10.0), 2000.0), new))
    return {"id": new, "name": name, "updated": False}


def used(connection, place_id):
    ensure(connection)
    with db.transaction(connection):
        connection.execute("UPDATE saved_places SET used = used + 1 WHERE id = ?", (int(place_id),))


def delete(connection, place_id):
    ensure(connection)
    with db.transaction(connection):
        connection.execute("DELETE FROM saved_places WHERE id = ?", (int(place_id),))


def update(connection, place_id, name=None, note=None, lat=None, lon=None, error_m=None, by="", private=None, kind=None, details=None,
           auto_name=None, radius_m=None):
    """Changes a place of one's own: its name, its note, its point, how sure, public or private, its kind and
    details, and whether its name follows its kind's rule (then the name given is not used)."""
    from .people import Refused
    ensure(connection)
    row = connection.execute("SELECT name, lat, lon, error_m, note, private, kind, details, auto_name FROM saved_places WHERE id = ?",
                             (int(place_id),)).fetchone()
    if not row:
        raise Refused("No such place.")
    kind = row[6] if kind is None else (kind if kind in placetypes.KINDS else "")
    details = placetypes.clean(kind, _details(row[7]) if details is None else details) if kind else {}
    auto = bool(kind) and bool(row[8] if auto_name is None else auto_name)
    if auto:
        name = unique_name(connection, placetypes.name(kind, details) or row[0], details, int(place_id))
    new_name = " ".join(str(row[0] if name is None else name).split())[:80]
    if not new_name:
        raise Refused("Give it a name.")
    other = connection.execute("SELECT id FROM saved_places WHERE lower(name) = lower(?) AND id != ?", (new_name, int(place_id))).fetchone()
    if other:
        raise Refused(f"Another of your places is called {new_name}.")
    point = (row[1], row[2])
    if lat is not None or lon is not None:
        try:
            point = _ok(row[1] if lat is None else lat, row[2] if lon is None else lon)
        except (TypeError, ValueError):
            point = None
        if not point:
            raise Refused("That isn't a place on Earth.")
    error_m = row[3] if error_m is None else min(max(float(error_m), 1.0), 50000.0)
    note = " ".join(str(row[4] if note is None else note).split())[:300]
    with db.transaction(connection):
        if radius_m is not None:
            connection.execute("UPDATE saved_places SET radius_m = ? WHERE id = ?", (min(max(float(radius_m), 10.0), 2000.0), int(place_id)))
        connection.execute("UPDATE saved_places SET name = ?, note = ?, lat = ?, lon = ?, error_m = ?, private = ?, at = ?, by_whom = ?, "
                           "kind = ?, details = ?, auto_name = ? WHERE id = ?",
                           (new_name, note, *point, error_m, int(row[5] if private is None else bool(private)), db.now(), by,
                            kind, json.dumps(details, ensure_ascii=False), int(auto), int(place_id)))
    return {"id": int(place_id), "name": new_name}


def export(connection, kind="tsv"):
    """Every place of one's own, to keep or to take elsewhere: as photo-tools reads them (tab-separated:
    name, latitude, longitude, how sure in metres, the note, private or public) or as JSON."""
    rows = search(connection, "", 100000)
    rows.sort(key=lambda r: r["name"].lower())
    if kind == "json":
        return json.dumps([{k: r[k] for k in ("name", "lat", "lon", "error_m", "note", "private", "kind", "details", "auto_name")} for r in rows],
                          ensure_ascii=False, indent=1)
    lines = ["# name<TAB>latitude<TAB>longitude<TAB>approximate to N metres<TAB>note<TAB>private or public<TAB>kind "
             "(photoindex saved places; edit freely; private: only the town goes into the photos)"]
    for r in rows:
        lines.append("\t".join([r["name"].replace("\t", " "), f"{r['lat']:.6f}", f"{r['lon']:.6f}", f"{r['error_m']:.0f}", r["note"].replace("\t", " "),
                                "private" if r["private"] else "public", r["kind"]]))
    return "\n".join(lines) + "\n"


def parse(text):
    """Places from a file: JSON (a list of {name, lat, lon, error_m, note}) or photo-tools' places.tsv (one a
    line: name, latitude, longitude[, metres[, note]], tab-separated; # starts a comment). [(row, problem)]"""
    text = str(text or "").lstrip("\ufeff")
    out = []
    if text.lstrip().startswith("["):
        try:
            items = json.loads(text)
        except ValueError as error:
            return [(None, f"Not JSON that can be read: {error}")]
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                out.append(item)
    else:
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            parts = line.rstrip("\r").split("\t")
            if len(parts) < 3:
                out.append({"name": parts[0], "lat": None, "lon": None})
                continue
            out.append({"name": parts[0], "lat": parts[1], "lon": parts[2], "error_m": parts[3] if len(parts) > 3 and parts[3].strip() else None,
                        "note": parts[4] if len(parts) > 4 else "", "private": parts[5] if len(parts) > 5 else None,
                        "kind": parts[6].strip() if len(parts) > 6 else ""})
    checked = []
    for item in out:
        name = " ".join(str(item.get("name") or "").split())[:80]
        try:
            point = _ok(item.get("lat"), item.get("lon"))
        except (TypeError, ValueError):
            point = None
        if not name or not point:
            checked.append((None, f"Left out: {name or 'a line with no name'} (no point that can be read)"))
            continue
        try:
            error_m = float(item["error_m"]) if item.get("error_m") not in (None, "") else 10.0
        except (TypeError, ValueError):
            error_m = 10.0
        flag = item.get("private")
        if isinstance(flag, str):
            flag = {"private": True, "yes": True, "1": True, "true": True, "public": False, "no": False, "0": False, "false": False}.get(flag.strip().lower())
        kind = str(item.get("kind") or "")
        kind = kind if kind in placetypes.KINDS else ""
        checked.append(({"name": name, "lat": point[0], "lon": point[1], "error_m": error_m, "note": str(item.get("note") or "")[:300],
                         "private": None if flag is None else bool(flag), "kind": kind,
                         "details": placetypes.clean(kind, item.get("details")) if kind else {}}, None))
    return checked


def import_(connection, text, by, dry=False):
    """Adds the places of a file; one of the same name gets the file's point and note. With dry, only says what
    it would do. {added, changed, same, problems, places}"""
    ensure(connection)
    have = {r["name"].lower(): r for r in search(connection, "", 100000)}
    added = changed = same = 0
    problems, places = [], []
    for row, problem in parse(text):
        if problem:
            problems.append(problem)
            continue
        old = have.get(row["name"].lower())
        what = "new" if not old else "same" if (abs(old["lat"] - row["lat"]) < 1e-6 and abs(old["lon"] - row["lon"]) < 1e-6
                                                and (old["note"] == row["note"] or not row["note"])
                                                and (row["private"] is None or row["private"] == old["private"])) else "changed"
        shown = row if row["private"] is not None else {**row, "private": old["private"] if old else looks_private(row["name"])}
        places.append({**shown, "what": what})
        if what == "same":
            same += 1
            continue
        if what == "new":
            added += 1
        else:
            changed += 1
        if not dry:
            done = save(connection, row["name"], row["lat"], row["lon"], row["error_m"], by, row["private"])
            if row["note"] or row["private"] is not None or row["kind"]:
                update(connection, done["id"], note=row["note"] or None, by=by, private=row["private"],
                       kind=row["kind"] or None, details=row["details"] if row["kind"] else None)
    return {"added": added, "changed": changed, "same": same, "problems": problems, "places": places}
