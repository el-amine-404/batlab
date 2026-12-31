"""The one search box (search.py): folders, people and places shown while typing; files by the folder they are
shown in (also one to be moved there at step 7) and their name, underscores and accents aside."""
import os
import shutil
import tempfile
import unittest

from photoindex import browse, dashboard, db, fixes, search
from test_guard import big_library


class Words(unittest.TestCase):
    def test_one_form_for_what_is_typed_and_what_is_named(self):
        self.assertEqual(search.norm("Cap_Testel-Phare.jpg"), "cap testel phare jpg")
        self.assertEqual(search.norm("Tétouan"), "tetouan")
        self.assertEqual(search.score(["cap"], "2024 02 18 family cap testel"), 2)
        self.assertEqual(search.score(["cap", "te"], "cap testel"), 3)
        self.assertEqual(search.score(["cap"], "escape"), 1)
        self.assertEqual(search.score(["cap"], "testville"), 0)


class Suggest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.path = os.path.join(cls.tmp, "index.db")
        c = big_library(cls.path, files=600)
        c.execute("UPDATE files SET path = REPLACE(path, '01_FAMILY/0001/', '06_TRIPS/TESTLAND/TESTVILLE/2014-08-04_FAMILY/') WHERE path LIKE '01_FAMILY/0001/%'")
        c.commit()
        # Moved in the index only (step 7 moves the files): searched where they are shown.
        fixes.ensure(c)
        moving = [r[0] for r in c.execute("SELECT id FROM files WHERE path LIKE '01_FAMILY/0002/%' AND kind = 'photo'")]
        fixes.move(c, moving, "06_TRIPS/TESTLAND/TESTVILLE/2024-02-18_FAMILY_CAP_TESTEL", "test")
        cls.moving = moving
        c.close()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.c = db.connect(self.path)
        self.snap = dashboard.Snapshot(self.c)

    def tearDown(self):
        self.c.close()

    def test_a_folder_moved_in_the_index_is_found_by_its_new_name(self):
        x = browse.extras(self.c, self.snap)
        found = browse.find(self.snap, x, {}, "06_TRIPS/TESTLAND/TESTVILLE/2024-02-18_FAMILY_CAP_TESTEL", True, "cap", limit=0)
        self.assertEqual(found["total"], len(self.moving))
        found = browse.find(self.snap, x, {}, "", True, "cap testel", limit=0)  # a space for the _
        self.assertEqual(found["total"], len(self.moving))

    def test_suggests_folders_people_and_places_with_their_counts(self):
        people = [{"key": "p1", "name": "Karim Testa", "rank": 0}, {"key": "p2", "name": "Capucine Testb", "rank": 1}]
        places = [{"id": 4, "name": "Cap Testel lighthouse", "city": "Testville", "photos": 12},
                  {"id": 5, "name": "Old port", "city": "Testville", "photos": 3}]
        out = search.suggest(search.Index(self.snap), "CAP", "06_TRIPS/TESTLAND/TESTVILLE/2014-08-04_FAMILY", people, places)
        self.assertEqual([f["name"] for f in out["folders"]], ["2024-02-18_FAMILY_CAP_TESTEL"])
        self.assertEqual(out["folders"][0]["files"], len(self.moving))
        self.assertEqual(out["here"], 0)  # none in the folder open
        self.assertEqual(out["everywhere"], len(self.moving))
        self.assertEqual([p["key"] for p in out["people"]], ["p2"])
        self.assertEqual([p["id"] for p in out["places"]], [4])
        self.assertEqual(search.suggest(search.Index(self.snap), "  ", "")["folders"], [])

    def test_the_spot_photos_were_put_on_is_found_by_their_folder(self):
        c = db.connect(self.path)
        c.executemany("UPDATE meta SET gps_lat = 45.5, gps_lon = -7.25 WHERE file_id = ?", [(i,) for i in self.moving])
        c.commit()
        snap = dashboard.Snapshot(c)
        c.close()
        found = search.used_spots(search.Spots(snap), "cap testel")
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["lat"], found[0]["lon"]), (45.5, -7.25))
        self.assertEqual(found[0]["photos"], len(self.moving))
        self.assertTrue(found[0]["folder"].endswith("_CAP_TESTEL"))
        self.assertEqual(search.used_spots(search.Spots(snap), "nowhere at all"), [])

    def test_a_town_s_folder_comes_before_its_trips(self):
        out = search.suggest(search.Index(self.snap), "testv", "")
        self.assertEqual(out["folders"][0]["path"], "06_TRIPS/TESTLAND/TESTVILLE")


if __name__ == "__main__":
    unittest.main()
