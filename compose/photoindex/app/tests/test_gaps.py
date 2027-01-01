import os
import shutil
import tempfile
import unittest

from photoindex import dashboard, db, fixes, gaps, people, taken
from test_dashboard import add

F = "01_FAMILY/2020-01-01_TESTVILLE"


class GapsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        fixes.ensure(self.c)
        taken.ensure(self.c)

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def items(self):
        return dashboard.Snapshot(self.c).items

    def test_dates_come_from_the_name_then_a_one_day_folder_then_the_folder_s_name(self):
        named = add(self.c, f"{F}/2013-01-28_15h-48m-50s.mp4", kind="video")
        day = add(self.c, f"{F}/IMG-20130129-WA0001.jpg")
        add(self.c, "a/b/x1.jpg", taken="2015-06-07T10:00:00")
        add(self.c, "a/b/x2.jpg", taken="2015-06-07T18:00:00")
        lone = add(self.c, "a/b/photo_3.jpg")
        add(self.c, "c/2016-05-04_TRIP/y1.jpg", taken="2016-05-04T10:00:00")
        add(self.c, "c/2016-05-04_TRIP/y2.jpg", taken="2016-05-06T10:00:00")
        trip = add(self.c, "c/2016-05-04_TRIP/photo_9.jpg")
        nothing = add(self.c, "d/e/photo_1.jpg")
        future = add(self.c, "d/e/IMG_20990101_101010.jpg")
        got = {r["id"]: r for r in gaps.dates(self.items())}
        self.assertEqual((got[named]["taken"], got[named]["level"]), ("2013-01-28T15:48:50", "sure"))
        self.assertEqual((got[day]["taken"], got[day]["level"], got[day]["source"]), ("2013-01-29T12:00:00", "sure", "name_day"))
        self.assertEqual((got[lone]["taken"], got[lone]["level"]), ("2015-06-07T12:00:00", "likely"))
        self.assertIn("2 other photos", got[lone]["why"])
        self.assertEqual((got[trip]["taken"], got[trip]["level"]), ("2016-05-04T12:00:00", "check"))
        self.assertIn("4 May 2016 to 6 May 2016", got[trip]["why"])
        self.assertNotIn(nothing, got)
        self.assertNotIn(future, got)
        key = gaps.fill(self.c, [got[named], got[lone]], [], "me")
        self.assertIn("Filled in 2 dates", key.what)
        self.assertEqual(dict(self.c.execute("SELECT file_id, taken FROM date_set").fetchall()),
                         {named: "2013-01-28T15:48:50", lone: "2015-06-07T12:00:00"})
        self.assertNotIn(named, {r["id"] for r in gaps.dates(self.items())})

    def test_a_place_s_label_says_the_place_of_yours_it_is_in_or_near_else_its_town(self):
        mine = [{"name": "Home on Test Street", "lat": 45.5, "lon": -7.25, "radius_m": 50},
                {"name": "Cap Testel", "lat": 45.33, "lon": -7.40, "radius_m": None}]
        self.assertEqual(gaps.near_label(45.5002, -7.25, mine, "Testville, Testland"), "In Home on Test Street")  # 22 m
        self.assertEqual(gaps.near_label(45.5015, -7.25, mine, "Testville, Testland"), "Near Home on Test Street, 170 m")
        self.assertEqual(gaps.near_label(45.51, -7.25, mine, "Testville, Testland"), "Testville, Testland")  # 1.1 km
        self.assertEqual(gaps.near_label(45.51, -7.25, [], None), "")

    def test_places_come_from_the_folder_s_photos_nearest_in_time_and_are_set_at_once(self):
        a = add(self.c, f"{F}/a.jpg", taken="2020-01-01T10:00:00", lat=45.1, lon=-7.1)
        add(self.c, f"{F}/b.jpg", taken="2020-01-01T10:30:00", lat=45.1003, lon=-7.1)  # 33 m on
        between = add(self.c, f"{F}/c.jpg", taken="2020-01-01T10:20:00")
        add(self.c, f"{F}/d.jpg", taken="2020-01-01T14:00:00", lat=45.5, lon=-7.5)  # far: not between
        soon = add(self.c, f"{F}/e.jpg", taken="2020-01-01T14:05:00")
        later = add(self.c, f"{F}/f.jpg", taken="2020-01-01T20:00:00")
        far = add(self.c, f"{F}/g.jpg", taken="2020-01-05T20:00:00")
        rough = add(self.c, "x/y/r.jpg", taken="2020-01-01T10:00:00", lat=45.0, lon=-7.0, error=5000)
        near_rough = add(self.c, "x/y/s.jpg", taken="2020-01-01T10:01:00")
        got = {r["id"]: r for r in gaps.places(self.items(), town_of=lambda lat, lon: "Testville, Testland")}
        self.assertEqual(got[between]["level"], "sure")
        self.assertIn("33 m apart", got[between]["why"])
        self.assertEqual(got[soon]["level"], "likely")
        self.assertEqual((got[soon]["lat"], got[soon]["label"]), (45.5, "Testville, Testland"))
        self.assertEqual(got[later]["level"], "check")
        self.assertNotIn(far, got)
        self.assertNotIn(rough, got)
        self.assertNotIn(near_rough, got)  # a rough place is not passed on
        # Set at once with a date: one change; undo puts all back.
        key = gaps.fill(self.c, [], [got[between], got[soon]], "me")
        self.assertIn("Filled in 2 places", key.what)
        rows = dict(self.c.execute("SELECT file_id, how FROM gps_set").fetchall())
        self.assertEqual(rows, {between: "time", soon: "time"})
        self.assertNotIn(between, {r["id"] for r in gaps.places(self.items())})
        people.undo(self.c, key.change, "me")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM gps_set").fetchone()[0], 0)
        self.assertIsNotNone(a)

    def test_a_place_of_one_s_own_is_passed_on_with_its_name_and_not_these_are_not_suggested_again(self):
        a = add(self.c, f"{F}/a.jpg", taken="2020-01-01T10:00:00")
        b = add(self.c, f"{F}/b.jpg", taken="2020-01-01T10:04:00")
        taken.set_place(self.c, [a], 45.1, -7.1, 10, "place", "Testville Square", "me", saved=7)
        got = {r["id"]: r for r in gaps.places(self.items(), {a: 7}, {7: "Testville Square"})}
        self.assertEqual((got[b]["saved"], got[b]["label"], got[b]["level"]), (7, "Testville Square", "likely"))
        gaps.fill(self.c, [], [got[b]], "me")
        self.assertEqual(self.c.execute("SELECT saved_id FROM gps_set WHERE file_id = ?", (b,)).fetchone()[0], 7)
        lone = add(self.c, f"{F}/2013-01-28_15h-48m-50s.jpg")
        self.assertEqual(gaps.dismiss(self.c, [lone], "date", "me"), 1)
        self.assertNotIn(lone, {r["id"] for r in gaps.dates(self.items(), gaps.dismissed(self.c)["date"])})
        with self.assertRaises(people.Refused):
            gaps.dismiss(self.c, [lone], "turn", "me")
        with self.assertRaises(people.Refused):
            gaps.fill(self.c, [], [], "me")


if __name__ == "__main__":
    unittest.main()
