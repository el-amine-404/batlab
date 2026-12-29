import os
import threading
import unittest

import numpy as np
from PIL import Image

from photoindex import addfaces, changes, people, vision
from tests.test_dashboard import add
from tests import test_people
from tests.test_people import face_like


class FakeFaces:
    """The finder, told what it sees: boxes in pixels of the picture it is given, with a score each."""

    def __init__(self, sees, vector):
        self.sees, self.vector, self.asked = sees, vector, []

    def _detect(self, bgr, threshold=0.5):
        self.asked.append((bgr.shape[1], bgr.shape[0], threshold))
        out = []
        for box, score in self.sees(bgr.shape[1], bgr.shape[0]):
            if score >= threshold:
                b = np.array(box, np.float32)
                points = np.array([[b[0], b[1]], [b[2], b[1]], [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2],
                                   [b[0], b[3]], [b[2], b[3]]], np.float32)
                out.append((b, points, score))
        return out

    def _describe(self, bgr, points):
        return self.vector.astype(np.float32)


class FakeFinder:
    def __init__(self, faces):
        self.faces, self.lock = faces, threading.Lock()

    def get(self):
        return self.faces


class AddFacesTest(unittest.TestCase):
    """The made-up people of test_people (its tests not run again here), and a wedding photo."""
    _face = test_people.PeopleTest._face
    tearDown = test_people.PeopleTest.tearDown
    group_of = test_people.PeopleTest.group_of

    def setUp(self):
        test_people.PeopleTest.setUp(self)
        self.library = os.path.join(self.tmp, "lib")
        os.makedirs(os.path.join(self.library, "02 Wedding"))
        Image.new("RGB", (800, 600), (90, 90, 90)).save(os.path.join(self.library, "02 Wedding", "w.jpg"))
        self.photo = add(self.c, "02 Wedding/w.jpg", vision=True)
        rng = np.random.default_rng(9)
        self.a_like = face_like(np.mean([np.frombuffer(r[0], np.float16).astype(np.float32) for r in self.c.execute(
            "SELECT vector FROM faces WHERE id IN (%s)" % ",".join(map(str, self.faces["A"])))], axis=0), rng, 0.02)
        # A face already found on the wedding photo, on the left.
        self.found = self.c.execute(
            "INSERT INTO faces (file_id, t, x1, y1, x2, y2, score, size_px, vector) VALUES (?, -1, .1, .1, .25, .3, .9, 120, ?)",
            (self.photo, vision.f16(face_like(np.ones(512), rng)))).lastrowid
        people.ensure(self.c)
        addfaces.ensure(self.c)
        changes.ensure(self.c)

    def finder(self, seen):
        return FakeFinder(FakeFaces(seen, self.a_like))

    def name_a(self):
        return people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "Anna Test", "", "t")

    def test_a_drawn_box_finds_the_face_in_it_nearest_its_middle(self):
        # In the crop (box + a third around it): a weak face in the middle, a sure one at its edge, out of the box.
        def seen(w, h):
            return [((w * .3, h * .3, w * .7, h * .7), 0.3), ((0, 0, w * .2, h * .2), 0.9)]
        finder = self.finder(seen)
        out = addfaces.look(self.c, self.library, finder, self.photo, [0.5, 0.4, 0.7, 0.7])
        face = out["face"]
        self.assertIsNotNone(face)
        self.assertAlmostEqual(face["score"], 0.3)
        self.assertIsNone(out["same"])
        middle = ((face["box"][0] + face["box"][2]) / 2, (face["box"][1] + face["box"][3]) / 2)
        self.assertAlmostEqual(middle[0], 0.6, places=2)
        self.assertAlmostEqual(middle[1], 0.55, places=2)
        self.assertEqual(finder.faces.asked[0][2], addfaces.LOOSE)
        self.assertTrue(addfaces.shown(out)["face"]["picture"].startswith("data:image/jpeg;base64,"))

    def test_nothing_like_a_face_or_the_face_already_there(self):
        empty = addfaces.look(self.c, self.library, self.finder(lambda w, h: []), self.photo, [0.5, 0.4, 0.7, 0.7])
        self.assertEqual(empty, {"face": None, "same": None})
        # Drawn over the face found already: that one, not a second.
        whole = self.finder(lambda w, h: [((w * .25, h * .25, w * .75, h * .75), 0.9)])
        out = addfaces.look(self.c, self.library, whole, self.photo, [0.1, 0.1, 0.25, 0.3])
        self.assertEqual(out["same"]["id"], self.found)
        with self.assertRaises(people.Refused):
            addfaces.look(self.c, self.library, whole, self.photo, [0.5, 0.5, 0.501, 0.9])

    def test_an_added_face_is_shown_grouped_kept_and_undone(self):
        face = {"box": [0.5, 0.4, 0.7, 0.7], "landmarks": [[0.55, 0.5]] * 5, "score": 0.37, "size_px": 150,
                "vector": self.a_like}
        key = people.add_face(self.c, self.photo, face, "hand", "t")
        shown = people.in_photo(self.c, self.photo)["faces"]
        self.assertEqual([(f["id"], f["source"]) for f in shown], [(self.found, ""), (key.face, "hand")])
        # Not sure (0.37) but added by hand: grouped with A's faces all the same.
        people.cluster(self.c)
        self.assertEqual(self.group_of(key.face), self.group_of(self.faces["A"][0]))
        # The photo read again (changed): faces found go and come again, the added one stays.
        row = self.c.execute("SELECT id, data_md5, 0 AS turned_only FROM files WHERE id = ?", (self.photo,)).fetchone()
        vision._store(self.c, row, [])
        self.assertEqual([f["id"] for f in people.in_photo(self.c, self.photo)["faces"]], [key.face])
        # Undone from the history: gone from the photo and from the groups.
        self.assertTrue(people.history(self.c)[0]["what"].startswith("Added a face drawn by hand in w.jpg"))
        people.undo(self.c, key.change, "t")
        self.assertEqual(people.in_photo(self.c, self.photo)["faces"], [])
        people.cluster(self.c)
        self.assertIsNone(self.c.execute("SELECT 1 FROM face_groups WHERE face_id = ?", (key.face,)).fetchone())

    def test_added_as_someone_named_or_someone_new(self):
        anna = self.name_a()
        self.assertEqual(people.look_alike(self.c, self.a_like)[0]["key"], str(anna))
        self.assertEqual(people.look_alike(self.c, -self.a_like), [])
        face = {"box": [0.5, 0.4, 0.7, 0.7], "landmarks": None, "score": None, "size_px": 150, "vector": None}
        key = people.add_face(self.c, self.photo, face, "unseen", "t", person=str(anna))
        self.assertEqual(people.in_photo(self.c, self.photo)["faces"][1]["name"], "Anna Test")
        self.assertIn(key.face, [f["id"] for f in people.faces_of(self.c, str(anna))["faces"]])
        self.assertEqual(people.history(self.c)[0]["what"], "Added someone whose face can't be seen in w.jpg: Anna Test")
        people.undo(self.c, key.change, "t")
        self.assertNotIn(key.face, [f["id"] for f in people.faces_of(self.c, str(anna))["faces"]])
        # Someone new: the one face becomes a person of that name.
        other = people.add_face(self.c, self.photo, dict(face, box=[0.75, 0.4, 0.9, 0.7]), "unseen", "t")
        named = people.name(self.c, f"f{other.face}", "Bilal Test", "", "t")
        self.assertEqual(people.faces_of(self.c, str(named))["name"], "Bilal Test")
        with self.assertRaises(people.Refused):  # named already: not renamed through the face
            people.name(self.c, f"f{other.face}", "Someone Else", "", "t")

    def test_one_face_named_moved_or_someone_new(self):
        anna = self.name_a()
        # The face found on the wedding photo, not in any group: it is Anna.
        key = people.set_face(self.c, self.found, str(anna), "t")
        self.assertEqual(str(key), str(anna))
        self.assertEqual(people.in_photo(self.c, self.photo)["faces"][0]["name"], "Anna Test")
        self.assertEqual(people.history(self.c)[0]["what"], "Named a face in w.jpg: Anna Test")
        with self.assertRaises(people.Refused):
            people.set_face(self.c, self.found, str(anna), "t")
        with self.assertRaises(people.Refused):  # a name taken: pick them in the list
            people.set_face(self.c, self.found, "", "t", "anna test")
        # Not Anna after all, but someone new: moved, and marked not Anna.
        bilal = people.set_face(self.c, self.found, "", "t", "bilal test")
        self.assertEqual(people.faces_of(self.c, str(bilal))["name"], "Bilal Test")
        self.assertEqual(people.history(self.c)[0]["what"], "Moved a face in w.jpg from Anna Test to Bilal Test")
        self.assertIsNotNone(self.c.execute("SELECT 1 FROM face_marks WHERE face_id = ? AND person_id = ?",
                                            (self.found, int(str(anna)[1:]))).fetchone())
        people.undo(self.c, bilal.change, "t")
        self.assertEqual(people.in_photo(self.c, self.photo)["faces"][0]["name"], "Anna Test")
        self.assertIsNone(self.c.execute("SELECT 1 FROM people WHERE name = 'Bilal Test'").fetchone())
        # A group's size is shown with its faces.
        b = self.faces["B"][0]
        shown = people.in_photo(self.c, self.c.execute("SELECT file_id FROM faces WHERE id = ?", (b,)).fetchone()[0])
        mine = next(f for f in shown["faces"] if f["id"] == b)
        self.assertEqual(mine["group"], len(self.faces["B"]))

    def test_someone_not_of_the_family(self):
        anna = self.name_a()
        people.set_face(self.c, self.found, str(anna), "t")
        b = self.faces["B"]
        grp = f"g{self.group_of(b[0])}"
        key = people.not_family(self.c, grp, b + [self.found], "t")
        self.assertEqual(people.history(self.c)[0]["what"], f"Marked {len(b) + 1} faces not family (someone in the background)")
        # Out of the groups to name and of Anna, still on its photo, marked.
        self.assertNotIn(grp, [g["key"] for g in people.overview(self.c)["groups"]])
        self.assertEqual(people.overview(self.c)["strangers"], len(b) + 1)
        self.assertNotIn(self.found, [f["id"] for f in people.faces_of(self.c, str(anna))["faces"]])
        shown = people.in_photo(self.c, self.photo)["faces"][0]
        self.assertEqual((shown["stranger"], shown["name"]), (True, ""))
        # Named after all: no longer a stranger.
        people.set_face(self.c, b[0], str(anna), "t")
        self.assertEqual(people.overview(self.c)["strangers"], len(b))
        people.undo(self.c, people.history(self.c)[0]["id"], "t")
        people.undo(self.c, key.change, "t")
        self.assertEqual(people.overview(self.c)["strangers"], 0)
        self.assertIn(self.found, [f["id"] for f in people.faces_of(self.c, str(anna))["faces"]])

    def test_the_photos_before_and_after(self):
        a = add(self.c, "02 Wedding/a.jpg", vision=True)
        z = add(self.c, "02 Wedding/z.jpg", vision=True)
        add(self.c, "02 Wedding/inner/b.jpg", vision=True)  # another folder, inside
        add(self.c, "02 Weddings/x.jpg", vision=True)  # another folder, alike
        self.assertEqual(people.near(self.c, self.photo), {"folder": "02 Wedding", "at": 2, "total": 3, "prev": a, "next": z})
        self.assertEqual(people.near(self.c, a)["prev"], None)
        self.assertEqual(people.near(self.c, z)["next"], None)

    def test_the_maybe_list(self):
        # The finder at the maybe threshold: one sure face (kept by the finder already), one over the face found,
        # one too small, one maybe.
        def seen(w, h):
            return [((w * .4, h * .1, w * .5, h * .3), 0.8), ((w * .1, h * .1, w * .25, h * .3), 0.45),
                    ((w * .9, h * .9, w * .92, h * .92), 0.4), ((w * .6, h * .4, w * .8, h * .7), 0.37)]
        finder = self.finder(seen)
        counts = addfaces.scan(self.c, self.library, finder, "02 Wedding/")
        self.assertEqual(counts, {"photos": 1, "maybes": 1, "failed": 0})
        self.assertEqual(addfaces.scan(self.c, self.library, finder, "02 Wedding/")["maybes"], 0)  # not twice
        self.assertEqual(addfaces.scan(self.c, self.library, finder, "01 Family/x")["photos"], 0)
        waiting = addfaces.maybes(self.c)
        self.assertEqual((waiting["waiting"], len(waiting["maybes"])), (1, 1))
        maybe = waiting["maybes"][0]
        self.assertTrue(addfaces.picture(self.c, maybe["id"]).startswith(b"\xff\xd8"))
        said = addfaces.answer(self.c, maybe["id"], "face", "t")
        self.assertEqual([f["source"] for f in people.in_photo(self.c, self.photo)["faces"]], ["", "maybe"])
        self.assertEqual(addfaces.maybes(self.c)["waiting"], 0)
        # Asked again: the face it became is taken away (marked not a face); then no.
        addfaces.answer(self.c, maybe["id"], "", "t")
        self.assertEqual(len(people.in_photo(self.c, self.photo)["faces"]), 1)
        self.assertTrue(people.history(self.c)[0]["what"].startswith("Marked 1 face not a face"))
        addfaces.answer(self.c, maybe["id"], "no", "t")
        self.assertEqual(addfaces.maybes(self.c, "no")["no"], 1)
        self.assertIsNotNone(said["face_id"])
        with self.assertRaises(people.Refused):
            addfaces.answer(self.c, maybe["id"], "perhaps", "t")


if __name__ == "__main__":
    unittest.main()
