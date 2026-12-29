"""Where someone may have studied or worked, from their photos: to suggest it when an organization is added on
their page, so that it is picked rather than typed.

- The places named in their photos ("What it shows" on a photo: a school, a company named by hand), the most
  photographed first.
- The schools, universities and workplaces of the map on lab2 (OpenStreetMap's, nearby.py) near where their
  photos were taken, counted by the days they were there: a school is where someone was on many days.
- The towns their photos were taken in, the same way: to fill in the town.

All on lab2: the photos' points are never sent anywhere."""

import collections
import threading
import time

from . import nearby

# The map's kinds an organization can be.
ORG_KINDS = {"school": "School", "university": "University", "college": "College", "kindergarten": "Kindergarten",
             "education": "Education", "library": "Library", "hospital": "Hospital", "clinic": "Clinic",
             "townhall": "Town hall", "institutional": "Institution", "administrative": "Administration",
             "company": "Company", "office": "Office", "government": "Government office", "courthouse": "Court",
             "embassy": "Embassy", "factory": "Factory", "industrial": "Industry", "research": "Research"}
# What a circle of each would be: a school (studied there), else a workplace.
LEARNING = {"school", "university", "college", "kindergarten", "education", "library", "research"}
NEAR_M = 150
EXACT_M = 1000  # only points known within a kilometre count
TOP_CELLS = 60  # the places they were on the most days, looked at on the map
KEEP_S = 600

_kept, _lock = {}, threading.Lock()


def _cells(points):
    """[(lat, lon, days)] of the ~100 m squares they were in, the most days first."""
    days = collections.defaultdict(set)
    spot = {}
    for lat, lon, day in points:
        key = (round(lat, 3), round(lon, 3))
        days[key].add(day)
        spot.setdefault(key, (lat, lon))
    return sorted(((spot[k][0], spot[k][1], len(v)) for k, v in days.items()), key=lambda c: -c[2])


def hints(connection, items, person_id, archive=None, town_of=None, now=None):
    """{named: [{name, city, photos}], map: [{name, kind, days, lat, lon}], towns: [{name, days}]} for a person.
    items: the dashboard's items by id (lat, lon, error_m, date); town_of(lat, lon): the town's name or ''."""
    now = now or time.time()
    stamp = connection.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM faces WHERE person_id = ?", (person_id,)).fetchone()
    key = (person_id, tuple(stamp), id(items))
    with _lock:
        got = _kept.get(key)
        if got and now - got[0] < KEEP_S:
            return got[1]
    files = [r[0] for r in connection.execute("SELECT DISTINCT file_id FROM faces WHERE person_id = ? AND t = -1", (person_id,))]
    named = [{"name": r["name"], "city": r["city"], "country": r["country"], "photos": r["n"]} for r in connection.execute(
        "SELECT p.name, p.city, p.country, COUNT(*) AS n FROM photo_places pp JOIN places p ON p.id = pp.place_id "
        "JOIN (SELECT DISTINCT file_id FROM faces WHERE person_id = ? AND t = -1) f ON f.file_id = pp.file_id "
        "GROUP BY p.id ORDER BY n DESC, p.name LIMIT 12", (person_id,))]
    points = []
    for file_id in files:
        item = items.get(file_id)
        if item is None or item.lat is None or (item.error_m or 0) >= EXACT_M:
            continue
        points.append((item.lat, item.lon, item.date[:3] if item.date else None))
    cells = _cells(points)
    found = {}
    if archive is not None:
        for lat, lon, days in cells[:TOP_CELLS]:
            for place in nearby.from_map(archive, lat, lon, NEAR_M, kinds=ORG_KINDS):
                k = (place["name"].lower(), round(place["lat"], 3), round(place["lon"], 3))
                if k not in found:
                    found[k] = {"name": place["name"], "kind": ORG_KINDS.get(place.get("kind", ""), place["about"]),
                                "circle": "school" if place.get("kind") in LEARNING else "work",
                                "lat": place["lat"], "lon": place["lon"], "days": 0}
                found[k]["days"] += days
    towns = collections.Counter()
    if town_of is not None:
        by_town = collections.defaultdict(set)
        for lat, lon, day in points:
            by_town[(round(lat, 2), round(lon, 2))].add(day)
        for (lat, lon), days in sorted(by_town.items(), key=lambda x: -len(x[1]))[:40]:
            name = town_of(lat, lon)
            if name:
                towns[name] += len(days)
    on_map = sorted((p for p in found.values() if p["days"] >= 2), key=lambda p: (-p["days"], p["name"]))[:15]
    for p in on_map:
        p["town"] = town_of(p["lat"], p["lon"]) if town_of is not None else ""
    out = {"named": named,
           "map": on_map,
           "towns": [{"name": n, "days": d} for n, d in towns.most_common(8)],
           "photos": len(files), "with_place": len(points)}
    with _lock:
        if len(_kept) > 64:
            _kept.pop(next(iter(_kept)))
        _kept[key] = (now, out)
    return out
