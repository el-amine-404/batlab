import os
import tempfile
import unittest

from photoindex import db, notyet, people, tree


class NotYetTest(unittest.TestCase):
    """Named here, not in the tree yet: made-up names."""

    def setUp(self):
        self.c = db.connect(os.path.join(tempfile.mkdtemp(), "index.db"))
        people.ensure(self.c)
        tree.ensure(self.c)
        rows = [("h1", "I0001", "Karim", ""), ("h2", "I0002", "Lina", "El Amrani"), ("h3", "I0003", "Si Omar", ""),
                ("h4", "I0004", "Sara", "Tazi"), ("h5", "I0005", "Nora", ""), ("h6", "I0006", "Adam", ""), ("h7", "I0007", "Mounir", ""),
                ("h8", "I0008", "Osama", "")]
        self.c.executemany("INSERT INTO tree_people (handle, gramps_id, given, surname) VALUES (?,?,?,?)", rows)
        now = db.now()
        named = [("Karim El Amrani", ""), ("Lina El Amrani *", ""), ("Siomar El Amrani", ""), ("Sara Bennani", ""),
                 ("Nora Hassan", ""), ("Aya Bnt Rkia", ""), ("Hamid Tazi", ""), ("Adam El Amrani", "I0006"),
                 ("Mounia Tazi", ""), ("Oussama Tazi", "")]
        self.c.executemany("INSERT INTO people (name, gramps_id, created, changed, by_whom) VALUES (?, ?, ?, ?, 'test')",
                           [(n, g, now, now) for n, g in named])
        self.c.commit()

    def tearDown(self):
        self.c.close()

    def found(self):
        return {x["name"]: x for x in notyet.overview(self.c)["people"]}

    def test_who_and_who_they_may_be(self):
        seen = self.found()
        self.assertNotIn("Adam El Amrani", seen)  # linked already
        self.assertEqual([(m["gramps_id"], m["family_name"], m["family_sure"]) for m in seen["Karim El Amrani"]["matches"]],
                         [("I0001", "El Amrani", True)])
        self.assertEqual(seen["Lina El Amrani *"]["matches"][0]["rank"], notyet.SAME)  # the * set aside
        self.assertEqual(seen["Siomar El Amrani"]["matches"][0]["gramps_id"], "I0003")  # Si Omar in two words
        self.assertEqual(seen["Sara Bennani"]["matches"][0]["rank"], notyet.SAME_FIRST)
        nora = seen["Nora Hassan"]["matches"][0]
        self.assertEqual((nora["family_name"], nora["family_sure"]), ("Hassan", False))  # maybe her father's name
        self.assertEqual(seen["Aya Bnt Rkia"]["matches"], [])
        self.assertEqual(seen["Hamid Tazi"]["matches"], [])
        self.assertEqual(seen["Mounia Tazi"]["matches"], [])  # a woman's name, Mounir a man's
        self.assertEqual([(m["gramps_id"], m["rank"]) for m in seen["Oussama Tazi"]["matches"]], [("I0008", notyet.FIRST_ALIKE)])
        # The likely ones first.
        self.assertEqual(notyet.overview(self.c)["people"][0]["name"], "Lina El Amrani *")

    def test_plan_link_says_what_changes(self):
        key = self.found()["Karim El Amrani"]["key"]
        plain = notyet.plan_link(self.c, key, "I0001", family=False)
        self.assertIsNone(plain["rename"])
        self.assertEqual(plain["steps"][-1], "Here they are then named as in the tree: Karim.")
        both = notyet.plan_link(self.c, key, "I0001", family=True)
        self.assertEqual(both["rename"], ("I0001", "Karim", "El Amrani"))
        self.assertEqual(len(both["steps"]), 2)  # the name here is then the tree's: nothing more to say

    def test_plan_link_refuses_someone_linked(self):
        key = self.found()["Karim El Amrani"]["key"]
        with self.assertRaises(tree.Refused):
            notyet.plan_link(self.c, key, "I0006")
        with self.assertRaises(tree.Refused):
            notyet.plan_link(self.c, key, "I0099")


if __name__ == "__main__":
    unittest.main()
