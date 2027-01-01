import unittest

from photoindex import todo

COUNTS = {
    "coverage": {"date": (980, 1000), "gps": (300, 1000)},
    "gaps": {"dates": {"sure": 5, "likely": 1, "check": 0}, "places": {"sure": 0, "likely": 0, "check": 7}},
    "dupes": [{"tab": "exact", "open": 3}, {"tab": "bursts", "open": 40}, {"tab": "copies", "open": 0}],
    "trash": {"files": 1, "size": "2 MB"},
    "names_tidy": 0,
    "faces": {"groups": [{"key": "g7", "faces": 80, "face": 11}, {"key": "g8", "faces": 3, "face": None}], "named": 90, "faces": 100, "suggested": 0},
    "maybes": 0,
    "videos": [{"key": "p1", "name": "Karim", "videos": 12, "face": 5}],
    "found": 2,
    "tree": {"missing": 1, "checks": 0, "people": 10},
    "placeless_folders": {"folders": 4, "files": 50},
}


class TodoTest(unittest.TestCase):
    def test_ranked_quick_ones_first_and_nothing_for_zero(self):
        got = todo.tasks(COUNTS)
        keys = [t["key"] for t in got]
        self.assertEqual(keys[:3], ["fill-dates", "dupes-exact", "trash"])
        self.assertEqual([t["kind"] for t in got], sorted((t["kind"] for t in got), key=todo.ORDER.get))
        for gone in ("fill-places", "names", "maybes", "faces-suggested", "tree-checks", "dupes-copies"):
            self.assertNotIn(gone, keys)
        by = {t["key"]: t for t in got}
        self.assertEqual(by["fill-dates"]["title"], "Set 6 dates worked out from the files round them")
        self.assertEqual(by["fill-places-check"]["kind"], todo.LONG)
        self.assertEqual(by["trash"]["title"], "Empty the trash: 1 file, 2 MB")
        self.assertEqual(by["faces-groups"]["href"], "#/people/g7")  # the biggest first
        self.assertIn("80 faces", by["faces-groups"]["about"])
        self.assertEqual(by["videos"]["action"], "Start with Karim")
        self.assertEqual(by["tree-missing"]["title"], "Link 1 person named here to the family tree")
        self.assertEqual((by["places-folders"]["progress"]["pct"], by["places-folders"]["progress"]["after"]), (30.0, 35.0))
        self.assertEqual(by["fill-dates"]["progress"]["after"], 98.6)
        self.assertEqual(todo._pct(24495, 24501), 99.9)  # not 100 until all

    def test_a_source_missing_is_left_out(self):
        self.assertEqual([t["key"] for t in todo.tasks({"trash": {"files": 2, "size": "1 MB"}})], ["trash"])
        self.assertEqual(todo.tasks({}), [])

    def test_summary(self):
        got = {s["key"]: s["pct"] for s in todo.summary(COUNTS)}
        self.assertEqual(got, {"date": 98.0, "gps": 30.0, "faces": 90.0, "tree": 90.0})


if __name__ == "__main__":
    unittest.main()
