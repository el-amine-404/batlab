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

    def test_a_copy_without_a_time_doesnt_join_a_burst(self):
        """Three shots seconds apart, each looking like one copy that has only a day: once one group of 'copies'."""
        shots = [add(self.c, f"03 Events/shot{n}.jpg", taken=f"2019:09:22 04:44:{50 + n:02d}", vision=True) for n in range(3)]
        dated = add(self.c, "03 Events/date-only.jpg", taken="2019:09:22 00:00:00", vision=True)
        twin = add(self.c, "03 Events/shot0 (1).jpg", taken="2019:09:22 04:44:50", vision=True)
        self.c.executemany("INSERT INTO similar (a, b, kind, score) VALUES (?, ?, ?, ?)",
                           [(shots[0], dated, "copy", 0.99), (shots[1], dated, "copy", 0.97), (shots[2], dated, "copy", 0.95),
                            (shots[0], twin, "copy", 0.98)])
        items = {i.id: i for i in dashboard.Snapshot(self.c).items}
        groups = [sorted(f["id"] for f in g["files"]) for tab in ("exact", "copies")
                  for g in dupes.page(self.c, items, tab)["groups"]]
        burst = [g for g in groups if set(g) & set(shots)]
        self.assertEqual(len(burst), 1)
        self.assertEqual(burst[0], sorted([shots[0], dated, twin]))  # the dated copy joins its best match only
        sure = dupes.page(self.c, items, "exact")["groups"]
        self.assertNotIn(shots[0], [f["id"] for g in sure for f in g["files"]])  # a copy has no time: not sure

    def test_same_second_copies_are_sure_and_the_best_says_why(self):
        a = add(self.c, "03 Events/IMG_9.jpg", taken="2020:01:01 10:00:00", size=900_000, vision=True)
        b = add(self.c, "03 Events/IMG_9 (1).jpg", taken="2020:01:01 10:00:00", size=900_000, vision=True)
        c = add(self.c, "03 Events/IMG_9-small.jpg", taken="2020:01:01 10:00:00", size=300_000, vision=True)
        for fid in (a, b, c):
            self.c.execute("UPDATE pictures SET width = 4000, height = 3000 WHERE file_id = ?", (fid,))
        self.c.executemany("INSERT INTO similar (a, b, kind, score) VALUES (?, ?, 'copy', .99)", [(a, b), (a, c)])
        items = {i.id: i for i in dashboard.Snapshot(self.c).items}
        group = next(g for g in dupes.page(self.c, items, "exact")["groups"] if a in [f["id"] for f in g["files"]])
        best = next(f for f in group["files"] if f["best"])
        self.assertEqual(best["id"], a)
        self.assertEqual(best["why"][0], "As many pixels as the others")
        self.assertTrue(best["why"][-2].startswith("Biggest file (878.9 KB)"), best["why"])
        self.assertTrue(best["why"][-1].startswith("Its name has no copy mark"), best["why"])
        copy = next(f for f in group["files"] if f["id"] == b)
        self.assertIn("Name with a copy mark", copy["worse"])

    def test_bursts_still_group_their_shots(self):
        shots = [add(self.c, f"03 Events/b{n}.jpg", taken=f"2019:09:22 04:44:{50 + n:02d}", vision=True) for n in range(3)]
        self.c.executemany("INSERT INTO similar (a, b, kind, score) VALUES (?, ?, 'similar-shot', .9)",
                           [(shots[0], shots[1]), (shots[1], shots[2])])
        items = {i.id: i for i in dashboard.Snapshot(self.c).items}
        groups = dupes.page(self.c, items, "bursts")["groups"]
        self.assertEqual([sorted(f["id"] for f in g["files"]) for g in groups], [shots])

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
