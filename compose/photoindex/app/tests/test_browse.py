"""The Photos page's filters (facets, counts, people, folders), a link checked before it is kept, and a place
set for some photos of a folder only: made-up files and names only."""
import os
import shutil
import tempfile
import unittest

from photoindex import browse, dashboard, db, filtered, links, people, taken
from tests.test_dashboard import add


class BrowseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        self.exact = add(self.c, "01 Family/a/1.jpg", taken="2020:01:02 10:00:00", lat=10.0, lon=20.0, error=5)
        self.town = add(self.c, "01 Family/a/2.jpg", taken="2020:01:02 11:00:00")
        self.none = add(self.c, "01 Family/a/3.jpg")
        self.deep = add(self.c, "01 Family/a/b/4.jpg", taken="2021:05:06 10:00:00")
        self.video = add(self.c, "02 Trips/5.mp4", kind="video", taken="2019:01:01 00:00:00", lat=1.0, lon=2.0)
        taken.set_place(self.c, [self.town], 11.0, 21.0, 5000, "place", "Testtown", "t")
        now = db.now()
        self.anna = self.c.execute("INSERT INTO people (name, created, changed) VALUES ('Anna Test', ?, ?)", (now, now)).lastrowid
        for fid, person in ((self.exact, self.anna), (self.exact, None), (self.none, None)):
            self.c.execute("INSERT INTO faces (file_id, x1, y1, x2, y2, score, size_px, person_id) VALUES (?, 0, 0, .1, .1, .9, 80, ?)",
                           (fid, person))
        filtered.say(self.c, self.none, True, "t")

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def find(self, wanted=None, **kw):
        dashboard.forget()
        snap = dashboard.Snapshot(self.c)
        return browse.find(snap, browse.extras(self.c, snap), wanted, **kw)

    def names(self, out):
        return sorted(f["name"] for f in out["files"])

    def counts(self, out, facet):
        return {v["id"]: v["count"] for f in out["facets"] if f["key"] == facet for v in f["values"] if v["count"]}

    def test_each_facet_value_counts_what_the_other_facets_leave(self):
        out = self.find({"place": ["none", "5km"]})
        self.assertEqual(self.names(out), ["2.jpg", "3.jpg", "4.jpg"])
        # Place's own counts ignore the place asked (a click adds to it); the others count among the three.
        self.assertEqual(self.counts(out, "place"), {"exact": 2, "5km": 1, "none": 2})
        self.assertEqual(self.counts(out, "from"), {"set": 1, "none": 2})
        self.assertEqual(self.counts(out, "faces"), {"none": 2, "to_name": 1})
        self.assertEqual(self.counts(out, "filter"), {"yes": 1, "no": 2})
        both = self.find({"place": ["none"], "faces": ["to_name"]})
        self.assertEqual(self.names(both), ["3.jpg"])

    def test_a_small_face_nobody_named_is_not_all_named(self):
        # An old phone photo: its one face 30 px; once "All named", it was nowhere to find.
        self.c.execute("INSERT INTO faces (file_id, x1, y1, x2, y2, score, size_px) VALUES (?, 0, 0, .1, .1, .9, 30)", (self.deep,))
        out = self.find({"faces": ["small"]})
        self.assertEqual(self.names(out), ["4.jpg"])
        self.assertEqual(next(f for f in out["files"])["small_faces"], 1)
        self.assertNotIn("4.jpg", self.names(self.find({"faces": ["named"]})))

    def test_a_photo_shows_its_date_place_faces_and_people(self):
        row = next(f for f in self.find()["files"] if f["name"] == "1.jpg")
        self.assertEqual((row["date"], row["is"]["place"], row["is"]["from"], row["faces_n"], row["to_name"]),
                         ("2020-01-02", "exact", "file", 2, 1))
        self.assertEqual(row["people"], [{"key": f"p{self.anna}", "name": "Anna Test"}])
        self.assertEqual(self.names(self.find(people=[f"p{self.anna}"])), ["1.jpg"])

    def test_folder_deep_or_not_words_year_and_order(self):
        self.assertEqual(self.names(self.find(folder="01 Family/a")), ["1.jpg", "2.jpg", "3.jpg", "4.jpg"])
        self.assertEqual(self.names(self.find(folder="01 Family/a", deep=False)), ["1.jpg", "2.jpg", "3.jpg"])
        self.assertEqual(self.names(self.find(words="trips")), ["5.mp4"])
        self.assertEqual(self.names(self.find(year=2021)), ["4.jpg"])
        self.assertEqual([f["name"] for f in self.find(sort="date_desc")["files"]][:2], ["4.jpg", "2.jpg"])
        self.assertEqual([f["name"] for f in self.find(sort="date")["files"]][-1], "3.jpg")  # no date: last
        page = self.find(offset=1, limit=2)
        self.assertEqual((page["total"], len(page["files"])), (5, 2))

    def test_names_are_seen_at_once_after_a_change_and_kept_until_one(self):
        snap = dashboard.Snapshot(self.c)
        first = browse.extras(self.c, snap)
        self.assertIs(browse.extras(self.c, snap), first)  # nothing changed: not made again
        self.c.execute("UPDATE faces SET person_id = ? WHERE file_id = ? AND person_id IS NULL", (self.anna, self.none))
        self.c.execute("INSERT INTO people_changes (at, what, people, faces, before, after) VALUES ('x', 'x', '[]', '[]', x'00', x'00')")
        row = next(f for f in browse.find(snap, browse.extras(self.c, snap))["files"] if f["name"] == "3.jpg")
        self.assertEqual((row["to_name"], [p["name"] for p in row["people"]]), (0, ["Anna Test"]))

    def test_the_query_keeps_known_values_only(self):
        self.assertEqual(browse.parse({"place": "none,nowhere", "faces": "to_name"})["place"], ["none"])


class LinkCheckTest(unittest.TestCase):
    def test_a_pasted_address_is_told_before_it_is_kept(self):
        self.assertEqual({k: v for k, v in links.check("www.instagram.com/anna.test/").items() if k != "url"},
                         {"ok": True, "kind": "instagram", "handle": "@anna.test", "site": "Instagram", "problem": ""})
        self.assertIn("not their page", links.check("https://instagram.com/")["problem"])
        self.assertFalse(links.check("not an address")["ok"])
        self.assertEqual(links.check("https://example.org/shop")["problem"], "")


class PlaceForSomeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        self.files = [add(self.c, f"06 Trips/a/{i}.jpg") for i in range(4)]
        self.placed = add(self.c, "06 Trips/a/9.jpg", lat=1.0, lon=2.0)

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def test_what_step_7_writes_is_the_gps_tags_only(self):
        taken.set_place(self.c, [self.files[0]], 45.5, -7.25, 5000, "place", "Testtown", "t")
        tags = taken.writes(taken.position(self.c, self.files[0]), city="Testtown", country="Testland")
        self.assertEqual([(t["tag"], t["value"]) for t in tags],
                         [("GPSLatitude", "45.500000"), ("GPSLatitudeRef", "N"), ("GPSLongitude", "7.250000"),
                          ("GPSLongitudeRef", "W"), ("GPSHPositioningError", "5000"),
                          ("LocationCreatedCity", "Testtown"), ("LocationCreatedCountryName", "Testland")])
        self.assertEqual(taken.writes(taken.position(self.c, self.placed)), [])  # from the camera: nothing to write
