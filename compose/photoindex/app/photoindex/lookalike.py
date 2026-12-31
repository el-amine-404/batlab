"""Where a photo with no place was taken, by its look: compared with every public photo of its town that says
where it was taken (Wikimedia Commons' geotagged photos), with SigLIP 2 (models.Looks), on lab2.

Asked only when told (a button). Commons is sent the town's point, never the photo. Its photos come back at
330 px, are described once and kept (commons_pictures), so the next photo of that town costs nothing. The
public photos closest in look are grouped by where they were taken (within 75 m), and each group is named from
lab2's map (the fort, the viewpoint there) and from Wikipedia's article there, if there is one.

A helper to check by eye, never an answer: measured 2026-12-31 on 239 of the library's photos whose place is
known, only 17 % had a public photo taken within 150 m, and the first place shown was right for about a fifth
of those; no score cut-off made it right even half the time (README.md, Where by its look). It works for a
landmark seen from where its public photos were taken (a fort, a viewpoint); a home or a café has none."""

import concurrent.futures
import datetime
import difflib
import io
import math
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
from PIL import Image

from . import db, lookup, nearby

SCHEMA = """
CREATE TABLE IF NOT EXISTS commons_pictures (
    page_id   INTEGER PRIMARY KEY,
    title     TEXT NOT NULL,
    lat       REAL NOT NULL,
    lon       REAL NOT NULL,
    thumb     TEXT NOT NULL DEFAULT '',
    vector    BLOB,                 -- 768 float16, of length 1; NULL: its picture couldn't be had
    at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS commons_pictures_at ON commons_pictures (lat, lon);
CREATE TABLE IF NOT EXISTS commons_areas (
    key       TEXT PRIMARY KEY,     -- the point asked, to 0.02 degree (about 2 km)
    lat       REAL NOT NULL,
    lon       REAL NOT NULL,
    files     INTEGER NOT NULL,
    reach_m   REAL NOT NULL DEFAULT 10000,  -- how far its photos reach: less than 10 km where there are more than 500
    at        TEXT NOT NULL
);
"""
AREA_M = 10000        # Commons' widest search round a point
AREA_FILES = 500      # and the most it gives at once (the nearest first)
FRESH_DAYS = 90
GROUP_M = 75          # public photos taken within this of the best one are of one place
SHOWN = 4             # pictures shown of each place
PLACES = 5
# How close in look (cosine of SigLIP 2's vectors) a public photo must be to count as alike; less than 0.08
# under it, none is shown. Not a sign of the right place (README.md, Where by its look).
ALIKE = 0.70
NAMED_M = 150         # what lab2's map and Wikipedia name round a place found
FETCHING = 4         # pictures fetched at once
WIDTH = 330           # one of Wikimedia's usual thumbnail widths (kept ready by its servers)
# What the map's kinds are as a kind of place of one's own (placetypes): kind, what.
MAP_KINDS = {"fort": ("landmark", "castle"), "castle": ("landmark", "castle"), "museum": ("landmark", "museum"),
             "place_of_worship": ("landmark", "mosque"), "monument": ("landmark", "monument"),
             "memorial": ("landmark", "monument"), "archaeological_site": ("landmark", "ruins"), "ruins": ("landmark", "ruins"),
             "lighthouse": ("landmark", "tower"), "tower": ("landmark", "tower"), "attraction": ("landmark", "other"),
             "viewpoint": ("nature", "viewpoint"), "beach": ("nature", "beach"), "park": ("nature", "park"),
             "garden": ("nature", "park"), "cape": ("nature", "viewpoint"), "peak": ("nature", "mountain"),
             "square": ("street", ""), "pedestrian": ("street", "")}


def ensure(connection):
    connection.executescript(SCHEMA)
    if "reach_m" not in {r[1] for r in connection.execute("PRAGMA table_info(commons_areas)")}:
        connection.execute("ALTER TABLE commons_areas ADD COLUMN reach_m REAL NOT NULL DEFAULT 10000")


def metres(lat1, lon1, lat2, lon2):
    return math.hypot((lat2 - lat1) * 111320, (lon2 - lon1) * 111320 * math.cos(math.radians((lat1 + lat2) / 2)))


def area_key(lat, lon):
    return f"{round(lat / 0.02) * 0.02:.2f},{round(lon / 0.02) * 0.02:.2f}"


def fresh(connection, lat, lon):
    """Whether the public photos round this point were fetched in the last 90 days."""
    ensure(connection)
    row = connection.execute("SELECT at FROM commons_areas WHERE key = ?", (area_key(lat, lon),)).fetchone()
    return bool(row) and _age_days(row[0]) < FRESH_DAYS


def _age_days(stamp):
    try:
        then = datetime.datetime.fromisoformat(stamp)
    except ValueError:
        return 1e9
    now = datetime.datetime.now(then.tzinfo) if then.tzinfo else datetime.datetime.now()
    return (now - then).total_seconds() / 86400


def fetch(connection, lat, lon, looks, get=lookup._get, picture=None, progress=lambda done, of, text: None, cool=lambda: None):
    """The public photos round a point (Commons, up to 500, the nearest first), each described once and kept.
    Sends Commons only the point. Returns how many there are round it. cool(): waits while lab2 is too hot."""
    ensure(connection)
    progress(0, 0, "Asking Wikimedia Commons which public photos were taken round there")
    found = get(lookup.COMMONS, {"action": "query", "format": "json", "list": "geosearch", "gscoord": f"{lat:.4f}|{lon:.4f}",
                                 "gsradius": str(AREA_M), "gsnamespace": "6", "gslimit": str(AREA_FILES)})
    if "error" in found or "query" not in found:  # "too busy": said, and nothing kept as if there were none
        raise lookup.Unreachable("Wikimedia Commons is busy just now: try again in a minute.")
    files = found["query"].get("geosearch") or []
    reach = float(files[-1].get("dist", AREA_M)) if len(files) >= AREA_FILES else float(AREA_M)
    known = {r[0] for r in connection.execute("SELECT page_id FROM commons_pictures WHERE page_id IN (%s)" % ",".join("?" * len(files)),
                                              [int(f["pageid"]) for f in files])} if files else set()
    new = [f for f in files if int(f["pageid"]) not in known]
    done = 0
    for start in range(0, len(new), 50):
        batch = new[start:start + 50]
        info = get(lookup.COMMONS, {"action": "query", "format": "json", "prop": "imageinfo", "iiprop": "url|mime",
                                    "iiurlwidth": str(WIDTH), "pageids": "|".join(str(f["pageid"]) for f in batch)})
        if "error" in info:
            raise lookup.Unreachable("Wikimedia Commons is busy just now: try again in a minute.")
        pages = (info.get("query") or {}).get("pages") or {}
        rows = []
        for f in batch:
            ii = ((pages.get(str(f["pageid"])) or {}).get("imageinfo") or [{}])[0]
            thumb = ii.get("thumburl") or "" if str(ii.get("mime", "")).startswith("image/") else ""
            rows.append((int(f["pageid"]), str(f.get("title") or ""), float(f["lat"]), float(f["lon"]), thumb))

        def one(row):
            if not row[4]:
                return None
            try:
                data = (picture or _picture)(row[4])
                return Image.open(io.BytesIO(data)).convert("RGB") if data else None
            except (lookup.Unreachable, OSError, ValueError):
                return None
        with concurrent.futures.ThreadPoolExecutor(FETCHING) as pool:  # a few at once: Wikimedia's own advice is "a few"
            images = list(pool.map(one, rows))
        done += len(batch)
        progress(done, len(new), f"Fetching the public photos taken round there ({done} of {len(new)}, once for this town)")
        have = [i for i, im in enumerate(images) if im is not None]
        vectors = {}
        cool()
        for s in range(0, len(have), 16):
            part = have[s:s + 16]
            for i, v in zip(part, looks.describe([images[i] for i in part])):
                vectors[i] = v.astype(np.float16).tobytes()
        with db.transaction(connection):
            connection.executemany("INSERT OR REPLACE INTO commons_pictures (page_id, title, lat, lon, thumb, vector, at) "
                                   "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                   [(*r, vectors.get(i), db.now()) for i, r in enumerate(rows)])
    with db.transaction(connection):
        connection.execute("INSERT OR REPLACE INTO commons_areas (key, lat, lon, files, reach_m, at) VALUES (?, ?, ?, ?, ?, ?)",
                           (area_key(lat, lon), lat, lon, len(files), reach, db.now()))
    return len(files)


def _picture(url):
    """A Commons thumbnail's bytes (not kept: the page shows it through /shown/picture, which keeps its own)."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in lookup.PICTURES:
        return None
    request = urllib.request.Request(url, headers={"User-Agent": lookup.AGENT})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=lookup.TIMEOUT) as response:
                return response.read(600_000)
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt:
                raise lookup.Unreachable(str(error.code)) from error
            time.sleep(2)
        except OSError as error:
            raise lookup.Unreachable(error.__class__.__name__) from error
    return None


VISIT_S = 600         # the folder's photos taken within 10 minutes of it: the same visit, looked at with it


def _when(text):
    try:
        return datetime.datetime.strptime(str(text)[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def visit(connection, file_id, most=5):
    """The photos of its folder taken within 10 minutes of it (the nearest in time first, at most 5): the same
    visit, so the place is seen from more sides. [] when it has no date."""
    row = connection.execute("SELECT f.path, m.date_taken FROM files f LEFT JOIN meta m ON m.file_id = f.id WHERE f.id = ?",
                             (int(file_id),)).fetchone()
    when = _when(row[1]) if row else None
    if when is None:
        return []
    folder = row[0].rsplit("/", 1)[0] + "/"
    # The folder's photos only, not those of folders inside it (the next / after it).
    mates = connection.execute("SELECT f.id, m.date_taken FROM files f JOIN meta m ON m.file_id = f.id WHERE f.present = 1 "
                               "AND f.kind = 'photo' AND f.id != ? AND f.path >= ? AND f.path < ? AND instr(substr(f.path, ?), '/') = 0",
                               (int(file_id), folder, folder[:-1] + "0", len(folder) + 1)).fetchall()
    near = []
    for mate_id, taken in mates:
        then = _when(taken)
        if then is not None and abs((then - when).total_seconds()) <= VISIT_S:
            near.append((abs((then - when).total_seconds()), mate_id))
    return [m for _, m in sorted(near)[:most]]


def views(image):
    """The photo as it is, and its middle square: the place is often in the middle, and a squashed wide photo
    hides it (SigLIP 2 sees 256 x 256)."""
    w, h = image.size
    side = min(w, h)
    middle = image.crop(((w - side) // 2, (h - side) // 2, (w - side) // 2 + side, (h - side) // 2 + side))
    return [image, middle]


def match(connection, vectors, lat, lon, radius_m=AREA_M, places=PLACES, skip_m=None):
    """The places the photo looks like, the most alike first: [{lat, lon, score, alike (how many of its public
    photos are close), pictures: [{title, page, thumb, score, metres}]}]. vectors: the photo's (views()).
    skip_m: (lat, lon, metres): public photos taken within that of a point left out (for the measurement only)."""
    ensure(connection)
    dlat = radius_m / 111320
    dlon = radius_m / (111320 * max(math.cos(math.radians(lat)), 0.01))
    rows = connection.execute("SELECT page_id, title, lat, lon, thumb, vector FROM commons_pictures WHERE vector IS NOT NULL "
                              "AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
                              (lat - dlat, lat + dlat, lon - dlon, lon + dlon)).fetchall()
    if not rows:
        return []
    matrix = np.stack([np.frombuffer(r[5], np.float16) for r in rows]).astype(np.float32)
    scores = (np.asarray(vectors, np.float32) @ matrix.T).max(axis=0)
    order = np.argsort(-scores)
    groups = []
    for k in order[:200]:
        r, s = rows[k], float(scores[k])
        if s < ALIKE - 0.08:
            break
        if skip_m and metres(r[2], r[3], skip_m[0], skip_m[1]) < skip_m[2]:
            continue
        home = next((g for g in groups if metres(g["lat"], g["lon"], r[2], r[3]) <= GROUP_M), None)
        item = {"title": r[1].removeprefix("File:"), "page": f"https://commons.wikimedia.org/wiki/{urllib.parse.quote(r[1].replace(' ', '_'), safe=':/')}",
                "thumb": r[4], "score": round(s, 3), "metres": 0, "lat": r[2], "lon": r[3]}
        if home is None:
            if len(groups) >= places:
                continue
            groups.append({"lat": r[2], "lon": r[3], "score": round(s, 3), "alike": 0, "pictures": [item]})
            home = groups[-1]
        elif len(home["pictures"]) < SHOWN:
            item["metres"] = round(metres(home["lat"], home["lon"], r[2], r[3]))
            home["pictures"].append(item)
        if s >= ALIKE:
            home["alike"] += 1
    return groups


def name_on_map(archive, lat, lon):
    """What lab2's map names round a place found, the nearest first: [{name, about, kind, metres, place_kind, what}]."""
    if archive is None:
        return []
    found = sorted(nearby.from_map(archive, lat, lon, radius=NAMED_M), key=lambda f: f["metres"])
    out, seen = [], set()
    for f in found:
        if not f["name"] or f["name"].lower() in seen:
            continue
        seen.add(f["name"].lower())
        kind, what = MAP_KINDS.get(f.get("kind", ""), ("", ""))
        out.append({"name": f["name"], "about": f["about"], "metres": f["metres"], "lat": f["lat"], "lon": f["lon"],
                    "place_kind": kind, "what": what, "url": f["url"]})
    # A landmark first (the fort beats the café beside it), then the nearest.
    out.sort(key=lambda f: (not f["place_kind"] or f["place_kind"] == "street", f["metres"]))
    return out[:5]


def name_online(lat, lon, get=lookup._get):
    """Wikipedia's articles about places within 150 m (sending only the point): [{title, url, about, qid, metres}]."""
    found = get(lookup.WIKIPEDIA, {"action": "query", "format": "json", "list": "geosearch", "gscoord": f"{lat:.5f}|{lon:.5f}",
                                   "gsradius": str(NAMED_M), "gslimit": "3"})
    pages = (found.get("query") or {}).get("geosearch") or []
    if not pages:
        return []
    more = get(lookup.WIKIPEDIA, {"action": "query", "format": "json", "prop": "extracts|pageprops|info", "exintro": "1",
                                  "explaintext": "1", "exsentences": "2", "ppprop": "wikibase_item", "inprop": "url",
                                  "pageids": "|".join(str(p["pageid"]) for p in pages)})
    info = (more.get("query") or {}).get("pages") or {}
    out = []
    for p in pages:
        page = info.get(str(p["pageid"])) or {}
        out.append({"title": p.get("title", ""), "url": page.get("fullurl", ""), "about": _first_lines(page.get("extract") or ""),
                    "qid": (page.get("pageprops") or {}).get("wikibase_item", ""), "metres": round(p.get("dist", 0))})
    return out


def _plain(name):
    """A name to compare: no accents, case, articles (al, el, the, de, la) or signs."""
    folded = unicodedata.normalize("NFKD", name.lower())
    words = re.findall(r"[^\W\d_]+|\d+", "".join(ch for ch in folded if not unicodedata.combining(ch)))
    return " ".join(w for w in words if w not in ("al", "el", "the", "de", "la", "le", "of", "du", "des"))


def same_name(a, b):
    """Two spellings of one name (Borj Testel, Borj El Testeli): nearly the same letters once plain."""
    x, y = _plain(a), _plain(b)
    if not x or not y:
        return False
    return x == y or difflib.SequenceMatcher(None, x, y).ratio() >= 0.85


def choices_of(place):
    """The names it may have, the likeliest first, each with what it is and its own note: the map's within 100 m
    (a landmark first; with its Wikipedia article when one of nearly the same name is there), then Wikipedia's
    articles within 120 m that no map name is. [{name, source, place_kind, what, about, metres, lat, lon, wikipedia, note}]"""
    wikis = [w for w in place.get("wikipedia", []) if w["metres"] <= NAMED_M]
    out, used = [], set()
    for m in place.get("map", []):
        if m["metres"] > 100 or any(same_name(m["name"], c["name"]) for c in out):
            continue
        wiki = next((w for w in wikis if same_name(w["title"], m["name"])), None)
        if wiki:
            used.add(wiki["title"])
        out.append({"name": m["name"], "source": "map", "place_kind": m["place_kind"], "what": m["what"], "about": m["about"],
                    "metres": m["metres"], "lat": m["lat"], "lon": m["lon"], "wikipedia": wiki})
    for w in wikis:
        if w["title"] in used or w["metres"] > 120 or any(same_name(w["title"], c["name"]) for c in out):
            continue
        out.append({"name": w["title"], "source": "wikipedia", "place_kind": "", "what": "", "about": "",
                    "metres": w["metres"], "lat": place["lat"], "lon": place["lon"], "wikipedia": w})
    best = (place.get("pictures") or [None])[0]
    for choice in out:
        choice["note"] = note_for(choice, best["page"] if best else "")
    return out


def names_of(place):
    """Its names, the likeliest first (choices_of)."""
    return [c["name"] for c in place.get("choices") or choices_of(place)]


def merged(places):
    """Places of the same name made one (a landmark's public photos are taken from all round it: the tower from
    its foot and from the bridge before it): the first keeps its point, gets the others' pictures and counts."""
    out, by_name = [], {}
    for place in places:
        names = names_of(place)
        home = by_name.get(names[0]) if names else None
        if home is None:
            out.append(place)
            if names:
                by_name[names[0]] = place
            continue
        home["alike"] += place["alike"]
        home["pictures"] = (home["pictures"] + place["pictures"])[:SHOWN]
        home["wikipedia"] = home["wikipedia"] or place["wikipedia"]
    return out


def _first_lines(text):
    """Wikipedia's first lines without the pronunciation and other names in brackets after the name."""
    return re.sub(r"\s*\([^()]*\)", "", text, count=1).strip()


def _sentences(text, room):
    """As many whole sentences of text as fit in room (the first one cut at a word if even it is too long)."""
    text = " ".join(text.split())
    if len(text) <= room:
        return text
    parts = re.split(r"(?<=[.!?])\s+", text)
    kept = ""
    for part in parts:
        if len(kept) + len(part) + 1 > room:
            break
        kept = f"{kept} {part}".strip()
    return kept or text[:room - 1].rsplit(" ", 1)[0] + "…"


def note_for(choice, found_by=""):
    """The note a name chosen gets, about that place only, one line of at most 300 characters (links never cut):
    what Wikipedia's article of that name says of it and its link; with no article, what the map says it is and
    the public photo it was found by. Nothing about the places round it."""
    wiki = choice.get("wikipedia")
    if wiki:
        link = f"Wikipedia: {wiki['url']}" if wiki.get("url") else ""
        about = _sentences(wiki.get("about") or "", 300 - len(link) - 1) if 300 - len(link) > 40 else ""
        return " ".join(x for x in (about, link) if x)
    what = f"{choice['about']} (OpenStreetMap)." if choice.get("about") else ""
    link = f"Matching public photo: {found_by}" if found_by else ""
    return " ".join(x for x in (what, link) if x)[:300] if len(what) + len(link) < 300 else link[:300]


class Jobs:
    """One photo looked at a time (the town's public photos may take a few minutes the first time); each photo's
    last answer kept a while, for the page to come back to."""

    KEEP_S = 3600

    def __init__(self, work):
        self.work, self.lock, self.state, self.busy = work, threading.Lock(), {}, None

    def get(self, file_id):
        with self.lock:
            state = self.state.get(file_id)
            return dict(state) if state else {"state": "none"}

    def start(self, file_id, **args):
        with self.lock:
            if self.busy is not None and self.busy != file_id:
                return None
            if self.busy == file_id:
                return dict(self.state[file_id])
            for k in [k for k, v in self.state.items() if v.get("ended", 1e18) < time.time() - self.KEEP_S]:
                del self.state[k]
            self.busy = file_id
            self.state[file_id] = {"state": "working", "step": "Starting", "done": 0, "of": 0}
            threading.Thread(target=self._run, args=(file_id, args), name="lookalike", daemon=True).start()
            return dict(self.state[file_id])

    def _progress(self, file_id):
        def say(done, of, text):
            with self.lock:
                self.state[file_id].update(done=done, of=of, step=text)
        return say

    def _run(self, file_id, args):
        try:
            result = self.work(file_id, self._progress(file_id), **args)
            ended = {"state": "done", "result": result}
        except Exception as error:  # noqa: BLE001 (said on the page, and the next one can start)
            ended = {"state": "failed", "problem": str(error) or error.__class__.__name__}
        with self.lock:
            self.state[file_id] = {**ended, "ended": time.time()}
            self.busy = None
