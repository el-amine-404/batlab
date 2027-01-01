import os
import shutil
import tempfile
import unittest

from photoindex import browse, dashboard, db, events, people
from test_dashboard import add


class EventsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        self.c.execute("INSERT INTO people (id, name, created, changed) VALUES (1, 'Karim Testel', 'x', 'x'), (2, 'Sara Testel', 'x', 'x'), "
                       "(3, 'Test Person', 'x', 'x')")

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def file(self, path, taken, lat=None, lon=None, who=(), kind="photo"):
        fid = add(self.c, path, taken=taken, lat=lat, lon=lon, kind=kind)
        for pid in who:
            self.c.execute("INSERT INTO faces (file_id, t, x1, y1, x2, y2, score, size_px, person_id) VALUES (?, -1, .1, .1, .3, .3, .9, 90, ?)", (fid, pid))
        return fid

    def cards(self, saved=(), town=lambda lat, lon: "Testville, Testland"):
        snap = dashboard.Snapshot(self.c)
        x = browse.extras(self.c, snap)
        names = dict(self.c.execute("SELECT id, name FROM people").fetchall())
        found = events.build(snap.items)
        return found, [events.summary(e, x.people, {}, list(saved), town, names) for e in found], x

    def test_a_folder_comes_apart_where_6_hours_pass_and_never_joins_another(self):
        trip = "06_TRIPS/2019-05-04_CAP_TESTEL"
        a = [self.file(f"{trip}/a{k}.jpg", f"2019:05:04 {10 + k}:00:00", 45.50 + k * 0.01, -7.25, who=(1,)) for k in range(3)]
        self.file(f"{trip}/v.mp4", "2019:05:04 13:30:00", kind="video")
        [self.file(f"{trip}/b{k}.jpg", f"2019:05:05 {9 + k:02d}:00:00") for k in range(3)]  # the next morning: another event
        self.file(f"{trip}/c.jpg", "2019:05:06 09:00:00")  # alone: not an event
        # The same hours in another folder: its own event, named by who is in it (the folder is a phone's dump).
        [self.file(f"09_PHONE/0003/d{k}.jpg", f"2019:05:04 {11 + k}:10:00", who=(2, 3) if k else (2,)) for k in range(3)]
        found, cards, x = self.cards()
        self.assertEqual([(c["name"], c["name_from"], c["photos"], c["videos"], c["days"]) for c in cards],
                         [("Cap Testel", "folder", 3, 0, 1), ("Sara and Test", "people", 3, 0, 1), ("Cap Testel", "folder", 3, 1, 1)])
        first = cards[2]
        self.assertEqual((first["id"], first["start"], first["end"]), (f"e{a[0]}", "2019-05-04T10:00", "2019-05-04T13:30"))
        self.assertEqual(first["cover"], a[1])  # the middle of the photos with the most people
        self.assertEqual((first["stops"], first["km"]), (3, 2.2))
        self.assertEqual([p["key"] for p in first["people"]], ["p1"])
        detail = events.detail(found[2], x.people, {}, [], lambda lat, lon: "Testville, Testland", {1: "Karim Testel"})
        self.assertEqual(len(detail["files"]), 4)
        self.assertEqual([(s["count"], s["place"]) for s in detail["stop_list"]], [(1, "Testville")] * 3)

    def test_names_when_the_folder_says_nothing(self):
        for k in range(3):
            self.file(f"01_FAMILY/2020-01-01/a{k}.jpg", f"2020:01:01 1{k}:00:00", 45.5 + k * 0.0001, -7.25)
            self.file(f"01_FAMILY/0007/b{k}.jpg", f"2020:02:01 1{k}:00:00", 46.5, -7.25)
            self.file(f"01_FAMILY/0008/c{k}.jpg", f"2020:03:01 1{k}:00:00")
        saved = [{"name": "Testel Steps", "lat": 45.5001, "lon": -7.25, "radius_m": 60}]
        _, cards, _ = self.cards(saved)
        self.assertEqual({c["folder"].rsplit("/", 1)[-1]: (c["name"], c["name_from"]) for c in cards},
                         {"2020-01-01": ("Testel Steps", "place"), "0007": ("Testville", "town"), "0008": ("Family", "theme")})
        self.assertEqual(events.pretty("CAP_DE_TESTEL"), "Cap de Testel")
        self.assertEqual(events._with(["Karim Testel", "Karim Other", "Sara Testel", "Test Person"]), "Karim Testel, Karim Other and 2 more")


if __name__ == "__main__":
    unittest.main()
