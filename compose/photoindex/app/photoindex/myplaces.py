"""Places of one's own (home, the grandparents' house, a mosque the map doesn't name), and points pasted.

  - Saved places: a name and a point, kept here (saved_places), found by typing their name the next time a
    photo's place is set, so "House …" is one click.
  - A point pasted: the coordinates in what was pasted are read. Plain numbers (48.858370, 2.294481, or in
    degrees, minutes and seconds), and the links of map sites: Google Maps (…/@48.85,2.29,17z, …!3d48.85!4d2.29,
    ?q=48.85,2.29), OpenStreetMap (?mlat=…&mlon=…, #map=17/48.85/2.29), Apple Maps (?ll= or ?q=), geo: links.
    A short link (maps.app.goo.gl/…, goo.gl/maps/…) holds no point: it is opened once at Google (only that
    link is sent) to read where it leads.
"""

import re
import urllib.error
import urllib.parse
import urllib.request

from . import db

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


class Problem(Exception):
    """Said to the page: why the point couldn't be read."""


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)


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
    rows = connection.execute("SELECT id, name, lat, lon, error_m, used FROM saved_places ORDER BY used DESC, name").fetchall()
    out = [{"id": r[0], "name": r[1], "lat": r[2], "lon": r[3], "error_m": r[4], "used": r[5]} for r in rows
           if all(w in _plain(r[1]) for w in words)]
    return out[:limit]


def save(connection, name, lat, lon, error_m, by):
    """A place of one's own, or a new point for one of that name."""
    from .people import Refused
    ensure(connection)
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
        row = connection.execute("SELECT id FROM saved_places WHERE lower(name) = lower(?)", (name,)).fetchone()
        if row:
            connection.execute("UPDATE saved_places SET lat = ?, lon = ?, error_m = ?, at = ?, by_whom = ? WHERE id = ?",
                               (*point, error_m, db.now(), by, row[0]))
            return {"id": row[0], "name": name, "updated": True}
        new = connection.execute("INSERT INTO saved_places (name, lat, lon, error_m, at, by_whom) VALUES (?, ?, ?, ?, ?, ?)",
                                 (name, *point, error_m, db.now(), by)).lastrowid
    return {"id": new, "name": name, "updated": False}


def used(connection, place_id):
    ensure(connection)
    with db.transaction(connection):
        connection.execute("UPDATE saved_places SET used = used + 1 WHERE id = ?", (int(place_id),))


def delete(connection, place_id):
    ensure(connection)
    with db.transaction(connection):
        connection.execute("DELETE FROM saved_places WHERE id = ?", (int(place_id),))
