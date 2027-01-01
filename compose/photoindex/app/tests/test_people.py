import os
import shutil
import tempfile
import unittest

import numpy as np

from photoindex import db, people, vision
from tests.test_dashboard import add


def face_like(base, rng, noise=0.15):
    v = base + rng.normal(0, noise, base.shape)
    return v / np.linalg.norm(v)


class PeopleTest(unittest.TestCase):
    """Three made-up people, A (12 faces), B (8) and C (5), one face each per photo, and one stray face."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        rng = np.random.default_rng(3)
        bases = {name: rng.normal(0, 1, 512) for name in "ABC"}
        self.faces = {"A": [], "B": [], "C": []}
        n = 0
        for name, count in (("A", 12), ("B", 8), ("C", 5)):
            for _ in range(count):
                n += 1
                fid = add(self.c, f"01 Family/{n}.jpg", vision=True)
                self.faces[name].append(self._face(fid, face_like(bases[name], rng)))
        stray = add(self.c, "01 Family/stray.jpg", vision=True)
        self.stray = self._face(stray, rng.normal(0, 1, 512) / 22.6)
        small = add(self.c, "01 Family/small.jpg", vision=True)
        self._face(small, face_like(bases["A"], rng), size=20)  # too small to group
        self.result = people.cluster(self.c)

    def _face(self, file_id, vector, size=120):
        return self.c.execute(
            "INSERT INTO faces (file_id, t, x1, y1, x2, y2, score, size_px, vector) VALUES (?, -1, .1, .1, .3, .3, .9, ?, ?)",
            (file_id, size, vision.f16(vector))).lastrowid

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def group_of(self, face):
        return self.c.execute("SELECT grp FROM face_groups WHERE face_id = ?", (face,)).fetchone()[0]

    def test_each_person_is_one_group_and_small_faces_wait(self):
        self.assertEqual(self.result["faces"], 26)
        for name, ids in self.faces.items():
            self.assertEqual(len({self.group_of(f) for f in ids}), 1, name)
        self.assertEqual(len({self.group_of(ids[0]) for ids in self.faces.values()}), 3)
        view = people.overview(self.c)
        self.assertEqual([g["suggested"] for g in view["groups"]], [12, 8, 5])
        self.assertEqual(view["alone"], 1)
        self.assertEqual((view["found"], view["in_videos"], view["too_small"]), (27, 0, 1))
        self.assertEqual(view["people"], [])

    def test_naming_a_group_makes_a_person_that_survives_grouping_again(self):
        key = f"g{self.group_of(self.faces['A'][0])}"
        pkey = people.name(self.c, key, "  Person   A ", "I0001", "tester")
        view = people.overview(self.c)
        self.assertEqual([(p["name"], p["gramps_id"], p["named"]) for p in view["people"]], [("Person A", "I0001", 12)])
        self.assertEqual(len(view["groups"]), 2)
        people.cluster(self.c)
        again = people.overview(self.c)
        self.assertEqual(again["people"][0]["key"], pkey)
        self.assertEqual(again["people"][0]["named"], 12)
        self.assertEqual(len(again["groups"]), 2)

    def test_a_new_face_of_a_named_person_is_suggested(self):
        pkey = people.name(self.c, f"g{self.group_of(self.faces['B'][0])}", "Person B", "", "tester")
        rng = np.random.default_rng(9)
        base = np.mean([np.frombuffer(r[0], np.float16).astype(np.float32) for r in self.c.execute(
            f"SELECT vector FROM faces WHERE id IN ({','.join(map(str, self.faces['B']))})")], axis=0)
        new = self._face(add(self.c, "01 Family/new.jpg", vision=True), face_like(base, rng, 0.01))
        people.cluster(self.c)
        page = people.faces_of(self.c, pkey)
        self.assertEqual(page["named"], 8)
        self.assertIn(new, [f["id"] for f in page["faces"] if not f["named"]])
        people.confirm(self.c, pkey, "tester")
        self.assertEqual(people.faces_of(self.c, pkey)["named"], 9)

    def test_removed_faces_stay_out(self):
        pkey = people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "Person A", "", "tester")
        gone, not_face = self.faces["A"][:2]
        people.remove(self.c, pkey, [gone], "tester")
        people.remove(self.c, pkey, [not_face], "tester", not_a_face=True)
        people.cluster(self.c)
        page = people.faces_of(self.c, pkey)
        ids = [f["id"] for f in page["faces"]]
        self.assertNotIn(gone, ids)
        self.assertNotIn(not_face, ids)
        self.assertEqual(page["total"], 10)
        self.assertEqual(self.result["faces"] - 1, people.cluster(self.c)["faces"])  # not a face: not grouped

    def test_merge_keeps_names_and_every_face(self):
        a = people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "", "I0007", "tester")
        c = f"g{self.group_of(self.faces['C'][0])}"
        with self.assertRaises(people.Refused):
            people.merge(self.c, [a], a, "tester")
        merged = people.merge(self.c, [a, c], c, "tester")
        view = people.overview(self.c)
        self.assertEqual(len(view["people"]), 1)
        self.assertEqual(view["people"][0]["key"], merged)
        self.assertEqual(view["people"][0]["named"], 17)
        self.assertEqual(view["people"][0]["gramps_id"], "I0007")

    def test_faces_carry_their_photo_path(self):
        key = f"g{self.group_of(self.faces['C'][0])}"
        page = people.faces_of(self.c, key)
        self.assertTrue(all(f["path"].startswith("01 Family/") for f in page["faces"]))
        card = next(g for g in people.overview(self.c)["groups"] if g["key"] == key)
        self.assertEqual(len(card["paths"]), 4)

    def test_the_nightly_grouping_skips_when_no_face_changed(self):
        self.assertEqual(people.cluster(self.c, force=False), {"unchanged": 1})
        self._face(add(self.c, "01 Family/late.jpg", vision=True), np.ones(512) / 22.6)
        self.assertEqual(people.cluster(self.c, force=False)["faces"], 27)
        self.assertEqual(people.cluster(self.c)["faces"], 27)  # the page's button always groups

    def test_face_pictures_are_cut_ahead_once_per_photo(self):
        from unittest import mock

        from PIL import Image

        from photoindex import faces
        cache = os.path.join(self.tmp, "faces")
        opened = []

        def photo(path):
            opened.append(path)
            return Image.new("RGB", (400, 300), (120, 90, 60))

        with mock.patch.object(faces.media, "photo", photo):
            first = faces.prepare_crops(self.c, os.path.join(self.tmp, "lib"), cache)
            again = faces.prepare_crops(self.c, os.path.join(self.tmp, "lib"), cache)
        self.assertEqual((first["made"], first["failed"]), (26, 0))  # every grouped face; the 20 px one isn't
        self.assertEqual(len(opened), 26)  # one face per made-up photo, each read once
        self.assertEqual((again["made"], again["had"]), (0, 26))
        self.assertTrue(os.path.isfile(os.path.join(cache, f"{self.faces['A'][0]}.jpg")))

    def test_one_name_is_one_person(self):
        a = people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "Person A", "", "tester")
        with self.assertRaises(people.Refused) as said:
            people.name(self.c, f"g{self.group_of(self.faces['B'][0])}", "person  a", "", "tester")
        self.assertIn("join this group", str(said.exception))
        self.assertEqual(people.name(self.c, a, "Person A", "I0003", "tester"), a)  # the same person again is fine

    def test_many_known_only_by_who_they_are(self):
        # Two friends of Karim, names not known: two people, the second numbered; the first keeps its name.
        name = lambda key, n: people.name(self.c, key, n, "", "tester")  # noqa: E731
        a = name(f"g{self.group_of(self.faces['A'][0])}", "Karim's friend (name not known)")
        b = name(f"g{self.group_of(self.faces['B'][0])}", "Karim's friend (name not known)")
        names = lambda: dict(self.c.execute("SELECT id, name FROM people").fetchall())  # noqa: E731
        self.assertEqual((names()[int(a[1:])], names()[int(b[1:])]), ("Karim's friend (name not known)", "Karim's friend 2 (name not known)"))
        self.assertEqual(name(a, "Karim's friend (name not known)"), a)  # named again as it is: unchanged
        self.assertEqual(names()[int(a[1:])], "Karim's friend (name not known)")
        name(b, "Lina Test")
        with self.assertRaises(people.Refused):  # a real name is still one person
            name(a, "lina test")

    def test_a_gone_group_is_refused(self):
        with self.assertRaises(people.Refused):
            people.name(self.c, "g999", "x", "", "tester")
        with self.assertRaises(people.Refused):
            people.name(self.c, "p999", "x", "", "tester")


if __name__ == "__main__":
    unittest.main()


class NotSureTest(PeopleTest):
    def test_a_group_put_aside_stays_aside_when_grouped_again_and_comes_back(self):
        key = f"g{self.group_of(self.faces['C'][0])}"
        people.set_aside(self.c, key, "me")
        view = people.overview(self.c)
        self.assertEqual([g["suggested"] for g in view["groups"]], [12, 8])
        self.assertEqual([g["suggested"] for g in view["aside"]], [5])
        people.cluster(self.c)
        key = f"g{self.group_of(self.faces['C'][0])}"
        self.assertTrue(people.faces_of(self.c, key)["aside"])
        people.set_aside(self.c, key, "me", back=True)
        self.assertEqual(people.overview(self.c)["aside"], [])
        with self.assertRaises(people.Refused):
            people.set_aside(self.c, "p1", "me")

    def test_a_photo_lists_its_faces_with_who(self):
        key = people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "Anna Test", "", "me")
        file_id = self.c.execute("SELECT file_id FROM faces WHERE id = ?", (self.faces["A"][0],)).fetchone()[0]
        found = people.in_photo(self.c, file_id)
        self.assertEqual(found["faces"][0]["key"], key)
        self.assertEqual(found["faces"][0]["name"], "Anna Test")
        self.assertEqual(found["faces"][0]["box"], [0.1, 0.1, 0.3, 0.3])
        self.assertIsNone(people.in_photo(self.c, 99999))


class HistoryTest(PeopleTest):
    def state(self):
        return (self.c.execute("SELECT id, name, gramps_id FROM people ORDER BY id").fetchall(),
                self.c.execute("SELECT id, person_id FROM faces ORDER BY id").fetchall(),
                self.c.execute("SELECT face_id, person_id FROM face_marks ORDER BY 1, 2").fetchall())

    def named(self):
        a = people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "Anna Test", "", "me")
        b = people.name(self.c, f"g{self.group_of(self.faces['B'][0])}", "Bea Test", "", "me")
        people.remove(self.c, b, [self.faces["B"][0]], "me")  # a mark on B, that the join moves
        return a, b

    def test_joining_two_named_people_asks_first_and_undoes(self):
        a, b = self.named()
        before = self.state()
        with self.assertRaises(people.Sure) as asked:
            people.merge(self.c, [a, b], a, "me")
        self.assertIn("Anna Test (12 faces) and Bea Test (7 faces)", str(asked.exception))
        joined = people.merge(self.c, [a, b], a, "me", sure=True)
        self.assertEqual(people.faces_of(self.c, joined)["named"], 19)
        self.assertEqual(people.history(self.c)[0]["what"], "Joined Bea Test (7 faces) into Anna Test (12 faces)")
        undone = people.undo(self.c, joined.change, "me")
        self.assertEqual(self.state(), before)
        with self.assertRaises(people.Refused):
            people.undo(self.c, joined.change, "me")
        people.undo(self.c, undone["change"], "me")  # and the undo undone: joined again
        self.assertEqual(people.faces_of(self.c, joined)["named"], 19)
        self.assertIsNone(next(h for h in people.history(self.c) if h["id"] == joined.change)["undone_at"])

    def test_a_group_added_to_someone_named_is_not_asked(self):
        a, _ = self.named()
        c = f"g{self.group_of(self.faces['C'][0])}"
        joined = people.merge(self.c, [c, a], a, "me")
        self.assertIsNotNone(joined.change)

    def test_undo_waits_for_a_later_change_to_the_same_people(self):
        a, b = self.named()
        renamed = people.name(self.c, a, "Anna Tester", "", "me")
        apart = people.set_aside(self.c, f"g{self.group_of(self.faces['C'][0])}", "me")
        first = people.history(self.c)[-1]["id"]  # naming Anna
        with self.assertRaises(people.Refused) as refused:
            people.undo(self.c, first, "me")
        self.assertIn("Renamed Anna Test to Anna Tester", str(refused.exception))
        people.undo(self.c, renamed.change, "me")
        people.undo(self.c, first, "me")  # the aside, other faces, is no matter
        self.assertEqual(people.faces_of(self.c, a)["total"], 0)
        self.assertTrue(people.faces_of(self.c, f"g{self.group_of(self.faces['C'][0])}")["aside"])
        self.assertIsNotNone(apart.change)

    def test_nothing_changed_is_not_kept(self):
        a, _ = self.named()
        n = len(people.history(self.c))
        people.name(self.c, a, "Anna Test", "", "me")
        self.assertEqual(len(people.history(self.c)), n)


class NameRulesTest(PeopleTest):
    def test_a_name_is_written_the_usual_way_and_old_ones_are_tidied_in_one_undo(self):
        a = people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "anna  TEST", "", "me")
        self.assertEqual(people.faces_of(self.c, a)["name"], "Anna Test")
        self.c.execute("INSERT INTO people (name, created, changed) VALUES ('bea test*', '', ''), ('3amti zed', '', '')")
        self.assertEqual([(r["name"], r["proper"]) for r in people.tidy_names(self.c)],
                         [("3amti zed", "3amti Zed"), ("bea test*", "Bea Test*")])
        done = people.tidy(self.c, "me")
        self.assertEqual((done["changed"], people.tidy_names(self.c)), (2, []))
        people.undo(self.c, done["change"], "me")
        self.assertEqual(len(people.tidy_names(self.c)), 2)

    def test_a_change_made_meanwhile_is_not_written_over(self):
        a = people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "Anna Test", "", "me")
        seen = people.faces_of(self.c, a)["changed"]
        self.c.execute("UPDATE people SET changed = '2099-01-01T10:00:00+00:00', by_whom = 'other tab' WHERE id = ?",
                       (int(a[1:]),))
        with self.assertRaises(people.Refused) as refused:
            people.name(self.c, a, "Anna Tester", "", "me", expect=seen)
        self.assertIn("by other tab", str(refused.exception))
        people.name(self.c, a, "Anna Tester", "", "me", expect="2099-01-01T10:00:00+00:00")
