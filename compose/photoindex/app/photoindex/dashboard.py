"""The dashboard's numbers (web.py), from the index alone: it never reads the
library, except face crops (faces.py).

One pass loads what is known of every present photo and video (about 25,000
rows) and works everything out in Python; the result is kept until the index
changes (Cache: an edit by hand is put in at once, the rest made again aside).
A photo's place and date are its sidecar's when it has one (as Immich and
the photo tools read them). A place's precision is GPSHPositioningError (or
Apple's LocationAccuracyHorizontal), as the photo tools write it: from 1 km
it counts as approximate."""

import collections
import datetime
import gzip
import json
import math
import os
import re
import threading
import time

from . import db, thermal

ROWS = """
SELECT f.id, f.path, f.kind, f.ext, f.size, f.data_md5, f.hash_error, f.meta_error, f.hashed_at, f.verified_at,
       m.date_taken, m.date_offset, m.gps_lat, m.gps_lon, m.gps_error_m, m.make, m.model, m.duration_s,
       m.width, m.height, p.width AS pic_width, p.height AS pic_height,
       s.date_taken AS side_date, s.gps_lat AS side_lat, s.gps_lon AS side_lon, s.gps_error_m AS side_error,
       p.data_md5 AS pic_md5, p.error AS pic_error, p.faces AS pic_faces,
       g.lat AS set_lat, g.lon AS set_lon, g.error_m AS set_error, d.taken AS set_date, d.zone AS set_zone,
       t.quarters AS set_turn, mv.folder AS move_to
FROM files f
LEFT JOIN gps_set g ON g.file_id = f.id
LEFT JOIN date_set d ON d.file_id = f.id
LEFT JOIN turn_set t ON t.file_id = f.id
LEFT JOIN move_set mv ON mv.file_id = f.id AND mv.written_at IS NULL
LEFT JOIN meta m ON m.file_id = f.id
LEFT JOIN (SELECT sidecar_of, MAX(id) AS id FROM files
           WHERE present = 1 AND lower(ext) = 'xmp' AND sidecar_of IS NOT NULL GROUP BY sidecar_of) x
       ON x.sidecar_of = f.id
LEFT JOIN meta s ON s.file_id = x.id
LEFT JOIN pictures p ON p.file_id = f.id
WHERE f.present = 1 AND f.kind IN ('photo', 'video') AND f.id NOT IN (SELECT file_id FROM trash_set)"""

APPROXIMATE_M = 1000
MAKERS = {"samsung": "Samsung", "apple": "Apple", "huawei": "Huawei", "xiaomi": "Xiaomi", "nikon": "Nikon",
          "nikon corporation": "Nikon", "canon": "Canon", "sony": "Sony", "infinix": "Infinix", "oppo": "OPPO",
          "lge": "LG", "lg electronics": "LG", "motorola": "Motorola", "google": "Google", "oneplus": "OnePlus",
          "hmd global": "Nokia", "nokia": "Nokia", "tecno": "TECNO", "realme": "realme", "gopro": "GoPro",
          "dji": "DJI", "fujifilm": "Fujifilm", "olympus imaging corp.": "Olympus", "panasonic": "Panasonic"}
ZONE = re.compile(r"([+-]\d\d:?\d\d|Z)$")


def precision(error_m):
    if error_m is None or error_m < 1000:
        return "exact"
    if error_m < 5000:
        return "1km"
    if error_m < 50000:
        return "5km"
    return "50km"


def parse_date(text):
    match = re.match(r"(\d{4})\D(\d{2})\D(\d{2})(?:\D(\d{2}))?", text or "")
    if not match:
        return None
    year, month, day = int(match[1]), int(match[2]), int(match[3])
    if not (1900 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31):
        return None
    return year, month, day


class Item:
    __slots__ = ("id", "path", "folder", "theme", "kind", "ext", "size", "md5", "hash_error", "verified_at",
                 "lat", "lon", "error_m", "place_by_hand", "place_from", "date", "zone", "date_by_hand", "camera", "duration", "turn",
                 "vision", "faces", "maker", "pixels", "turn_by_hand", "moved_from", "_text", "when")

    def search_text(self):
        """Its folder (the one it is shown in) and name as the search compares them (search.py), made once."""
        if self._text is None:
            from . import search
            self._text = search.item_text(self)
        return self._text

    def __init__(self, row):
        self.id, self.path, self.kind, self.size = row["id"], row["path"], row["kind"], row["size"] or 0
        self.ext = (row["ext"] or "").lower()
        # The folder it is shown in: the one it is to go to (fixes.move_set) until step 7 moves it; path stays the file's.
        self.folder = row["move_to"] or os.path.dirname(row["path"])
        self.moved_from = os.path.dirname(row["path"]) if row["move_to"] else None
        self._text = None
        self.theme = self.folder.split("/", 1)[0] if "/" in self.folder else self.folder
        self.md5, self.hash_error = row["data_md5"], row["hash_error"]
        # Hashing stamps verified_at too: only a later stamp is a damage check (scrub.py) reading it again.
        verified, hashed = row["verified_at"], row["hashed_at"]
        self.verified_at = verified if verified and hashed and verified > hashed else None
        if row["set_lat"] is not None:  # set in photoindex (taken.py): wins until written into the file
            self.lat, self.lon, self.error_m, self.place_by_hand = row["set_lat"], row["set_lon"], row["set_error"], True
            self.place_from = "set"
        elif row["side_lat"] is not None:
            self.lat, self.lon, self.error_m, self.place_by_hand = row["side_lat"], row["side_lon"], row["side_error"], True
            self.place_from = "sidecar"
        else:
            self.lat, self.lon, self.error_m, self.place_by_hand = row["gps_lat"], row["gps_lon"], row["gps_error_m"], False
            self.place_from = "file" if self.lat is not None else None
        text = row["set_date"] or row["side_date"] or row["date_taken"]
        self.when = text  # as known: 2013-01-28T15:48:50, with a zone or not (gaps.py reads its time)
        self.date = parse_date(text)
        self.date_by_hand = bool((row["set_date"] or row["side_date"]) and self.date)
        self.zone = bool(row["set_zone"] if row["set_date"] else (row["date_offset"] or (text and ZONE.search(str(text).strip()))))
        self.turn = row["set_turn"] or 0
        self.turn_by_hand = row["set_turn"] is not None  # turned here, or said to be right: no "maybe turned"
        make, model = (row["make"] or "").strip(), (row["model"] or "").strip()
        # One spelling per maker: phones write "samsung", "SAMSUNG" or "Samsung".
        make = MAKERS.get(make.lower(), make)
        if model.lower().startswith(make.lower()) and make:
            model = model[len(make):].strip()
        self.camera = f"{make} {model}".strip() if make else model
        self.maker = make
        # Real pixels, as decoded by the fingerprint step, before what the tags say.
        width, height = row["pic_width"] or row["width"], row["pic_height"] or row["height"]
        self.pixels = (width, height) if width and height else None
        self.duration = row["duration_s"] or 0
        if row["pic_error"] and row["pic_md5"] == self.md5:
            self.vision = "failed"
        elif row["pic_md5"] and row["pic_md5"] == self.md5:
            self.vision = "done"
        else:
            self.vision = "waiting"
        self.faces = row["pic_faces"] or 0


def plain_name(text):
    """Fès, fes, FES → fes."""
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).replace("-", " ").split())


class Towns:
    """The nearest town of 15,000 people or more (GeoNames, CC BY 4.0), in a 1° grid. Found by its name or by
    one of its other names (Lisboa, Wien, Roma: GeoNames' alternate names, in Latin letters or Arabic, added
    2026-12-31): a town's own name always wins over another town's other name, then the biggest; a short other
    name counts only when it starts as the town's own (Roma for Rome, not Pets for Pécs)."""

    def __init__(self, path=os.path.join(os.path.dirname(__file__), "data", "cities.tsv.gz")):
        self.grid = collections.defaultdict(list)
        self.names = {}
        others = {}
        with gzip.open(path, "rt", encoding="utf-8") as file:
            for line in file:
                name, country, lat, lon, population, *more = line.rstrip("\n").split("\t")
                lat, lon = float(lat), float(lon)
                # Population in thousands.
                town = (lat, lon, name, country, int(population) * 1000)
                self.grid[(math.floor(lat), math.floor(lon))].append(town)
                key = plain_name(name)
                if key not in self.names or self.names[key][4] < town[4]:
                    self.names[key] = town
                for other in (more[0].split("|") if more and more[0] else ()):
                    key = plain_name(other)
                    # A short one only when it starts as the town's own name: Roma for Rome, not Pets for Pécs
                    # (a folder of pets is no town).
                    if len(key) < 4 or (len(key) == 4 and key[:3] != plain_name(name)[:3]):
                        continue
                    if key not in others or others[key][4] < town[4]:
                        others[key] = town
        for key, town in others.items():
            self.names.setdefault(key, town)

    def named(self, text):
        """A town of that name (the biggest of the name): (lat, lon, name, country) or None."""
        town = self.names.get(plain_name(text))
        return town[:4] if town else None

    def near(self, lat, lon, within_km=40):
        best, best_km = None, within_km
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for town in self.grid.get((math.floor(lat) + dy, math.floor(lon) + dx), ()):
                    km = distance_km(lat, lon, town[0], town[1])
                    # A big city wins over a suburb a little nearer.
                    score = km / (1 + math.log10(max(town[4], 15000) / 15000))
                    if score < best_km:
                        best, best_km = town, score
        return (best[2], best[3]) if best else None


def distance_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(a)))


_towns = None
_towns_lock = threading.Lock()


_borders = None


def use_borders(found):
    """Names places by the commune they are in (borders.py) where border files cover them."""
    global _borders
    _borders = found


def borders():
    """The border files in use (borders.Borders), or None."""
    return _borders


def town_name(lat, lon):
    """The commune the point is in where the border files reach; elsewhere the nearest big town (GeoNames),
    which put a village 60 km out under the city's name."""
    if _borders is not None:
        name = _borders.town(lat, lon)
        if name:
            return name
    town = towns().near(lat, lon)
    return f"{town[0]}, {town[1]}" if town else None


def towns():
    global _towns
    with _towns_lock:
        if _towns is None:
            _towns = Towns()
        return _towns


def _part(key, label, count, hint, total):
    return {"key": key, "label": label, "count": count, "pct": round(100 * count / total, 1) if total else 0.0,
            "hint": hint}


class Snapshot:
    """Everything the page shows, worked out once from the index."""

    def __init__(self, connection, today=None):
        from . import fixes, taken, trash
        taken.ensure(connection)
        fixes.ensure(connection)
        trash.ensure(connection)
        self.items = [Item(row) for row in connection.execute(ROWS)]
        self.today = today or datetime.date.today()
        one = lambda sql, *a: connection.execute(sql, a).fetchone()[0]  # noqa: E731
        self.rot = one("SELECT COUNT(*) FROM events WHERE kind = 'rot'")
        self.unstable = one("SELECT COUNT(*) FROM events WHERE kind = 'unstable'")
        self.moved_week = one("SELECT COUNT(*) FROM events WHERE kind = 'moved' AND at >= ?", self._ago(7))
        self.gone_week = one("SELECT COUNT(*) FROM events WHERE kind = 'gone' AND at >= ?", self._ago(7))
        self.unreadable = one("SELECT COUNT(*) FROM files WHERE present = 1 AND kind IN ('photo', 'video') "
                              "AND meta_error IS NOT NULL")
        self.faces_total = one("SELECT COUNT(*) FROM faces")
        self.others = [dict(r) for r in connection.execute(
            "SELECT upper(COALESCE(NULLIF(ext, ''), '?')) AS format, kind, COUNT(*) AS files, SUM(size) AS bytes "
            "FROM files WHERE present = 1 AND kind NOT IN ('photo', 'video') GROUP BY 1, 2")]
        self.similar = dict(connection.execute("SELECT kind, COUNT(*) FROM similar GROUP BY kind").fetchall())

    def patched(self, database, ids):
        """A copy with these files read again (a place, a date, a turn set by hand), the rest kept."""
        import copy
        ids = sorted({int(i) for i in ids})
        fresh = {}
        connection = db.connect(database)
        try:
            for k in range(0, len(ids), 500):
                part = ids[k:k + 500]
                for row in connection.execute(ROWS + f" AND f.id IN ({','.join('?' * len(part))})", part):
                    fresh[row["id"]] = Item(row)
        finally:
            connection.close()
        wanted = set(ids)
        new = copy.copy(self)
        new.items = [fresh.get(i.id, i) for i in self.items if i.id not in wanted or i.id in fresh]
        # One shown again (out of the trash): put back in the index's order.
        back = set(fresh) - {i.id for i in self.items}
        if back:
            new.items = sorted(new.items + [fresh[i] for i in back], key=lambda i: i.id)
        new.__dict__.pop("_spots", None)
        # What changed, for the photo list to redo only those (browse._table_for); one step back at most.
        self.__dict__.pop("patched_from", None)
        new.patched_from, new.patched_ids = self, wanted
        return new

    def _ago(self, days):
        moment = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
        return moment.isoformat(timespec="seconds")

    # ---- the top of the page --------------------------------------------------------------------

    def overview(self):
        photos = [i for i in self.items if i.kind == "photo"]
        videos = [i for i in self.items if i.kind == "video"]
        years = [i.date[0] for i in self.items if i.date]
        return {
            "files": len(self.items), "photos": len(photos), "videos": len(videos),
            "bytes": sum(i.size for i in self.items), "photo_bytes": sum(i.size for i in photos),
            "video_bytes": sum(i.size for i in videos), "video_hours": round(sum(i.duration for i in videos) / 3600, 1),
            "first_year": min(years) if years else None, "last_year": max(years) if years else None,
            "faces": self.faces_total, "duplicates": self.similar,
        }

    def coverage(self):
        items, total = self.items, len(self.items)
        hashed = [i for i in items if i.md5]
        checked_since = self._ago(30)
        checked = sum(1 for i in items if i.verified_at and i.verified_at >= checked_since)
        dated = [i for i in items if i.date]
        placed = [i for i in items if i.lat is not None]
        level = collections.Counter(precision(i.error_m) for i in placed)
        done = [i for i in items if i.vision == "done"]
        failed = sum(1 for i in items if i.vision == "failed")
        by_hand = sum(1 for i in placed if i.place_by_hand)
        part = lambda *a: _part(*a, total)  # noqa: E731
        return [
            {"key": "hash", "label": "Hashed", "hint": "the file's own fingerprint", "count": len(hashed),
             "title": "Every file hashed" if len(hashed) == total else f"{total - len(hashed):,} not hashed yet",
             "note": "Two hashes per file: the whole file (exact copies, damage), and the picture alone, which "
                     "stays the same when tags are edited.",
             "parts": [part("checked", "Hashed and checked again", sum(1 for i in hashed if i.verified_at),
                            "Read again from the disk later; it still matched"),
                       part("once", "Hashed once", sum(1 for i in hashed if not i.verified_at),
                            "Checked again in the coming nights"),
                       part("failed", "Could not be read", sum(1 for i in items if not i.md5 and i.hash_error),
                            "The disk refused it: see Health"),
                       part("waiting", "Waiting", sum(1 for i in items if not i.md5 and not i.hash_error),
                            "In the next run")]},
            {"key": "date", "label": "Date", "hint": "when it was taken", "count": len(dated), "fix": True,
             "title": f"{total - len(dated):,} have no date taken" if total - len(dated) else "Every file has a date",
             "note": "The time zone tells whether 14:00 was 14:00 where you were. A file with no date sorts at the "
                     "wrong place in every app.",
             "parts": [part("zone", "Date and time zone", sum(1 for i in dated if i.zone and not i.date_by_hand),
                            "The exact moment, anywhere"),
                       part("nozone", "Date, no time zone", sum(1 for i in dated if not i.zone and not i.date_by_hand),
                            "The right day and hour; the zone is unknown"),
                       part("hand", "Set by hand", sum(1 for i in dated if i.date_by_hand),
                            "In a sidecar: the photo tools or Immich"),
                       part("none", "No date", total - len(dated), "Can be set offline")]},
            {"key": "gps", "label": "GPS", "hint": "where it was taken", "count": len(placed), "fix": True,
             "title": f"{total - len(placed):,} have no place" if total - len(placed) else "Every file has a place",
             "note": "Precision comes from the GPSHPositioningError tag (LocationAccuracyHorizontal in Apple "
                     "videos), as the photo tools write it. "
                     + (f"{by_hand:,} place was set by hand." if by_hand == 1 else f"{by_hand:,} places were set by hand."),
             "parts": [part("exact", "Exact", level["exact"], "From the phone, or set on the spot"),
                       part("1km", "About 1 km", level["1km"], "A neighbourhood"),
                       part("5km", "About 5 km", level["5km"], "A city or town"),
                       part("50km", "About 50 km", level["50km"], "A region"),
                       part("none", "No place", total - len(placed), "Can be set offline")]},
            {"key": "fp", "label": "Fingerprint", "hint": "what it looks like", "count": len(done),
             "title": "Every picture fingerprinted" if len(done) == total else "Fingerprints are being made",
             "note": "What each picture looks like (SSCD and PDQ), to find edited copies, burst shots and "
                     "look-alikes. Videos: a frame every 5 s or more.",
             "parts": [part("done", "Done", len(done), "Photos, and frames of videos"),
                       part("failed", "Could not be read", failed, "A broken or unusual file"),
                       part("waiting", "Waiting", total - len(done) - failed, "In the next run")]},
            {"key": "faces", "label": "Faces", "hint": "looked for", "count": len(done),
             "title": f"{self.faces_total:,} faces found",
             "note": "Faces are found here (SCRFD) and described (ArcFace); grouping them by person, and naming "
                     "each group once, comes next.",
             "parts": [part("with", "With faces", sum(1 for i in done if i.faces), "At least one face"),
                       part("without", "No face", sum(1 for i in done if not i.faces), "Places, objects, screenshots"),
                       part("waiting", "Not looked at yet", total - len(done), "In the next run")]},
            {"key": "check", "label": "Damage check", "hint": "in the last 30 days", "count": checked,
             "title": "Nothing damaged" if not self.rot else f"{self.rot} damaged files",
             "note": "Disks can silently change a few bytes of an old file. Each night 15 GB is read again and "
                     "compared with its hash: the whole library about once a month.",
             "parts": [part("recent", "Checked in the last 30 days", checked, "Matched its hash"),
                       part("older", "Checked before", sum(1 for i in items if i.verified_at) - checked,
                            "Due again soon"),
                       part("never", "Not checked again yet", sum(1 for i in items if not i.verified_at),
                            "Comes in the next nights"),
                       part("rot", "Damaged", self.rot, "Two reads agree, and not with the hash")]},
        ]

    # ---- what to fix -----------------------------------------------------------------------------

    def missing(self, what):
        if what == "date":
            return [i for i in self.items if not i.date]
        if what == "gps":
            return [i for i in self.items if i.lat is None or precision(i.error_m) != "exact"]
        raise KeyError(what)

    def fix_folders(self, what, limit=300):
        rows = collections.defaultdict(lambda: {"files": 0, "missing": 0, "approximate": 0})
        for i in self.items:
            row = rows[i.folder]
            row["files"] += 1
            if what == "date" and not i.date:
                row["missing"] += 1
            elif what == "gps":
                if i.lat is None:
                    row["missing"] += 1
                elif precision(i.error_m) != "exact":
                    row["approximate"] += 1
        found = [{"folder": folder, **row} for folder, row in rows.items() if row["missing"] or row["approximate"]]
        found.sort(key=lambda r: (-r["missing"], -r["approximate"], r["folder"]))
        return {"folders": len(found), "rows": found[:limit]}

    def fix_export(self, what):
        """The files to fix, grouped by folder: for the offline app (JSON) or a spreadsheet (CSV)."""
        groups = collections.defaultdict(list)
        for i in sorted(self.missing(what), key=lambda i: i.path):
            entry = {"path": i.path, "kind": i.kind, "data_md5": i.md5}
            if what == "gps":
                entry["precision"] = "none" if i.lat is None else precision(i.error_m)
                if i.lat is not None:
                    entry.update(lat=round(i.lat, 6), lon=round(i.lon, 6), error_m=i.error_m)
            if i.date:
                entry["date"] = "%04d-%02d-%02d" % i.date
            groups[i.folder].append(entry)
        return {"kind": "missing-place" if what == "gps" else "missing-date", "made": db.now(),
                "files": sum(len(v) for v in groups.values()),
                "folders": [{"folder": folder, "files": files} for folder, files in sorted(groups.items())]}

    # ---- charts ------------------------------------------------------------------------------------

    def places(self):
        """Spots about 1 km wide, with their counts, and the top places by town."""
        spots = collections.defaultdict(lambda: [0, 0, 0, None, None])
        for i in self.items:
            if i.lat is None:
                continue
            key = (round(i.lat, 2), round(i.lon, 2), precision(i.error_m))
            spot = spots[key]
            spot[0 if i.kind == "photo" else 1] += 1
            spot[2] = max(spot[2], i.error_m or 0)
            if i.date:
                spot[3] = min(spot[3] or 9999, i.date[0])
                spot[4] = max(spot[4] or 0, i.date[0])
        points = [{"lat": k[0], "lon": k[1], "photos": v[0], "videos": v[1], "precision": k[2],
                   "error_m": v[2] or None, "from": v[3], "to": v[4]} for k, v in spots.items()]
        # Each photo is counted under the town of its own ~10 m spot, the same name the map's spots carry.
        named = collections.defaultdict(lambda: {"photos": 0, "videos": 0, "lat": 0.0, "lon": 0.0, "n": 0})
        for i in self.items:
            if i.lat is None:
                continue
            lat, lon = round(i.lat, 4), round(i.lon, 4)
            place = named[town_name(lat, lon) or f"{lat:.2f}, {lon:.2f}"]
            place["photos" if i.kind == "photo" else "videos"] += 1
            place["lat"] += lat
            place["lon"] += lon
            place["n"] += 1
        top = sorted(({"name": k, "photos": v["photos"], "videos": v["videos"], "lat": v["lat"] / v["n"],
                       "lon": v["lon"] / v["n"]} for k, v in named.items()), key=lambda t: -(t["photos"] + t["videos"]))
        return {"points": points, "top": top[:40], "places": len(top),
                "with_place": sum(p["photos"] + p["videos"] for p in points)}

    def spots(self):
        if getattr(self, "_spots", None) is None:
            self._spots = self._make_spots()
        return self._spots

    def _make_spots(self):
        """Every place about 10 m wide, for the street map: its counts, years and a few files to show."""
        found = collections.defaultdict(lambda: {"photos": 0, "videos": 0, "error_m": 0, "from": None, "to": None,
                                                 "ids": []})
        for i in sorted((i for i in self.items if i.lat is not None), key=lambda i: i.date or (0, 0, 0), reverse=True):
            spot = found[(round(i.lat, 4), round(i.lon, 4), precision(i.error_m))]
            spot["photos" if i.kind == "photo" else "videos"] += 1
            spot["error_m"] = max(spot["error_m"], i.error_m or 0)
            if i.date:
                spot["from"] = min(spot["from"] or 9999, i.date[0])
                spot["to"] = max(spot["to"] or 0, i.date[0])
            if len(spot["ids"]) < 8:
                spot["ids"].append(i.id)
        names, index, out = [], {}, []
        for k, v in found.items():
            name = town_name(k[0], k[1]) or ""
            if name not in index:
                index[name] = len(names)
                names.append(name)
            out.append([k[1], k[0], v["photos"], v["videos"], k[2], v["error_m"] or None, v["from"], v["to"], v["ids"],
                        index[name]])
        return {"spots": out, "towns": names}

    def spot_files(self, lon, lat, level, kind="all", offset=0, limit=48):
        """Every photo and video of one spot of the map (as spots() rounds it), newest first."""
        wanted = [i for i in self.items if i.lat is not None and round(i.lat, 4) == round(lat, 4)
                  and round(i.lon, 4) == round(lon, 4) and precision(i.error_m) == level
                  and (kind == "all" or i.kind == kind.rstrip("s"))]
        wanted.sort(key=lambda i: (i.date or (0, 0, 0), i.id), reverse=True)
        return {"total": len(wanted), "offset": offset,
                "files": [{"id": i.id, "kind": i.kind, "name": i.path.rsplit("/", 1)[-1], "path": i.path,
                           "date": "%04d-%02d-%02d" % i.date if i.date else None} for i in wanted[offset:offset + limit]]}

    def spots_files(self, keys, offset=0, limit=48, ids=False):
        """Every photo and video of some spots of the map at once (each (lon, lat, level) as spots() rounds it),
        newest first; ids: every id too (to set them all)."""
        wanted = {(round(lat, 4), round(lon, 4), level) for lon, lat, level in keys}
        found = [i for i in self.items if i.lat is not None and (round(i.lat, 4), round(i.lon, 4), precision(i.error_m)) in wanted]
        found.sort(key=lambda i: (i.date or (0, 0, 0), i.id), reverse=True)
        out = {"total": len(found), "offset": offset,
               "files": [{"id": i.id, "kind": i.kind, "name": i.path.rsplit("/", 1)[-1], "path": i.path,
                          "date": "%04d-%02d-%02d" % i.date if i.date else None} for i in found[offset:offset + limit]]}
        if ids:
            out["ids"] = [i.id for i in found]
        return out

    def timeline(self):
        months = collections.Counter((i.date[0], i.date[1], i.kind) for i in self.items if i.date)
        if not months:
            return {"months": [], "photos": [], "videos": [], "undated": len(self.items)}
        first, last = min(k[:2] for k in months), max(k[:2] for k in months)
        labels, photos, videos = [], [], []
        year, month = first
        while (year, month) <= last:
            labels.append(f"{year}-{month:02d}")
            photos.append(months[(year, month, "photo")])
            videos.append(months[(year, month, "video")])
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        yearly = collections.Counter(i.date[0] for i in self.items if i.date)
        busiest = max(yearly, key=yearly.get)
        daily = collections.Counter(("%04d-%02d-%02d" % i.date, i.kind) for i in self.items if i.date)
        days = [[d, daily[(d, "photo")], daily[(d, "video")]] for d in sorted({d for d, _ in daily})]
        return {"months": labels, "photos": photos, "videos": videos, "days": days, "busiest": busiest,
                "busiest_count": yearly[busiest], "undated": sum(1 for i in self.items if not i.date)}

    def calendar(self, year=None):
        years = sorted({i.date[0] for i in self.items if i.date}, reverse=True)
        if not years:
            return {"years": [], "year": None, "days": []}
        year = year if year in years else years[0]
        days = collections.Counter("%04d-%02d-%02d" % i.date for i in self.items if i.date and i.date[0] == year)
        return {"years": years, "year": year, "days": sorted(days.items())}

    def formats(self):
        found = collections.defaultdict(lambda: {"files": 0, "bytes": 0, "kind": ""})
        for i in self.items:
            row = found[i.ext.upper() or "?"]
            row["files"] += 1
            row["bytes"] += i.size
            row["kind"] = i.kind
        rows = [{"format": k, **v} for k, v in found.items()]
        rows += [{"format": r["format"], "kind": r["kind"], "files": r["files"], "bytes": r["bytes"] or 0} for r in self.others]
        return sorted(rows, key=lambda r: -r["files"])

    def folders(self, path=""):
        """The folders right inside one folder of the library ("" for the themes), with what each holds."""
        prefix = path.strip("/")
        depth = len(prefix.split("/")) if prefix else 0
        found = collections.defaultdict(lambda: {"files": 0, "bytes": 0, "deeper": False})
        loose = {"files": 0, "bytes": 0}
        for i in self.items:
            parts = i.path.split("/")
            if prefix and parts[:depth] != prefix.split("/"):
                continue
            rest = parts[depth:]
            if len(rest) == 1:
                loose["files"] += 1
                loose["bytes"] += i.size
                continue
            cell = found[rest[0]]
            cell["files"] += 1
            cell["bytes"] += i.size
            cell["deeper"] = cell["deeper"] or len(rest) > 2
        rows = [{"name": k, "path": f"{prefix}/{k}" if prefix else k, **v} for k, v in found.items()]
        if loose["files"]:
            rows.append({"name": "(files right here)", "path": None, "deeper": False, **loose})
        rows.sort(key=lambda r: (-r["files"], r["name"]))
        return {"path": prefix, "files": sum(r["files"] for r in rows), "bytes": sum(r["bytes"] for r in rows),
                "folders": rows}

    def cameras(self, limit=10):
        """The cameras with the most files, and what the files say about each: years used, the biggest photo and
        video it made (real pixels when the fingerprint step has decoded them)."""
        by = collections.defaultdict(list)
        for i in self.items:
            by[i.camera or ""].append(i)
        unknown = by.pop("", [])
        ranked = sorted(by.items(), key=lambda kv: -len(kv[1]))
        top, rest = ranked[:limit], ranked[limit:]

        def biggest(items, kind):
            sizes = [i.pixels for i in items if i.kind == kind and i.pixels]
            return list(max(sizes, key=lambda wh: wh[0] * wh[1])) if sizes else None

        rows = []
        for name, items in top:
            years = [i.date[0] for i in items if i.date]
            rows.append({"camera": name, "maker": items[0].maker, "files": len(items),
                         "photos": sum(1 for i in items if i.kind == "photo"), "videos": sum(1 for i in items if i.kind == "video"),
                         "from": min(years) if years else None, "to": max(years) if years else None,
                         "photo_px": biggest(items, "photo"), "video_px": biggest(items, "video")})
        if rest:
            rows.append({"camera": "Other cameras", "files": sum(len(v) for _, v in rest), "group": len(rest)})
        if unknown:
            rows.append({"camera": "No camera in the tags", "files": len(unknown)})
        return rows

    def health(self):
        checked_since = self._ago(30)
        return {"checked_30_days": sum(1 for i in self.items if i.verified_at and i.verified_at >= checked_since),
                "rot": self.rot, "unstable": self.unstable, "unreadable_tags": self.unreadable,
                "hash_errors": sum(1 for i in self.items if i.hash_error and not i.md5),
                "moved_week": self.moved_week, "gone_week": self.gone_week}


_caches = []


def forget(ids=None):
    """Something it counts was changed by hand: those files (their place, date or turn) are read again at the
    next look, in milliseconds; without ids, all of it is made again then."""
    for cache in _caches:
        cache.forget(ids)


PATCH_AT_MOST = 3000  # files read again at once; more: all of it made again


class Cache:
    """The Snapshot, made once and kept until the index changes; never made again inside a question once there
    is one. An edit by hand (forget with the files) is read into it at once (a few ms); any other change (the
    nightly run, a sidecar written by Dolphin) is seen by the index's files changing and a new one is made aside, at
    most every `seconds`, the old one answering meanwhile."""

    def __init__(self, database, seconds=60):
        self.database, self.seconds = database, seconds
        self.lock = threading.Lock()
        self.made, self.value = 0.0, None
        self.version, self.building, self.all_again = None, False, False
        self.again, self.since = set(), set()  # files to read again; files read again while one is being made
        self.after = None  # called with a new one, aside, before questions use it (the photo list's work)
        _caches.append(self)

    def _version(self):
        """Changes when anything was written to the index since (a commit grows the WAL file, a checkpoint
        writes the database file): no connection held to see it."""
        out = []
        for path in (self.database, self.database + "-wal"):
            try:
                st = os.stat(path)
                out.append((st.st_mtime_ns, st.st_size))
            except OSError:
                out.append(None)
        return tuple(out)

    def forget(self, ids=None):
        with self.lock:
            if ids is None or len(ids) > PATCH_AT_MOST:
                self.all_again = True
            else:
                self.again.update(int(i) for i in ids)

    def stale(self):
        """Made again aside now (a sidecar changed): the next look still gets this one."""
        with self.lock:
            self.made = -1e9

    def _make(self):
        connection = db.connect(self.database)
        try:
            return Snapshot(connection)
        finally:
            connection.close()

    def _aside(self, version):
        try:
            value = self._make()
            if self.after:
                self.after(value)
        except Exception:  # noqa: BLE001 - kept as it was; tried again at the next look
            with self.lock:
                self.building = False
            raise
        with self.lock:
            if self.since:  # edits by hand while it was being made: read again into the new one
                value = value.patched(self.database, self.since)
            self.value, self.version, self.made, self.building = value, version, time.monotonic(), False
            self.since = set()

    def get(self):
        with self.lock:
            if self.value is None or self.all_again:
                version = self._version()
                self.value, self.version, self.made = self._make(), version, time.monotonic()
                self.all_again, self.again, self.since = False, set(), set()
                return self.value
            if self.again:
                self.value = self.value.patched(self.database, self.again)
                if self.building:
                    self.since |= self.again
                self.again = set()
            if not self.building and time.monotonic() - self.made > self.seconds:
                version = self._version()
                if version != self.version or self.made < 0:
                    self.building = True
                    threading.Thread(target=self._aside, args=(version,), name="snapshot", daemon=True).start()
                else:
                    self.made = time.monotonic()
            return self.value


STEPS = [("scan", "Finding new and changed files"), ("tags", "Reading tags"), ("hash", "Hashing"),
         ("vision", "Fingerprints and faces"), ("similar", "Listing duplicates"), ("people", "Grouping faces"), ("faces", "Face pictures"),
         ("thumbs", "Thumbnails"), ("filters", "Filtered photos"), ("play", "Video copies to play"),
         ("scrub", "Damage check"),
         ("backup", "Saving a copy of the index")]


STEP_ABOUT = {
    "scan": "Walks the whole library and notes the files that are new, changed, moved or gone.",
    "tags": "Reads each new or changed file's tags with ExifTool: date, place, camera, people.",
    "hash": "Reads every byte of each new file to make its own fingerprint (BLAKE3), to find exact copies and, later, damage.",
    "vision": "Looks at each photo and video: a fingerprint of what it shows (for look-alike copies) and every face in it.",
    "similar": "Compares the fingerprints and lists the copies and look-alikes for the Duplicates page. About 10 minutes on lab2, and "
              "skipped when no file, fingerprint or tag changed since the last time.",
    "people": "Puts each person's faces together, comparing every face with all the others. Takes about a "
              "minute. Names you give on the People page are kept and win over the guess.",
    "faces": "Cuts each grouped face out of its full-size photo once (a thumbnail is too small for a face), so the "
             "People page shows them at once. Each photo is read once for all its faces.",
    "play": "Makes a copy every browser can play (H.264 in MP4) of each video that isn't one already (iPhone videos "
            "are HEVC): on lab2's graphics chip, newest first, at most 150 minutes a night, paused when hot. Kept with the "
            "thumbnails, never in the library.",
    "thumbs": "Makes the small preview of each photo and video (360 px) once, so the map and the Duplicates page "
              "show them at once instead of reading the big file from the USB disk while you wait.",
    "filters": "Looks at each new photo's small preview for a filter or effect (outlines on black): their faces are "
               "grouped apart, and a filtered copy of a normal photo is listed under Duplicates.",
    "scrub": "Reads 15 GB of old files again and compares them with their fingerprint, to catch a disk that silently changed them.",
    "backup": "Saves a clean copy of the index itself (not the photos) for the nightly backup.",
}


class Heat:
    """lab2's temperature, and whether the run was paused, every 30 s for the last 12 hours (in memory)."""

    def __init__(self, database, sensor, every=30, keep=1440):
        self.database, self.sensor, self.every = database, sensor, every
        self.samples = collections.deque(maxlen=keep)
        self.lock = threading.Lock()

    def sample(self):
        degrees = thermal.read(self.sensor) if self.sensor else None
        paused, phase = False, None
        try:
            connection = db.connect(self.database)
            try:
                run = connection.execute("SELECT status, phase, paused FROM runs ORDER BY id DESC LIMIT 1").fetchone()
            finally:
                connection.close()
            if run and run["status"] == "running":
                paused, phase = bool(run["paused"]), run["phase"]
        except Exception:
            pass
        with self.lock:
            self.samples.append((db.now(), degrees, paused, phase))

    def loop(self, stop):
        while not stop.is_set():
            self.sample()
            stop.wait(self.every)

    def history(self):
        with self.lock:
            return list(self.samples)

    def paused_since(self):
        since = None
        for at, _degrees, paused, _phase in reversed(self.history()):
            if not paused:
                break
            since = at
        return since

    def paused_minutes(self, since_iso):
        """Minutes paused since the run started, from the samples (they cover 12 hours at most)."""
        return round(sum(self.every for at, _d, paused, _p in self.history() if paused and at >= since_iso) / 60)


_seen = collections.defaultdict(lambda: collections.deque(maxlen=400))


def _speed(run, window=900):
    """Files a second for a step that keeps no times of its own (thumbnails, the damage check): from how its
    count moved while the page was looking, over the last 15 minutes. None until a minute of it was seen."""
    key = (run["id"], run["phase"])
    seen = _seen[key]
    now = time.monotonic()
    seen.append((now, run["done"] or 0))
    while seen and now - seen[0][0] > window:
        seen.popleft()
    first_at, first = seen[0]
    if now - first_at < 60 or run["done"] <= first:
        return None
    return (run["done"] - first) / (now - first_at)


def job(connection, sensor, heat=None):
    """The running build, for the strip at the top: its steps, how far, how fast, when it should end."""
    run = connection.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    temperature = thermal.read(sensor) if sensor else None
    if not run or run["status"] != "running":
        last = run["finished"] if run else None
        return {"running": False, "temperature": temperature, "last_finished": last,
                "last_status": run["status"] if run else None}
    window = 900
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=window)).isoformat(timespec="seconds")
    phase, rate, unit, left = run["phase"], None, None, None
    # The whole step's progress, not only this run's: a restarted run carries on where the last one stopped.
    overall = None
    if phase == "vision":
        overall = connection.execute(
            "SELECT COUNT(*), COUNT(p.file_id) FROM files f LEFT JOIN pictures p ON p.file_id = f.id AND p.data_md5 = f.data_md5 "
            "WHERE f.present = 1 AND f.kind IN ('photo', 'video')").fetchone()
        overall = {"done": overall[1], "total": overall[0], "unit": "files"}
    elif phase == "hash":
        row = connection.execute("SELECT COALESCE(SUM(size), 0), COALESCE(SUM(CASE WHEN data_md5 IS NOT NULL THEN size END), 0) "
                                 "FROM files WHERE present = 1 AND kind IN ('photo', 'video')").fetchone()
        overall = {"done": row[1], "total": row[0], "unit": "bytes"}
    if phase == "hash":
        done = connection.execute("SELECT COALESCE(SUM(size), 0) FROM files WHERE hashed_at >= ?", (since,)).fetchone()[0]
        rate, unit = done / window, "bytes"
        left = max(run["bytes_total"] - run["bytes_done"], 0)
        pct = 100 * run["bytes_done"] / run["bytes_total"] if run["bytes_total"] else 0
    else:
        if phase == "vision":
            rate = connection.execute("SELECT COUNT(*) FROM pictures WHERE at >= ?", (since,)).fetchone()[0] / window
        else:
            rate = _speed(run)
        unit = "files"
        left = max(run["total"] - run["done"], 0)
        pct = 100 * run["done"] / run["total"] if run["total"] else 0
    eta = None
    if rate:
        eta = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=left / rate)).isoformat(
            timespec="minutes")
    keys = [k for k, _ in STEPS]
    at = keys.index(phase) if phase in keys else -1
    steps = [{"key": k, "label": label, "about": STEP_ABOUT.get(k, ""), "state": "done" if i < at else "now" if i == at else "next"}
             for i, (k, label) in enumerate(STEPS)]
    labels = dict(STEPS)
    if overall and overall["total"]:
        pct = 100 * overall["done"] / overall["total"]
    return {"running": True, "phase": phase, "label": labels.get(phase, phase), "pct": round(pct, 1), "overall": overall,
            "done": run["done"], "total": run["total"], "bytes_done": run["bytes_done"], "bytes_total": run["bytes_total"],
            "rate": rate, "unit": unit, "eta": eta, "paused": run["paused"],
            "paused_since": heat.paused_since() if heat and run["paused"] else None,
            "paused_minutes": heat.paused_minutes(run["started"]) if heat else None,
            "started": run["started"], "temperature": temperature, "steps": steps, "step": at + 1, "steps_total": len(STEPS)}


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
