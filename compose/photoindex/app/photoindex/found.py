"""Places found in the photos: every point a photo is at, set to one of one's saved places, near one, or grouped
into places not saved yet, to be named and saved from the Places page.

A saved place is one point, as a place searched is (the Eiffel Tower is a point, so is a home). A photo is at it
once it is set to it (gps_set.saved_id): its point becomes the place's, how sure that the place's, and what its
file said stays in its history of places. A phone's fix wanders 10-50 m round a house: photos not set to any place
within NEAR_M of one are offered under it, to be set to it. The others are grouped round the densest spot first,
each group within RADIUS_M of its middle: a group is a place not saved yet when it has MIN_PHOTOS. Approximate
places (a town, a region: error over APPROX_M) are left out.
Nothing here asks another server; names are suggested from the folders and lab2's own map."""

import collections
import math
import re

RADIUS_M = 75.0
NEAR_M = 150.0
MIN_PHOTOS = 3
APPROX_M = 500.0
PREVIEWS = 6
CELL_DEG = 0.0007  # about 75 m north-south


def metres(lat1, lon1, lat2, lon2):
    """Distance on the ground, close enough under a few km."""
    dy = (lat2 - lat1) * 111320.0
    dx = (lon2 - lon1) * 111320.0 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def _spread(items, most=PREVIEWS):
    """A few of them across their dates: the first, the last and between."""
    items = sorted(items, key=lambda i: (i.date or (), i.id))
    if len(items) <= most:
        return [i.id for i in items]
    step = (len(items) - 1) / (most - 1)
    return [items[round(k * step)].id for k in range(most)]


class Found:
    """Made once per snapshot and set of saved places: at[file_id] = the saved place it is set to, near[place id] =
    photos set to none within NEAR_M of it (the nearest), groups (not saved)."""

    def __init__(self, snap, saved, set_to=None, dismissed=()):
        set_to = set_to or {}
        self.places = {p["id"]: p for p in saved}
        self.at = {}
        loose = []
        grid = collections.defaultdict(list)
        for p in saved:
            grid[(int(p["lat"] // CELL_DEG), int(p["lon"] // CELL_DEG))].append(p)
        cells = int(NEAR_M / 75.0) + 1
        near = collections.defaultdict(list)
        for item in snap.items:
            if item.id in set_to and set_to[item.id] in self.places:
                self.at[item.id] = set_to[item.id]
                continue
            if item.lat is None or item.lon is None or (item.error_m or 0) > APPROX_M:
                continue
            cy, cx = int(item.lat // CELL_DEG), int(item.lon // CELL_DEG)
            best = None
            for dy in range(-cells, cells + 1):
                for dx in range(-cells, cells + 1):
                    for p in grid.get((cy + dy, cx + dx), ()):
                        d = metres(item.lat, item.lon, p["lat"], p["lon"])
                        if d <= NEAR_M and (best is None or d < best[0]):
                            best = (d, p["id"])
            if best:
                near[best[1]].append(item)
            else:
                loose.append(item)
        self.near = near
        self.groups, self.lone = self._group(loose, dismissed)
        self.by_place = collections.defaultdict(list)
        items = {i.id: i for i in snap.items}
        for fid, pid in self.at.items():
            if fid in items:
                self.by_place[pid].append(items[fid])

    @staticmethod
    def _group(items, dismissed):
        cells = collections.defaultdict(list)
        for i in items:
            cells[(int(i.lat // CELL_DEG), int(i.lon // CELL_DEG))].append(i)
        taken, groups = set(), []
        for key in sorted(cells, key=lambda k: -len(cells[k])):
            seed = [i for i in cells[key] if i.id not in taken]
            if len(seed) < 1:
                continue
            lat = sum(i.lat for i in seed) / len(seed)
            lon = sum(i.lon for i in seed) / len(seed)
            for _ in range(2):  # the middle of what is round it, twice: it settles on the dense part
                near = [i for dy in (-1, 0, 1) for dx in (-2, -1, 0, 1, 2) for i in cells.get((key[0] + dy, key[1] + dx), ())
                        if i.id not in taken and metres(lat, lon, i.lat, i.lon) <= RADIUS_M]
                if not near:
                    break
                lat = sum(i.lat for i in near) / len(near)
                lon = sum(i.lon for i in near) / len(near)
            if len(near) < MIN_PHOTOS:
                continue
            taken.update(i.id for i in near)
            if any(metres(lat, lon, d[0], d[1]) <= RADIUS_M for d in dismissed):
                continue
            far = sorted(metres(lat, lon, i.lat, i.lon) for i in near)
            days = {i.date[:3] for i in near if i.date}
            dated = sorted(i.date for i in near if i.date)
            folders = collections.Counter(i.folder for i in near).most_common(3)
            groups.append({"key": f"{lat:.5f},{lon:.5f}", "lat": round(lat, 6), "lon": round(lon, 6),
                           "spread_m": round(max(far[int(0.9 * (len(far) - 1))], 5.0)), "photos": len(near),
                           "points": [[round(i.lat, 6), round(i.lon, 6)] for i in near[:300]],
                           "by_hand": sum(1 for i in near if i.place_by_hand), "days": len(days),
                           "first": "%04d-%02d-%02d" % dated[0][:3] if dated else None,
                           "last": "%04d-%02d-%02d" % dated[-1][:3] if dated else None,
                           "folders": [{"path": f, "photos": n} for f, n in folders], "previews": _spread(near),
                           "ids": [i.id for i in near]})
        groups.sort(key=lambda g: -g["photos"])
        lone = len(items) - len(taken)
        return groups, lone

    def files_of(self, place_id):
        return self.by_place.get(int(place_id), [])

    def ids_at(self, key):
        """p12: the photos set to saved place 12; n12: those near it set to none; g35.12345,-5.12345: a group's."""
        if key.startswith("p") and key[1:].isdigit():
            return {i.id for i in self.files_of(int(key[1:]))}
        if key.startswith("n") and key[1:].isdigit():
            return {i.id for i in self.near.get(int(key[1:]), [])}
        g = next((g for g in self.groups if g["key"] == key[1:]), None) if key.startswith("g") else None
        return set(g["ids"]) if g else set()


# ---- names to suggest -------------------------------------------------------------------------------------------

_DATE = re.compile(r"^\d{4}(-\d{2}){0,2}(_TO_\d{4}(-\d{2}){0,2})?_?", re.I)
AROUND_M = 600.0
POINTS = 1500


def _points(items, where):
    """Photos by the point they are at (to about a metre): [{lat, lon, ids, photos, videos, first, last}], the
    most photos first. where(item) is its point, or None."""
    by = collections.defaultdict(list)
    for item in items:
        at = where(item)
        if at:
            by[(round(at[0], 5), round(at[1], 5))].append(item)
    out = []
    for (lat, lon), group in sorted(by.items(), key=lambda x: -len(x[1]))[:POINTS]:
        dates = sorted("%04d-%02d-%02d" % tuple(i.date[:3]) for i in group if i.date and len(i.date) >= 3)
        out.append({"lat": lat, "lon": lon, "ids": [i.id for i in group], "photos": sum(1 for i in group if i.kind != "video"),
                    "videos": sum(1 for i in group if i.kind == "video"), "first": dates[0] if dates else "",
                    "last": dates[-1] if dates else ""})
    return out


def around(f, place_id, file_gps):
    """One saved place and what is round it, for its map: the photos near it set to no place, by their point; its
    own photos by the point their files say (theirs now is the place's: these show whether the pin is right);
    the other saved places within AROUND_M. file_gps: {file id: (lat, lon)} of its own photos. None: no such place."""
    place = f.places.get(int(place_id))
    if not place:
        return None
    others = [{"id": p["id"], "name": p["name"], "lat": p["lat"], "lon": p["lon"],
               "metres": round(metres(place["lat"], place["lon"], p["lat"], p["lon"]))}
              for p in f.places.values() if p["id"] != place["id"]
              and metres(place["lat"], place["lon"], p["lat"], p["lon"]) <= AROUND_M]
    others.sort(key=lambda p: p["metres"])
    own = f.files_of(place["id"])
    return {"place": {k: place[k] for k in ("id", "name", "lat", "lon")},
            "near": _points(f.near.get(place["id"], []), lambda i: (i.lat, i.lon)),
            "own": _points(own, lambda i: file_gps.get(i.id)), "own_total": len(own),
            "others": others[:50], "near_m": NEAR_M}


_SKIP = {"family", "famille", "friends", "trip", "to", "and", "the", "with", "photos", "img", "dcim", "camera", "misc", "unknown", "town"}


def folder_name(path):
    """A place's name a folder says, if any: 2024-02-18_FAMILY_CAP_TESTEL → Cap Testel; 2014-08-04_FAMILY → ''."""
    last = _DATE.sub("", path.rsplit("/", 1)[-1])
    words = [w for w in re.split(r"[_\-\s]+", last) if w and w.lower() not in _SKIP and not w.isdigit()]
    return " ".join(w.capitalize() if w.isupper() or w.islower() else w for w in words)


def suggest(group, saved, where=None):
    """[{name, why, kind?}] for a group: the folder's words, lab2's map (what is right there, the street), a saved
    place near it to join. where: address.at's answer for its middle (lab2's map), or None."""
    out, seen = [], set()

    def add(name, why, **more):
        name = " ".join(str(name).split())[:80]
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append({"name": name, "why": why, **more})

    for f in group["folders"]:
        n = folder_name(f["path"])
        if n:
            add(n, f"the folder {f['path'].rsplit('/', 1)[-1]}")
    if where:
        for thing in (where.get("near") or [])[:3]:
            if thing.get("name") and (thing.get("metres") or 0) <= 150:
                add(thing["name"], f"{thing.get('about') or 'on the map'}, {round(thing.get('metres') or 0)} m away")
        town = where.get("town") or where.get("village")
        if where.get("street") and town:
            # Many days over a long time at one spot of a street: a home, most often.
            homely = group["days"] >= 8
            add(f"{'Home on ' if homely else ''}{where['street']}, {town}", "the street on lab2's map", **({"kind": "home"} if homely else {}))
        elif town:
            add(f"{where.get('district') + ', ' if where.get('district') else ''}{town}", "the town")
    for p in saved:
        d = metres(group["lat"], group["lon"], p["lat"], p["lon"])
        if d <= 1000:
            add(p["name"], f"your place {round(d)} m away", join=p["id"], metres=round(d))
    return out[:6]
