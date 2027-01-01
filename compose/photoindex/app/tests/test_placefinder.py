"""Finding places by name however spelled, what is near a point, an official school on the map, and the towns."""

import io
import math
import os
import shutil
import tempfile
import unittest
import zipfile

from photoindex import gazetteer, nearby, placefinder, spelling


class Spelling(unittest.TestCase):
    def same(self, typed, name):
        return spelling.score(spelling.words(typed), spelling.Name(name))

    def test_one_name_however_it_is_written(self):
        for typed, name in (("firdaoussia", "Al Firdaous"), ("firdaousia", "El-Firdaous"), ("al firdaws", "الفردوس"),
                            ("testaqosta", "Rue Testagosta"), ("testel", "Téstel"), ("tesstel", "Testel"), ("nakhil", "Annakhil"),
                            ("annakhil", "Palais Nakhil"), ("testvile", "Testville"), ("cafe", "Café de la Gare")):
            self.assertGreater(self.same(typed, name), 0, (typed, name))

    def test_other_names_are_not_one(self):
        for typed, name in (("paris", "Parcs"), ("firdaous", "Anfa"), ("testville", "Farland"), ("tour testel", "Tour Eiffel")):
            self.assertEqual(self.same(typed, name), 0, (typed, name))

    def test_a_whole_word_beats_a_sound_alike(self):
        self.assertGreater(self.same("firdaous", "Firdaous"), self.same("firdaous", "Firdaoussia"))


# ---- a made-up tile of several layers: Mapbox Vector Tile 2.1, written by hand --------------------------------------


def _var(n):
    out = bytearray()
    while True:
        byte = n & 0x7F
        n >>= 7
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _field(number, payload):
    if isinstance(payload, int):
        return _var(number << 3) + _var(payload)
    return _var(number << 3 | 2) + _var(len(payload)) + payload


def _zig(v):
    v = int(round(v))
    return (v << 1) ^ (v >> 31)


def _tile(features, z, x, y, extent=4096):
    """features = [(layer, props, gtype, parts)]: parts as [[(lat, lon)...]] (a point: one part of one point)."""
    n = 2 ** z
    out = b""
    for layer in sorted({f[0] for f in features}):
        keys, values, body = [], [], b""
        for _, props, gtype, parts in (f for f in features if f[0] == layer):
            tags = []
            for k, v in props.items():
                if k not in keys:
                    keys.append(k)
                if v not in values:
                    values.append(v)
                tags += [keys.index(k), values.index(v)]
            geometry, cx, cy = [], 0, 0
            for part in parts:
                pts = [(((lon + 180) / 360 * n - x) * extent, ((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n - y) * extent)
                       for lat, lon in part]
                for i, (px, py) in enumerate(pts[:-1] if gtype == 3 else pts):
                    if i == 0:
                        geometry.append(1 | 1 << 3)
                    elif i == 1:
                        geometry.append(2 | (len(pts) - (2 if gtype == 3 else 1)) << 3)
                    geometry += [_zig(px - cx), _zig(py - cy)]
                    cx, cy = int(round(px)), int(round(py))
                if gtype == 3:
                    geometry.append(7 | 1 << 3)
            body += _field(2, _field(2, b"".join(_var(t) for t in tags)) + _field(3, gtype) + _field(4, b"".join(_var(g) for g in geometry)))
        out += _field(3, _field(15, 2) + _field(1, layer.encode()) + body + b"".join(_field(3, k.encode()) for k in keys)
                      + b"".join(_field(4, _field(1, v.encode())) for v in values) + _field(5, extent))
    return out


def _clip(parts, z, x, y):
    """The parts of a shape whose points are in the tile (a street crossing two tiles is in both, in pieces)."""
    out = []
    for part in parts:
        kept = [p for p in part if nearby._tile_of(p[0], p[1], z) == (x, y)]
        if len(kept) >= (1 if len(part) == 1 else 2):
            out.append(kept)
    return out


class FakeMap:
    path, stamp = "fake-layers", 1

    def __init__(self, features):
        self.features = features

    def tile(self, z, x, y):
        here = []
        for layer, props, gtype, parts in self.features:
            if gtype == 3:
                if nearby._tile_of(parts[0][0][0], parts[0][0][1], z) == (x, y):
                    here.append((layer, props, gtype, parts))
                continue
            clipped = _clip(parts, z, x, y)
            if clipped:
                here.append((layer, props, gtype, clipped))
        return _tile(here, z, x, y) if here else None


def _square(lat, lon, m):
    d, e = m / 111320, m / (111320 * math.cos(math.radians(lat)))
    return [[(lat - d, lon - e), (lat - d, lon + e), (lat + d, lon + e), (lat + d, lon - e), (lat - d, lon - e)]]


LAT, LON = 45.5, -7.25  # Testville: made-up


def _street(name, lat, lon0, lon1, steps=12):
    return ("roads", {"name": name, "kind": "minor_road"}, 2, [[(lat, lon0 + (lon1 - lon0) * i / steps) for i in range(steps + 1)]])


class Finder(unittest.TestCase):
    def setUp(self):
        placefinder._kept.clear()
        self.map = FakeMap([
            # A street long enough to cross a tile's edge, so found in two pieces, shown as one.
            _street("Rue Testagosta", LAT + 0.004, LON - 0.02, LON + 0.02),
            ("places", {"name": "Cité Firdaous", "name:ar": "الفردوس", "kind": "neighbourhood"}, 1, [[(LAT + 0.006, LON + 0.001)]]),
            ("landuse", {"kind": "school"}, 3, _square(LAT + 0.0055, LON + 0.0005, 40)),  # no name: 160 m from the street
            ("pois", {"name": "Ecole Riad Al Firdaous", "kind": "school"}, 1, [[(LAT + 0.0045, LON - 0.004)]]),
            ("pois", {"name": "Café Testel", "kind": "cafe"}, 1, [[(LAT + 0.0041, LON)]]),
            ("pois", {"name": "Al Firdaous", "kind": "butcher"}, 1, [[(LAT + 0.02, LON)]]),
            ("pois", {"kind": "crossing"}, 1, [[(LAT + 0.004, LON)]]),
        ])

    def test_a_street_is_found_however_spelled_and_in_one_piece(self):
        found = placefinder.search(self.map, "testaqosta", LAT, LON)
        self.assertEqual([(f["name"], f["about"], f["shape"]["type"]) for f in found], [("Rue Testagosta", "Street", "lines")])
        self.assertGreater(len(found[0]["shape"]["parts"]), 1)  # its pieces of both tiles, drawn together
        self.assertLess(abs(found[0]["metres"] - 445), 20)  # from the middle to its nearest point

    def test_what_it_is_typed_puts_its_kind_first(self):
        found = placefinder.search(self.map, "firdaoussia ecole", LAT, LON)
        self.assertEqual(found[0]["name"], "Ecole Riad Al Firdaous")
        self.assertIn("Al Firdaous", [f["name"] for f in found])  # the butcher, after the school
        self.assertEqual(placefinder.search(self.map, "الفردوس", LAT, LON)[0]["name"], "Cité Firdaous")

    def test_what_is_near_a_point_named_or_not_the_nearest_first(self):
        out = placefinder.near(self.map, LAT + 0.004, LON, "schools", 500)
        self.assertEqual([(f["name"], f["named"]) for f in out["found"]],
                         [("A school with no name on the map", False), ("Ecole Riad Al Firdaous", True)])
        self.assertEqual(out["found"][0]["shape"]["type"], "area")
        counts = {g["key"]: g["count"] for g in out["groups"]}
        self.assertEqual((counts["schools"], counts["food"], counts["streets"]), (2, 1, 1))
        every = placefinder.near(self.map, LAT + 0.004, LON, "", 500)["found"]
        self.assertEqual(every[0]["name"], "Café Testel")  # the nearest; no street, no crossing
        self.assertNotIn("Rue Testagosta", [f["name"] for f in every])
        inside = placefinder.near(self.map, LAT + 0.0055, LON + 0.0005, "schools", 100)["found"]
        self.assertEqual(inside[0]["metres"], 0)  # in its outline

    def test_an_official_school_is_found_from_its_name_and_address(self):
        self.assertEqual(placefinder.address_parts("N° 7, CITE FIRDAOUS RUE testaqosta TESTVILLE"),
                         [("area", ["firdaous"]), ("street", ["testaqosta", "testville"])])
        school = {"name": "AL Firdaous", "official_name": "AL Firdaous", "name_ar": "", "address": "CITE FIRDAOUS RUE testaqosta TESTVILLE",
                  "commune": "Testville", "province": ""}
        out = placefinder.locate_school(self.map, school, LAT, LON)
        self.assertEqual([a["name"] for a in out["address"]], ["Cité Firdaous", "Rue Testagosta"])
        first, second = out["candidates"][:2]
        self.assertEqual((first["name"], first["why"]), ("Ecole Riad Al Firdaous", "Named “Ecole Riad Al Firdaous” on the map"))
        self.assertEqual(second["name"], "A school with no name on the map")
        self.assertIn("m from Rue Testagosta", second["why"])
        self.assertTrue(second["likely"])
        # No name on the map: the school near its street still comes.
        nameless = dict(school, name="Groupe Scolaire Testel Nour", official_name="Groupe Scolaire Testel Nour")
        self.assertEqual(placefinder.locate_school(self.map, nameless, LAT, LON)["candidates"][0]["name"], "A school with no name on the map")


# ---- the towns: made-up GeoNames files --------------------------------------------------------------------------


def _geonames():
    rows = [
        # geonameid, name, asciiname, alternatenames, lat, lon, class, code, country, cc2, admin1, admin2, admin3, admin4, population
        ("1", "Téstville", "Testville", "Testvilla,تستفيل", "45.5", "-7.25", "P", "PPL", "TL", "", "04", "", "", "", "90000"),
        ("2", "Testel", "Testel", "", "45.6", "-7.1", "P", "PPL", "TL", "", "04", "", "", "", "3000"),
        ("3", "Testville Nord", "Testville Nord", "", "45.55", "-7.2", "P", "PPL", "TL", "", "04", "", "", "", "1200"),
        ("4", "Farland City", "Farland City", "Farlandia", "10.0", "20.0", "P", "PPLC", "FL", "", "01", "", "", "", "500000"),
        ("5", "Testville", "Testville", "", "11.0", "21.0", "P", "PPL", "FL", "", "01", "", "", "", "2000"),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("cities1000.txt", "\n".join("\t".join(r + ("", "", "tz", "2026-01-01")) for r in rows))
    files = {"cities1000.zip": buf.getvalue(),
             "admin1CodesASCII.txt": "TL.04\tTest Region\tTest Region\t1\nFL.01\tFar Region\tFar Region\t2\n".encode(),
             "countryInfo.txt": "#ISO\tISO3\tnum\tfips\tCountry\n"
                                "TL\tTLD\t1\tTL\tTestland\nFL\tFLD\t2\tFL\tFarland\n".encode()}
    return lambda url: files[url.rsplit("/", 1)[-1]]


class Towns(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.g = gazetteer.Gazetteer(os.path.join(self.tmp, "gazetteer.db"))
        self.assertEqual(self.g.refresh(get=_geonames(), force=True), {"done": True, "towns": 5})

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def names(self, q, country=""):
        return [(t["name"], t["country"]) for t in self.g.towns(q, country)]

    def test_a_town_is_completed_from_its_start_the_biggest_first(self):
        self.assertEqual(self.names("testv"), [("Téstville", "Testland"), ("Testville", "Farland"), ("Testville Nord", "Testland")])
        self.assertEqual(self.names("testv", "Farland"), [("Testville", "Farland")])
        first = self.g.towns("testv")[0]
        self.assertEqual((first["region"], first["people"]), ("Test Region", 90000))

    def test_another_name_a_sound_alike_or_a_typo_find_it_spelled_right(self):
        self.assertEqual(self.names("تستفيل"), [("Téstville", "Testland")])
        self.assertEqual(self.g.towns("farlandia")[0]["as"], "name")  # by another name of it
        self.assertEqual(self.names("tesstel"), [("Testel", "Testland")])  # by sound
        self.assertEqual(self.names("tastel")[:1], [("Testel", "Testland")])  # the closest name

    def test_countries_by_name_code_or_the_closest(self):
        self.assertEqual([c["name"] for c in self.g.countries()], ["Testland", "Farland"])
        self.assertEqual([c["name"] for c in self.g.countries("far")], ["Farland"])
        self.assertEqual([c["name"] for c in self.g.countries("tl")], ["Testland"])
        self.assertEqual([c["name"] for c in self.g.countries("testlnd")], ["Testland"])

    def test_the_bundled_towns_until_geonames_files_are_fetched(self):
        g = gazetteer.Gazetteer(os.path.join(self.tmp, "other.db"))
        about = g.about()
        self.assertEqual(about["towns"], "bundled")
        self.assertGreater(about["count"], 30000)
        self.assertGreater(len(g.countries()), 150)


if __name__ == "__main__":
    unittest.main()
