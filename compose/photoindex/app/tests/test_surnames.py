import os
import tempfile
import unittest

from photoindex import db, people, surnames, tree


class KeyTest(unittest.TestCase):
    def test_spellings_of_one_name(self):
        for a, b in [("El Amrani", "el-amrani"), ("Bennaceur", "Ben Naceur"), ("El Ammrani", "El Amrani"),
                     ("Tazi", "El Tazi"), ("Ouazzani", "Wazzani"), ("Tahiri", "Tahirie"), ("Chraibi", "Shraibi")]:
            self.assertTrue(surnames.alike(a, b), (a, b))

    def test_names_apart_stay_apart(self):
        for a, b in [("Hamrani", "El Amrani"), ("Bennani", "Benali"), ("Alaoui", "Bakkali"), ("Omar", "Amina")]:
            self.assertFalse(surnames.alike(a, b), (a, b))

    def test_typos_of_a_long_name(self):
        self.assertTrue(surnames.alike("El Mansuori", "El Mansouri"))
        self.assertTrue(surnames.alike("El Manousri", "El Mansouri"))


class OverviewTest(unittest.TestCase):
    def setUp(self):
        self.c = db.connect(os.path.join(tempfile.mkdtemp(), "index.db"))
        people.ensure(self.c)
        tree.ensure(self.c)
        rows = [("h1", "I0001", "Karim", "EL AMRANI"), ("h2", "I0002", "Lina", "El Amrani"), ("h3", "I0003", "Sara", "Bennaceur")]
        self.c.executemany("INSERT INTO tree_people (handle, gramps_id, given, surname) VALUES (?,?,?,?)", rows)
        now = db.now()
        self.c.executemany("INSERT INTO people (name, gramps_id, created, changed, by_whom) VALUES (?, '', ?, ?, 'test')",
                           [(n, now, now) for n in ("nora el amrani", "adam el ammrani *", "salwa ben naceur *",
                                                    "hamid hamrani", "yassin hamrani", "aya bnt rkia", "rami wld hanane")])
        self.c.commit()

    def tearDown(self):
        self.c.close()

    def test_names_alike_and_cases(self):
        seen = surnames.overview(self.c)
        names = {n["name"]: n for n in seen["names"]}
        self.assertEqual((names["El Amrani"]["tree"], names["El Amrani"]["photos"]), (2, 1))
        self.assertIn("Hamrani", names)
        self.assertNotIn("Rkia", names)  # a mother's name after bnt, not a family name
        groups = [set(g["names"]) for g in seen["alike"]]
        self.assertIn({"El Amrani", "El Ammrani"}, groups)
        self.assertIn({"Bennaceur", "Ben Naceur"}, groups)
        self.assertFalse(any("Hamrani" in g for g in groups))
        self.assertEqual([x["gramps_id"] for x in seen["cases"]], ["I0001"])

    def test_said_different_stays_apart(self):
        surnames.different(self.c, ["El Amrani", "El Ammrani"])
        self.assertNotIn({"El Amrani", "El Ammrani"}, [set(g["names"]) for g in surnames.overview(self.c)["alike"]])

    def test_one_spelling_rewrites_names_with_one_undo(self):
        planned = surnames.plan_spelling(self.c, ["Bennaceur", "Ben Naceur"], "bennaceur")
        self.assertEqual(planned["steps"], ["salwa ben naceur * → Salwa Bennaceur *"])
        self.assertEqual(planned["tree"], [])
        done = people.rename_many(self.c, planned["photos"], "test", "Wrote Ben Naceur as Bennaceur (1 names)")
        self.assertEqual(self.c.execute("SELECT name FROM people WHERE name LIKE 'Salwa%'").fetchone()[0], "Salwa Bennaceur *")
        people.undo(self.c, done["change"], "test")
        self.assertEqual(self.c.execute("SELECT name FROM people WHERE name LIKE 'salwa%'").fetchone()[0], "salwa ben naceur *")

    def test_tree_names_in_the_plan(self):
        planned = surnames.plan_spelling(self.c, ["El Amrani", "El Ammrani"], "El Ammrani")
        self.assertIn(("I0002", "Lina", "El Ammrani"), planned["tree"])
        self.assertIn("nora el amrani → Nora El Ammrani", planned["steps"])


if __name__ == "__main__":
    unittest.main()
