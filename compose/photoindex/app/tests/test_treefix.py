import os
import tempfile
import unittest

from photoindex import db, people, tree, treefix
from test_tree import Fake


class TreeFixTest(unittest.TestCase):
    """Merging two people of the made-up tree (test_tree), deleting one: the plans, and what is sent."""

    def setUp(self):
        self.c = db.connect(os.path.join(tempfile.mkdtemp(), "index.db"))
        people.ensure(self.c)
        tree.ensure(self.c)
        self.fake = Fake()
        tree.sync(self.c, self.fake)
        now = db.now()
        self.c.executemany("INSERT INTO people (name, gramps_id, created, changed, by_whom) VALUES (?, ?, ?, ?, 'test')",
                           [("Youssef Testa", "I0005", now, now), ("Youssef T", "I0006", now, now)])
        self.c.commit()

    def tearDown(self):
        self.c.close()

    def test_merge_plan(self):
        planned = treefix.plan_merge(self.c, "I0005", "I0006")
        self.assertTrue(planned["steps"][0].startswith("Youssef Testa (I0005) and Youssef Testa (I0006) become one person"))
        self.assertIn("born 1994 and 2001", " ".join(planned["warnings"]).lower())
        self.assertIn("joins", planned["steps"][-1])  # both have photos here: joined
        self.assertEqual(planned["work"]["photos_keep"][0], "p")

    def test_merge_refuses_a_man_and_a_woman_and_close_family(self):
        with self.assertRaises(tree.Refused):
            treefix.plan_merge(self.c, "I0003", "I0004")  # Karim and Salma
        with self.assertRaises(tree.Refused):
            treefix.plan_merge(self.c, "I0003", "I0005")  # Karim and his son
        with self.assertRaises(tree.Refused):
            treefix.plan_merge(self.c, "I0005", "I0005")

    def test_merge_sends_gramps_merge_then_joins_photos(self):
        treefix.merge(self.fake, self.c, "I0005", "I0006", "keep", "test")
        self.assertIn(("POST", "/api/people/h5/merge/h6", {"family_merger": True}), self.fake.sent)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM people").fetchone()[0], 1)

    def test_delete_plan(self):
        planned = treefix.plan_delete(self.c, "I0008")  # Rami, the only child of Nadia
        self.assertIn("Rami Testc (I0008) is deleted from the family tree.", planned["steps"])
        self.assertIn("The family F0003 then links no one: it is removed.", planned["steps"])
        planned = treefix.plan_delete(self.c, "I0005")
        self.assertTrue(any("stay, named, no longer linked" in s for s in planned["steps"]))
        self.assertEqual(planned["work"]["empty"], ["f2"])  # Karim and Youssef: Karim alone then


if __name__ == "__main__":
    unittest.main()
