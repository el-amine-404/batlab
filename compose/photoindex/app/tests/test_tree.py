import os
import shutil
import tempfile
import unittest

from photoindex import db, faces, people, tree

# A made-up family. Ahmed and Fatima have Karim and Salma*; Karim alone has Youssef (1994); another Youssef
# (2001) is in nobody's family; Nadia has a family of her own with no partner and child Rami.
PEOPLE = [
    ("h1", "I0001", "Ahmed", "TESTA", 1, "1950", ["f1"], []),
    ("h2", "I0002", "Fatima", "TESTB", 0, "1955-10-04", ["f1"], []),
    ("h3", "I0003", "Karim", "TESTA", 1, "1980", ["f2"], ["f1"]),
    ("h4", "I0004", "Salma*", "TESTA", 0, "", [], ["f1"]),
    ("h5", "I0005", "Youssef", "TESTA", 1, "1994", [], ["f2"]),
    ("h6", "I0006", "Youssef", "TESTA", 1, "2001", [], []),
    ("h7", "I0007", "Nadia", "TESTC", 0, "", ["f3"], []),
    ("h8", "I0008", "Rami", "TESTC", 1, "", [], ["f3"]),
]
FAMILIES = [("f1", "F0001", "h1", "h2", ["h3", "h4"]), ("f2", "F0002", "h3", "", ["h5"]),
            ("f3", "F0003", "", "h7", ["h8"])]


class Fake:
    """Gramps Web's answers for the made-up family, and what was sent to it."""

    def __init__(self):
        self.sent = []

    def call(self, method, path, body=None):
        self.sent.append((method, path, body))
        if path.startswith("/api/people/?"):
            return [{"handle": h, "gramps_id": i, "gender": g, "family_list": fams, "parent_family_list": parents,
                     "note_list": ["n1"] if h == "h4" else [],
                     "profile": {"name_given": given, "name_surname": surname, "birth": {"date": born} if born else {},
                                 "death": {}}}
                    for h, i, given, surname, g, born, fams, parents in PEOPLE]
        if path.startswith("/api/families/?"):
            return [{"handle": h, "gramps_id": i, "father_handle": fa, "mother_handle": mo,
                     "child_ref_list": [{"ref": c} for c in kids]} for h, i, fa, mo, kids in FAMILIES]
        if path.startswith("/api/notes/"):
            return [{"handle": "n1", "text": {"string": "Spelling not sure."}}]
        if path == "/api/objects/":
            return [{"_class": o["_class"], "new": {**o, "gramps_id": "I0099"}} for o in body]
        if method == "GET" and path.startswith("/api/families/"):
            h = path.rsplit("/", 1)[1]
            family = next(f for f in FAMILIES if f[0] == h)
            return {"handle": h, "father_handle": family[2], "mother_handle": family[3],
                    "child_ref_list": [{"ref": c} for c in family[4]]}
        return {}


class TreeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        self.fake = Fake()
        tree.sync(self.c, self.fake)
        self.tree = tree.Tree(self.c)

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def plan(self, **spec):
        return tree.plan(self.tree, {"given": "Lina", "surname": "TESTA", "sex": "F", **spec})

    def test_the_copy_knows_relations_and_tells_namesakes_apart(self):
        karim = self.tree.detail(self.tree.get("I0003"))
        self.assertEqual(karim["name"], "Karim Testa")
        self.assertEqual([p["id"] for p in karim["parents"]], ["I0001", "I0002"])
        self.assertEqual([p["id"] for p in karim["siblings"]], ["I0004"])
        self.assertEqual([p["id"] for p in karim["children"]], ["I0005"])
        self.assertEqual(self.tree.hint(self.tree.get("I0005")), "born 1994 · son of Karim")
        self.assertEqual(self.tree.hint(self.tree.get("I0006")), "born 2001")
        salma = self.tree.detail(self.tree.get("I0004"))
        self.assertEqual((salma["state"], salma["notes"]), ("unsure", ["Spelling not sure."]))
        self.assertEqual(tree.name_state("3amti Fatima"), "temporary")
        self.assertEqual(tree.name_state("Fatima Testb"), "")

    def test_a_linked_person_takes_the_tree_name_and_namesakes_need_their_own_ids(self):
        now = db.now()
        for name in ("youssef", "yous"):
            self.c.execute("INSERT INTO people (name, gramps_id, created, changed) VALUES (?, '', ?, ?)", (name, now, now))
        first = people.name(self.c, "p1", "", "I0005", "me", "Youssef Testa")
        self.assertEqual(self.c.execute("SELECT name FROM people WHERE id = 1").fetchone()[0], "Youssef Testa")
        # The second Youssef, not linked yet, may not take the name...
        with self.assertRaises(people.Refused):
            people.name(self.c, "p2", "Youssef Testa", "", "me")
        # ...nor the same person of the tree; linked to the other Youssef, he may.
        with self.assertRaises(people.Refused):
            people.name(self.c, "p2", "", "I0005", "me", "Youssef Testa")
        self.assertEqual(people.name(self.c, "p2", "", "I0006", "me", "Youssef Testa"), "p2")
        self.assertEqual(first, "p1")
        # A name changed in the tree comes with the next copy.
        self.c.execute("UPDATE people SET name = 'old' WHERE id = 1")
        tree.sync(self.c, self.fake)
        self.assertEqual(self.c.execute("SELECT name FROM people WHERE id = 1").fetchone()[0], "Youssef Testa")

    def test_a_child_of_a_couple_asks_the_other_parent_then_says_what_follows(self):
        asked = self.plan(relation="child", of="I0001", birth="1985")
        self.assertEqual([o["value"] for o in asked["question"]["options"]], ["f1", "new"])
        planned = self.plan(relation="child", of="I0001", birth="1985", family="f1")
        self.assertIsNone(planned["question"])
        self.assertEqual(planned["work"]["family"], "f1")
        self.assertIn("Lina Testa is the daughter of Ahmed and Fatima", " ".join(planned["steps"]))
        self.assertIn("sister of Karim and Salma*", " ".join(planned["steps"]))

    def test_a_child_of_a_single_parent_asks_nothing_and_joins_their_family(self):
        planned = self.plan(relation="child", of="I0003")
        self.assertEqual(planned["work"]["family"], "f2")

    def test_a_child_of_someone_without_family_gets_one(self):
        planned = self.plan(relation="child", of="I0006")
        self.assertEqual(planned["work"]["new_family"], {"father": "h6", "children": ["NEW"]})

    def test_a_parent_fills_the_empty_place_or_is_refused(self):
        planned = self.plan(relation="parent", of="I0005")
        self.assertEqual((planned["work"]["family"], planned["work"]["slot"]), ("f2", "mother"))
        with self.assertRaises(tree.Refused):
            self.plan(relation="parent", of="I0003")  # Karim has a mother already
        with self.assertRaises(tree.Refused):
            self.plan(relation="parent", of="I0005", sex="U")  # father or mother?
        self.assertEqual(self.plan(relation="parent", of="I0006")["work"]["new_family"], {"mother": "NEW", "children": ["h6"]})

    def test_a_spouse_of_a_single_parent_is_asked_about_the_children(self):
        planned = tree.plan(self.tree, {"given": "Omar", "sex": "M", "relation": "spouse", "of": "I0007"})
        self.assertEqual([o["value"] for o in planned["question"]["options"]], ["f3", "new"])
        self.assertIn("Rami", planned["question"]["options"][0]["label"])
        yes = tree.plan(self.tree, {"given": "Omar", "sex": "M", "relation": "spouse", "of": "I0007", "family": "f3"})
        self.assertEqual((yes["work"]["family"], yes["work"]["slot"]), ("f3", "father"))
        no = tree.plan(self.tree, {"given": "Omar", "sex": "M", "relation": "spouse", "of": "I0007", "family": "new"})
        self.assertEqual(no["work"]["new_family"], {"mother": "h7", "father": "NEW", "children": []})

    def test_a_sibling_joins_the_parents_family(self):
        planned = self.plan(relation="sibling", of="I0004")
        self.assertEqual(planned["work"]["family"], "f1")
        self.assertEqual(self.plan(relation="sibling", of="I0006")["work"]["new_family"], {"children": ["h6", "NEW"]})

    def test_bad_forms_are_refused(self):
        for spec in ({"given": ""}, {"birth": "94"}, {"birth": "2999"}, {"birth": "1994-13"}, {"relation": "uncle", "of": "I0001"},
                     {"relation": "child"}, {"relation": "child", "of": "I0404"}, {"sex": "X"}):
            with self.assertRaises(tree.Refused, msg=spec):
                self.plan(**spec)

    def test_adding_sends_the_person_their_birth_and_the_family_change(self):
        gramps_id = tree.add(self.fake, self.tree, {"given": "Lina", "surname": "TESTA", "sex": "F", "birth": "2016-06",
                                                    "relation": "child", "of": "I0003"})
        self.assertEqual(gramps_id, "I0099")
        objects = next(b for m, p, b in self.fake.sent if p == "/api/objects/")
        event, person = objects
        self.assertEqual(event["date"]["dateval"], [0, 6, 2016, False])
        self.assertEqual(person["event_ref_list"][0]["ref"], event["handle"])
        put = next(b for m, p, b in self.fake.sent if m == "PUT")
        self.assertEqual([c["ref"] for c in put["child_ref_list"]], ["h5", person["handle"]])

    def test_a_new_family_goes_with_the_person_in_one_change(self):
        tree.add(self.fake, self.tree, {"given": "Lina", "sex": "F", "relation": "sibling", "of": "I0006"})
        objects = next(b for m, p, b in self.fake.sent if p == "/api/objects/")
        self.assertEqual([o["_class"] for o in objects], ["Person", "Family"])
        self.assertEqual([c["ref"] for c in objects[1]["child_ref_list"]], ["h6", objects[0]["handle"]])
        self.assertFalse(any(m == "PUT" for m, p, b in self.fake.sent))


class UprightTest(unittest.TestCase):
    def test_turn_from_eyes_to_mouth(self):
        up = [[0.4, 0.4], [0.6, 0.4], [0.5, 0.5], [0.42, 0.6], [0.58, 0.6]]
        self.assertAlmostEqual(faces.roll(up, 100, 100), 0)
        down = [[1 - x, 1 - y] for x, y in up]
        self.assertAlmostEqual(abs(faces.roll(down, 100, 100)), 180)
        lying = [[1 - y, x] for x, y in up]  # head to the right, the face turned a quarter
        self.assertAlmostEqual(abs(faces.roll(lying, 100, 100)), 90)
        # Seen from the side: the eyes nearly one point, the mouth below: upright, whatever the eyes say.
        side = [[0.893, 0.364], [0.887, 0.365], [0.885, 0.457], [0.940, 0.490], [0.934, 0.489]]
        self.assertLess(abs(faces.roll(side, 640, 480)), 35)
        self.assertEqual(faces.roll(None, 1, 1), 0)
