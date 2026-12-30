"""The address of a point, from what lab2 holds (nothing is asked elsewhere: a home's point stays here).

  - street: the nearest named road within 60 m (the map's "roads" layer, zoom 15), with its number (a road's ref,
    N1, A7) when it has one, and the house number of the nearest building within 25 m when the map has it;
  - district and village: the nearest neighbourhood, suburb or quarter within 1.5 km, the nearest village,
    hamlet or locality within 3 km (the "places" layer, zoom 12);
  - town and region: the commune and region the point is in (the border files: borders.py), else the nearest
    town of 15,000 people (GeoNames);
  - near: the named things within 80 m (a mosque, a beach, a hotel), nearest first, to name a place by;
  - water: the sea, lake or river within 300 m (a beach's coast).

Every part is a best guess, shown to be checked, never written into a photo without being seen.
"""

import math

from . import dashboard, nearby

STREET_M = 60
NUMBER_M = 25
DISTRICT_M = 1500
VILLAGE_M = 3000
NEAR_M = 80
WATER_M = 300
DISTRICTS = {"neighbourhood", "macrohood"}
VILLAGES = {"village", "hamlet", "isolated_dwelling", "farm"}
STAYS = {"hotel", "hostel", "guest_house", "camp_site", "motel", "apartment", "chalet"}
NOT_WATER = {"fountain", "swimming_pool", "basin", "reflecting_pool", "pond", "water_park"}


def _features(archive, z, x, y, layer):
    """(props, geometry) of every feature of one layer of one tile."""
    import gzip
    data = archive.tile(z, x, y)
    if not data:
        return []
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    data = memoryview(data)
    want = layer.encode()
    out = []
    for number, _, part in nearby._fields(data):
        if number != 3:
            continue
        parts = list(nearby._fields(part))
        if not any(n == 1 and bytes(v) == want for n, _, v in parts):
            continue
        keys = [bytes(v).decode() for n, _, v in parts if n == 3]
        values = [nearby._value(v) for n, _, v in parts if n == 4]
        extent = next((v for n, _, v in parts if n == 5), 4096)
        for n, _, feature in parts:
            if n != 2:
                continue
            tags, geometry = [], []
            for fn, _, fv in nearby._fields(feature):
                if fn == 2:
                    tags = nearby._packed(fv)
                elif fn == 4:
                    geometry = nearby._packed(fv)
            props = {keys[tags[i]]: values[tags[i + 1]] for i in range(0, len(tags) - 1, 2)
                     if tags[i] < len(keys) and tags[i + 1] < len(values)}
            out.append((props, _paths(geometry, z, x, y, extent)))
    return out


def _paths(geometry, z, x, y, extent):
    """A feature's geometry as lines of (lat, lon): MoveTo starts a line, LineTo adds to it, ClosePath closes it
    (Mapbox Vector Tile 2.1, 4.3)."""
    zig = lambda v: (v >> 1) ^ -(v & 1)  # noqa: E731
    lines, line, cx, cy, at = [], [], 0, 0, 0
    while at < len(geometry):
        command, count = geometry[at] & 7, geometry[at] >> 3
        at += 1
        if command == 7:
            if line:
                line.append(line[0])
            continue
        for _ in range(count):
            if at + 1 >= len(geometry):
                break
            cx += zig(geometry[at])
            cy += zig(geometry[at + 1])
            at += 2
            if command == 1:
                if line:
                    lines.append(line)
                line = []
            line.append(_lat_lon(z, x + cx / extent, y + cy / extent))
    if line:
        lines.append(line)
    return lines


def _lat_lon(z, px, py):
    n = 2 ** z
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * py / n)))), px / n * 360 - 180


def _to_segment_m(lat, lon, a, b):
    """Metres from the point to the segment a-b (flat, fine within a few hundred metres)."""
    k = math.cos(math.radians(lat)) * 111320
    ax, ay, bx, by = (a[1] - lon) * k, (a[0] - lat) * 111320, (b[1] - lon) * k, (b[0] - lat) * 111320
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
    return math.hypot(ax + t * dx, ay + t * dy)


def _to_lines_m(lat, lon, lines):
    best = math.inf
    for line in lines:
        if len(line) == 1:
            best = min(best, nearby.distance_m(lat, lon, *line[0]))
        for a, b in zip(line, line[1:]):
            best = min(best, _to_segment_m(lat, lon, a, b))
    return best


def _tiles_round(lat, lon, z, metres):
    n = 2 ** z
    dlat = metres / 111320
    dlon = metres / (111320 * max(math.cos(math.radians(lat)), 0.01))
    x0, y1 = nearby._tile_of(lat - dlat, lon - dlon, z)
    x1, y0 = nearby._tile_of(lat + dlat, lon + dlon, z)
    return [(tx, ty) for tx in range(max(x0, 0), min(x1, n - 1) + 1) for ty in range(max(y0, 0), min(y1, n - 1) + 1)]


def _nearest(archive, lat, lon, z, layer, metres, keep):
    """The features of a layer within metres, nearest first: [(metres, props)]."""
    found = []
    for tx, ty in _tiles_round(lat, lon, z, metres):
        for props, lines in _features(archive, z, tx, ty, layer):
            if keep(props):
                far = _to_lines_m(lat, lon, lines)
                if far <= metres:
                    found.append((far, props))
    return sorted(found, key=lambda f: f[0])


def at(lat, lon, archive=None, borders=None):
    """{street, number, road_ref, district, village, town, region, country, near: [{name, kind, about, metres}],
    water}: "" for what isn't known."""
    out = {"street": "", "number": "", "road_ref": "", "district": "", "village": "", "town": "", "region": "",
           "country": "", "near": [], "water": ""}
    if borders is not None and getattr(borders, "ready", False):
        found = borders.at(lat, lon)
        from .borders import country_name, town
        if found["city"]:
            out["town"] = town(found["city"]["properties"]["name"])
            out["country"] = country_name(found["city"]["properties"]["country"])
        if found["region"]:
            out["region"] = found["region"]["properties"]["name"]
            out["country"] = out["country"] or country_name(found["region"]["properties"]["country"])
    if not out["town"]:
        near_town = dashboard.towns().near(lat, lon, within_km=15)
        if near_town:
            out["town"], out["country"] = near_town[0], out["country"] or near_town[1]
    if archive is None:
        return out
    roads = _nearest(archive, lat, lon, 15, "roads", STREET_M, lambda p: p.get("name") or p.get("ref"))
    named = [r for r in roads if r[1].get("name")]
    if named:
        out["street"] = nearby._name(named[0][1])
    if roads and roads[0][1].get("ref"):
        out["road_ref"] = str(roads[0][1]["ref"])
    numbers = _nearest(archive, lat, lon, 15, "buildings", NUMBER_M, lambda p: p.get("addr_housenumber"))
    if numbers and out["street"]:
        out["number"] = str(numbers[0][1]["addr_housenumber"])
    places = _nearest(archive, lat, lon, 12, "places", VILLAGE_M, lambda p: p.get("name") and p.get("kind") in DISTRICTS | {"locality"})
    for far, props in places:
        name = nearby._name(props)
        if not out["district"] and props.get("kind") in DISTRICTS and far <= DISTRICT_M and name.lower() != out["town"].lower():
            out["district"] = name
        if (not out["village"] and props.get("kind") == "locality" and props.get("kind_detail") in VILLAGES
                and name.lower() != out["town"].lower()):
            out["village"] = name
    pois = nearby.from_map(archive, lat, lon, radius=NEAR_M, kinds=nearby.EVERY)
    # What a place is named by first (a mosque, a beach, a hotel), then shops and the rest, nearest first.
    out["near"] = [{"name": p["name"], "kind": p["kind"], "about": p["about"], "metres": p["metres"]}
                   for p in sorted(pois, key=lambda p: (p["kind"] not in nearby.KINDS_TEXT and p["kind"] not in STAYS, p["metres"]))[:6]]
    water = _nearest(archive, lat, lon, 15, "water", WATER_M, lambda p: p.get("name") and p.get("kind_detail") not in NOT_WATER)
    if water:
        out["water"] = nearby._name(water[0][1])
    return out
