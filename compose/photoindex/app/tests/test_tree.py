import os
import shutil
import tempfile
import unittest

from photoindex import db, faces, people, tree, treecheck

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

    def call(self, method, path, body=None, if_match=None, etag=False):
        self.sent.append((method, path, body))
        answer = self._answer(method, path, body)
        return (answer, "etag1") if etag else answer

    refuse = ()  # paths whose PUT answers 412, as when changed in Gramps meanwhile

    def _answer(self, method, path, body):
        if method == "PUT" and path in self.refuse:
            raise tree.Changed("412")
        if path.startswith("/api/people/?gramps_id="):
            gid = path.split("=")[1].split("&")[0]
            return [{"handle": h} for h, i, *_ in PEOPLE if i == gid]
        if method == "GET" and path.startswith("/api/people/h"):
            h = path.rsplit("/", 1)[1]
            _, i, given, surname, g, born, fams, parents = next(p for p in PEOPLE if p[0] == h)
            return {"handle": h, "gramps_id": i, "gender": g, "family_list": fams, "parent_family_list": parents,
                    "primary_name": {"first_name": given, "nick": "", "surname_list": [{"surname": surname, "primary": True}]},
                    "event_ref_list": [{"ref": f"e{h}"}] if born else [], "birth_ref_index": 0 if born else -1,
                    "death_ref_index": -1}
        if method == "GET" and path.startswith("/api/events/"):
            h = path.rsplit("/", 1)[1][1:]
            born = next(p for p in PEOPLE if p[0] == h)[5]
            y, m, d = (born.split("-") + ["0", "0"])[:3]
            return {"handle": f"e{h}", "type": {"string": "Birth"}, "place": "pl1" if h == "h2" else "",
                    "date": {"dateval": [int(d), int(m), int(y), False], "modifier": 0, "quality": 0}}
        if method == "GET" and path.startswith("/api/places/pl"):
            return {"handle": "pl1", "name": {"value": "Testville"}}
        if path.startswith("/api/places/"):
            return [{"handle": "pl1", "gramps_id": "P0001", "name": {"value": "Testville"}}]
        if path.startswith("/api/people/?"):
            return [{"handle": h, "gramps_id": i, "gender": g, "family_list": fams, "parent_family_list": parents,
                     "note_list": ["n1"] if h == "h4" else [], "primary_name": {"nick": "Didi" if h == "h7" else ""},
                     "profile": {"name_given": given, "name_surname": surname, "birth": {"date": born} if born else {},
                                 "death": {"type": "Death", "date": ""} if h == "h1" else {}}}
                    for h, i, given, surname, g, born, fams, parents in PEOPLE]
        if path.startswith("/api/families/?"):
            return [{"handle": h, "gramps_id": i, "father_handle": fa, "mother_handle": mo,
                     "type": "Married" if i == "F0001" else "Unknown",
                     "child_ref_list": [{"ref": c, **({"frel": "Adopted", "mrel": "Adopted"} if c == "h5" else {})} for c in kids]}
                    for h, i, fa, mo, kids in FAMILIES]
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

    def test_kinship_says_what_the_tree_knows_between_two(self):
        said = {(k["a"], k["b"]): k["text"] for k in self.tree.kinship(["I0001", "I0002", "I0003", "I0004", "I0005", "I0008"])}
        self.assertEqual(said[("I0002", "I0001")] if ("I0002", "I0001") in said else said[("I0001", "I0002")],
                         "Ahmed is Fatima's husband")
        self.assertEqual(said[("I0001", "I0003")], "Ahmed is Karim's father")
        self.assertEqual(said[("I0003", "I0004")], "Karim is Salma*'s brother")
        self.assertEqual(said[("I0003", "I0005")], "Karim is the man who raised Youssef")  # adopted: not "father"
        self.assertNotIn(("I0001", "I0005"), said)  # an adopted grandchild: not said as a grandson
        self.assertNotIn(("I0001", "I0008"), said)
        self.assertEqual(self.tree.kin(self.tree.get("I0004"), self.tree.get("I0002")), "daughter")

    def test_kin_groups_say_siblings_and_parents_in_one_line(self):
        kin = self.tree.kinship(["I0001", "I0002", "I0003", "I0004"])
        groups = self.tree.kin_groups(kin)
        self.assertEqual([g["text"] for g in groups], ["Ahmed and Fatima are the parents of Karim and Salma*"])
        self.assertEqual(sorted(kin[i]["word"] for i in groups[0]["pairs"]), ["father", "father", "mother", "mother"])
        # Three who are all siblings of each other: one line; two alone stay a pair.
        sib = lambda a, b: {"a": a, "b": b, "word": "brother", "text": ""}  # noqa: E731
        three = [sib("I0003", "I0005"), sib("I0003", "I0006"), sib("I0005", "I0006")]
        self.assertEqual(self.tree.kin_groups(three), [{"text": "Karim, Youssef and Youssef are brothers",
                                                        "ids": ["I0003", "I0005", "I0006"], "pairs": [0, 1, 2]}])
        self.assertEqual(self.tree.kin_groups(three[:2]), [])  # not every two of them: no line
        self.assertEqual(self.tree.kin_groups([sib("I0003", "I0005")]), [])

    def test_about_says_whose_child_partner_and_parent(self):
        self.assertEqual(self.tree.about(self.tree.get("I0003")), "born 1980 · son of Ahmed and Fatima · father of Youssef")
        self.assertEqual(self.tree.about(self.tree.get("I0001")), "born 1950 · husband of Fatima · father of Karim, Salma*")
        self.assertEqual(self.tree.about(self.tree.get("I0001"), most=1), "born 1950 · husband of Fatima · father of Karim +1")
        self.assertEqual(self.tree.about(self.tree.get("I0006")), "born 2001")
        self.assertEqual(self.tree.about(self.tree.get("I0005")), "born 1994 · adopted son of Karim")

    def test_someone_known_only_by_who_they_are_keeps_it_said(self):
        name = tree.proper("karim's wife (NAME not known)")
        self.assertEqual(name, "Karim's wife (name not known)")
        self.assertEqual(tree.proper("lina rose's Husband (name not known)"), "Lina Rose's husband (name not known)")
        self.assertEqual(tree.name_state(name), "temporary")
        self.assertEqual(tree.letters_only("Karim's wife (name not known)", "First name"), "Karim's wife (name not known)")
        planned = tree.plan(self.tree, {"given": "Karim's wife (name not known)", "surname": "", "sex": "F",
                                        "links": [{"relation": "spouse", "of": "I0003", "type": "Unknown"}], "answers": {"0": "f2"}})
        self.assertIsNone(planned["question"])
        self.assertIn("Karim's wife (name not known)", " ".join(planned["steps"]))
        for bad in ("(name not known)", "Karim (wife) (name not known)"):
            with self.assertRaises(tree.Refused):
                tree.letters_only(bad, "First name")

    def test_no_name_known_they_are_called_by_their_relation(self):
        def named(sex, link, answers=None):
            planned = tree.plan(self.tree, {"given": "", "surname": "", "sex": sex, "links": [link], "answers": answers or {}})
            return planned["work"]["spec"]["given"], " ".join(planned["steps"])
        given, steps = named("F", {"relation": "spouse", "of": "I0003", "type": "Married"}, {"0": "f2"})
        self.assertEqual(given, "Karim's wife (name not known)")
        self.assertIn("New person Karim's wife (name not known)", steps)
        self.assertEqual(tree.name_state(given), "temporary")  # marked, never written into the photos
        given, _ = named("M", {"relation": "child", "of": ["I0001", "I0002"]})
        self.assertEqual(given, "Ahmed and Fatima's son (name not known)")
        self.assertEqual(tree.proper(given), given)  # as it is when edited later
        given, _ = named("U", {"relation": "sibling", "of": "I0004"})
        self.assertEqual(given, "Salma's brother or sister (name not known)")  # the * of a name not sure left out
        with self.assertRaises(tree.Refused) as said:
            tree.plan(self.tree, {"given": "", "surname": "", "sex": "M", "links": []})
        self.assertIn("how they are related", str(said.exception))

    def test_checks_a_family_name_from_the_father_and_years_that_cannot_be(self):
        self.c.execute("UPDATE tree_people SET surname = '' WHERE gramps_id IN ('I0004', 'I0005', 'I0008')")
        self.c.execute("UPDATE tree_people SET birth = '1945' WHERE gramps_id = 'I0004'")
        found = treecheck.checks(tree.Tree(self.c))
        first = found[0]
        self.assertEqual((first["id"], first["fix"]), ("I0004", {"surname": "TESTA"}))
        adopted = next(c for c in found if c["id"] == "I0005" and c["kind"] == "surname")
        self.assertIsNone(adopted["fix"])  # adopted: the father's name is not theirs by birth
        rami = next(c for c in found if c["id"] == "I0008" and c["kind"] == "surname")
        self.assertIsNone(rami["fix"])  # no father in the tree: said, not fixed
        self.assertTrue(any(c["id"] == "I0004" and c["kind"] == "dates" and "not born yet" in c["text"] for c in found))
        self.assertEqual(treecheck.plan_fix(self.c, ["I0004"])["steps"], ["Give Salma* the family name TESTA (their father's)."])
        with self.assertRaises(tree.Refused):
            treecheck.plan_fix(self.c, ["I0008"])
        self.assertEqual(treecheck.fix(self.fake, self.c, ["I0004"]), 1)
        put = [b for m, path, b in self.fake.sent if m == "PUT" and path == "/api/people/h4"][-1]
        self.assertEqual(put["primary_name"]["surname_list"][0]["surname"], "TESTA")
        self.assertEqual(put["primary_name"]["first_name"], "Salma*")

    def test_someone_of_the_tree_with_no_photo_yet_becomes_a_person_here_linked_and_undone(self):
        key = people.from_tree(self.c, "I0003", "t")
        row = self.c.execute("SELECT name, gramps_id FROM people WHERE id = ?", (int(key[1:]),)).fetchone()
        self.assertEqual(row["gramps_id"], "I0003")
        self.assertEqual(row["name"], people.proper(self.tree.name(self.tree.get("I0003"))))
        self.assertEqual(people.from_tree(self.c, "I0003", "t"), key)  # asked again: the same one
        people.undo(self.c, key.change, "t")
        self.assertIsNone(self.c.execute("SELECT 1 FROM people WHERE gramps_id = 'I0003'").fetchone())
        with self.assertRaises(people.Refused):
            people.from_tree(self.c, "I9999", "t")

    def test_the_copy_knows_relations_and_tells_namesakes_apart(self):
        karim = self.tree.detail(self.tree.get("I0003"))
        self.assertEqual(karim["name"], "Karim Testa")
        self.assertEqual([p["id"] for p in karim["parents"]], ["I0001", "I0002"])
        self.assertEqual([p["id"] for p in karim["siblings"]], ["I0004"])
        self.assertEqual([p["id"] for p in karim["children"]], ["I0005"])
        self.assertEqual(self.tree.hint(self.tree.get("I0005")), "born 1994 · adopted son of Karim")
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

    def joins(self, planned):
        return [(j["family"], j["as"], j["slot"]) for j in planned["work"]["joins"]]

    def news(self, planned):
        return [{k: v for k, v in f.items() if k not in ("kind", "type")} for f in planned["work"]["new_families"]]

    def test_a_child_of_a_couple_asks_the_other_parent_then_says_what_follows(self):
        asked = self.plan(relation="child", of="I0001", birth="1985")
        self.assertEqual([o["value"] for o in asked["question"]["options"]], ["f1", "new"])
        planned = self.plan(relation="child", of="I0001", birth="1985", family="f1")
        self.assertIsNone(planned["question"])
        self.assertEqual(self.joins(planned), [("f1", "child", None)])
        self.assertIn("Lina Testa is the daughter of Ahmed and Fatima", " ".join(planned["steps"]))
        self.assertIn("sister of Karim and Salma*", " ".join(planned["steps"]))

    def test_a_child_of_both_parents_asks_nothing(self):
        planned = self.plan(links=[{"relation": "child", "of": ["I0002", "I0001"], "kind": "Adopted"}])
        self.assertIsNone(planned["question"])
        self.assertEqual(planned["work"]["joins"][0]["kind"], "Adopted")
        self.assertEqual(self.joins(planned), [("f1", "child", None)])
        apart = self.plan(links=[{"relation": "child", "of": ["I0003", "I0007"]}])  # no family together yet
        self.assertEqual(self.news(apart), [{"father": "h3", "mother": "h7", "children": ["NEW"]}])
        self.assertIn("a new one is made", " ".join(apart["steps"]))

    def test_a_child_of_a_single_parent_asks_nothing_and_joins_their_family(self):
        self.assertEqual(self.joins(self.plan(relation="child", of="I0003")), [("f2", "child", None)])

    def test_a_child_of_someone_without_family_gets_one(self):
        self.assertEqual(self.news(self.plan(relation="child", of="I0006")), [{"father": "h6", "children": ["NEW"]}])

    def test_a_parent_fills_the_empty_place_or_is_refused(self):
        self.assertEqual(self.joins(self.plan(relation="parent", of="I0005")), [("f2", "parent", "mother")])
        with self.assertRaises(tree.Refused):
            self.plan(relation="parent", of="I0003")  # Karim has a mother already
        with self.assertRaises(tree.Refused):
            self.plan(relation="parent", of="I0005", sex="U")  # father or mother?
        self.assertEqual(self.news(self.plan(relation="parent", of="I0006")), [{"mother": "NEW", "children": ["h6"]}])

    def test_a_spouse_of_a_single_parent_is_asked_about_the_children(self):
        planned = tree.plan(self.tree, {"given": "Omar", "sex": "M", "relation": "spouse", "of": "I0007"})
        self.assertEqual([o["value"] for o in planned["question"]["options"]], ["f3", "new"])
        self.assertIn("Rami", planned["question"]["options"][0]["label"])
        yes = tree.plan(self.tree, {"given": "Omar", "sex": "M", "relation": "spouse", "of": "I0007", "family": "f3"})
        self.assertEqual(self.joins(yes), [("f3", "parent", "father")])
        no = tree.plan(self.tree, {"given": "Omar", "sex": "M", "relation": "spouse", "of": "I0007", "family": "new"})
        self.assertEqual(self.news(no), [{"mother": "h7", "father": "NEW", "children": []}])
        self.assertEqual(no["work"]["new_families"][0]["type"], "Married")

    def test_a_sibling_joins_the_parents_family(self):
        self.assertEqual(self.joins(self.plan(relation="sibling", of="I0004")), [("f1", "child", None)])
        self.assertEqual(self.news(self.plan(relation="sibling", of="I0006")), [{"children": ["h6", "NEW"]}])

    def test_several_links_at_once_and_what_they_already_say(self):
        # Mother of Youssef (fills Karim's family) and wife of Karim: the same family, said once.
        planned = self.plan(links=[{"relation": "spouse", "of": "I0003"}, {"relation": "parent", "of": "I0005"}])
        self.assertEqual(self.joins(planned), [("f2", "parent", "mother")])
        self.assertIn("already the wife of Karim Testa", " ".join(planned["steps"]))
        # Daughter of Ahmed and Fatima, and sister of Karim: the same family too.
        planned = self.plan(links=[{"relation": "sibling", "of": "I0003"}, {"relation": "child", "of": ["I0001", "I0002"]}])
        self.assertEqual(self.joins(planned), [("f1", "child", None)])
        # Daughter of Karim and sister of Youssef (2001, in no family): two places.
        planned = self.plan(links=[{"relation": "child", "of": ["I0003"]}, {"relation": "sibling", "of": "I0006"}])
        self.assertEqual(len(planned["work"]["joins"]) + len(planned["work"]["new_families"]), 2)

    def test_warnings_say_what_looks_wrong_but_do_not_stop(self):
        young = self.plan(relation="child", of="I0003", birth="1987")  # Karim was born 1980
        self.assertIn("Karim Testa would have been 7", " ".join(young["warnings"]))
        odd = self.plan(links=[{"relation": "child", "of": ["I0003"]}, {"relation": "spouse", "of": "I0005"}])
        self.assertIn("Lina Testa would be the wife of Youssef Testa and also their sister", " ".join(odd["warnings"]))
        twice = tree.plan(self.tree, {"given": "youssef", "surname": "testa", "sex": "M"})
        self.assertEqual(len(twice["warnings"]), 2)  # two Youssef Testa already

    def test_names_are_letters_written_the_usual_way(self):
        spec = tree.check({"given": "lina", "surname": "EL AMRANI-test", "nickname": "3amti", "sex": "F"})
        self.assertEqual((spec["given"], spec["surname"], spec["nickname"]), ("Lina", "El Amrani-Test", "3amti"))
        self.assertEqual(tree.proper("mcDonald salma* 3amti fatima-zahra"), "mcDonald Salma* 3amti Fatima-Zahra")
        self.assertEqual(tree.check({"given": "Aïcha", "surname": "عائشة"})["surname"], "عائشة")
        for given in ("Lina2", "Lina!", "-Lina", "Li--na"):
            with self.assertRaises(tree.Refused, msg=given):
                tree.check({"given": given})

    def test_dates_with_about_before_after_and_real_days(self):
        spec = tree.check({"given": "Lina", "birth": {"year": "1950", "mod": "about"}, "alive": False,
                           "death": {"year": 2020, "month": 2, "day": 29}})
        self.assertEqual(tree.say_date(spec["birth"]), "about 1950")
        self.assertEqual(tree.say_date(spec["death"]), "29 February 2020")
        for birth in ({"year": 2021, "month": 2, "day": 29}, {"year": 1990, "day": 3}, {"month": 3}, {"year": 1990, "mod": "soon"}):
            with self.assertRaises(tree.Refused, msg=birth):
                tree.check({"given": "Lina", "birth": birth})
        with self.assertRaises(tree.Refused):
            tree.check({"given": "Lina", "birth": "1990", "alive": False, "death": "1980"})

    def test_bad_forms_are_refused(self):
        for spec in ({"given": ""}, {"birth": "94"}, {"birth": "2999"}, {"birth": "1994-13"}, {"relation": "uncle", "of": "I0001"},
                     {"relation": "child"}, {"relation": "child", "of": "I0404"}, {"sex": "X"},
                     {"links": [{"relation": "child", "of": ["I0001", "I0001"]}]},
                     {"links": [{"relation": "spouse", "of": "I0001", "type": "Engaged"}]}):
            with self.assertRaises(tree.Refused, msg=spec):
                self.plan(**spec)

    def test_adding_sends_the_person_their_birth_and_the_family_change(self):
        gramps_id = tree.add(self.fake, self.tree, {"given": "Lina", "surname": "TESTA", "sex": "F", "birth": "2016-06",
                                                    "birth_place": "testville", "relation": "child", "of": "I0003"},
                             tree.places(self.c))
        self.assertEqual(gramps_id, "I0099")
        objects = next(b for m, p, b in self.fake.sent if p == "/api/objects/")
        event, person = objects
        self.assertEqual(event["date"]["dateval"], [0, 6, 2016, False])
        self.assertEqual(event["place"], "pl1")  # Testville, already in the tree
        self.assertEqual(person["event_ref_list"][0]["ref"], event["handle"])
        self.assertEqual(person["primary_name"]["surname_list"][0]["surname"], "Testa")
        put = next(b for m, p, b in self.fake.sent if m == "PUT")
        self.assertEqual([c["ref"] for c in put["child_ref_list"]], ["h5", person["handle"]])

    def test_also_called_died_and_raised_are_told(self):
        nadia, ahmed, youssef = (self.tree.detail(self.tree.get(i)) for i in ("I0007", "I0001", "I0005"))
        self.assertEqual((nadia["nick"], nadia["hint"].split(" · ")[0]), ("Didi", "called Didi"))
        self.assertEqual((ahmed["died"], ahmed["death"], nadia["died"]), (True, "", False))
        self.assertEqual((youssef["parents"], [(r["kind"], [p["id"] for p in r["people"]]) for r in youssef["raised"]]),
                         ([], [("Adopted", ["I0003"])]))
        karim = self.tree.detail(self.tree.get("I0003"))
        self.assertEqual(([x["id"] for x in karim["children"]], karim["raised_kids"]), (["I0005"], []))  # adopted: theirs
        self.assertEqual(youssef["siblings"], [])  # an adopted child's family: no brothers or sisters by birth

    def test_kinds_and_types_go_as_the_words_gramps_keeps(self):
        # Gramps Web 26 takes a type as its word ("Foster"); {"_class": "ChildRefType", "string": "Foster"} was
        # stored as the default (Birth) without a word said.
        tree.add(self.fake, self.tree, {"given": "Lina", "sex": "F", "alive": False,
                                        "links": [{"relation": "child", "of": ["I0007"], "kind": "Foster"}]})
        objects = next(b for m, p, b in self.fake.sent if p == "/api/objects/")
        death = next(o for o in objects if o["_class"] == "Event")
        self.assertEqual(death["type"], "Death")
        put = next(b for m, p, b in self.fake.sent if m == "PUT" and p.startswith("/api/families/"))
        added = put["child_ref_list"][-1]
        self.assertEqual((added["frel"], added["mrel"]), ("Foster", "Foster"))

    def test_everything_else_goes_in_the_same_change(self):
        tree.add(self.fake, self.tree, {"given": "Lina", "sex": "F", "nickname": "Lili", "alive": False,
                                        "death": {"year": 2020, "mod": "before"}, "death_place": "Elsewhere",
                                        "occupation": "Teacher", "note": "Told by her cousin.",
                                        "links": [{"relation": "spouse", "of": "I0006", "type": "Unmarried"}]})
        objects = next(b for m, p, b in self.fake.sent if p == "/api/objects/")
        self.assertEqual([o["_class"] for o in objects], ["Place", "Event", "Event", "Note", "Person", "Family"])
        place, death, work, note, person, family = objects
        self.assertEqual((death["date"]["modifier"], death["place"]), (1, place["handle"]))
        self.assertEqual((work["type"], work["description"]), ("Occupation", "Teacher"))
        self.assertEqual((person["primary_name"]["nick"], person["death_ref_index"], person["note_list"]), ("Lili", 0, [note["handle"]]))
        self.assertEqual((family["type"], family["father_handle"], family["mother_handle"]), ("Unmarried", "h6", person["handle"]))

    def test_a_family_changed_meanwhile_in_gramps_is_read_again(self):
        fake = self.fake
        first = {"n": 0}
        original = fake.call

        def call(method, path, body=None, if_match=None, etag=False):
            if method == "PUT" and first["n"] == 0:
                first["n"] += 1
                fake.sent.append((method, path, body))
                raise tree.Changed("412")
            return original(method, path, body, if_match, etag)
        fake.call = call
        tree.add(fake, self.tree, {"given": "Lina", "sex": "F", "relation": "child", "of": "I0003"})
        self.assertEqual(sum(1 for m, p, b in fake.sent if m == "PUT"), 2)
        self.assertEqual(sum(1 for m, p, b in fake.sent if m == "GET" and p == "/api/families/f2"), 2)

    def test_a_new_family_goes_with_the_person_in_one_change(self):
        tree.add(self.fake, self.tree, {"given": "Lina", "sex": "F", "relation": "sibling", "of": "I0006"})
        objects = next(b for m, p, b in self.fake.sent if p == "/api/objects/")
        self.assertEqual([o["_class"] for o in objects], ["Person", "Family"])
        self.assertEqual([c["ref"] for c in objects[1]["child_ref_list"]], ["h6", objects[0]["handle"]])
        self.assertFalse(any(m == "PUT" for m, p, b in self.fake.sent))


class EditTest(TreeTest):
    def test_the_form_is_filled_from_gramps_as_it_is(self):
        form = tree.read_person(self.fake, "I0002")["form"]
        self.assertEqual((form["given"], form["surname"], form["sex"], form["birth_place"], form["alive"]),
                         ("Fatima", "TESTB", "F", "Testville", True))
        self.assertEqual(form["birth"], {"year": "1955", "month": "10", "day": "4", "mod": ""})

    def test_saying_what_changes_then_saving_it(self):
        spec = {**tree.read_person(self.fake, "I0003")["form"], "surname": "testa", "nickname": "Kiki",
                "birth": {"year": "1980", "mod": "about"}, "birth_place": "testville",
                "links": [{"relation": "spouse", "of": "I0007", "type": "Married"}], "answers": {"0": "f3"}}
        planned = tree.plan_edit(self.fake, self.tree, "I0003", spec)
        self.assertEqual(planned["steps"][:4], ["Family name: TESTA → Testa", "Also called: — → Kiki",
                                                "Born in: — → Testville", "Born: 1980 → about 1980"])
        self.assertIn("Karim Testa is the husband of Nadia Testc, and the father of Rami.", planned["steps"])
        tree.edit(self.fake, self.tree, "I0003", spec, tree.places(self.c))
        puts = {p: b for m, p, b in self.fake.sent if m == "PUT"}
        person = puts["/api/people/h3"]
        self.assertEqual((person["primary_name"]["surname_list"][0]["surname"], person["primary_name"]["nick"]), ("Testa", "Kiki"))
        self.assertEqual((puts["/api/events/eh3"]["date"]["modifier"], puts["/api/events/eh3"]["place"]), (3, "pl1"))
        self.assertEqual(puts["/api/families/f3"]["father_handle"], "h3")

    def test_what_they_are_already_is_not_made_twice(self):
        spec = {**tree.read_person(self.fake, "I0003")["form"],
                "links": [{"relation": "child", "of": ["I0001", "I0002"]}, {"relation": "sibling", "of": "I0004"},
                          {"relation": "parent", "of": "I0005"}]}
        planned = tree.plan_edit(self.fake, self.tree, "I0003", spec)
        self.assertEqual((planned["work"]["joins"], planned["work"]["new_families"]), ([], []))
        self.assertIn("Karim Testa is already the son of Ahmed Testa and Fatima Testb.", planned["steps"])
        same = tree.plan_edit(self.fake, self.tree, "I0003", tree.read_person(self.fake, "I0003")["form"])
        self.assertEqual(same["steps"], ["Family name: TESTA → Testa"])  # written the usual way, said so
        same = tree.plan_edit(self.fake, self.tree, "I0003", {**tree.read_person(self.fake, "I0003")["form"], "surname": "Testa"})
        self.assertEqual(same["steps"], ["Family name: TESTA → Testa"])
        with self.assertRaises(tree.Refused):
            tree.plan_edit(self.fake, self.tree, "I0003", {**spec, "links": [{"relation": "spouse", "of": "I0003"}]})

    def test_changed_in_gramps_meanwhile_saves_nothing(self):
        self.fake.refuse = ("/api/people/h3",)
        spec = {**tree.read_person(self.fake, "I0003")["form"], "nickname": "Kiki", "note": "A note."}
        with self.assertRaises(tree.Refused) as refused:
            tree.edit(self.fake, self.tree, "I0003", spec)
        self.assertIn("nothing was saved", str(refused.exception))
        made = next(b for m, p, b in self.fake.sent if p == "/api/objects/")
        self.assertEqual([p for m, p, b in self.fake.sent if m == "DELETE"], [f"/api/notes/{made[0]['handle']}"])


class LinkTest(TreeTest):
    def test_a_line_between_two_people_uses_the_tree_names_even_unsure_ones(self):
        planned = tree.plan_link(self.tree, "I0004", [{"relation": "spouse", "of": "I0006"}])  # Salma*, as the tree has it
        self.assertEqual(planned["steps"], ["Salma* Testa is the wife of Youssef Testa (married): a new family for the two of them."])
        tree.link(self.fake, self.tree, "I0004", [{"relation": "spouse", "of": "I0006"}])
        family = next(b for m, p, b in self.fake.sent if p == "/api/objects/")[0]
        self.assertEqual((family["father_handle"], family["mother_handle"]), ("h6", "h4"))
        self.assertFalse(any(m == "PUT" and "/people/" in p for m, p, b in self.fake.sent))  # the person is not touched

    def test_a_line_to_a_family_already_there_and_one_already_drawn(self):
        tree.link(self.fake, self.tree, "I0006", [{"relation": "sibling", "of": "I0005"}])
        put = next(b for m, p, b in self.fake.sent if m == "PUT")
        self.assertEqual([c["ref"] for c in put["child_ref_list"]], ["h5", "h6"])
        again = tree.plan_link(self.tree, "I0003", [{"relation": "child", "of": ["I0001"]}], {"0": "f1"})
        self.assertEqual(again["steps"], ["Karim Testa is already the son of Ahmed Testa."])

    def test_a_child_given_other_parents_is_warned(self):
        planned = tree.plan_link(self.tree, "I0005", [{"relation": "child", "of": ["I0007"]}])
        self.assertTrue(any("already the son of Karim Testa" in w for w in planned["warnings"]), planned["warnings"])

    def test_a_relation_that_cant_be_is_refused(self):
        # Salma is Karim's sister: not his daughter too; Ahmed is his father: not his son; nor Karim his son's son.
        for gid, links in [("I0004", [{"relation": "child", "of": ["I0003"]}]), ("I0003", [{"relation": "parent", "of": "I0001"}]),
                           ("I0003", [{"relation": "parent", "of": "I0004"}]), ("I0005", [{"relation": "parent", "of": "I0003"}]),
                           ("I0001", [{"relation": "child", "of": ["I0005"]}])]:
            with self.assertRaises(tree.Refused, msg=(gid, links)):
                tree.plan_link(self.tree, gid, links)

    def test_a_place_taken_says_who_has_it(self):
        with self.assertRaises(tree.Taken) as said:
            tree.plan(self.tree, {"given": "Omar", "surname": "Testa", "sex": "M", "links": [{"relation": "parent", "of": "I0003"}]})
        self.assertEqual({k: said.exception.who[k] for k in ("gramps_id", "slot", "of")}, {"gramps_id": "I0001", "slot": "father", "of": "I0003"})

    def test_someone_with_nothing_else_is_told_by_their_children(self):
        self.assertEqual(self.tree.hint(self.tree.get("I0007")), "called Didi · mother of Rami Testc")  # Nadia: no birth, no parents

    def test_the_drawing_gets_every_family(self):
        found = {f["id"]: f for f in self.tree.family_list()}
        self.assertEqual({k: found["F0003"][k] for k in ("father", "mother", "children")}, {"father": "", "mother": "I0007", "children": ["I0008"]})
        self.assertEqual((found["F0001"]["type"], found["F0001"]["kinds"]), ("Married", {}))
        self.assertEqual(found["F0002"]["kinds"], {"I0005": "Adopted"})


class UnlinkTest(TreeTest):
    def test_a_child_taken_out_of_one_family_only(self):
        planned = tree.plan_unlink(self.tree, "I0004", "F0001")
        self.assertEqual(planned["steps"], ["Salma* Testa is no longer the daughter of Ahmed Testa and Fatima Testb (F0001)."])
        tree.unlink(self.fake, self.tree, "I0004", "F0001")
        put = next(b for m, p, b in self.fake.sent if m == "PUT")
        self.assertEqual([c["ref"] for c in put["child_ref_list"]], ["h3"])
        self.assertFalse(any(m == "DELETE" for m, p, b in self.fake.sent))

    def test_a_family_left_with_no_one_is_removed(self):
        planned = tree.plan_unlink(self.tree, "I0008", "F0003")
        self.assertEqual(planned["steps"][-1], "The family F0003 then links no one: it is removed.")
        tree.unlink(self.fake, self.tree, "I0008", "F0003")
        self.assertIn(("DELETE", "/api/families/f3"), [(m, p) for m, p, b in self.fake.sent])

    def test_someone_not_in_that_family(self):
        with self.assertRaises(tree.Refused):
            tree.plan_unlink(self.tree, "I0007", "F0001")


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
