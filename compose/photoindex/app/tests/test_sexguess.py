"""Woman or man (sexguess.py, people.set_about): the faces' vote, who is guessed, what counts, undo and joins.
Made-up data only; the faces are not looked at (a made-up judge says what each face is)."""
import io
import os
import shutil
import tempfile
import unittest
from unittest import mock

from PIL import Image

from photoindex import db, people, sexguess
from tests.test_dashboard import add


def jpeg():
    b = io.BytesIO()
    Image.new("RGB", (8, 8), "gray").save(b, "JPEG")
    return b.getvalue()


class Judge:
    """Says woman for the faces of the people in `women`, by the order the faces come."""

    def __init__(self, answers):
        self.answers = answers  # [bool] for the next faces

    def woman(self, images):
        out, self.answers = self.answers[:len(images)], self.answers[len(images):]
        return out


class Verdict(unittest.TestCase):
    def test_votes(self):
        self.assertEqual(sexguess.verdict([True] * 9 + [False]), ("F", 0.9))
        self.assertEqual(sexguess.verdict([False] * 4), ("M", 0.0))
        self.assertEqual(sexguess.verdict([True, True]), ("", 1.0))          # under 3 faces: not sure
        self.assertEqual(sexguess.verdict([True] * 3 + [False] * 2)[0], "")  # 60 %: not sure (a child, often)
        self.assertEqual(sexguess.verdict([]), ("", 0.0))


class People(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        now = db.now()
        self.ids = {}
        for name, gramps in (("Lina Test", ""), ("Karim's friend (name not known)", ""), ("Test Person", "I0001")):
            pid = self.c.execute("INSERT INTO people (name, gramps_id, created, changed) VALUES (?, ?, ?, ?)", (name, gramps, now, now)).lastrowid
            self.ids[name] = pid
            for n in range(4):
                f = add(self.c, f"01 Family/{pid}/{n}.jpg")
                self.c.execute("INSERT INTO faces (file_id, t, x1, y1, x2, y2, score, size_px, person_id) VALUES (?, -1, .1, .1, .5, .5, .9, 120, ?)", (f, pid))
        self.c.commit()
        patcher = mock.patch("photoindex.faces.crop", return_value=jpeg())
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def test_only_those_not_in_the_tree_nor_said_and_once(self):
        lina, friend, tree = self.ids["Lina Test"], self.ids["Karim's friend (name not known)"], self.ids["Test Person"]
        self.assertEqual(sorted(p for p, _ in sexguess.wanted(self.c)), sorted([lina, friend]))
        out = sexguess.guess(self.c, "", "", Judge([True] * 4 + [False, True, False, True]))
        self.assertEqual((out["guessed"], out["said"]), (2, 1))
        self.assertEqual(sexguess.of_person(self.c, lina), {"sex": "F", "from": "guess", "guess": {"sex": "F", "share": 1.0, "faces": 4}})
        self.assertEqual(sexguess.of_person(self.c, friend)["from"], "")  # split: not sure
        self.assertEqual(sexguess.wanted(self.c), [])  # the same faces: not again
        self.assertEqual(sexguess.of_person(self.c, tree, "M")["from"], "tree")

    def test_said_by_hand_counts_and_undoes(self):
        lina = self.ids["Lina Test"]
        sexguess.guess(self.c, "", "", Judge([True] * 8))
        done = people.set_about(self.c, f"p{lina}", "t", sex="M")
        self.assertEqual(sexguess.of_person(self.c, lina)["sex"], "M")
        self.assertEqual(sexguess.of_person(self.c, lina)["from"], "hand")
        people.undo(self.c, done.change, "t")
        self.assertEqual(sexguess.of_person(self.c, lina)["from"], "guess")
        with self.assertRaises(people.Refused):
            people.set_about(self.c, f"p{self.ids['Test Person']}", "t", sex="F")  # the tree's
        with self.assertRaises(people.Refused):
            people.set_about(self.c, f"p{lina}", "t", sex="X")


if __name__ == "__main__":
    unittest.main()
