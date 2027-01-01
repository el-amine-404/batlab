"""Places for whole folders: the folders where no photo or video says where it was taken, each with what is known
of where it was (best first), to set for the whole folder with one press.

What is tried, in this order, and how each did when tried on the 122 folders whose photos all have a place
(their place hidden, then guessed; measured 2027-01-01):
  - saved:   the folder's name has all the words of one of your places' names (but a town's name: "Home in
             Testville" is no guess for a trip to Testville): that place.
  - others:  the photos with a place in the other folders of its parent folder (the nearest one up that has 3 or
             more, never the theme alone): their middle. Spread within 1 km: within 1 km of the truth 9 times in
             10 (63 folders); spread 1 to 10 km: its town (within 5 km 86 %).
  - town:    a folder named after a town (the whole name, a date or a number before it left out; GeoNames' towns
             of 15,000 people or more, in the country of a folder above when one is named after a country): the town, about 5 km
             (within 15 km 94 %, 63 folders). A word of a name alone (Ain, Dar…) found towns 1,600 km away: not used.
  - home:    one of your homes with the years lived there (From, Until) and the folder's photos all from those
             years, in a theme of life at home (family, birthdays, New Year's Eve, selfies…): a guess to look at
             first (most photos at home carry no GPS, so none could be tried).
  - day:     photos taken the same days in other folders, within 1 km of each other: right about half the time, so
             only a hint to look at.
Nothing is set here: web.py sets what is pressed (taken.set_place), one change in the History per folder."""

import collections
import re
import statistics

from . import dashboard, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS folder_place_skip (
    folder  TEXT PRIMARY KEY,   -- skipped by hand: shown last, under Skipped
    at      TEXT NOT NULL
);
"""


def ensure(connection):
    connection.executescript(SCHEMA)


def skipped(connection):
    ensure(connection)
    return {r[0] for r in connection.execute("SELECT folder FROM folder_place_skip")}


def skip(connection, folder, back=False):
    ensure(connection)
    with db.transaction(connection):
        if back:
            connection.execute("DELETE FROM folder_place_skip WHERE folder = ?", (folder,))
        else:
            connection.execute("INSERT OR REPLACE INTO folder_place_skip (folder, at) VALUES (?, ?)", (folder, db.now()))

LIKELY, CHECK = "likely", "check"
GENERIC = {"home", "house", "in", "the", "de", "la", "le", "of", "and", "al", "el", "my", "our", "des", "du"}
HOME_LIFE = ("01_FAMILY", "02_BIRTHDAYS", "04_RELIGION", "05_NEW_YEARS_EVE", "07_RELATIVES", "08_FRIENDS", "09_ME", "13_OLD_PHOTOS")
DATE = re.compile(r"\d{4}(-\d\d){0,2}")
km = dashboard.distance_km


def words(text):
    return [w for w in re.split(r"[^a-z0-9]+", dashboard.plain_name(text).replace(" ", "_")) if w]


def _middle(points):
    return statistics.median(p[0] for p in points), statistics.median(p[1] for p in points)


def _spread_km(points, middle):
    """How far 8 in 10 of the points are from their middle."""
    far = sorted(km(p[0], p[1], *middle) for p in points)
    return far[int(len(far) * 0.8)] if far else 0.0


def _year(item):
    return item.date[0] if item.date else None


class Finder:
    """Built once for a snapshot's items and the saved places; suggest(folder, files) for each folder."""

    def __init__(self, items, saved, towns=None, town_name=None):
        self.items = [i for i in items if i.kind in ("photo", "video")]
        self.saved = saved  # [{id, name, lat, lon, error_m, radius_m, private, kind, details}]
        self.towns = towns or dashboard.towns()
        self.town_name = town_name or dashboard.town_name
        # The countries, as the towns' list names them: a folder named so says where the towns under it are.
        self.countries = {dashboard.plain_name(t[3]): t[3] for t in getattr(self.towns, "names", {}).values()}
        self.under = collections.defaultdict(list)  # a folder above -> [(lat, lon, folder)] of the photos with a place
        self.on_day = collections.defaultdict(list)  # (y, m, d) -> [(lat, lon, folder)]
        for i in self.items:
            if i.lat is None:
                continue
            parts = i.folder.split("/")
            for n in range(1, len(parts)):
                self.under["/".join(parts[:n])].append((i.lat, i.lon, i.folder))
            if i.date:
                self.on_day[i.date].append((i.lat, i.lon, i.folder))

    # ---- each way ----------------------------------------------------------------------------------------------

    def _saved_named(self, folder):
        said = set(words(folder.replace("/", " ")))
        best = None
        for s in self.saved:
            # Not its town's name: "Home in Testville" is no guess for every folder named after the town.
            own = s["name"].rsplit(",", 1)[0] if "," in s["name"] else s["name"]  # "Home on X, Testville": the town left out
            need = [w for w in words(own) if len(w) >= 3 and w not in GENERIC and not w.isdigit() and not self.towns.named(w)]
            if need and all(w in said for w in need) and (best is None or len(need) > best[0]):
                best = (len(need), s)
        if not best:
            return None
        s = best[1]
        return self._at_saved(s, "saved", LIKELY, f"The folder's name has the name of your place {s['name']}.")

    def _at_saved(self, s, how, level, why):
        return {"how": how, "level": level, "label": s["name"], "lat": s["lat"], "lon": s["lon"],
                "error_m": s.get("error_m") or 10, "saved": s["id"], "why": why}

    def _saved_near(self, lat, lon):
        """One of your places the point is in (its radius, at least 150 m): the nearest."""
        best = None
        for s in self.saved:
            d = km(lat, lon, s["lat"], s["lon"]) * 1000
            if d <= max(150, s.get("radius_m") or 0) and (best is None or d < best[0]):
                best = (d, s)
        return best[1] if best else None

    def _others(self, folder):
        parts = folder.split("/")
        for n in range(len(parts) - 1, 1, -1):  # never the theme alone (all of 06_TRIPS is no place)
            above = "/".join(parts[:n])
            points = [(a, b) for a, b, f in self.under.get(above, ()) if not (f + "/").startswith(folder + "/")]
            if len(points) < 3:
                continue
            middle = _middle(points)
            spread = _spread_km(points, middle)
            if spread >= 10:
                return None
            where = parts[n - 1]
            base = f"{len(points):,} photos of the other folders in {where} were taken "
            if spread < 1:
                near = self._saved_near(*middle)
                if near:
                    return self._at_saved(near, "others", LIKELY, base + f"at your place {near['name']} (8 in 10 within "
                                          f"{max(10, round(spread * 1000)):,} m). Tried: within 1 km 9 times in 10.")
                return {"how": "others", "level": LIKELY, "label": self.town_name(*middle) or "", "lat": middle[0], "lon": middle[1],
                        "error_m": max(30, round(spread * 1000)), "saved": None,
                        "why": base + f"here, 8 in 10 within {max(10, round(spread * 1000)):,} m of each other. Tried: within 1 km 9 times in 10."}
            return {"how": "others", "level": CHECK, "label": self.town_name(*middle) or "", "lat": middle[0], "lon": middle[1],
                    "error_m": 5000, "saved": None,
                    "why": base + f"round here, spread over {spread:.0f} km: set as its town, about 5 km."}
        return None

    def _town(self, folder):
        segments = folder.split("/")
        country = None
        for seg in segments:
            country = self.countries.get(" ".join(words(seg)), country)
        for seg in reversed(segments[1:]):
            toks = words(seg)
            while toks and (toks[0].isdigit() or DATE.fullmatch(toks[0])):
                toks = toks[1:]
            if not toks:
                continue
            town = self.towns.named(" ".join(toks))
            if town and (country is None or dashboard.plain_name(town[3]) == dashboard.plain_name(country)):
                near = self._saved_near(town[0], town[1])
                label = f"{town[2]}, {town[3]}"
                return {"how": "town", "level": LIKELY, "label": label, "lat": town[0], "lon": town[1], "error_m": 5000,
                        "saved": None, "near_saved": near["name"] if near else None,
                        "why": f"The folder is named after the town {town[2]}: set as the town, about 5 km. "
                               "Tried: within 15 km 94 % of the time."}
        return None

    def _home(self, folder, files):
        if not folder.startswith(HOME_LIFE):
            return None
        years = {_year(i) for i in files}
        if None in years or not years:
            return None
        lo, hi = min(years), max(years)
        fits = []
        for s in self.saved:
            d = s.get("details") or {}
            if s.get("kind") != "home" or d.get("whose", "ours") != "ours" or not d.get("since"):
                continue
            since, until = int(d["since"]), int(d.get("until") or 9999)
            if since <= lo and hi <= until:
                fits.append(s)
        if len(fits) != 1:  # two homes at once: no guess
            return None
        s = fits[0]
        span = f"{lo}" if lo == hi else f"{lo} to {hi}"
        return self._at_saved(s, "home", CHECK, f"Taken in {span}, when you lived at {s['name']}. Look first: "
                                                 "it may have been somewhere else.")

    def _day(self, folder, files):
        days = {i.date for i in files if i.date}
        points = [(a, b) for d in days for a, b, f in self.on_day.get(d, ()) if f != folder]
        if len(points) < 3:
            return None
        middle = _middle(points)
        spread = _spread_km(points, middle)
        if spread >= 1:
            return None
        near = self._saved_near(*middle)
        why = f"{len(points):,} photos taken the same {'day' if len(days) == 1 else 'days'} in other folders were here. Right about half the time: look first."
        if near:
            return self._at_saved(near, "day", CHECK, why)
        return {"how": "day", "level": CHECK, "label": self.town_name(*middle) or "", "lat": middle[0], "lon": middle[1],
                "error_m": max(30, round(spread * 1000)), "saved": None, "why": why}

    def suggest(self, folder, files):
        """What is known of where the folder's photos were taken: [suggestion], best first, one per point."""
        out = []
        for found in (self._saved_named(folder), self._others(folder), self._town(folder), self._home(folder, files), self._day(folder, files)):
            if found and not any(km(found["lat"], found["lon"], o["lat"], o["lon"]) < 0.05 for o in out):
                out.append(found)
        # A likely one first, in the order tried.
        out.sort(key=lambda s: s["level"] != LIKELY)
        return out


def placeless(items):
    """{folder: [items]} of the folders where no photo or video has a place."""
    by_folder = collections.defaultdict(list)
    for i in items:
        if i.kind in ("photo", "video"):
            by_folder[i.folder].append(i)
    return {f: fs for f, fs in by_folder.items() if all(i.lat is None for i in fs)}


def cards(items, saved, skipped=(), towns=None, town_name=None):
    """Every placeless folder with its suggestions: [{folder, files, photos, videos, first, last, sample, level,
    suggestions}], the likely ones first, then those to check, then those with none; the biggest first in each."""
    finder = Finder(items, saved, towns, town_name)
    out = []
    for folder, files in placeless(items).items():
        files = sorted(files, key=lambda i: (i.date or (9999,), i.id))
        found = finder.suggest(folder, files)
        level = found[0]["level"] if found else "none"
        dated = [i.date for i in files if i.date]
        out.append({"folder": folder, "files": len(files), "photos": sum(i.kind == "photo" for i in files),
                    "videos": sum(i.kind == "video" for i in files),
                    "first": "%04d-%02d-%02d" % min(dated) if dated else None, "last": "%04d-%02d-%02d" % max(dated) if dated else None,
                    "sample": [i.id for i in files[:: max(1, len(files) // 8)][:8]], "level": level,
                    "skipped": folder in skipped, "suggestions": found})
    rank = {LIKELY: 0, CHECK: 1, "none": 2}
    out.sort(key=lambda c: (c["skipped"], rank[c["level"]], -c["files"], c["folder"]))
    return out


def homes_without_years(saved):
    """Your own homes with no From year: their years make the home guesses."""
    return [{"id": s["id"], "name": s["name"], "details": s.get("details") or {}} for s in saved
            if s.get("kind") == "home" and (s.get("details") or {}).get("whose", "ours") == "ours" and not (s.get("details") or {}).get("since")]


def _span(details, now):
    """A home's years as (since, until), until this year when it has no end; None without a From year."""
    try:
        since = int(details.get("since") or 0)
        until = int(details.get("until") or now)
    except ValueError:
        return None
    return (since, max(since, until)) if since else None


def homes(items, saved, cards_made, now):
    """Your homes for the Homes page: each with whose it is, its years and how many placeless folders it is the
    guess of; the years two of your own homes overlap (the family folders of those years get no home guess: which
    one was it?), and how many such folders that leaves without one.
    {homes: [{id, name, whose, who, since, until, lat, lon, private, folders, files}], clashes: [{from, to, homes}],
     unguessed: {folders, files}, first, last}"""
    guessed = collections.Counter()
    guessed_files = collections.Counter()
    for c in cards_made:
        for s in c["suggestions"]:
            if s["how"] == "home" and s.get("saved") is not None:
                guessed[s["saved"]] += 1
                guessed_files[s["saved"]] += c["files"]
    out = []
    for s in saved:
        if s.get("kind") != "home":
            continue
        d = s.get("details") or {}
        span = _span(d, now)
        out.append({"id": s["id"], "name": s["name"], "whose": d.get("whose", "ours"), "who": d.get("who", ""),
                    "since": span[0] if span else None, "until": span[1] if span and str(d.get("until") or "").isdigit() else None,
                    "lat": s["lat"], "lon": s["lon"], "private": bool(s.get("private")),
                    "folders": guessed[s["id"]], "files": guessed_files[s["id"]]})
    out.sort(key=lambda h: (h["whose"] != "ours", h["since"] is None, h["since"] or 0, h["name"].lower()))
    # The years in which two or more of your own homes are lived in, as runs of the same homes.
    ours = [(h["id"], _span({"since": h["since"], "until": h["until"]}, now)) for h in out if h["whose"] == "ours" and h["since"]]
    clashes = []
    if ours:
        for year in range(min(a for _, (a, _b) in ours), max(b for _, (_a, b) in ours) + 1):
            there = sorted(i for i, (a, b) in ours if a <= year <= b)
            if len(there) < 2:
                continue
            if clashes and clashes[-1]["homes"] == there and clashes[-1]["to"] == year - 1:
                clashes[-1]["to"] = year
            else:
                clashes.append({"from": year, "to": year, "homes": there})
    # The family folders no home is guessed for though a home of yours was lived in one of their years.
    spans = [span for _, span in ours]
    unguessed = {"folders": 0, "files": 0}
    guessed_folders = {c["folder"] for c in cards_made if any(s["how"] == "home" for s in c["suggestions"])}
    for folder, files in placeless(items).items():
        if folder in guessed_folders or not folder.startswith(HOME_LIFE):
            continue
        years = {_year(i) for i in files} - {None}
        if years and any(a <= y <= b for y in years for a, b in spans):
            unguessed["folders"] += 1
            unguessed["files"] += len(files)
    years = [y for h in out for y in (h["since"], h["until"]) if y]
    return {"homes": out, "clashes": clashes, "unguessed": unguessed, "first": min(years) if years else None,
            "last": max([*years, now]) if years else None, "now": now}


EVENT_GAP_S = 2 * 3600  # a new event after two hours with no photo, or on another day
MOST_FILES = 3000


def events_of(items, folder, gap_s=EVENT_GAP_S):
    """The photos and videos of a folder with no place, in time order, as events (a run with no two hours'
    gap, on one day); those with no time last, as one. [{first, last, files: [{id, name, kind, when}]}]"""
    from .gaps import _time
    timed, untimed = [], []
    for i in items:
        if i.folder != folder or i.kind not in ("photo", "video") or i.lat is not None:
            continue
        t = _time(i.when)
        (timed if t else untimed).append((t, i))
    timed.sort(key=lambda x: (x[0], x[1].id))
    out, last = [], None
    for t, i in timed[:MOST_FILES]:
        if last is None or (t - last).total_seconds() > gap_s or t.date() != last.date():
            out.append({"first": t.isoformat(timespec="minutes"), "last": "", "files": []})
        out[-1]["files"].append({"id": i.id, "name": i.path.rsplit("/", 1)[-1], "kind": i.kind, "when": t.isoformat(timespec="minutes")})
        out[-1]["last"] = t.isoformat(timespec="minutes")
        last = t
    if untimed:
        out.append({"first": None, "last": None, "files": [{"id": i.id, "name": i.path.rsplit("/", 1)[-1], "kind": i.kind, "when": None}
                                                             for _, i in sorted(untimed, key=lambda x: x[1].path)[:MOST_FILES]]})
    return out
