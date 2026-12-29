"""Town and region borders for the map, looked up by point.

The shapes are GeoJSON files in <maps>/borders, named <country>-city.geojson (communes, municipalities)
and <country>-region.geojson (regions). Where they come from is in the README. `photoindex borders`
puts them in <maps>/borders.sqlite: one row per area with its bounding box in an R-tree, so a lookup reads
only the few areas whose box holds the point and tests those exactly. Nothing is kept in memory.
"""

import functools
import json
import os
import re
import sqlite3
from pathlib import Path

LEVELS = ("city", "region")
COUNTRIES = {"MAR": "Morocco", "FRA": "France", "BEL": "Belgium", "ESP": "Spain", "DZA": "Algeria"}


def _rings(geometry):
    """Every polygon as (outer ring, holes)."""
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiPolygon":
        return geometry["coordinates"]
    return []


def _box(geometry):
    xs, ys = [], []
    for polygon in _rings(geometry):
        for x, y, *_ in polygon[0]:
            xs.append(x)
            ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def _inside(ring, x, y):
    """Ray casting: does the ring hold the point."""
    hit = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def contains(geometry, lon, lat):
    for polygon in _rings(geometry):
        if _inside(polygon[0], lon, lat) and not any(_inside(hole, lon, lat) for hole in polygon[1:]):
            return True
    return False


def build(folder, database):
    """Puts every border file of the folder in one SQLite file, replacing it whole."""
    folder = Path(folder)
    part = f"{database}.part"
    if os.path.exists(part):
        os.remove(part)
    connection = sqlite3.connect(part)
    connection.executescript("""
        CREATE TABLE area (id INTEGER PRIMARY KEY, level TEXT NOT NULL, country TEXT NOT NULL, name TEXT NOT NULL,
                           shape TEXT NOT NULL);
        CREATE VIRTUAL TABLE box USING rtree(id, min_x, max_x, min_y, max_y);
    """)
    counts = {}
    for path in sorted(folder.glob("*-*.geojson")):
        country, level = path.stem.split("-", 1)
        if level not in LEVELS:
            continue
        with open(path, encoding="utf-8") as f:
            features = json.load(f)["features"]
        for feature in features:
            geometry = feature.get("geometry")
            box = geometry and _box(geometry)
            if not box:
                continue
            name = (feature.get("properties") or {}).get("shapeName") or ""
            row = connection.execute("INSERT INTO area (level, country, name, shape) VALUES (?, ?, ?, ?)",
                                     (level, country, name, json.dumps(geometry, separators=(",", ":"))))
            connection.execute("INSERT INTO box VALUES (?, ?, ?, ?, ?)", (row.lastrowid, box[0], box[2], box[1], box[3]))
        counts[path.stem] = len(features)
        del features
    connection.commit()
    connection.close()
    os.replace(part, database)
    return counts


class Borders:
    def __init__(self, database):
        self.database = database
        self._names = {}

    @functools.lru_cache(maxsize=256)
    def at(self, lat, lon):
        """The town and region around the point: {"city": feature|None, "region": feature|None}.

        The largest area of each level that holds it: in Morocco a city's districts are at the same level as the
        city (Marrakech holds Mechouar Kasbah), and the city is what the map shows. Paris is no commune in
        the French files, only its arrondissements, so there it is the arrondissement."""
        found = {level: None for level in LEVELS}
        if not os.path.exists(self.database):
            return found
        connection = sqlite3.connect(f"file:{self.database}?mode=ro", uri=True)
        try:
            rows = connection.execute(
                "SELECT area.level, area.name, area.country, area.shape, box.min_x, box.min_y, box.max_x, box.max_y FROM box "
                "JOIN area ON area.id = box.id WHERE box.min_x <= ? AND box.max_x >= ? AND box.min_y <= ? AND box.max_y >= ? "
                "ORDER BY (box.max_x - box.min_x) * (box.max_y - box.min_y) DESC", (lon, lon, lat, lat)).fetchall()
        finally:
            connection.close()
        for level, name, country, shape, *box in rows:
            if found[level] is not None:
                continue
            geometry = json.loads(shape)
            if contains(geometry, lon, lat):
                found[level] = {"type": "Feature", "properties": {"name": name, "level": level, "country": country},
                                "bbox": box,
                                "geometry": geometry}
        return found

    def town(self, lat, lon):
        """The name of the town (commune) the point is in, as "Témara, Morocco", or None outside the files."""
        key = (round(lat, 4), round(lon, 4))
        if key not in self._names:
            if len(self._names) > 200_000:
                self._names.clear()
            city = self.at(*key)["city"] if self.ready else None
            props = city and city["properties"]
            self._names[key] = f"{props['name']}, {COUNTRIES.get(props['country'], props['country'])}" if city else None
        return self._names[key]

    @property
    def ready(self):
        return os.path.exists(self.database)


# The border files' countries (ISO 3166 alpha-3), by name: what a place shown is written with.
COUNTRIES = {"MAR": "Morocco", "FRA": "France", "ESP": "Spain", "BEL": "Belgium", "DZA": "Algeria", "TUN": "Tunisia",
             "PRT": "Portugal", "ITA": "Italy", "DEU": "Germany", "NLD": "Netherlands", "GBR": "United Kingdom",
             "CHE": "Switzerland", "TUR": "Turkey", "EGY": "Egypt", "SAU": "Saudi Arabia", "ARE": "United Arab Emirates",
             "USA": "United States", "CAN": "Canada", "LUX": "Luxembourg", "AUT": "Austria", "SEN": "Senegal",
             "MRT": "Mauritania", "QAT": "Qatar", "GRC": "Greece", "IRL": "Ireland"}


def country_name(code):
    return COUNTRIES.get(str(code or "").upper(), str(code or ""))


def town(name):
    """A town's name as said: Paris for "Paris 7e Arrondissement" (Paris is only its arrondissements there)."""
    return re.sub(r"\s+\d+(e|er)?\s+arrondissement$", "", str(name or ""), flags=re.I).strip()
