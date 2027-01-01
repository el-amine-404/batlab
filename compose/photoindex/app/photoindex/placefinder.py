"""Places found on lab2's map (detail.pmtiles, OpenStreetMap at zoom 15): by their name, or by what they are near
a point. Nothing is asked of another server.

The map has more than its named points (the "pois" layer, nearby.py): the streets with their names (roads),
the neighbourhoods and villages (places), and the outlines of schools, parks, cemeteries, hospitals, many with
no name (landuse). A school the map has only as an outline is still a school near the photos.

Each tile's features are read once and kept (the last TILES_KEPT tiles): their kind, names (made ready to be
compared, spelling.py), a point to show them at, and their shape as the tile has it, decoded only when a result
is shown. A search reads at most the tiles within MOST_M of its middle."""

import gzip
import math
import threading

from . import nearby, spelling

ZOOM = 15
TILES_KEPT = 800
MOST_M = 6000
MOST_NEAR_M = 1500
LAYERS = {b"pois", b"roads", b"places", b"landuse"}
# Kinds kept with no name: a school, a mosque, a park the map shows only as a shape or a dot.
UNNAMED = {"school", "kindergarten", "college", "university", "place_of_worship", "hospital", "clinic", "park",
           "playground", "pitch", "cemetery", "grave_yard", "stadium", "sports_centre", "marketplace", "townhall",
           "library", "museum", "fire_station", "police", "post_office", "bus_station", "train_station"}
# Kinds never found (marks on the ground, not places).
SKIPPED = {"crossing", "tree", "turning_circle", "traffic_signals", "bus_stop", "parking_entrance", "street_lamp",
           "bench", "waste_basket", "vending_machine", "grass", "scrub", "bare_rock", "meadow", "farmland", "earth",
           "other", "path", "rail", "ferry", "aerialway", "runway", "taxiway", "address", "building"}
ROAD_KINDS = {"highway", "major_road", "minor_road", "path"}
# What is near, by group: the map's kinds in each.
GROUPS = {
    "schools": ("Schools", {"school", "kindergarten", "college", "university", "language_school", "music_school",
                            "driving_school", "training"}),
    "worship": ("Mosques and worship", {"place_of_worship", "shrine", "monastery"}),
    "food": ("Cafés and food", {"cafe", "restaurant", "fast_food", "bakery", "ice_cream", "pastry", "confectionery",
                                "bar", "pub", "food_court", "caterer", "tea"}),
    "shops": ("Shops", {"supermarket", "convenience", "marketplace", "clothes", "butcher", "greengrocer", "mall",
                        "department_store", "hairdresser", "shoes", "jewelry", "electronics", "mobile_phone", "books",
                        "optician", "bank", "atm", "hardware", "furniture", "beauty", "kiosk", "florist"}),
    "health": ("Health", {"pharmacy", "hospital", "clinic", "doctors", "dentist", "veterinary", "laboratory"}),
    "parks": ("Parks and sport", {"park", "garden", "playground", "pitch", "stadium", "sports_centre", "dog_park",
                                  "swimming_pool", "beach", "golf_course", "fitness_centre"}),
    "stay": ("Hotels", {"hotel", "hostel", "guest_house", "motel", "apartment", "camp_site", "riad"}),
    "public": ("Public places", {"townhall", "library", "museum", "post_office", "police", "fire_station", "courthouse",
                                 "community_centre", "theatre", "cinema", "attraction", "monument", "memorial",
                                 "cemetery", "grave_yard", "bus_station", "train_station", "fuel"}),
    "streets": ("Streets", ROAD_KINDS),
    "areas": ("Neighbourhoods", {"neighbourhood", "suburb", "quarter", "locality", "hamlet", "village", "residential"}),
}
KIND_TEXT = dict(nearby.KINDS_TEXT, **{
    "cafe": "Café", "restaurant": "Restaurant", "fast_food": "Fast food", "bakery": "Bakery", "pharmacy": "Pharmacy",
    "kindergarten": "Kindergarten", "clinic": "Clinic", "doctors": "Doctor", "dentist": "Dentist", "bank": "Bank",
    "supermarket": "Supermarket", "convenience": "Shop", "butcher": "Butcher", "hairdresser": "Hairdresser",
    "hotel": "Hotel", "guest_house": "Guest house", "hostel": "Hostel", "fuel": "Petrol station", "police": "Police",
    "post_office": "Post office", "playground": "Playground", "pitch": "Sports ground", "sports_centre": "Sports centre",
    "major_road": "Street", "minor_road": "Street", "highway": "Main road", "path": "Path", "neighbourhood": "Neighbourhood",
    "suburb": "District", "quarter": "Quarter", "locality": "Place", "hamlet": "Hamlet", "village": "Village",
    "town": "Town", "city": "City", "residential": "Neighbourhood", "grave_yard": "Cemetery", "caterer": "Caterer",
    "clothes": "Clothes shop", "mall": "Shopping centre", "marketplace": "Market", "language_school": "Language school",
    "driving_school": "Driving school", "atm": "Cash machine", "cinema": "Cinema", "community_centre": "Community centre",
    "courthouse": "Court", "bus_station": "Bus station", "ice_cream": "Ice cream", "swimming_pool": "Swimming pool",
    "fitness_centre": "Gym", "veterinary": "Vet", "laboratory": "Laboratory", "optician": "Optician"})
# Words typed that say what a place is: the group (or kinds) they mean, matched apart from the name.
KIND_WORDS = {
    "school": "schools", "schools": "schools", "ecole": "schools", "ecoles": "schools", "lycee": "schools",
    "college": "schools", "groupe": None, "scolaire": "schools", "madrasa": "schools", "madrassa": "schools",
    "مدرسة": "schools", "ثانوية": "schools", "إعدادية": "schools", "university": "schools", "universite": "schools",
    "faculte": "schools", "kindergarten": "schools", "creche": "schools", "maternelle": "schools",
    "mosque": "worship", "mosquee": "worship", "masjid": "worship", "jamaa": "worship", "مسجد": "worship",
    "جامع": "worship", "church": "worship", "eglise": "worship", "synagogue": "worship",
    "cafe": "food", "restaurant": "food", "snack": "food", "patisserie": "food", "boulangerie": "food",
    "pharmacie": "health", "pharmacy": "health", "hopital": "health", "hospital": "health", "clinique": "health",
    "clinic": "health", "hotel": "stay", "riad": "stay", "park": "parks", "parc": "parks", "jardin": "parks",
    "garden": "parks", "stade": "parks", "stadium": "parks", "plage": "parks", "beach": "parks",
    "rue": "streets", "avenue": "streets", "av": "streets", "boulevard": "streets", "bd": "streets", "street": "streets",
    "road": "streets", "zankat": "streets", "zenkat": "streets", "derb": "streets", "شارع": "streets", "زنقة": "streets",
    "hay": "areas", "cite": "areas", "quartier": "areas", "lotissement": "areas", "residence": "areas", "douar": "areas",
    "حي": "areas", "market": "shops", "marche": "shops", "souk": "shops", "supermarche": "shops",
}
TYPED_KINDS = {w: GROUPS[g][1] for w, g in KIND_WORDS.items() if g}


# ---- a tile read, its features kept -------------------------------------------------------------------------


class Feature:
    __slots__ = ("layer", "kind", "name", "name_ar", "match", "lat", "lon", "raw", "gtype", "tile", "extent", "rank")

    def __init__(self, layer, kind, props, lat, lon, raw, gtype, tile, extent):
        self.layer, self.kind, self.lat, self.lon = layer, kind, lat, lon
        self.raw, self.gtype, self.tile, self.extent = raw, gtype, tile, extent
        self.name = (nearby._name(props) if props.get("name") else
                     str(props.get("name:fr") or props.get("name:en") or props.get("name:ar") or ""))
        ar = props.get("name:ar") or (props.get("name") if spelling.arabic(str(props.get("name") or "")) else "")
        self.name_ar = str(ar) if ar and str(ar) != self.name else ""
        names = [str(v) for k, v in props.items() if k == "name" or k.startswith("name:")]
        self.match = spelling.Name(*names) if names else None
        self.rank = int(props.get("min_zoom") or 15)

    @property
    def shape(self):
        """Its parts as (lat, lon), decoded from the tile's bytes each time (kept small in memory)."""
        return _commands(nearby._packed(self.raw), self.extent, ZOOM, *self.tile)


def _commands(geometry, extent, z, x, y):
    """A feature's geometry (MVT commands) as parts: [[(lat, lon)...]...]: a point's one, a line's, a shape's rings."""
    parts, part, cx, cy, i = [], [], 0, 0, 0
    zig = lambda v: (v >> 1) ^ -(v & 1)  # noqa: E731
    n = 2 ** z
    while i < len(geometry):
        command, count = geometry[i] & 7, geometry[i] >> 3
        i += 1
        if command == 7:
            if part:
                part.append(part[0])
            continue
        for _ in range(count):
            if i + 1 >= len(geometry):
                break
            cx += zig(geometry[i])
            cy += zig(geometry[i + 1])
            i += 2
            if command == 1 and part:
                parts.append(part)
                part = []
            px, py = x + cx / extent, y + cy / extent
            lon = px / n * 360 - 180
            lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * py / n))))
            part.append((lat, lon))
    if part:
        parts.append(part)
    return parts


def _middle(parts, gtype):
    """Where to show a feature: a point itself, a line's middle point, a shape's middle (its first ring's)."""
    if not parts or not parts[0]:
        return None
    if gtype == 1:
        return parts[0][0]
    if gtype == 2:
        longest = max(parts, key=len)
        return longest[len(longest) // 2]
    ring = parts[0]
    area = cx = cy = 0.0
    for (y0, x0), (y1, x1) in zip(ring, ring[1:]):
        cross = x0 * y1 - x1 * y0
        area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(area) < 1e-14:
        return sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)
    return cy / (3 * area), cx / (3 * area)


def features_in_tile(data, z, x, y):
    """The features of a tile worth finding: named ones of every layer kept, and the unnamed of UNNAMED kinds."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    data = memoryview(data)
    out = []
    for number, _, layer in nearby._fields(data):
        if number != 3:
            continue
        parts = list(nearby._fields(layer))
        name = next((bytes(v) for n, _, v in parts if n == 1), b"")
        if name not in LAYERS:
            continue
        keys = [bytes(v).decode() for n, _, v in parts if n == 3]
        values = [nearby._value(v) for n, _, v in parts if n == 4]
        extent = next((v for n, _, v in parts if n == 5), 4096)
        for n, _, feature in parts:
            if n != 2:
                continue
            tags, gtype, raw = [], 0, b""
            for fn, _, fv in nearby._fields(feature):
                if fn == 2:
                    tags = nearby._packed(fv)
                elif fn == 3:
                    gtype = fv
                elif fn == 4:
                    raw = fv
            props = {keys[tags[i]]: values[tags[i + 1]] for i in range(0, len(tags) - 1, 2)
                     if tags[i] < len(keys) and tags[i + 1] < len(values)}
            kind = str(props.get("kind") or props.get("pmap:kind") or "")
            if kind in SKIPPED or not raw:
                continue
            if not props.get("name") and kind not in UNNAMED:
                continue
            raw = bytes(raw)
            shape = _commands(nearby._packed(raw), extent, z, x, y)
            middle = _middle(shape, gtype)
            if middle is None:
                continue
            out.append(Feature(name.decode(), kind, props, middle[0], middle[1], raw, gtype, (x, y), extent))
    return out


_kept, _lock = {}, threading.Lock()


def _tile(archive, x, y):
    key = (archive.path, archive.stamp, x, y)
    with _lock:
        if key in _kept:
            return _kept[key]
    data = archive.tile(ZOOM, x, y)
    found = features_in_tile(data, ZOOM, x, y) if data else []
    with _lock:
        while len(_kept) >= TILES_KEPT:
            _kept.pop(next(iter(_kept)))
        _kept[key] = found
    return found


def _tiles_round(lat, lon, radius):
    n = 2 ** ZOOM
    dlat = radius / 111320
    dlon = radius / (111320 * max(math.cos(math.radians(lat)), 0.01))
    x0, y1 = nearby._tile_of(lat - dlat, lon - dlon, ZOOM)
    x1, y0 = nearby._tile_of(lat + dlat, lon + dlon, ZOOM)
    for tx in range(max(x0, 0), min(x1, n - 1) + 1):
        for ty in range(max(y0, 0), min(y1, n - 1) + 1):
            yield tx, ty


def _nearest(feature, lat, lon):
    """The metres from a point to a feature: to its nearest corner for a street or a shape, else its point."""
    best = nearby.distance_m(lat, lon, feature.lat, feature.lon)
    if feature.gtype == 1 or best > 20000:
        return best
    for part in feature.shape:
        for p in part[::2] if len(part) > 40 else part:
            best = min(best, nearby.distance_m(lat, lon, p[0], p[1]))
    return best


def _inside(feature, lat, lon):
    if feature.gtype != 3:
        return False
    shape = feature.shape
    if not shape:
        return False
    ring, inside = shape[0], False
    for (y0, x0), (y1, x1) in zip(ring, ring[1:]):
        if (y0 > lat) != (y1 > lat) and lon < (x1 - x0) * (lat - y0) / ((y1 - y0) or 1e-12) + x0:
            inside = not inside
    return inside


def _simplified(parts, most=300):
    """A shape to draw, at most `most` points (every nth kept), as GeoJSON's [lon, lat]."""
    total = sum(len(p) for p in parts) or 1
    step = max(1, math.ceil(total / most))
    out = []
    for p in parts:
        kept = p[::step]
        if p[-1] not in kept:
            kept.append(p[-1])
        out.append([[round(q[1], 6), round(q[0], 6)] for q in kept])
    return out


def _about(feature):
    text = KIND_TEXT.get(feature.kind) or feature.kind.replace("_", " ").capitalize() or "Place"
    if feature.layer == "landuse":
        text += ", its outline"
    return text


def card(feature, lat=None, lon=None):
    """A feature as the page shows it: name (or what it is, with no name), kind, point, shape, metres away."""
    shape = None
    if feature.gtype in (2, 3):
        shape = {"type": "lines" if feature.gtype == 2 else "area", "parts": _simplified(feature.shape)}
    name = feature.name or f"A {(KIND_TEXT.get(feature.kind) or feature.kind.replace('_', ' ')).lower()} with no name on the map"
    out = {"key": f"map:{feature.layer}:{feature.lat:.6f},{feature.lon:.6f}", "source": "map", "name": name,
           "named": bool(feature.name), "name_ar": feature.name_ar, "about": _about(feature), "kind": feature.kind,
           "layer": feature.layer, "lat": round(feature.lat, 6), "lon": round(feature.lon, 6), "shape": shape,
           "url": f"https://www.openstreetmap.org/?mlat={feature.lat:.6f}&mlon={feature.lon:.6f}#map=18/{feature.lat:.6f}/{feature.lon:.6f}"}
    if lat is not None:
        out["metres"] = round(_nearest(feature, lat, lon))
    return out


def _ends(f):
    return [p for part in f.shape for p in (part[0], part[-1])]


def _touch(pieces, f):
    """Whether a piece of street meets one of those kept (their ends within 150 m), or is near them (1.5 km)."""
    if any(nearby.distance_m(p.lat, p.lon, f.lat, f.lon) < 1500 for p in pieces):
        return True
    ends = _ends(f)
    return any(nearby.distance_m(a[0], a[1], b[0], b[1]) < 150 for p in pieces for a in _ends(p) for b in ends)


def _joined(found):
    """A street is in many tiles, in many pieces: one result per name for the pieces that meet, drawn together."""
    out = []
    for score, metres, f in found:
        if f.layer == "roads" and f.name:
            same = next((o for o in out if o[2].layer == "roads" and o[2].name == f.name and _touch(o[3], f)), None)
            if same:
                same[3].append(f)
                if metres < same[1]:
                    out[out.index(same)] = (same[0], metres, f, same[3])
                continue
        out.append((score, metres, f, [f]))
    return out


def _card_of(entry, lat, lon):
    _, metres, f, pieces = entry
    c = card(f, lat, lon)
    c["metres"] = round(metres)
    if len(pieces) > 1:
        c["shape"] = {"type": "lines", "parts": _simplified([p for piece in pieces for p in piece.shape])}
    return c


def search(archive, text, lat, lon, radius=MOST_M, limit=10):
    """[card] of _found: the best names, then the nearest, first."""
    return [_card_of(e, lat, lon) for e in _joined(_found(archive, text, lat, lon, radius))[:limit]]


def _found(archive, text, lat, lon, radius=MOST_M):
    """Places of the map named so within radius metres of a point: every word typed in one of its names (however
    spelled, spelling.py), the words that say what it is (école, rue, mosque) as its kind; streets and
    neighbourhoods too. [card], the best names then the nearest first."""
    radius = min(radius, MOST_M)
    typed = spelling.words(text)
    kinds = set().union(*(TYPED_KINDS[w] for w in typed if w in TYPED_KINDS)) if any(w in TYPED_KINDS for w in typed) else set()
    name_words = [w for w in typed if w not in KIND_WORDS]
    if not name_words:
        return []
    found, seen = [], set()
    for tx, ty in _tiles_round(lat, lon, radius):
        for f in _tile(archive, tx, ty):
            if f.match is None:
                continue
            got = spelling.score(name_words, f.match)
            if not got:
                continue
            metres = nearby.distance_m(lat, lon, f.lat, f.lon)
            if metres > radius * 1.2:
                continue
            key = (f.layer, f.name, round(f.lat, 4), round(f.lon, 4))
            if key in seen:
                continue
            seen.add(key)
            if kinds:
                got += 3 if f.kind in kinds else -1
            # A whole name matched beats a part of a longer one; a point of interest a shop's sign.
            got += 2 if len(name_words) >= len([t for t in f.match.tokens if t not in spelling.FILLER]) / 2 else 0
            found.append((got, metres if f.gtype == 1 else _nearest(f, lat, lon), f))
    found.sort(key=lambda e: (-e[0], e[1]))
    return found


def near(archive, lat, lon, group="", radius=500, limit=60):
    """What is within radius metres of a point, the nearest first: of a group (GROUPS), or everything but the
    streets; named or not (a school's outline with no name is still a school). {groups: {group: count}, found}."""
    radius = max(50, min(radius, MOST_NEAR_M))
    counts, found, seen = {g: 0 for g in GROUPS}, [], set()
    wanted = GROUPS[group][1] if group in GROUPS else None
    for tx, ty in _tiles_round(lat, lon, radius):
        for f in _tile(archive, tx, ty):
            if f.layer == "places" and f.kind in ("city", "town", "country", "region", "state"):
                continue
            metres = 0 if _inside(f, lat, lon) else _nearest(f, lat, lon)
            if metres > radius:
                continue
            key = (f.layer, f.name or id(f), round(f.lat, 4), round(f.lon, 4))
            if key in seen or (f.layer == "roads" and not f.name):
                continue
            seen.add(key)
            of = next((g for g, (_, kinds) in GROUPS.items() if f.kind in kinds), "")
            if of and not (of == "streets" and ("street", f.name) in seen):
                counts[of] += 1
                if of == "streets":
                    seen.add(("street", f.name))
            if wanted is not None and f.kind not in wanted:
                continue
            if wanted is None and of in ("streets", "areas"):
                continue
            found.append((metres, f))
    found.sort(key=lambda e: e[0])
    out = []
    for entry in _joined([(0, m, f) for m, f in found]):
        out.append(_card_of(entry, lat, lon))
        if len(out) >= limit:
            break
    return {"groups": [{"key": g, "label": GROUPS[g][0], "count": counts[g]} for g in GROUPS], "found": out}


def schools_near(archive, lat, lon, radius):
    """The schools of the map within radius metres, named or not: [(metres, feature)]."""
    kinds = GROUPS["schools"][1]
    out, seen = [], set()
    for tx, ty in _tiles_round(lat, lon, radius):
        for f in _tile(archive, tx, ty):
            if f.kind not in kinds:
                continue
            key = (round(f.lat, 4), round(f.lon, 4))
            if key in seen:
                continue
            seen.add(key)
            metres = 0 if _inside(f, lat, lon) else _nearest(f, lat, lon)
            if metres <= radius:
                out.append((metres, f))
    return out


# ---- an official school found on the map, from its name and address -------------------------------------------

# Words of a school's name that say what it is, not which one.
SCHOOL_WORDS = {"groupe", "scolaire", "ecole", "complexe", "prive", "privee", "institution", "institut", "lycee",
                "college", "etablissement", "enseignement", "primaire", "secondaire", "collegial", "qualifiant",
                "maternelle", "centre", "academie", "academy", "gs", "ep", "es", "ecoles", "international"}
STREET_WORDS = {"rue", "avenue", "av", "ave", "boulevard", "bd", "blvd", "zankat", "zenkat", "znkt", "derb", "impasse",
                "route", "rte", "chemin", "allee", "place", "angle", "شارع", "زنقة", "درب", "طريق"}
AREA_WORDS = {"hay", "cite", "quartier", "qrt", "lotissement", "lot", "residence", "res", "secteur", "douar",
              "ensemble", "riad", "حي", "تجزئة", "اقامة", "إقامة"}
# Short forms of addresses, in full.
ABBREVIATIONS = {"med": "mohammed", "mohamed": "mohammed", "mly": "moulay", "sid": "sidi", "bd": "boulevard",
                 "av": "avenue", "ave": "avenue", "hy": "hay", "res": "residence", "lot": "lotissement", "qrt": "quartier"}
NOISE = {"n", "no", "num", "numero", "imm", "immeuble", "bloc", "appt", "etage", "c", "commune", "cu", "cr", "bp"}


def address_parts(address):
    """An address as the streets and areas it names: [(what, words)], what = street, area or any.
    "CITE FIRDAOUS RUE testaqosta TESTVILLE" → [(area, [firdaous]), (street, [testaqosta, testville])]."""
    parts, what, now = [], "any", []
    for w in spelling.plain(address).split():
        w = ABBREVIATIONS.get(w, w)
        if w in STREET_WORDS or w in AREA_WORDS:
            if now:
                parts.append((what, now))
            what, now = ("street" if w in STREET_WORDS else "area"), []
        elif not w.isdigit() and w not in NOISE and w not in spelling.FILLER and len(w) > 1:
            now.append(w)
    if now:
        parts.append((what, now))
    return parts


def locate_school(archive, school, lat, lon):
    """Where an official school is likely to be, on the map round its town's middle: the schools named so; the
    schools (named or not) near the streets and areas of its address; those streets and areas themselves.
    {address: [card], candidates: [card + why]}, the likeliest first."""
    name_words = [w for w in spelling.words(school.get("official_name") or school.get("name") or "")
                  if w not in SCHOOL_WORDS and not w.isdigit()]
    ar_words = [w for w in spelling.words(school.get("name_ar") or "") if w not in KIND_WORDS]
    town_words = set(spelling.words(school.get("commune") or "")) | set(spelling.words(school.get("province") or ""))
    found_at = []  # (what, entry) of the address's streets and areas found
    for what, words in address_parts(school.get("address") or ""):
        words = [w for w in words if w not in town_words] or words
        best = None
        # All its words, else fewer from the end ("guich loudaya dakhla": a place of another town's name after it).
        for n in range(len(words), 0, -1):
            tried = words[:n]
            if n < len(words) and sum(len(w) for w in tried) < 5:
                break
            for e in _joined(_found(archive, " ".join(tried), lat, lon)):
                f = e[2]
                fits = (what == "street" and f.layer == "roads") or (what == "area" and (f.layer in ("places", "landuse") or f.kind in GROUPS["areas"][1])) \
                    or (what == "any" and f.layer in ("roads", "places", "landuse"))
                if fits and e[0] >= 2 * len(tried):
                    best = e
                    break
            if best:
                break
        if best:
            found_at.append((what, best))
    candidates = {}

    def add(f, score, why, metres=None):
        k = (round(f.lat, 4), round(f.lon, 4))
        if k not in candidates or candidates[k][0] < score:
            candidates[k] = (score, why, f, metres)

    for words in (name_words, ar_words):
        if not words:
            continue
        for score, metres, f in _found(archive, " ".join(words), lat, lon):
            if f.kind in GROUPS["schools"][1] and score >= 2 * len(words):
                add(f, 100 + score, f"Named “{f.name}” on the map", None)
    for what, (_, _, street, pieces) in found_at:
        reach = 400 if what == "street" else 700
        points = [(p[0], p[1]) for piece in pieces for part in piece.shape for p in part[::3]] or [(street.lat, street.lon)]
        mid = points[len(points) // 2]
        for metres, f in schools_near(archive, mid[0], mid[1], reach + 600):
            d = min(nearby.distance_m(p[0], p[1], f.lat, f.lon) for p in points)
            if what == "area" and _inside(street, f.lat, f.lon):
                d = 0
            if d > reach:
                continue
            named = bool(f.name)
            score = (60 if what == "street" else 40) - d / 20 + (0 if named else 10)
            where = f"{round(d / 10) * 10} m from {street.name}" if what == "street" else f"in {street.name}" if d == 0 else f"{round(d / 10) * 10} m from {street.name}"
            why = f"{where}, with no name on the map" if not named else f"{where}; the map names it “{f.name}”: maybe another school"
            prior = candidates.get((round(f.lat, 4), round(f.lon, 4)))
            if prior:  # near a street and in an area of the address: likelier still
                why = prior[1] + "; " + where
                score = max(score, prior[0]) + 25
            add(f, score - (30 if named else 0), why)
    out = []
    for score, why, f, _ in sorted(candidates.values(), key=lambda c: -c[0])[:8]:
        c = card(f, lat, lon)
        c["why"] = why
        c["likely"] = score >= 50
        out.append(c)
    address = []
    for what, e in found_at:
        c = _card_of(e, lat, lon)
        c["why"] = "A street of its address" if what == "street" else "An area of its address"
        address.append(c)
    return {"address": address, "candidates": out}
