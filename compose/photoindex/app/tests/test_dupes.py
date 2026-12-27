import os
import shutil
import tempfile
import unittest

from photoindex import dashboard, db, dupes
from tests.test_dashboard import add


class DupesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        # The original: big, with place and camera. A WhatsApp copy: small, no tags. A third copy, same bytes.
        self.orig = add(self.c, "02 Travel/IMG_1.heic", size=3_000_000, taken="2019:06:12 14:00:00", lat=34.0, lon=-6.8,
                        make="Apple", model="iPhone 12 Pro", vision=True)
        self.small = add(self.c, "09 Me/IMG-WA0001.jpg", size=200_000, vision=True)
        self.same = add(self.c, "09 Me/IMG-WA0001 (1).jpg", size=200_000, vision=True)
        self.lone = add(self.c, "01 Family/x.jpg", vision=True)
        for fid, w, h in ((self.orig, 4032, 3024), (self.small, 1600, 1200), (self.same, 1600, 1200)):
            self.c.execute("UPDATE pictures SET width = ?, height = ? WHERE file_id = ?", (w, h, fid))
        self.c.executemany("INSERT INTO similar (a, b, kind, score) VALUES (?, ?, ?, 0.9)",
                           [(self.orig, self.small, "copy"), (self.small, self.same, "exact")])
        self.items = {i.id: i for i in dashboard.Snapshot(self.c).items}

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def test_the_lists_are_made_again_only_when_their_input_changed(self):
        from photoindex import similar
        first = similar.rebuild(self.c)
        self.assertNotIn("unchanged", first)
        self.assertEqual(similar.rebuild(self.c), {"unchanged": 1})
        add(self.c, "01 Family/new.jpg", vision=True)
        self.assertNotIn("unchanged", similar.rebuild(self.c))
        self.assertNotIn("unchanged", similar.rebuild(self.c, force=True))

    def test_a_group_shows_every_copy_with_the_best_first_choice(self):
        page = dupes.page(self.c, self.items, "copies")
        self.assertEqual(page["total"], 1)
        group = page["groups"][0]
        self.assertEqual(sorted(f["id"] for f in group["files"]), sorted([self.orig, self.small, self.same]))
        self.assertEqual(group["best"], self.orig)
        best = next(f for f in group["files"] if f["id"] == self.orig)
        self.assertIn("Most pixels", best["reasons"])
        small = next(f for f in group["files"] if f["id"] == self.small)
        self.assertIn("Smaller: 16 % of the pixels", small["worse"])
        self.assertIn("No date, no place, no camera", small["worse"])
        self.assertEqual(group["spare"], 400_000)

    def test_a_choice_is_saved_listed_and_undone_and_nothing_is_deleted(self):
        key = dupes.page(self.c, self.items, "copies")["groups"][0]["key"]
        with self.assertRaises(dupes.Refused):
            dupes.decide(self.c, "copies", key, [], "me")
        with self.assertRaises(dupes.Refused):
            dupes.decide(self.c, "copies", key, [self.lone], "me")
        dupes.decide(self.c, "copies", key, [self.small], "me")
        self.assertEqual(dupes.page(self.c, self.items, "copies")["total"], 0)
        decided = dupes.page(self.c, self.items, "copies", "decided")
        self.assertEqual(decided["groups"][0]["choice"]["keep"], [self.small])
        self.assertEqual(decided["chosen"]["files_to_go"], 2)
        plan = dupes.plan(self.c)[0]
        self.assertEqual(plan["keep"], ["09 Me/IMG-WA0001.jpg"])
        self.assertEqual(set(plan["delete"]), {"02 Travel/IMG_1.heic", "09 Me/IMG-WA0001 (1).jpg"})
        # The kept small copy gets the original's date, place and camera before the others go.
        self.assertEqual({c["field"] for c in plan["copy_tags"]}, {"date", "place", "camera"})
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM files WHERE present = 1").fetchone()[0], 4)
        self.assertTrue(dupes.undo(self.c, key))
        self.assertEqual(dupes.page(self.c, self.items, "copies")["total"], 1)

    def test_tabs_count_groups(self):
        tabs = {t["tab"]: t for t in dupes.tabs(self.c)}
        self.assertEqual((tabs["copies"]["groups"], tabs["copies"]["files"]), (1, 3))
        self.assertEqual(tabs["videos"]["groups"], 0)


if __name__ == "__main__":
    unittest.main()
