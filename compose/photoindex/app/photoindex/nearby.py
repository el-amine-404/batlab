"""The known places near where a photo was taken, to pick the one it shows (the Sacré-Cœur, not "Montmartre").

From the map on lab2 (detail.pmtiles, OpenStreetMap's named places, the "pois" layer at zoom 15): the photo's
GPS stays here, and the answer takes a few milliseconds. The tiles round the point are read and decoded
(Mapbox Vector Tile 2.1: a protocol buffer, read here without a library).

Also, when allowed (settings: nearby_online), Wikipedia's places near a point rounded to about 1 km (two
decimals of a degree): never the exact GPS. Asked for 2 km round it, then measured here from the exact GPS.

The direction the camera faced (GPSImgDirection, in degrees from north) puts what was in front of it first."""

import gzip
import math
import threading
import time

from . import lookup

ZOOM = 15
LAYER = b"pois"
NEAR_M = 500
# What a photo can show as a place (the map's kinds): not shops, places to eat, stops and offices.
KINDS_TEXT = {"place_of_worship": "Place of worship", "attraction": "Attraction", "museum": "Museum",
              "monument": "Monument", "memorial": "Memorial", "castle": "Castle", "viewpoint": "Viewpoint",
              "park": "Park", "garden": "Garden", "beach": "Beach", "artwork": "Artwork", "fountain": "Fountain",
              "theatre": "Theatre", "stadium": "Stadium", "university": "University", "college": "College",
              "school": "School", "zoo": "Zoo", "aquarium": "Aquarium", "library": "Library", "townhall": "Town hall",
              "archaeological_site": "Archaeological site", "ruins": "Ruins", "square": "Square", "peak": "Hill",
              "lighthouse": "Lighthouse", "tower": "Tower", "bridge": "Bridge", "palace": "Palace", "gallery": "Gallery",
              "arts_centre": "Arts centre", "nature_reserve": "Nature reserve", "national_park": "National park",
              "cemetery": "Cemetery", "hospital": "Hospital", "marina": "Marina", "harbour": "Harbour",
              "monastery": "Monastery", "pedestrian": "Square or street", "dog_park": "Park", "waterfall": "Waterfall",
              "cave_entrance": "Cave", "cliff": "Cliff", "fort": "Fort", "city_gate": "City gate", "volcano": "Volcano",
              "wilderness_hut": "Hut", "camp_site": "Camp site", "picnic_site": "Picnic site", "water_park": "Water park",
              "theme_park": "Theme park", "golf_course": "Golf course", "racetrack": "Racetrack", "dam": "Dam",
              "windmill": "Windmill", "observatory": "Observatory", "planetarium": "Planetarium", "spring": "Spring",
              "bay": "Bay", "cape": "Cape", "island": "Island", "islet": "Island", "valley": "Valley",
              "forest": "Forest", "wood": "Forest", "mountain_range": "Mountains", "shrine": "Shrine",
              "train_station": "Station", "aerodrome": "Airport", "airport": "Airport", "pier": "Pier",
              "kasbah": "Kasbah", "medina": "Medina", "souq": "Souk", "hammam": "Hammam"}


# ---- reading vector tiles (protocol buffers) -----------------------------------------------------------------


def _varint(data, at):
    shift = value = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, at
        shift += 7


def _fields(data):
    """(field number, wire type, value) of one message: an int for varints, bytes for lengths."""
    at, end = 0, len(data)
    while at < end:
        key, at = _varint(data, at)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, at = _varint(data, at)
        elif wire == 2:
            size, at = _varint(data, at)
            value, at = data[at:at + size], at + size
        elif wire == 1:
            value, at = data[at:at + 8], at + 8
        elif wire == 5:
            value, at = data[at:at + 4], at + 4
        else:
            raise ValueError("a vector tile not as the format says")
        yield number, wire, value


def _packed(data):
    out, at = [], 0
    while at < len(data):
        value, at = _varint(data, at)
        out.append(value)
    return out


def _value(data):
    import struct
    for number, wire, value in _fields(data):
        if number == 1:
            return bytes(value).decode("utf-8", "replace")
        if number == 2:
            return struct.unpack("<f", bytes(value))[0]
        if number == 3:
            return struct.unpack("<d", bytes(value))[0]
        if number in (4, 5):
            return value
        if number == 6:
            return (value >> 1) ^ -(value & 1)
        if number == 7:
            return bool(value)
    return None


def _first_point(geometry):
    """The first point of a feature (a place is a point; a shape, its first corner), in tile units."""
    if len(geometry) < 3 or geometry[0] & 7 != 1:
        return None
    zig = lambda v: (v >> 1) ^ -(v & 1)  # noqa: E731
    return zig(geometry[1]), zig(geometry[2])


def places_in_tile(data, z, x, y, kinds=None):
    """The named places of a tile of those kinds (by default, the ones a photo can show): [{props, lat, lon}]."""
    kinds = KINDS_TEXT if kinds is None else kinds
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    data = memoryview(data)
    out = []
    for number, _, layer in _fields(data):
        if number != 3:
            continue
        parts = list(_fields(layer))
        if not any(n == 1 and bytes(v) == LAYER for n, _, v in parts):
            continue
        keys = [bytes(v).decode() for n, _, v in parts if n == 3]
        values = [_value(v) for n, _, v in parts if n == 4]
        extent = next((v for n, _, v in parts if n == 5), 4096)
        for n, _, feature in parts:
            if n != 2:
                continue
            tags, geometry = [], []
            for fn, _, fv in _fields(feature):
                if fn == 2:
                    tags = _packed(fv)
                elif fn == 4:
                    geometry = _packed(fv)
            props = {keys[tags[i]]: values[tags[i + 1]] for i in range(0, len(tags) - 1, 2)
                     if tags[i] < len(keys) and tags[i + 1] < len(values)}
            if props.get("kind") not in kinds:
                continue
            point = _first_point(geometry)
            if not point or not props.get("name"):
                continue
            px, py = (x + point[0] / extent), (y + point[1] / extent)
            lon = px / 2 ** z * 360 - 180
            lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * py / 2 ** z))))
            out.append({"props": props, "lat": lat, "lon": lon})
    return out


# ---- near a point --------------------------------------------------------------------------------------------


def _tile_of(lat, lon, z=ZOOM):
    n = 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return int(x), int(y)


def distance_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(min(1.0, a)))


def bearing(lat1, lon1, lat2, lon2):
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    return (math.degrees(math.atan2(math.sin(dl) * math.cos(p2),
                                    math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))) + 360) % 360


def _name(props):
    """In English or French when the map has it, else as written there (the Latin part of a name in two scripts)."""
    name = props.get("name:en") or props.get("name:fr") or props.get("name") or ""
    latin = " ".join(w for w in str(name).split() if all(ord(c) < 0x0370 for c in w))
    return (latin if latin and len(latin) < len(name) else str(name)).strip()


_tiles, _tiles_lock = {}, threading.Lock()


def _places(archive, x, y, kinds=None):
    """A tile's places, decoded once (the last 512 tiles are kept: a trip's photos ask the same ones)."""
    key = (archive.path, archive.stamp, x, y, id(kinds) if kinds is not None else None)
    with _tiles_lock:
        if key in _tiles:
            return _tiles[key]
    data = archive.tile(ZOOM, x, y)
    places = places_in_tile(data, ZOOM, x, y, kinds) if data else []
    with _tiles_lock:
        if len(_tiles) >= 512:
            _tiles.pop(next(iter(_tiles)))
        _tiles[key] = places
    return places


def from_map(archive, lat, lon, radius=NEAR_M, kinds=None):
    """Named places within radius metres, from the map on lab2: only the tiles that reach that far are read.
    kinds: the map's kinds wanted ({kind: words}), by default the ones a photo can show."""
    words = KINDS_TEXT if kinds is None else kinds
    n = 2 ** ZOOM
    dlat = radius / 111320
    dlon = radius / (111320 * max(math.cos(math.radians(lat)), 0.01))
    x0, y1 = _tile_of(lat - dlat, lon - dlon)
    x1, y0 = _tile_of(lat + dlat, lon + dlon)
    found, seen = [], set()
    for tx in range(max(x0, 0), min(x1, n - 1) + 1):
        for ty in range(max(y0, 0), min(y1, n - 1) + 1):
            for place in _places(archive, tx, ty, kinds):
                props = place["props"]
                kind = str(props.get("kind") or "")
                name = _name(props)
                metres = distance_m(lat, lon, place["lat"], place["lon"])
                key = (name.lower(), round(place["lat"], 3), round(place["lon"], 3))
                if metres > radius or key in seen:
                    continue
                seen.add(key)
                found.append({"key": f"map:{place['lat']:.6f},{place['lon']:.6f}", "source": "map", "qid": "",
                              "name": name, "about": words.get(kind, kind.replace("_", " ").capitalize() or "Place"), "kind": kind,
                              "picture": None, "lat": round(place["lat"], 6), "lon": round(place["lon"], 6),
                              "url": f"https://www.openstreetmap.org/?mlat={place['lat']:.6f}&mlon={place['lon']:.6f}#map=18/"
                                     f"{place['lat']:.6f}/{place['lon']:.6f}",
                              "metres": round(metres), "rank": int(props.get("min_zoom") or 15)})
    return found


_kept, _lock = {}, threading.Lock()
DAY = 86400


def from_wikipedia(lat, lon, get=None):
    """Wikipedia's places near a point rounded to 0.01 degree (about 1 km): asked for 2 km round it. Kept a day."""
    get = get or lookup._get
    point = (round(lat, 2), round(lon, 2))
    with _lock:
        hit = _kept.get(point)
        if hit and hit[0] > time.time():
            return hit[1]
    data = get(lookup.WIKIPEDIA, {
        "action": "query", "format": "json", "formatversion": "2", "generator": "geosearch",
        "ggscoord": f"{point[0]}|{point[1]}", "ggsradius": "2000", "ggslimit": "150", "pilimit": "50",
        "prop": "pageimages|description|coordinates|pageprops|info", "piprop": "thumbnail", "pithumbsize": "160",
        "ppprop": "wikibase_item", "inprop": "url"})
    pages = (data.get("query") or {}).get("pages") or []
    out = []
    for page in pages:
        spot = (page.get("coordinates") or [None])[0]
        qid = (page.get("pageprops") or {}).get("wikibase_item")
        if not spot or not qid:
            continue
        out.append({"key": qid, "source": "wikipedia", "qid": qid, "name": page["title"],
                    "about": page.get("description") or "",
                    "picture": lookup._picture((page.get("thumbnail") or {}).get("source")),
                    "lat": spot.get("lat"), "lon": spot.get("lon"), "url": page.get("fullurl") or ""})
    with _lock:
        if len(_kept) > 2000:
            _kept.clear()
        _kept[point] = (time.time() + DAY, out)
    return out


def _alike(a, b):
    return lookup._match(a, b) >= 0.8 or lookup._match(b, a) >= 0.8


def near(lat, lon, direction=None, archive=None, online=False, get=None, radius=NEAR_M):
    """The known places near the point, best first: in front of the camera first when its direction is known,
    then the nearest. [{key, source, qid, name, about, picture, lat, lon, url, metres, ahead}], with a problem
    (Wikipedia unreachable) said apart: {found, problem}."""
    found = from_map(archive, lat, lon, radius) if archive is not None else []
    problem = ""
    if online:
        try:
            wiki = from_wikipedia(lat, lon, get)
        except lookup.Unreachable as error:
            wiki, problem = [], str(error)
        for page in wiki:
            metres = distance_m(lat, lon, page["lat"], page["lon"])
            if metres > radius:
                continue
            twin = next((f for f in found if _alike(f["name"], page["name"]) and
                         distance_m(f["lat"], f["lon"], page["lat"], page["lon"]) < 300), None)
            if twin:  # on both: Wikipedia's name, picture and link, the map's point
                twin.update(source="wikipedia", qid=page["qid"], key=page["qid"], name=page["name"],
                            about=page["about"] or twin["about"], picture=page["picture"], url=page["url"])
                continue
            found.append({**page, "metres": round(metres), "rank": 14})
    for f in found:
        f["ahead"] = None
        if direction is not None and f["metres"] > 15:
            turn = abs((bearing(lat, lon, f["lat"], f["lon"]) - direction + 180) % 360 - 180)
            f["ahead"] = turn <= 45
    # In front first; then the better known (a smaller zoom shows it sooner on the map, Wikipedia has a page),
    # then the nearer.
    found.sort(key=lambda f: (f["ahead"] is False, f["source"] != "wikipedia", f.get("rank", 15) > 15, f["metres"]))
    for f in found:
        f.pop("rank", None)
    return {"found": found[:20], "problem": problem}


# ---- a place searched by name on the map, round a point --------------------------------------------------------

class _Every(dict):
    """Every kind of the map's places: a name searched may be a shop, a mosque, a house."""

    def __contains__(self, kind):
        return True

    def get(self, kind, default=None):
        return KINDS_TEXT.get(kind, default)


EVERY = _Every()
# Words saying what a place is, in the languages typed here, and the map's kinds they mean.
KIND_WORDS = {"mosque": "place_of_worship", "mosquee": "place_of_worship", "masjid": "place_of_worship",
              "jamaa": "place_of_worship", "jamae": "place_of_worship", "مسجد": "place_of_worship", "جامع": "place_of_worship",
              "church": "place_of_worship", "eglise": "place_of_worship", "school": "school", "ecole": "school",
              "lycee": "school", "college": "school", "مدرسة": "school", "hospital": "hospital", "hopital": "hospital",
              "clinique": "clinic", "clinic": "clinic", "park": "park", "parc": "park", "jardin": "garden",
              "garden": "garden", "beach": "beach", "plage": "beach", "cafe": "cafe", "restaurant": "restaurant",
              "hotel": "hotel", "pharmacie": "pharmacy", "pharmacy": "pharmacy", "stade": "stadium", "stadium": "stadium",
              "marche": "marketplace", "souk": "marketplace", "market": "marketplace", "hammam": "hammam"}
SKIP = {"maroc", "morocco", "al", "el", "de", "du", "la", "le", "les", "des", "the"}
# Arabic letters as Latin consonants: Arabic writes no short vowels, so "nour" and النور are compared
# on their consonants (n w r). Long vowels (ا ى) are left out like vowels.
AR = {"ب": "b", "ت": "t", "ث": "t", "ج": "j", "ح": "h", "خ": "k", "د": "d", "ذ": "d", "ر": "r", "ز": "z", "س": "s",
      "ش": "s", "ص": "s", "ض": "d", "ط": "t", "ظ": "d", "ع": "", "غ": "g", "ف": "f", "ق": "q", "ك": "k", "ل": "l",
      "م": "m", "ن": "n", "ه": "h", "ة": "", "و": "w", "ي": "y", "ء": "", "أ": "", "إ": "", "آ": "", "ا": "", "ى": "", "ئ": "", "ؤ": ""}
LATIN = {"q": "q", "k": "k", "c": "k", "x": "ks", "w": "w", "y": "y", "j": "j", "g": "g", "z": "z", "s": "s", "h": "h"}


def _plain(text):
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _bones(word):
    """A word's consonants, Arabic or Latin, the same way: nour → nwr, النور → lnwr; ch, sh, kh, gh as one."""
    word = _plain(word)
    if any("\u0600" <= c <= "\u06ff" for c in word):
        return "".join(AR.get(c, "") for c in word)
    for pair, one in (("ch", "s"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("ou", "w"), ("dh", "d"), ("th", "t")):
        word = word.replace(pair, one)
    return "".join(c for c in word if c.isalpha() and c not in "aeiou")


def _names(props):
    return [str(v) for k, v in props.items() if k == "name" or k.startswith("name:")]


def search_map(archive, text, lat, lon, radius=6000, limit=8):
    """Places of the map named so within radius metres of a point (a town's middle, or the pin): every word
    typed in one of its names (French, English, Arabic: Arabic compared on the consonants), words that say what
    it is (mosque, école) as its kind. [{key, source: map, name, about, lat, lon, metres}], the closest names,
    then the nearest, first. Nothing is asked of another server."""
    words = [w for w in _plain(text).replace(",", " ").split() if w not in SKIP]
    kinds = {KIND_WORDS[w] for w in words if w in KIND_WORDS}
    words = [w for w in words if w not in KIND_WORDS]
    if not words and not kinds:
        return []
    n = 2 ** ZOOM
    dlat = radius / 111320
    dlon = radius / (111320 * max(math.cos(math.radians(lat)), 0.01))
    x0, y1 = _tile_of(lat - dlat, lon - dlon)
    x1, y0 = _tile_of(lat + dlat, lon + dlon)
    found, seen = [], set()
    for tx in range(max(x0, 0), min(x1, n - 1) + 1):
        for ty in range(max(y0, 0), min(y1, n - 1) + 1):
            for place in _places(archive, tx, ty, EVERY):
                props = place["props"]
                names = _names(props)
                plain = [_plain(x) for x in names]
                bones = [" ".join(_bones(w) for w in x.split()) for x in names]
                score = 0
                for w in words:
                    if any(w in p for p in plain):
                        score += 2
                    elif len(_bones(w)) >= 2 and any(_bones(w) in b.replace(" ", "") for b in bones):
                        score += 1
                    else:
                        score = -1
                        break
                kind = str(props.get("kind") or "")
                if score < 0 or (kinds and kind not in kinds and not words):
                    continue
                if kinds and kind in kinds:
                    score += 1
                metres = distance_m(lat, lon, place["lat"], place["lon"])
                key = (round(place["lat"], 4), round(place["lon"], 4))
                if metres > radius or key in seen or score <= 0:
                    continue
                seen.add(key)
                name = _name(props)
                arabic = props.get("name:ar") or (props.get("name") if any("\u0600" <= c <= "\u06ff" for c in str(props.get("name"))) else "")
                found.append({"key": f"map:{place['lat']:.6f},{place['lon']:.6f}", "source": "map", "qid": "",
                              "name": name if not arabic or arabic == name else f"{name} ({arabic})" if name != arabic else name,
                              "about": KINDS_TEXT.get(kind, kind.replace("_", " ").capitalize() or "Place") + " on the map",
                              "kind": kind, "picture": None, "lat": round(place["lat"], 6), "lon": round(place["lon"], 6),
                              "url": f"https://www.openstreetmap.org/?mlat={place['lat']:.6f}&mlon={place['lon']:.6f}#map=18/"
                                     f"{place['lat']:.6f}/{place['lon']:.6f}",
                              "metres": round(metres), "score": score, "city": "", "country": ""})
    found.sort(key=lambda p: (-p["score"], p["metres"]))
    for p in found:
        p.pop("score")
    return found[:limit]
