"""The dates and places missing, filled from what is round them: each suggestion says where it comes from and how
sure it is, as measured on the library (2027-01-01, each rule tried on the files whose date or GPS is known, as if
it were not):

Dates, for a file with none:
  - name: its file name has the date and time (2013-01-28_15h-48m-50s, IMG_20130128_154850): 24,016 of 24,016
    such names agree with the file's own date to 2 s. Sure.
  - name_day: its name has the day only (IMG-20130128-WA0001): 692 of 692 the same day. Sure; noon, as a day
    alone is set (fixes.clean_date).
  - folder: at least two other photos of its folder are dated, all on one day: that day 99.6 % of the time
    (8,221 of 8,256). Likely; noon.
  - folder_name: its folder's name has a date: the same day 60 % of the time, within a week 98 %. To check; not
    ticked.

Places, for a file with a date and no place: the photos of the same folder with a place, nearest in time.
  - between: the one before and the one after are at most BETWEEN_M apart, less than a day away: the nearer
    one's point is within 150 m 99.5 % of the time. Sure.
  - soon: one of them at most SOON minutes away: 97 % within 150 m. Likely.
  - later: the nearest one a day away at most: 55-83 % within 150 m. To check; not ticked.
Photos of other folders taken at the same time were measured and left out (80 % of them km away: someone
else's), as were the same phone's in another folder (77 %) and towns named in folder names (almost none).

Nothing is set until asked (fill): one change in the History for all, undone at once. "Not these" keeps a
suggestion from coming back (gap_dismissed)."""

import bisect
import collections
import datetime
import math
import re

from . import db

BETWEEN_M = 200
SOON = 10  # minutes
LATER = 24 * 60
LEVELS = ("sure", "likely", "check")

SCHEMA = """
CREATE TABLE IF NOT EXISTS gap_dismissed (
    file_id INTEGER NOT NULL, what TEXT NOT NULL, at TEXT NOT NULL, by_whom TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (file_id, what));
"""

_YEARS = r"(19[89]\d|20[0-3]\d)"
NAME_TIME = re.compile(_YEARS + r"[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])[-_ T]{1,2}([01]\d|2[0-3])[h\-_.:]{0,2}"
                       r"([0-5]\d)[m\-_.:]{0,2}([0-5]\d)s?(?!\d)")
NAME_DAY = re.compile(r"(?<!\d)" + _YEARS + r"[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)")
_WHEN = re.compile(r"(\d{4})\D(\d\d)\D(\d\d)(?:\D(\d\d)\D(\d\d)(?:\D(\d\d))?)?")


def ensure(connection):
    connection.executescript(SCHEMA)


def _name_time(name):
    """(datetime, with the time) from a file name, or None."""
    m = NAME_TIME.search(name)
    if m:
        try:
            return datetime.datetime(*map(int, m.groups())), True
        except ValueError:
            pass
    m = NAME_DAY.search(name)
    if m:
        try:
            return datetime.datetime(*map(int, m.groups()), 12), False
        except ValueError:
            pass
    return None


def _time(text):
    """A date known (2013-01-28T15:48:50, zone or not) as a datetime; None without a time of day."""
    m = _WHEN.match(str(text or ""))
    if not m or m[4] is None:
        return None
    try:
        return datetime.datetime(*(int(x) for x in m.groups() if x is not None))
    except ValueError:
        return None


def metres(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742000 * math.asin(min(1.0, math.sqrt(h)))


def _away(minutes):
    if minutes < 1:
        return "less than a minute"
    if minutes < 90:
        return f"{round(minutes)} min"
    if minutes < 36 * 60:
        return f"{round(minutes / 60)} h"
    return f"{round(minutes / 1440)} days"


def _day(dt):
    return f"{dt.day} {dt.strftime('%b')} {dt.year}"


def dates(items, dismissed=frozenset(), today=None):
    """[{id, folder, name, kind, taken, level, why, source}] for the files with no date."""
    limit = datetime.datetime.combine(today or datetime.date.today(), datetime.time()) + datetime.timedelta(days=1)
    by_folder = collections.defaultdict(list)
    for i in items:
        by_folder[i.folder].append(i)
    out = []
    for folder, files in by_folder.items():
        days = collections.Counter(i.date for i in files if i.date)
        folder_day = _name_time(folder.rsplit("/", 1)[-1])
        for i in files:
            if i.date or i.id in dismissed:
                continue
            name = i.path.rsplit("/", 1)[-1]
            got = _name_time(name)
            if got and got[0] < limit:
                at, timed = got
                why = "From its file name." if timed else "From its file name, which has the day only (set at noon)."
                out.append(_date(i, folder, name, at, "sure", why, "name" if timed else "name_day"))
                continue
            others = sum(days.values())
            if len(days) == 1 and others >= 2:
                (y, m, d), = days
                at = datetime.datetime(y, m, d, 12)
                out.append(_date(i, folder, name, at, "likely",
                                 f"The {others} other photos of its folder with a date were all taken on {_day(at)} (the time isn't known: noon).",
                                 "folder"))
                continue
            if folder_day and folder_day[0] < limit:
                at = folder_day[0].replace(hour=12, minute=0, second=0)
                spread = (f" Its other photos go from {_day(datetime.datetime(*min(days)))} to {_day(datetime.datetime(*max(days)))}."
                          if len(days) > 1 else "")
                out.append(_date(i, folder, name, at, "check", f"Its folder's name says {_day(at)}.{spread} Only the day: noon.",
                                 "folder_name"))
    return out


def _date(i, folder, name, at, level, why, source):
    return {"id": i.id, "folder": folder, "name": name, "kind": i.kind, "taken": at.strftime("%Y-%m-%dT%H:%M:%S"),
            "level": level, "why": why, "source": source}


def near_label(lat, lon, saved_places, town=None):
    """A point's label by your places: "In X" inside X's circle (its radius, 60 m when it has none), "Near X,
    170 m" within 500 m of the nearest, else the town (or nothing)."""
    best = None
    for s in saved_places or ():
        d = metres((lat, lon), (s["lat"], s["lon"]))
        if best is None or d < best[0]:
            best = (d, s)
    if best:
        d, s = best
        if d <= max(s.get("radius_m") or 60, 15):
            return f"In {s['name']}"
        if d <= NEAR_LABEL_M:
            return f"Near {s['name']}, {int(round(d, -1)) if d >= 100 else int(round(d))} m"
    return town or ""


NEAR_LABEL_M = 500


def places(items, saved_of=None, saved_names=None, town_of=None, dismissed=frozenset(), saved_places=None):
    """[{id, folder, name, kind, lat, lon, error_m, level, why, from: [ids], saved, label}] for the files with a
    time and no place. saved_of: {file id: saved place id} of the photos set to one of one's places (the
    suggestion is that place then); else the label says the place of yours it is in or near (saved_places:
    [{name, lat, lon, radius_m}]), or town_of(lat, lon), the town's name."""
    saved_of, saved_names = saved_of or {}, saved_names or {}
    by_folder = collections.defaultdict(list)
    for i in items:
        t = _time(i.when)
        if t:
            by_folder[i.folder].append((t, i))
    out, towns = [], {}
    for folder, files in by_folder.items():
        files.sort(key=lambda x: x[0])
        # Only an exact place is passed on: one set roughly (a town, 1 km or more) would come out as if exact.
        placed = [(t, i) for t, i in files if i.lat is not None and (i.error_m is None or i.error_m < 1000)]
        if not placed:
            continue
        times = [t for t, _ in placed]
        for t, i in files:
            if i.lat is not None or i.id in dismissed:
                continue
            k = bisect.bisect_right(times, t)
            before = placed[k - 1] if k > 0 else None
            after = placed[k] if k < len(placed) else None
            sides = []  # (minutes away, the photo, before or after), a day away at most
            for got, side in ((before, "before"), (after, "after")):
                if got and abs((got[0] - t).total_seconds()) / 60 <= LATER:
                    sides.append((abs((got[0] - t).total_seconds()) / 60, got[1], side))
            if not sides:
                continue
            gap, near, side = min(sides, key=lambda s: s[0])
            apart = metres((sides[0][1].lat, sides[0][1].lon), (sides[1][1].lat, sides[1][1].lon)) if len(sides) == 2 else None
            if apart is not None and apart <= BETWEEN_M:
                level = "sure"
                why = (f"Between 2 photos of its folder with a place, {apart:.0f} m apart: {_away(sides[0][0])} before "
                       f"and {_away(sides[1][0])} after it.")
                error = max(25.0, apart)
            elif gap <= SOON:
                level, error = "likely", 50.0
                why = f"A photo of its folder with a place was taken {_away(gap)} {side}."
            else:
                level, error = "check", 150.0
                why = f"The nearest photo of its folder with a place was taken {_away(gap)} {side}: check it."
            saved = saved_of.get(near.id)
            if saved:
                label = saved_names.get(saved)
            else:
                spot = (round(near.lat, 4), round(near.lon, 4))  # a label per 10 m square, made once
                if spot not in towns:
                    towns[spot] = near_label(near.lat, near.lon, saved_places, town_of(near.lat, near.lon) if town_of else None)
                label = towns[spot]
            out.append({"id": i.id, "folder": folder, "name": i.path.rsplit("/", 1)[-1], "kind": i.kind,
                        "lat": near.lat, "lon": near.lon, "error_m": error, "level": level, "why": why,
                        "from": [j.id for _, j, _ in sides], "saved": saved, "label": label or ""})
    return out


def grouped(rows, most_folders=400):
    """The suggestions by level, then by folder (the most files first): {level: {files, folders: [{folder, files}]}}."""
    out = {}
    for level in LEVELS:
        mine = [r for r in rows if r["level"] == level]
        folders = collections.defaultdict(list)
        for r in mine:
            folders[r["folder"]].append(r)
        ordered = sorted(folders.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        out[level] = {"files": len(mine), "folders": [{"folder": f, "files": [{k: x for k, x in r.items() if k not in ("folder", "level")}
                                                                          for r in sorted(v, key=lambda r: r["name"])]}
                                                    for f, v in ordered[:most_folders]],
                      "more_folders": max(0, len(ordered) - most_folders)}
    return out


def dismissed(connection):
    ensure(connection)
    out = collections.defaultdict(set)
    for file_id, what in connection.execute("SELECT file_id, what FROM gap_dismissed"):
        out[what].add(file_id)
    return out


def fill(connection, date_rows, place_rows, by):
    """Sets the dates and places suggested (rows of dates() and places()), one change in the History."""
    from . import dashboard, fixes, people, taken
    fixes.ensure(connection)
    taken.ensure(connection)
    files = sorted({r["id"] for r in date_rows} | {r["id"] for r in place_rows})
    if not files:
        raise people.Refused("Tick the ones to fill in first.")
    with db.transaction(connection):
        known = {r[0] for r in people._rows(connection, "SELECT id FROM files WHERE present = 1 AND id IN ({})", files)}
        if len(known) != len(files):
            raise people.Refused("A photo is gone: reload the page.")
        before = people._snap(connection, [], [], files, [])
        now = db.now()
        connection.executemany("INSERT OR REPLACE INTO date_set (file_id, taken, zone, at, by_whom) VALUES (?, ?, '', ?, ?)",
                               [(r["id"], r["taken"], now, by) for r in date_rows])
        connection.executemany("INSERT OR REPLACE INTO gps_set (file_id, lat, lon, error_m, how, label, at, by_whom, saved_id) "
                               "VALUES (?, ?, ?, ?, 'time', ?, ?, ?, ?)",
                               [(r["id"], r["lat"], r["lon"], r["error_m"], r["label"], now, by, r["saved"]) for r in place_rows])
        parts = []
        if date_rows:
            parts.append("1 date" if len(date_rows) == 1 else f"{len(date_rows):,} dates")
        if place_rows:
            parts.append("1 place" if len(place_rows) == 1 else f"{len(place_rows):,} places")
        key = people._record(connection, f"Filled in {' and '.join(parts)} from what is round them", by, [], [], before,
                             key="", files=files, places=[])
        if place_rows:
            taken.log(connection, [r["id"] for r in place_rows], "set", by)
    dashboard.forget(files)
    return key


def dismiss(connection, file_ids, what, by):
    """Not these: the suggestions of this kind (date, place) for these files are not made again."""
    from . import people
    if what not in ("date", "place"):
        raise people.Refused("What is not to be suggested: date or place.")
    ensure(connection)
    ids = sorted({int(f) for f in file_ids})[:20000]
    if not ids:
        raise people.Refused("Tick the ones first.")
    with db.transaction(connection):
        connection.executemany("INSERT OR REPLACE INTO gap_dismissed (file_id, what, at, by_whom) VALUES (?, ?, ?, ?)",
                               [(f, what, db.now(), by) for f in ids])
    return len(ids)
