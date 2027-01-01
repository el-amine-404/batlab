"""Events: the photos and videos of one outing, found by time within each folder.

The library's folders are sorted by hand (one day out, a trip, a phone's dump), so an event never mixes folders:
in each one, the files in time order, a new event where more than GAP_H hours pass with nothing taken. Measured on
the library (2027-01-01, 24,078 files with a time): of the 239 folders named with a date whose files are all of
that day, 236 (98.7 %) are one event; 3 h keeps 92.9 %, 8 h 99.6 % but joins more evenings to next mornings in the
phones' dumps. A trip's folder comes apart into its days (and outings); a phone's dump into its outings. Only
events of LEAST files or more are listed (1,163 of 2,450; the others are one or two photos taken on their own).

Each event has a name (the folder's, without its date; where the folder says nothing, the saved place most of it
was taken at, else the town, else the theme), a cover (the photo with the most named faces, the middle one when
none), who is in it with their age that day (ages.py), and its stops on a map: the points it was taken at in
time order, one stop per place (within STOP_M) it stayed at."""

import collections
import datetime
import math
import re

from . import ages

GAP_H = 6
LEAST = 3
STOP_M = 250
_TIME = re.compile(r"(\d{4})\D(\d{2})\D(\d{2})\D(\d{2})\D(\d{2})(?:\D(\d{2}))?")
_LEAF_DATE = re.compile(r"^\d{4}-\d{2}(?:-\d{2})?(?:[_ -]+|$)")


def when_of(item):
    """A file's time as it was taken there (no zone): a datetime, or None."""
    found = _TIME.match(item.when or "")
    if not found:
        return None
    try:
        return datetime.datetime(*(int(v or 0) for v in found.groups()))
    except ValueError:
        return None


class Event:
    __slots__ = ("id", "folder", "items", "start", "end")

    def __init__(self, folder, timed):
        self.folder = folder
        self.items = [i for _, i in timed]
        self.start, self.end = timed[0][0], timed[-1][0]
        self.id = f"e{self.items[0].id}"  # its first file: the same from one index to the next


def build(items):
    """Every event of LEAST files or more, the latest first."""
    by_folder = collections.defaultdict(list)
    for item in items:
        t = when_of(item)
        if t is not None:
            by_folder[item.folder].append((t, item))
    out = []
    for folder, timed in by_folder.items():
        timed.sort(key=lambda r: (r[0], r[1].id))
        start = 0
        for k in range(1, len(timed) + 1):
            if k == len(timed) or (timed[k][0] - timed[k - 1][0]).total_seconds() > GAP_H * 3600:
                if k - start >= LEAST:
                    out.append(Event(folder, timed[start:k]))
                start = k
    out.sort(key=lambda e: (e.start, e.id), reverse=True)
    return out


def pretty(words):
    """A folder's name as words: CAP_TESTEL or cap-testel as Cap Testel; 'de', 'la' and the like stay small."""
    small = {"de", "du", "des", "la", "le", "les", "et", "a", "au", "of", "the", "and", "in", "at", "el", "al"}
    parts = [w for w in re.split(r"[_\s]+", words.replace("-", " ")) if w]
    return " ".join(w.lower() if k and w.lower() in small else (w[:1].upper() + w[1:].lower() if w.isupper() or w.islower() else w)
                    for k, w in enumerate(parts))


def _km(a, b):
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    return 6371.0 * math.hypot(x, math.radians(b[0] - a[0]))


def stops(event):
    """Where it was taken, in time order: [{lat, lon, start, end, count, file}], one per place it stayed at (the
    points within STOP_M of the stop's first), a new one when it moved on."""
    out = []
    for item in event.items:
        if item.lat is None or item.lon is None:
            continue
        here = (item.lat, item.lon)
        t = when_of(item)
        last = out[-1] if out else None
        if last and _km((last["lat"], last["lon"]), here) * 1000 <= STOP_M:
            last["end"], last["count"] = t, last["count"] + 1
            last["_pts"].append(here)
            continue
        out.append({"lat": item.lat, "lon": item.lon, "start": t, "end": t, "count": 1, "file": item.id, "_pts": [here]})
    for s in out:
        pts = s.pop("_pts")
        s["lat"], s["lon"] = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    return out


def route_km(found):
    return sum(_km((a["lat"], a["lon"]), (b["lat"], b["lon"])) for a, b in zip(found, found[1:]))


def _saved_at(saved, lat, lon):
    """The saved place a point is at (within its radius, 40 m at least), the nearest: its name, or None."""
    best = None
    for place in saved:
        d = _km((lat, lon), (place["lat"], place["lon"])) * 1000
        if d <= max(place["radius_m"] or 0, 40) and (best is None or d < best[0]):
            best = (d, place["name"])
    return best[1] if best else None


def _with(names):
    """Karim, Karim and Sara, Karim, Sara and Test, Karim, Sara and 3 more: by first name, whole when two share one."""
    firsts = [n.split(" ")[0] for n in names]
    said = [n if firsts.count(f) > 1 else f for n, f in zip(names, firsts)]
    if len(said) <= 1:
        return said[0] if said else ""
    if len(said) <= 3:
        return ", ".join(said[:-1]) + " and " + said[-1]
    return f"{said[0]}, {said[1]} and {len(said) - 2} more"


def name_of(event, saved, town_name, people=()):
    """(name, from): the folder's words (folder), the saved place most of it was at (place), its town (town), who
    is in it (people: the names, most seen first), or its theme (theme)."""
    leaf = event.folder.rsplit("/", 1)[-1]
    words = _LEAF_DATE.sub("", leaf).strip(" _-")
    if words and re.search(r"[A-Za-z\u00C0-\u024F\u0600-\u06FF]", words):
        return pretty(words), "folder"
    spots = [(i.lat, i.lon) for i in event.items if i.lat is not None]
    if spots:
        names = collections.Counter(n for n in (_saved_at(saved, *p) for p in spots) if n)
        if names:
            return names.most_common(1)[0][0], "place"
        mid = spots[len(spots) // 2]
        town = town_name(*mid)
        if town:
            return town.split(",")[0], "town"
    if people:
        return _with(list(people)), "people"
    theme = re.sub(r"^\d+[_ -]*", "", event.folder.split("/", 1)[0])
    return pretty(theme) if theme else "Photos", "theme"


def cover(event, in_it):
    """The photo with the most people named in it (the middle one of those), else the middle photo."""
    photos = [i for i in event.items if i.kind == "photo"] or event.items
    most = max(len(in_it.get(i.id, ())) for i in photos)
    best = [i for i in photos if len(in_it.get(i.id, ())) == most]
    return best[len(best) // 2].id


def summary(event, in_it, born, saved, town_name, names):
    """What an event's card shows."""
    seen = collections.Counter(p for i in event.items for p in in_it.get(i.id, ()))
    day = (event.start.year, event.start.month, event.start.day)
    people = [{"key": f"p{p}", "name": names[p], "age": ages.say(ages.age(born.get(p), day)), "files": n}
              for p, n in seen.most_common() if names.get(p)]
    # Named by who is in it: those in a third of it at least (the others passed by), most seen first.
    most = [p["name"] for p in people if p["files"] * 3 >= len(event.items)] or [p["name"] for p in people[:1]]
    name, source = name_of(event, saved, town_name, most)
    found = stops(event)
    return {"id": event.id, "name": name, "name_from": source, "folder": event.folder,
            "start": event.start.isoformat(timespec="minutes"), "end": event.end.isoformat(timespec="minutes"),
            "days": (event.end.date() - event.start.date()).days + 1,
            "photos": sum(i.kind == "photo" for i in event.items), "videos": sum(i.kind == "video" for i in event.items),
            "cover": cover(event, in_it), "people": people[:8], "more_people": max(len(people) - 8, 0),
            "stops": len(found), "km": round(route_km(found), 1) if len(found) > 1 else 0}


def detail(event, in_it, born, saved, town_name, names):
    """An event's page: its card, every file in time order, and its stops with their town."""
    out = summary(event, in_it, born, saved, town_name, names)
    found = stops(event)
    for s in found:
        s["start"], s["end"] = s["start"].isoformat(timespec="minutes"), s["end"].isoformat(timespec="minutes")
        s["place"] = _saved_at(saved, s["lat"], s["lon"]) or (town_name(s["lat"], s["lon"]) or "").split(",")[0]
    day = (event.start.year, event.start.month, event.start.day)
    seen = collections.Counter(p for i in event.items for p in in_it.get(i.id, ()))
    out.update(files=[i.id for i in event.items], stop_list=found,
               people=[{"key": f"p{p}", "name": names[p], "age": ages.say(ages.age(born.get(p), day)), "files": n}
                       for p, n in seen.most_common() if names.get(p)], more_people=0)
    return out
