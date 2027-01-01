import os
import shutil
import tempfile
import unittest

from photoindex import changes, dashboard, db, fixes, people, shown, taken, trash, writeplan
from test_dashboard import add

NOW = "2027-01-01T10:00:00+00:00"


class WritePlanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        for module in (people, fixes, taken, shown, trash, changes):
            module.ensure(self.c)

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def person(self, name):
        return self.c.execute("INSERT INTO people (name, created, changed) VALUES (?, ?, ?)", (name, NOW, NOW)).lastrowid

    def test_what_step_7_does_folder_by_folder_and_what_to_look_at_first(self):
        f = "01_FAMILY/2019-05-04_TESTVILLE"
        dated = add(self.c, f"{f}/a.jpg", taken="2019:05:03 10:00:00")
        turned = add(self.c, f"{f}/b.heic")
        placed = add(self.c, f"{f}/c.jpg", lat=45.5, lon=-7.25)
        named = add(self.c, f"{f}/d.jpg")
        old = add(self.c, "02_OLD/e.avi", kind="video")
        moved = add(self.c, "02_OLD/f.jpg")
        add(self.c, "03_TRIPS/f.jpg")  # already where f.jpg goes: that move stops
        gone = add(self.c, "02_OLD/g.jpg")
        self.c.execute("INSERT INTO date_set (file_id, taken, zone, at) VALUES (?, '2019-05-04T15:10:00', '', ?)", (dated, NOW))
        self.c.execute("INSERT INTO date_set (file_id, taken, zone, at) VALUES (?, '2001-01-01T12:00:00', '', ?)", (old, NOW))
        self.c.execute("INSERT INTO turn_set (file_id, quarters, at) VALUES (?, 1, ?)", (turned, NOW))
        self.c.execute("INSERT INTO gps_set (file_id, lat, lon, error_m, how, at) VALUES (?, 45.51, -7.25, 25, 'map', ?)", (placed, NOW))
        sure, unsure = self.person("Karim"), self.person("Sa*ra")
        self.c.execute("INSERT INTO photo_people (file_id, person_id, at) VALUES (?, ?, ?)", (named, sure, NOW))
        self.c.execute("INSERT INTO photo_people (file_id, person_id, at) VALUES (?, ?, ?)", (named, unsure, NOW))
        self.c.execute("INSERT INTO move_set (file_id, folder, at) VALUES (?, '03_TRIPS', ?)", (moved, NOW))
        self.c.execute("INSERT INTO trash_set (file_id, at, emptied_at) VALUES (?, ?, ?)", (gone, NOW, NOW))
        items = dashboard.Snapshot(self.c).items
        got = writeplan.plan(self.c, items)
        self.assertEqual(got["totals"], {"files": 7, "date": 2, "turn": 1, "place": 1, "shown": 0, "people": 1, "move": 1, "delete": 1})
        clashes = {c["key"]: c for c in got["clashes"]}
        self.assertEqual(clashes["onto"]["files"], [moved])
        self.assertEqual(clashes["onto"]["level"], "stop")
        self.assertEqual(clashes["far"]["files"], [placed])  # 1.1 km from its own GPS
        self.assertEqual(clashes["date"]["files"], [dated])  # another day than the file's own; the AVI has none to replace
        self.assertEqual(clashes["names"]["names"], ["Sa*ra"])
        self.assertEqual(clashes["cant"]["files"], [old])
        self.assertIn("immich", clashes)
        self.assertEqual(got["folders"][0], {"folder": f, "files": 4, "date": 1, "turn": 1, "place": 1, "shown": 0, "people": 1, "move": 0, "delete": 0})
        files = {x["name"]: x for x in writeplan.folder_files(self.c, items, f)}
        self.assertEqual(files["d.jpg"]["parts"]["people"], {"names": ["Karim"], "held": ["Sa*ra"]})
        self.assertEqual(files["c.jpg"]["parts"]["place"]["moved_m"], 1113)
        self.assertEqual(files["b.heic"]["parts"]["turn"], {"quarters": 1})
        self.assertEqual(writeplan.folder_files(self.c, items, "02_OLD")[-1]["parts"], {"delete": {}})

    def test_only_names_not_sure_is_nothing_to_write(self):
        only = add(self.c, "a/x.jpg")
        self.c.execute("INSERT INTO photo_people (file_id, person_id, at) VALUES (?, ?, ?)", (only, self.person("3amti"), NOW))
        got = writeplan.plan(self.c, dashboard.Snapshot(self.c).items)
        self.assertEqual(got["totals"]["files"], 0)
        self.assertEqual([c["key"] for c in got["clashes"]], ["names"])


if __name__ == "__main__":
    unittest.main()
