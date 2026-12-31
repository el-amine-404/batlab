"""Filtered photos, faces in bulk, where a photo was taken (a place set here), and what is near it: made-up
photos, faces, places and map tiles only."""
import math
import os
import shutil
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

from photoindex import circles, dashboard, db, filtered, nearby, people, taken
from tests import test_people
from tests.test_dashboard import add


class FilteredTest(unittest.TestCase):
    _face = test_people.PeopleTest._face
    tearDown = test_people.PeopleTest.tearDown
    group_of = test_people.PeopleTest.group_of

    def setUp(self):
        test_people.PeopleTest.setUp(self)
        people.ensure(self.c)

    def file_of(self, face):
        return self.c.execute("SELECT file_id FROM faces WHERE id = ?", (face,)).fetchone()[0]

    def picture(self, draw):
        path = os.path.join(self.tmp, f"{len(os.listdir(self.tmp))}.jpg")
        image = Image.new("RGB", (360, 270), (0, 0, 0))
        draw(image, ImageDraw.Draw(image))
        image.save(path, quality=90)
        return path

    def test_an_outline_filter_is_found_and_black_or_night_photos_are_not(self):
        rng = np.random.default_rng(1)

        def outlines(image, pen):
            for _ in range(90):
                x, y = rng.integers(0, 360), rng.integers(0, 270)
                pen.line((x, y, x + rng.integers(-60, 60), y + rng.integers(-60, 60)), fill=(235, 235, 235), width=1)

        def night(image, pen):
            for _ in range(6):
                x, y = rng.integers(20, 340), rng.integers(20, 250)
                pen.ellipse((x - 14, y - 14, x + 14, y + 14), fill=(250, 230, 160))

        def colour(image, pen):
            pen.rectangle((0, 0, 360, 270), fill=(40, 120, 200))
            pen.ellipse((100, 60, 260, 220), fill=(220, 170, 140))
        self.assertTrue(filtered.looks_filtered(self.picture(outlines)))
        self.assertFalse(filtered.looks_filtered(self.picture(lambda i, p: None)))
        self.assertFalse(filtered.looks_filtered(self.picture(night)))
        self.assertFalse(filtered.looks_filtered(self.picture(colour)))

    def test_filtered_faces_group_apart_and_suggest_no_one(self):
        apart = self.faces["A"][:5]
        for face in apart:
            filtered.say(self.c, self.file_of(face), True, "t")
        people.cluster(self.c)
        groups = {self.group_of(f) for f in apart}
        self.assertEqual(len(groups), 1)
        self.assertNotIn(self.group_of(self.faces["A"][-1]), groups)  # not with the normal photos' faces
        # Named, they are the person's faces; but never used to suggest who a face is.
        anna = people.name(self.c, f"g{self.group_of(apart[0])}", "Anna Test", "", "t")
        self.assertEqual(people.faces_of(self.c, anna)["faces"][0]["filtered"], True)
        vector = np.frombuffer(self.c.execute("SELECT vector FROM faces WHERE id = ?", (self.faces["A"][-1],)).fetchone()[0],
                               np.float16).astype(np.float32)
        self.assertEqual(people.look_alike(self.c, vector), [])
        # A word by hand wins, is in the history, and is undone.
        key = filtered.say(self.c, self.file_of(apart[0]), False, "t")
        self.assertFalse(filtered.of_photo(self.c, self.file_of(apart[0]))["filtered"])
        self.assertIn("not filtered", people.history(self.c)[0]["what"])
        people.undo(self.c, key.change, "t")
        self.assertTrue(filtered.of_photo(self.c, self.file_of(apart[0]))["filtered"])

    def test_a_filtered_copy_taken_in_the_same_second_is_listed_with_the_normal_one(self):
        normal = add(self.c, "05/n.jpg", taken="2020:01:02 10:11:12")
        copy = add(self.c, "05/n_filter.jpg", taken="2020:01:02 10:11:12")
        add(self.c, "05/other.jpg", taken="2020:01:02 10:11:13")
        filtered.say(self.c, copy, True, "t")
        filtered.pair(self.c)
        self.assertEqual([tuple(r) for r in self.c.execute("SELECT a, b, kind FROM similar")],
                         [(min(normal, copy), max(normal, copy), "filtered-copy")])

    def test_the_whole_group_is_not_a_face_or_not_family_at_once(self):
        first = self.faces["C"][0]
        key, ids = people.group_of(self.c, first)
        self.assertEqual((key, sorted(ids)), (f"g{self.group_of(first)}", sorted(self.faces["C"])))
        done = people.remove(self.c, key, ids, "t", not_a_face=True)
        self.assertEqual(people.history(self.c)[0]["what"], "Marked 5 faces not a face")
        self.assertNotIn(key, [g["key"] for g in people.overview(self.c)["groups"]])
        people.undo(self.c, done.change, "t")
        key, ids = people.group_of(self.c, self.faces["B"][0])
        people.not_family(self.c, key, ids, "t")
        self.assertEqual(people.overview(self.c)["strangers"], 8)
        self.assertEqual(people.group_of(self.c, self.faces["B"][1])[1], [self.faces["B"][1]])  # none left to name

    def test_a_group_s_faces_to_name_are_all_marked_not_family_from_its_page(self):
        key = f"g{self.group_of(self.faces['C'][0])}"
        people.remove(self.c, key, [self.faces["C"][0]], "t", not_a_face=True)  # one not a face: left as it is
        ids = people.group_faces(self.c, key)
        self.assertEqual(sorted(ids), sorted(self.faces["C"][1:]))
        people.not_family(self.c, key, ids, "t")
        self.assertEqual(people.group_faces(self.c, key), [])
        self.assertNotIn(key, [g["key"] for g in people.overview(self.c)["groups"]])
        with self.assertRaises(people.Refused):
            people.group_faces(self.c, "p1")


class CirclesTest(unittest.TestCase):
    _face = test_people.PeopleTest._face
    tearDown = test_people.PeopleTest.tearDown
    group_of = test_people.PeopleTest.group_of

    def setUp(self):
        test_people.PeopleTest.setUp(self)
        people.ensure(self.c)
        self.anna = people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "Anna Test", "", "t")
        self.bilal = people.name(self.c, f"g{self.group_of(self.faces['B'][0])}", "Bilal Test", "", "t")

    def test_classmate_then_coworker_in_two_circles_and_undone(self):
        school = {"new": {"name": "Lycée Test", "kind": "school", "place": "Testville"}, "role": "classmate",
                  "since": "2008", "until": "2011"}
        key = circles.set_for(self.c, self.anna, [school, {"new": {"name": "Acme", "kind": "work"}, "role": "coworker",
                                                           "since": "2016"}], "t")
        mine = circles.of_person(self.c, int(self.anna[1:]))
        self.assertEqual([(m["name"], m["role"], m["since"], m["until"]) for m in mine],
                         [("Acme", "coworker", "2016", ""), ("Lycée Test", "classmate", "2008", "2011")])
        self.assertIn("Anna Test: classmate in Lycée Test, coworker in Acme", people.history(self.c)[0]["what"])
        # The same school by name: that one, not a second.
        circles.set_for(self.c, self.bilal, [{**school, "new": {**school["new"], "name": "lycée test"}}], "t")
        self.assertEqual([c["people"] for c in circles.search(self.c, "lycée")], [2])
        people.undo(self.c, people.history(self.c)[0]["id"], "t")
        people.undo(self.c, key.change, "t")
        self.assertEqual(circles.of_person(self.c, int(self.anna[1:])), [])
        self.assertEqual(circles.search(self.c), [])  # a circle goes with its last person

    def test_joined_people_keep_their_circles_and_years_are_years(self):
        circles.set_for(self.c, self.bilal, [{"new": {"name": "Building 12", "kind": "home"}, "role": "neighbour"}], "t")
        people.merge(self.c, [str(self.bilal), str(self.anna)], str(self.anna), "t", sure=True)
        self.assertEqual([m["role"] for m in circles.of_person(self.c, int(self.anna[1:]))], ["neighbour"])
        for bad in ({"role": "boss", "circle": 1}, {"role": "member", "circle": 1, "since": "twenty"},
                    {"role": "member", "circle": 1, "since": "2010", "until": "2001"}, {"role": "member", "new": {"name": "X"}}):
            with self.assertRaises(people.Refused):
                circles.set_for(self.c, self.anna, [bad], "t")


class TakenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        self.own = add(self.c, "06 Trips/a/1.jpg", lat=10.0, lon=20.0, error=5)
        self.side = add(self.c, "06 Trips/a/2.jpg", lat=10.0, lon=20.0, side_lat=11.0, side_lon=21.0)
        self.none1 = add(self.c, "06 Trips/a/3.jpg")
        self.none2 = add(self.c, "06 Trips/a/4.jpg")
        add(self.c, "06 Trips/b/5.jpg")

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def item(self, fid):
        return next(i for i in dashboard.Snapshot(self.c).items if i.id == fid)

    def test_what_the_file_says_its_sidecar_first(self):
        self.assertEqual(taken.position(self.c, self.own)["from"], "file")
        self.assertEqual((taken.position(self.c, self.side)["lat"], taken.position(self.c, self.side)["from"]), (11.0, "sidecar"))
        self.assertIsNone(taken.position(self.c, self.none1))
        self.assertEqual(taken.folder_missing(self.c, self.own), [self.none1, self.none2])

    def test_a_place_set_here_wins_counts_and_is_undone(self):
        key = taken.set_place(self.c, [self.side], 12.5, 22.5, 1000, "place", "Old Town", "t")
        at = taken.position(self.c, self.side)
        self.assertEqual((at["lat"], at["from"], at["label"], at["file"]["lat"]), (12.5, "set", "Old Town", 11.0))
        self.assertEqual((self.item(self.side).lat, self.item(self.side).place_by_hand), (12.5, True))
        self.assertEqual(people.history(self.c)[0]["what"], "Set where 2.jpg was taken: Old Town")
        self.assertEqual(taken.pending(self.c)[0]["path"], "06 Trips/a/2.jpg")
        people.undo(self.c, key.change, "t")
        self.assertEqual(taken.position(self.c, self.side)["from"], "sidecar")
        # A whole folder's photos with no place, at once; then one taken back.
        missing = taken.folder_missing(self.c, self.own)
        taken.set_place(self.c, [self.own] + missing, 10, 20, 5000, "folder", "Testville", "t")
        self.assertIn("3 photos", people.history(self.c)[0]["what"])
        taken.clear(self.c, self.own, "t")
        self.assertEqual(taken.position(self.c, self.own)["from"], "file")
        self.assertEqual(taken.position(self.c, self.none2)["label"], "Testville")
        with self.assertRaises(people.Refused):
            taken.clear(self.c, self.own, "t")

    def test_each_photo_keeps_every_place_it_was_at_beyond_the_history(self):
        self.assertEqual(taken.history(self.c, self.side), [])
        key = taken.set_place(self.c, [self.side], 12.5, 22.5, 1000, "place", "Old Town", "t")
        taken.set_place(self.c, [self.side], 13.0, 23.0, 10, "map", "", "u")
        people.undo(self.c, people.history(self.c)[0]["id"], "t")
        people.undo(self.c, key.change, "t")
        steps = [(h["what"], h["lat"], h["label"], h["by"]) for h in taken.history(self.c, self.side)]
        self.assertEqual(steps, [("camera", 11.0, "", ""), ("set", 12.5, "Old Town", "t"), ("set", 13.0, "", "u"),
                                 ("undone", 12.5, "Old Town", ""), ("undone", 11.0, "", "")])
        self.c.execute("DELETE FROM people_changes")  # the History forgets: each photo's own does not
        self.assertEqual(len(taken.history(self.c, self.side)), 5)

    def test_a_place_set_is_marked_written_once_the_file_says_it(self):
        taken.set_place(self.c, [self.none1], 1.25, 2.5, 10, "map", "", "t")
        self.assertEqual(taken.check_written(self.c), 0)
        self.c.execute("UPDATE meta SET gps_lat = 1.25, gps_lon = 2.5 WHERE file_id = ?", (self.none1,))
        self.assertEqual(taken.check_written(self.c), 1)
        self.assertEqual(taken.pending(self.c), [])

    def test_no_place_that_isnt_one(self):
        for lat, lon in ((0, 0), (91, 0), (10, 181), ("x", 1)):
            with self.assertRaises(people.Refused):
                taken.set_place(self.c, [self.own], lat, lon, 10, "map", "", "t")
        with self.assertRaises(people.Refused):
            taken.set_place(self.c, [self.own], 1, 1, 10, "guess", "", "t")


# ---- a made-up map tile: Mapbox Vector Tile 2.1, written by hand --------------------------------------------------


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


def _tile(places, z, x, y, extent=4096):
    """A tile with a pois layer: places = [(name, kind, lat, lon)]."""
    keys, values, features = ["name", "kind"], [], b""
    for name, kind, lat, lon in places:
        tags = []
        for k, v in ((0, name), (1, kind)):
            if v not in values:
                values.append(v)
            tags += [k, values.index(v)]
        n = 2 ** z
        px = ((lon + 180) / 360 * n - x) * extent
        py = ((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n - y) * extent
        zig = lambda v: (int(round(v)) << 1) ^ (int(round(v)) >> 31)  # noqa: E731
        geometry = b"".join(_var(v) for v in (9, zig(px), zig(py)))
        features += _field(2, _field(2, b"".join(_var(t) for t in tags)) + _field(3, 1) + _field(4, geometry))
    layer = (_field(15, 2) + _field(1, b"pois") + features + b"".join(_field(3, k.encode()) for k in keys)
             + b"".join(_field(4, _field(1, v.encode())) for v in values) + _field(5, extent))
    return _field(3, layer)


class FakeMap:
    path, stamp = "fake", 1

    def __init__(self, places):
        self.places = places

    def tile(self, z, x, y):
        here = [p for p in self.places if nearby._tile_of(p[2], p[3], z) == (x, y)]
        return _tile(here, z, x, y) if here else None


class NearbyTest(unittest.TestCase):
    def setUp(self):
        nearby._tiles.clear()
        nearby._kept.clear()
        self.map = FakeMap([("Old Church", "place_of_worship", 1.0009, 2.0), ("Corner Cafe", "cafe", 1.0001, 2.0001),
                            ("Town Square", "pedestrian", 0.9992, 2.0), ("Far Hill", "peak", 1.02, 2.0)])

    def test_the_places_of_a_tile_are_read_back(self):
        x, y = nearby._tile_of(1.0009, 2.0)
        found = nearby.places_in_tile(self.map.tile(15, x, y), 15, x, y)
        church = next(p for p in found if p["props"]["name"] == "Old Church")
        self.assertAlmostEqual(church["lat"], 1.0009, places=4)
        self.assertNotIn("Corner Cafe", [p["props"]["name"] for p in found])  # a cafe is no place a photo shows

    def test_near_puts_what_the_camera_faced_first_then_the_nearest(self):
        out = nearby.near(1.0, 2.0, None, self.map)
        self.assertEqual([(f["name"], f["metres"]) for f in out["found"]], [("Town Square", 89), ("Old Church", 100)])
        facing_north = nearby.near(1.0, 2.0, 0.0, self.map)["found"]
        self.assertEqual([(f["name"], f["ahead"]) for f in facing_north], [("Old Church", True), ("Town Square", False)])

    def test_wikipedia_is_asked_with_a_rounded_point_and_merged(self):
        asked = []

        def get(url, params):
            asked.append(params["ggscoord"])
            return {"query": {"pages": [{"title": "Old Church of Testville", "description": "Church in Testville",
                                         "fullurl": "https://en.wikipedia.org/wiki/Old", "pageprops": {"wikibase_item": "Q5"},
                                         "coordinates": [{"lat": 1.00092, "lon": 2.0}]},
                                        {"title": "Far Museum", "pageprops": {"wikibase_item": "Q6"},
                                         "coordinates": [{"lat": 1.05, "lon": 2.0}]}]}}
        out = nearby.near(1.00012, 2.00049, None, self.map, online=True, get=get)
        self.assertEqual(asked, ["1.0|2.0"])  # never the exact GPS
        church = next(f for f in out["found"] if f["qid"] == "Q5")
        self.assertEqual((church["name"], church["source"]), ("Old Church of Testville", "wikipedia"))
        self.assertNotIn("Far Museum", [f["name"] for f in out["found"]])
        nearby.near(1.004, 2.003, None, self.map, online=True, get=get)
        self.assertEqual(len(asked), 1)  # kept a day for the same rounded point


if __name__ == "__main__":
    unittest.main()
