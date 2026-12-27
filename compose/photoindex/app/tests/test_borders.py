import json
import tempfile
import unittest
from pathlib import Path

from photoindex import borders


def square(x0, y0, x1, y1, hole=None):
    rings = [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]
    if hole:
        a, b, c, d = hole
        rings.append([[a, b], [c, b], [c, d], [a, d], [a, b]])
    return {"type": "Polygon", "coordinates": rings}


def features(*rows):
    return {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"shapeName": n}, "geometry": g}
                                                      for n, g in rows]}


class BordersTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        folder = Path(self.dir.name, "borders")
        folder.mkdir()
        # A town with a district at the same level inside it, a neighbour with a lake cut out, and a region.
        (folder / "XX-city.geojson").write_text(json.dumps(features(
            ("Town", square(0, 0, 10, 10)), ("District", square(2, 2, 4, 4)),
            ("Lakeside", square(10, 0, 20, 10, hole=(12, 2, 14, 4))))))
        (folder / "XX-region.geojson").write_text(json.dumps(features(("Region", square(-5, -5, 25, 15)))))
        (folder / "XX-other.geojson").write_text(json.dumps(features(("Ignored", square(0, 0, 1, 1)))))
        self.database = str(Path(self.dir.name, "borders.sqlite"))
        self.counts = borders.build(folder, self.database)

    def tearDown(self):
        self.dir.cleanup()

    def names(self, lat, lon):
        found = borders.Borders(self.database).at(lat, lon)
        return {k: v and v["properties"]["name"] for k, v in found.items()}

    def test_counts_only_known_levels(self):
        self.assertEqual(self.counts, {"XX-city": 3, "XX-region": 1})

    def test_the_largest_area_of_a_level_wins(self):
        self.assertEqual(self.names(3, 3), {"city": "Town", "region": "Region"})

    def test_holes_are_outside(self):
        self.assertEqual(self.names(3, 13)["city"], None)
        self.assertEqual(self.names(8, 13)["city"], "Lakeside")

    def test_outside_every_file(self):
        self.assertEqual(self.names(50, 50), {"city": None, "region": None})

    def test_box_comes_with_the_shape(self):
        found = borders.Borders(self.database).at(8.0, 13.0)
        self.assertEqual(found["city"]["bbox"], [10, 0, 20, 10])

    def test_town_name_has_the_country(self):
        b = borders.Borders(self.database)
        self.assertEqual(b.town(8.0, 13.0), "Lakeside, XX")
        self.assertIsNone(b.town(50, 50))

    def test_no_file_no_border(self):
        self.assertEqual(borders.Borders(str(Path(self.dir.name, "none.sqlite"))).at(1, 1), {"city": None, "region": None})


if __name__ == "__main__":
    unittest.main()
