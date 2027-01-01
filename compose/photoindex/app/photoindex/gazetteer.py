"""Every country and its towns, on lab2, to say where a place searched is (Testville, Testland) and to complete what
is typed with the right spelling (testv → Téstville, tastville → Téstville, Arabic letters → Téstville).

From GeoNames (CC BY 4.0): every town of 1,000 people or more (cities1000, about 160,000), its region
(admin1CodesASCII) and its country (countryInfo). Fetched on lab2 from download.geonames.org once, then looked
at again once a month: only those public files are asked for, nothing of ours is sent. Until they are there,
the 34,000 towns of 15,000 people or more that come with photoindex (data/cities.tsv.gz) are used.

Kept in its own file (gazetteer.db, next to the index): made again from the files whenever they change, so
nothing in it is ever edited. A town is found by its name or one of its other names (Latin or Arabic letters),
from the start of what is typed; then by how it sounds (spelling.key); then, when nothing starts so, by the
names closest to it. The biggest towns first."""

import csv
import difflib
import gzip
import io
import logging
import os
import sqlite3
import threading
import time
import urllib.request
import zipfile

from . import spelling

log = logging.getLogger(__name__)

SITE = "https://download.geonames.org/export/dump/"
FILES = {"towns": "cities1000.zip", "regions": "admin1CodesASCII.txt", "countries": "countryInfo.txt"}
BUNDLED = os.path.join(os.path.dirname(__file__), "data", "cities.tsv.gz")
SOURCE = "GeoNames (CC BY 4.0)"
EVERY = 30 * 86400
MOST_BYTES = 60_000_000
MOST_OTHER_NAMES = 12
TIMEOUT = 120
AGENT = "photoindex (a home photo library)"
# Countries by other names people type (French, Arabic, short forms): GeoNames' list has the English ones.
COUNTRY_NAMES = {
    "usa": "United States", "us": "United States", "etats unis": "United States", "amerique": "United States",
    "uk": "United Kingdom", "royaume uni": "United Kingdom", "angleterre": "United Kingdom", "england": "United Kingdom",
    "great britain": "United Kingdom", "grande bretagne": "United Kingdom", "ecosse": "United Kingdom",
    "allemagne": "Germany", "deutschland": "Germany", "espagne": "Spain", "espana": "Spain", "italie": "Italy",
    "italia": "Italy", "maroc": "Morocco", "المغرب": "Morocco", "algerie": "Algeria", "الجزائر": "Algeria",
    "tunisie": "Tunisia", "تونس": "Tunisia", "egypte": "Egypt", "مصر": "Egypt", "belgique": "Belgium",
    "suisse": "Switzerland", "schweiz": "Switzerland", "pays bas": "Netherlands", "hollande": "Netherlands",
    "holland": "Netherlands", "turquie": "Turkey", "turkiye": "Turkey", "arabie saoudite": "Saudi Arabia",
    "السعودية": "Saudi Arabia", "ksa": "Saudi Arabia", "emirats": "United Arab Emirates", "uae": "United Arab Emirates",
    "الإمارات": "United Arab Emirates", "autriche": "Austria", "grece": "Greece", "portugal": "Portugal",
    "irlande": "Ireland", "suede": "Sweden", "norvege": "Norway", "danemark": "Denmark", "finlande": "Finland",
    "pologne": "Poland", "russie": "Russia", "chine": "China", "japon": "Japan", "coree": "South Korea",
    "inde": "India", "bresil": "Brazil", "mexique": "Mexico", "canada": "Canada", "australie": "Australia",
    "mauritanie": "Mauritania", "senegal": "Senegal", "libye": "Libya", "liban": "Lebanon", "jordanie": "Jordan",
    "syrie": "Syria", "irak": "Iraq", "qatar": "Qatar", "koweit": "Kuwait", "oman": "Oman", "yemen": "Yemen",
    "cote d ivoire": "Ivory Coast", "afrique du sud": "South Africa", "tchequie": "Czechia", "hongrie": "Hungary",
    "roumanie": "Romania", "croatie": "Croatia", "thailande": "Thailand", "indonesie": "Indonesia", "malaisie": "Malaysia",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS towns (id INTEGER PRIMARY KEY, name TEXT NOT NULL, region TEXT NOT NULL, country TEXT NOT NULL,
    lat REAL NOT NULL, lon REAL NOT NULL, people INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS names (key TEXT NOT NULL, sound TEXT NOT NULL, bones TEXT NOT NULL, town INTEGER NOT NULL, own INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS countries (name TEXT PRIMARY KEY, code TEXT NOT NULL, key TEXT NOT NULL, towns INTEGER NOT NULL,
    lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS about (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""
INDEXES = """
CREATE INDEX IF NOT EXISTS names_key ON names (key);
CREATE INDEX IF NOT EXISTS names_sound ON names (sound);
CREATE INDEX IF NOT EXISTS names_bones ON names (bones);
CREATE INDEX IF NOT EXISTS towns_country ON towns (country, people);
"""


def _key(text):
    """A name as compared from its start: plain, no spaces (sidi slimane = sidislimane)."""
    return spelling.plain(text).replace(" ", "")


def _sound(text):
    return "".join(spelling.key(w) for w in spelling.plain(text).split())


ARTICLES = ("el", "al", "le", "la", "les", "los", "las", "the", "ad", "ar", "as", "at", "an", "ain")


def _without_article(name):
    """A name without its first word when that is an article: El Harhoura → Harhoura (found from either)."""
    words = spelling.plain(name).split()
    return " ".join(words[1:]) if len(words) > 1 and words[0] in ARTICLES else ""


def _bones(text):
    return "".join(spelling.bones(w) for w in spelling.plain(text).split())


def _latin_or_arabic(name):
    return all(ord(c) < 0x0250 or "\u0600" <= c <= "\u06ff" or c in " -'’." for c in name)


def _fill(connection, towns, countries, about):
    """The file made again from towns [(name, region, country, lat, lon, people, [other names])]."""
    connection.executescript("DROP TABLE IF EXISTS towns; DROP TABLE IF EXISTS names; DROP TABLE IF EXISTS countries;"
                             "DROP TABLE IF EXISTS about;" + SCHEMA)
    count, middle = {}, {}
    names = []
    rows = []
    for i, (name, region, country, lat, lon, people, others) in enumerate(towns, 1):
        rows.append((i, name, region, country, lat, lon, people))
        count[country] = count.get(country, 0) + 1
        if country not in middle or middle[country][2] < people:
            middle[country] = (lat, lon, people)
        seen = set()
        plain_others = [(_without_article(name), 1)] + [(o, 0) for o in others] + [(_without_article(o), 0) for o in others]
        for other, own in [(name, 1)] + [x for x in plain_others if x[0]]:
            k = _key(other)
            if len(k) < 2 or k in seen:
                continue
            seen.add(k)
            names.append((k, _sound(other), _bones(other), i, own))
    connection.executemany("INSERT INTO towns VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    connection.executemany("INSERT INTO names VALUES (?, ?, ?, ?, ?)", names)
    connection.executemany("INSERT INTO countries VALUES (?, ?, ?, ?, ?, ?)",
                           [(c, countries.get(c, ""), _key(c), n, middle[c][0], middle[c][1]) for c, n in count.items()])
    connection.executemany("INSERT INTO about VALUES (?, ?)", list(about.items()))
    connection.executescript(INDEXES)
    connection.commit()


def _bundled():
    with gzip.open(BUNDLED, "rt", encoding="utf-8") as file:
        for line in file:
            name, country, lat, lon, population, *more = line.rstrip("\n").split("\t")
            others = [o for o in (more[0].split("|") if more and more[0] else []) if _latin_or_arabic(o)][:MOST_OTHER_NAMES]
            yield name, "", country, float(lat), float(lon), int(population) * 1000, others


def towns_of(cities_zip, regions_text, countries_text):
    """GeoNames' files read: (towns, {country: code})."""
    countries, codes = {}, {}
    for line in countries_text.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        cols = line.split("\t")
        if len(cols) > 4:
            codes[cols[0]] = cols[4].strip()
            countries[cols[4].strip()] = cols[0]
    regions = {}
    for line in regions_text.splitlines():
        cols = line.split("\t")
        if len(cols) >= 2:
            regions[cols[0]] = cols[1]
    with zipfile.ZipFile(io.BytesIO(cities_zip)) as z:
        data = z.read(next(n for n in z.namelist() if n.endswith(".txt"))).decode("utf-8")
    towns = []
    for cols in csv.reader(io.StringIO(data), delimiter="\t", quoting=csv.QUOTE_NONE):
        if len(cols) < 15 or cols[8] not in codes:
            continue
        others = [o for o in cols[3].split(",") if o and _latin_or_arabic(o) and len(o) >= 3]
        # Its Arabic names (a few) and its Latin ones: a long list's Arabic ones come last in GeoNames.
        arabic = [o for o in others if spelling.arabic(o)][:3]
        latin = [o for o in others if not spelling.arabic(o)]
        if cols[2] and cols[2] != cols[1]:
            latin.insert(0, cols[2])
        towns.append((cols[1], regions.get(f"{cols[8]}.{cols[10]}", ""), codes[cols[8]], float(cols[4]), float(cols[5]),
                      int(cols[14] or 0), arabic + latin[:MOST_OTHER_NAMES - len(arabic)]))
    return towns, countries


def _get(url, timeout=TIMEOUT):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as answer:  # noqa: S310 - a fixed https site
        data = answer.read(MOST_BYTES + 1)
    if len(data) > MOST_BYTES:
        raise ValueError(f"{url}: bigger than expected")
    return data


class Gazetteer:
    """The file, opened read-only per question; made from the bundled towns at once when missing."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self._countries = None

    def _ready(self):
        with self.lock:
            if not os.path.exists(self.path):
                made = self.path + ".new"
                if os.path.exists(made):
                    os.remove(made)
                c = sqlite3.connect(made)
                try:
                    _fill(c, list(_bundled()), {}, {"source": SOURCE, "towns": "bundled", "checked": "0"})
                finally:
                    c.close()
                os.replace(made, self.path)
                self._countries = None

    def _open(self):
        self._ready()
        c = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        return c

    def about(self):
        c = self._open()
        try:
            out = dict(c.execute("SELECT k, v FROM about").fetchall())
            out["count"] = c.execute("SELECT COUNT(*) FROM towns").fetchone()[0]
            return out
        finally:
            c.close()

    def countries(self, q=""):
        """Every country ({name, code, towns, lat, lon}), the most towns first; with q, those named so, else the
        closest names (allemagne → Germany)."""
        if self._countries is None:
            c = self._open()
            try:
                self._countries = [dict(r) for r in c.execute("SELECT name, code, key, towns, lat, lon FROM countries ORDER BY towns DESC")]
            finally:
                c.close()
        every = self._countries
        k = _key(q)
        if not k:
            return [dict(x) for x in every]
        alias = {_key(a): n for a, n in COUNTRY_NAMES.items()}
        named = {alias[a] for a in alias if a.startswith(k) and (len(k) >= 3 or a == k)}
        starts = [x for x in every if x["name"] in named or x["key"].startswith(k) or x["code"].lower() == k]
        inside = [x for x in every if k in x["key"] and x not in starts]
        found = starts + inside
        if not found:
            close = difflib.get_close_matches(k, [x["key"] for x in every], n=5, cutoff=0.55)
            found = [x for name in close for x in every if x["key"] == name]
        return [dict(x) for x in found]

    def towns(self, q, country="", limit=8):
        """The towns named so (from the start of a name or of another name), in the country given: the biggest
        first; then by sound; then the closest names. [{id, name, region, country, lat, lon, people, as}]."""
        k, sound = _key(q), _sound(q)
        if len(k) < 1:
            return []
        c = self._open()
        try:
            where = " AND t.country = ?" if country else ""
            args = (country,) if country else ()
            out, seen = [], set()

            def take(rows, how):
                for r in rows:
                    if r["id"] in seen or len(out) >= limit:
                        continue
                    seen.add(r["id"])
                    t = dict(r)
                    t["as"] = how if how != "name" or not r["own"] else ""
                    out.append(t)

            sql = ("SELECT t.*, MAX(n.own) AS own, MAX(n.key = ? AND n.own) AS exact FROM names n JOIN towns t ON t.id = n.town "
                   "WHERE n.{col} >= ? AND n.{col} < ?{where} GROUP BY t.id ORDER BY exact DESC, t.people DESC LIMIT ?")
            take(c.execute(sql.format(col="key", where=where), (k, k, k + "\uffff", *args, limit * 3)).fetchall(), "name")
            if spelling.arabic(q) and len(out) < limit:  # Arabic typed, the town written in Latin: on their consonants
                b = _bones(q)
                if len(b) >= 2:
                    take(c.execute(sql.format(col="bones", where=where).replace("MAX(n.key = ? AND n.own)", "MAX(n.bones = ? AND n.own)"),
                                   (b, b, b + "\uffff", *args, limit * 3)).fetchall(), "sound")
            if len(out) < limit and len(sound) >= 4:
                take(c.execute(sql.format(col="sound", where=where), (k, sound, sound + "\uffff", *args, limit * 3)).fetchall(), "sound")
            if not out and len(k) >= 3:
                # A town's own name first: another name ("London Borough of Brent") only when no own name is close.
                rows = c.execute(f"SELECT n.key, n.own, t.* FROM names n JOIN towns t ON t.id = n.town WHERE n.key >= ? AND n.key < ?{where}",
                                 (k[0], k[0] + "\uffff", *args)).fetchall()
                keys = {}
                for r in rows:
                    keys.setdefault(r["key"][:len(k) + 2], []).append(r)
                own = {name: rs for name, rs in keys.items() if any(r["own"] for r in rs)}
                close = difflib.get_close_matches(k, list(own), n=limit * 2, cutoff=0.7) or difflib.get_close_matches(k, list(keys), n=limit * 2, cutoff=0.7)
                keys = {name: [r for r in rs if r["own"]] or rs for name, rs in keys.items()}
                ratio = {name: round(difflib.SequenceMatcher(None, k, name).ratio(), 1) for name in close}
                best = sorted((r for name in close for r in keys[name]), key=lambda r: (-ratio[r["key"][:len(k) + 2]], -r["people"]))
                take([dict(r, own=1) for r in best], "close")
            for t in out:
                t.pop("own", None)
                t.pop("exact", None)
                t.pop("key", None)
            return out
        finally:
            c.close()

    def town(self, town_id):
        c = self._open()
        try:
            r = c.execute("SELECT * FROM towns WHERE id = ?", (town_id,)).fetchone()
            return dict(r) if r else None
        finally:
            c.close()

    def refresh(self, get=_get, force=False):
        """GeoNames' files fetched and the file made again from them, once a month (at most): {done, towns}."""
        try:
            checked = float(self.about().get("checked") or 0)
        except sqlite3.Error:
            checked = 0
        if not force and time.time() - checked < EVERY:
            return {"done": False}
        data = {k: get(SITE + name) for k, name in FILES.items()}
        towns, codes = towns_of(data["towns"], data["regions"].decode("utf-8"), data["countries"].decode("utf-8"))
        if len(towns) < 50000 and not force:
            raise ValueError(f"only {len(towns)} towns in GeoNames' file")
        made = self.path + ".new"
        if os.path.exists(made):
            os.remove(made)
        c = sqlite3.connect(made)
        try:
            _fill(c, towns, codes, {"source": SOURCE, "towns": "cities1000", "checked": str(time.time())})
        finally:
            c.close()
        with self.lock:
            os.replace(made, self.path)
            self._countries = None
        return {"done": True, "towns": len(towns)}


def keep_fresh(gazetteer, stop):
    """In the background: GeoNames' files fetched once a month (first ten minutes after a start). A failure is
    tried again the next day; the towns kept stay meanwhile."""
    if stop.wait(600):
        return
    while True:
        try:
            done = gazetteer.refresh()
            if done.get("done"):
                log.info("towns: %s from GeoNames", done["towns"])
        except Exception:  # noqa: BLE001 - tried again tomorrow
            log.exception("towns from GeoNames")
        if stop.wait(86400):
            return
