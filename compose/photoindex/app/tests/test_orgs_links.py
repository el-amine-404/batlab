"""Organizations (circles with months, parts, Wikidata, the period asked, the same time, names alike and the
admins' merge) and links to someone on the web. Made-up names only."""

import unittest

import test_people
from photoindex import circles, links, people


class LinksTest(unittest.TestCase):
    def test_what_an_address_is(self):
        cases = {
            "https://www.instagram.com/anna.test/": ("instagram", "@anna.test"),
            "instagram.com/anna.test?igsh=abc": ("instagram", "@anna.test"),
            "https://m.facebook.com/anna.test": ("facebook", "@anna.test"),
            "https://www.facebook.com/profile.php?id=1000": ("facebook", ""),
            "https://fr.linkedin.com/in/anna-test-123": ("linkedin", "anna-test-123"),
            "https://www.linkedin.com/company/acme": ("linkedin", "company/acme"),
            "https://twitter.com/annatest": ("x", "@annatest"),
            "https://www.youtube.com/@annatest": ("youtube", "@annatest"),
            "https://github.com/annatest": ("github", "annatest"),
            "https://wa.me/212600000000": ("whatsapp", ""),
            "https://anna-test.example": ("website", ""),
            "http://blog.anna-test.example/about": ("website", ""),
        }
        for url, (kind, handle) in cases.items():
            got = links.read(url)
            self.assertEqual((got["kind"], got["handle"]), (kind, handle), url)
        self.assertTrue(links.read("instagram.com/x").get("url").startswith("https://"))
        for bad in ("", "not an address", "javascript:alert(1)", "ftp://x.example/a", "https://localhost", "a" * 600):
            with self.assertRaises(ValueError, msg=bad):
                links.read(bad)
        self.assertEqual(links.kind_of("notinstagram.com"), "website")


class OrganizationsTest(unittest.TestCase):
    _face = test_people.PeopleTest._face
    tearDown = test_people.PeopleTest.tearDown
    group_of = test_people.PeopleTest.group_of

    def setUp(self):
        test_people.PeopleTest.setUp(self)
        people.ensure(self.c)
        self.anna = people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "Anna Test", "", "t")
        self.bilal = people.name(self.c, f"g{self.group_of(self.faces['B'][0])}", "Bilal Test", "", "t")

    def ids(self, key):
        return int(key[1:])

    def test_links_are_kept_in_order_and_undone(self):
        done = links.set_for(self.c, self.anna, [{"url": "instagram.com/anna.test"}, {"url": "https://anna-test.example",
                                                                                     "label": "Her site"}], "t")
        got = links.of_person(self.c, self.ids(self.anna))
        self.assertEqual([(g["kind"], g["handle"], g["label"]) for g in got],
                         [("instagram", "@anna.test", ""), ("website", "", "Her site")])
        self.assertEqual(people.history(self.c)[0]["what"], "Anna Test on the web: Instagram, Website")
        people.undo(self.c, done.change, "t")
        self.assertEqual(links.of_person(self.c, self.ids(self.anna)), [])
        with self.assertRaises(people.Refused):
            links.set_for(self.c, self.anna, [{"url": "nope"}], "t")
        # Joined people keep their links.
        links.set_for(self.c, self.bilal, [{"url": "github.com/bilaltest"}], "t")
        people.merge(self.c, [str(self.bilal), str(self.anna)], str(self.anna), "t", sure=True)
        self.assertEqual([g["kind"] for g in links.of_person(self.c, self.ids(self.anna))], ["github"])

    def test_months_parts_period_and_the_same_time(self):
        circles.set_for(self.c, self.anna, [
            {"new": {"name": "Class 3B", "kind": "school", "place": "Testville", "parent_name": "Lycée Test"},
             "role": "classmate", "since": "2008-09", "until": "2011-06"},
            {"new": {"name": "Acme", "kind": "work", "wikidata": "Q100"}, "role": "coworker", "since": "2016-03"}], "t")
        school = next(c for c in circles.search(self.c, "lycée") if c["name"] == "Lycée Test")
        self.assertEqual((school["people"], school["parts"]), (1, 1))
        circles.set_for(self.c, self.bilal, [
            {"circle": school["id"], "role": "teacher", "since": "2005", "until": "2009"},
            # Acme again by its Wikidata id, though named otherwise: the same one.
            {"new": {"name": "ACME Inc.", "kind": "work", "wikidata": "Q100"}, "role": "manager", "since": "2010",
             "until": "2015"}], "t")
        self.assertEqual(len(circles.search(self.c, kind="work")), 1)
        acme = circles.search(self.c, kind="work")[0]["id"]
        # Who was at the school in 2010: Anna in its class (Bilal left in 2009).
        found = circles.period(self.c, [school["id"]], "2010", "2010")
        self.assertEqual([(f["name"], f["circle"]) for f in found], [("Anna Test", "Class 3B")])
        self.assertEqual([f["name"] for f in circles.period(self.c, [school["id"]], "2009", "")], ["Anna Test", "Bilal Test"])
        # At Acme from 2014 to 2015: Bilal only (Anna came in 2016); a month is a month.
        self.assertEqual([f["name"] for f in circles.period(self.c, [acme], "2014", "2015")], ["Bilal Test"])
        self.assertEqual([f["name"] for f in circles.period(self.c, [acme], "2016-01", "2016-02")], [])
        # The same time: Anna and Bilal at the school in 2008-09 to 2009.
        together = circles.together(self.c, self.ids(self.anna))
        self.assertEqual([(t["circle"], [w["name"] for w in t["with"]]) for t in together], [("Lycée Test", ["Bilal Test"])])
        # Now first.
        self.assertEqual([(m["name"], m["now"]) for m in circles.of_person(self.c, self.ids(self.anna))],
                         [("Acme", True), ("Class 3B", False)])
        whole = circles.members(self.c, school["id"])
        self.assertEqual(([p["name"] for p in whole["parts"]], len(whole["people"])), (["Class 3B"], 2))
        with self.assertRaises(people.Refused):
            circles.set_for(self.c, self.anna, [{"circle": acme, "role": "coworker", "since": "2016-13"}], "t")
        with self.assertRaises(people.Refused):
            circles.set_for(self.c, self.anna, [{"circle": acme, "role": "coworker", "since": "2016-05", "until": "2016-04"}], "t")
        circles.set_for(self.c, self.anna, [{"circle": acme, "role": "coworker", "since": "2016-05", "until": "2016"}], "t")

    def test_names_alike_merge_undo_and_different(self):
        self.assertTrue(circles.alike("Acme", "ACME Inc."))
        self.assertTrue(circles.alike("Groupe Acme", "acme"))
        self.assertTrue(circles.alike("Lycée Test", "Lycee Test"))
        self.assertFalse(circles.alike("Acme", "Zenith"))
        circles.set_for(self.c, self.anna, [{"new": {"name": "Acme", "kind": "work", "place": "Testville"}, "role": "coworker",
                                             "since": "2016"}], "t")
        circles.set_for(self.c, self.bilal, [{"new": {"name": "ACME Inc.", "kind": "work"}, "role": "coworker",
                                              "since": "2014", "until": "2018"},
                                             {"new": {"name": "Acme", "kind": "club"}, "role": "member"}], "t")
        self.assertEqual([c["name"] for c in circles.similar(self.c, "acme sarl", "work", "Testville")], ["Acme", "ACME Inc."])
        pairs = circles.duplicates(self.c)
        self.assertEqual([(p["a"]["name"], p["b"]["name"]) for p in pairs], [("Acme", "ACME Inc.")])  # not the club
        a, b = pairs[0]["a"]["id"], pairs[0]["b"]["id"]
        done = circles.merge(self.c, b, a, "admin")
        self.assertEqual(people.history(self.c)[0]["what"], "Circles merged: ACME Inc. into Acme")
        self.assertEqual(circles.members(self.c, a)["place"], "Testville")
        self.assertEqual(sorted(p["name"] for p in circles.members(self.c, a)["people"]), ["Anna Test", "Bilal Test"])
        self.assertEqual(circles.duplicates(self.c), [])
        people.undo(self.c, done.change, "admin")
        self.assertEqual(len(circles.search(self.c, kind="work")), 2)
        circles.different(self.c, a, b, "admin")
        self.assertEqual(circles.duplicates(self.c), [])
        # Renamed by an admin; an older change of those people can't be undone over it unnoticed.
        first = people.history(self.c)[-1]["id"]
        circles.edit(self.c, a, {"name": "Acme Testville"}, "admin")
        with self.assertRaises(people.Refused):
            people.undo(self.c, first, "t")
        with self.assertRaises(people.Refused):
            circles.edit(self.c, a, {"parent": a}, "admin")
        # Deleted, and back.
        gone = circles.remove(self.c, a, "admin")
        self.assertEqual([m["name"] for m in circles.of_person(self.c, self.ids(self.anna))], [])
        people.undo(self.c, gone.change, "admin")
        self.assertEqual([m["name"] for m in circles.of_person(self.c, self.ids(self.anna))], ["Acme Testville"])

    def test_what_wikidata_says_is_kept_and_found_by_its_short_name(self):
        logo = "/api/v1/shown/picture?u=https%3A%2F%2Fthumb.wikimedia.org%2Fwikipedia%2Fcommons%2Fthumb%2Fa%2Fab%2FX.png%2F250px-X.png"
        circles.set_for(self.c, self.anna, [{"new": {"name": "Office national de test", "kind": "work", "wikidata": "Q100",
                                                     "short_name": "ONT", "aka": ["Office National de Test", "ONT"],
                                                     "about": "a made-up office", "logo": logo}, "role": "coworker"}], "t")
        found = circles.search(self.c, "ont")
        self.assertEqual([(c["name"], c["short_name"], c["aka"], c["logo"]) for c in found],
                         [("Office national de test", "ONT", ["Office National de Test", "ONT"], logo)])
        self.assertEqual([c["name"] for c in circles.similar(self.c, "ONT", "work")], ["Office national de test"])
        cid = found[0]["id"]
        circles.edit(self.c, cid, {"short_name": "ONTE", "website": "https://ont.example"}, "admin")
        self.assertEqual((circles.members(self.c, cid)["short_name"], circles.members(self.c, cid)["website"]), ("ONTE", "https://ont.example"))
        for bad in ({"logo": "https://elsewhere.example/x.png"}, {"website": "javascript:alert(1)"}, {"short_name": "x" * 40}):
            with self.assertRaises(people.Refused):
                circles.edit(self.c, cid, bad, "admin")
        # Undone, the short name is back.
        people.undo(self.c, people.history(self.c)[0]["id"], "admin")
        self.assertEqual(circles.members(self.c, cid)["short_name"], "ONT")

    def test_a_part_keeps_its_whole_and_the_whole_goes_with_its_last_part(self):
        done = circles.set_for(self.c, self.anna, [{"new": {"name": "Rabat office", "kind": "work", "parent_name": "Acme"},
                                                    "role": "coworker"}], "t")
        self.assertEqual(sorted(c["name"] for c in circles.search(self.c)), ["Acme", "Rabat office"])
        office = next(c for c in circles.search(self.c) if c["name"] == "Rabat office")
        self.assertEqual(office["parent_name"], "Acme")
        people.undo(self.c, done.change, "t")
        self.assertEqual(circles.search(self.c), [])


class OrganizationSearchTest(unittest.TestCase):
    def test_once_more_without_the_words_saying_what_it_is(self):
        from photoindex import lookup
        asked = []

        def get(url, params):
            asked.append(params["search"])
            hit = params["search"] == "Al Test"
            return {"search": [{"id": "Q1", "label": "Al Test", "description": "private school in Testland"}] if hit else []}
        self.assertEqual([f["qid"] for f in lookup.organizations("Groupe scolaire Al Test", get)], ["Q1"])
        self.assertEqual(asked, ["Groupe scolaire Al Test"] * 2 + ["Al Test"] * 2)  # in English, then French
        asked.clear()
        self.assertEqual(lookup.organizations("Al Test", get)[0]["qid"], "Q1")
        self.assertEqual(asked, ["Al Test"] * 2)


if __name__ == "__main__":
    unittest.main()
