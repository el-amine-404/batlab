"""Morocco's communes and regions for the map's borders, from a Geofabrik OpenStreetMap extract.

    python osm_areas.py morocco-latest.osm.pbf OUT   (needs osmium and shapely: pip install osmium shapely)

Writes OUT/MAR-city.geojson (admin level 8, communes) and OUT/MAR-region.geojson (level 4), simplified to
about 30 m, for /config/maps/borders (README, Borders). The royal palace quarters (Touarga in Rabat,
Méchouar-Kasba in Marrakech, the Méchouars of Casablanca, Fès and Meknès) are municipalities of their own in
law but sit inside their city, and alone they look like a piece of the city missing: each is made part of
the commune holding most of its border. Only these: many real towns (Chefchaouen, Tiflet, Rommani) also sit
inside a larger rural commune, and they stay towns.
"""
import re
import json
import sys

import osmium
import shapely.wkb
from shapely.geometry import mapping
from shapely.ops import unary_union

PALACE = re.compile(r"m[ée]ch?ouar|machouar|touarga", re.I)
SHARED = 0.6          # folded when at least this part of its border runs along that one neighbour
KM2 = 11000           # square degrees to km² near 32° N, close enough for a threshold


class Areas(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.wkb = osmium.geom.WKBFactory()
        self.found = {"8": [], "4": []}

    def area(self, a):
        tags = a.tags
        level = tags.get("admin_level")
        if a.from_way() or tags.get("boundary") != "administrative" or level not in self.found:
            return
        try:
            shape = shapely.wkb.loads(self.wkb.create_multipolygon(a), hex=True)
        except Exception as e:
            print("skipped", a.orig_id(), e, file=sys.stderr)
            return
        self.found[level].append([tags.get("name:fr") or tags.get("name") or "", shape])


def fold(communes):
    """Folds each palace quarter into the neighbour holding most of its border."""
    merged = 0
    for small in sorted(communes, key=lambda c: c[1].area):
        name, shape = small
        if not PALACE.search(name) or small not in communes:
            continue
        edge = shape.boundary
        best, share = None, 0.0
        for other in communes:
            if other is small or not other[1].intersects(shape.buffer(0.001)):
                continue
            s = edge.intersection(other[1].buffer(0.0005)).length / edge.length
            if s > share:
                best, share = other, s
        if best and share >= SHARED:
            print(f"folded {name} ({shape.area * KM2:.0f} km², {share:.0%} of its border) into {best[0]}")
            best[1] = unary_union([best[1], shape]).buffer(0.0002).buffer(-0.0002)
            communes.remove(small)
            merged += 1
    return merged


def write(rows, path):
    features = [{"type": "Feature", "properties": {"shapeName": name},
                 "geometry": mapping(shape.simplify(0.0003, preserve_topology=True))} for name, shape in rows]
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f, separators=(",", ":"), ensure_ascii=False)


def main(source, out):
    areas = Areas()
    areas.apply_file(source, locations=True, idx="flex_mem")
    fold(areas.found["8"])
    write(areas.found["8"], f"{out}/MAR-city.geojson")
    write(areas.found["4"], f"{out}/MAR-region.geojson")
    print({level: len(rows) for level, rows in areas.found.items()})


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
