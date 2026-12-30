"""Kinds of places of one's own: their names, what is kept, and the saved places that follow them."""
import os
import shutil
import tempfile
import unittest

from photoindex import address, db, myplaces, placetypes


class Names(unittest.TestCase):
    def test_each_kind_names_by_its_rule(self):
        cases = [
            ("home", {"whose": "ours", "street": "Avenue Test", "town": "Testville"}, "Home on Avenue Test, Testville"),
            ("home", {"whose": "family", "who": "Grandparents (mother's side)", "village": "Testfields", "town": "Testville"},
             "Grandparents' home (mother's side), Testfields, Testville"),
            ("home", {"whose": "friend", "who": "Karim", "town": "Testville"}, "Karim's home, Testville"),
            ("stay", {"what": "rental", "district": "Old Town", "town": "Testville", "year": "2019"}, "Rental in Old Town, Testville (2019)"),
            ("nature", {"what": "beach", "village": "Testbay", "town": "Testville"}, "Beach near Testbay, Testville"),
            ("nature", {"what": "beach", "map_name": "Testville beach", "town": "Testville"}, "Testville beach, Testville"),
            ("road", {"from_town": "Testville", "to_town": "Testtown"}, "Road from Testville to Testtown"),
            ("street", {"street": "Rue Test", "town": "Testville"}, "Rue Test, Testville"),
        ]
        for kind, details, want in cases:
            self.assertEqual(placetypes.name(kind, details), want)

    def test_a_town_is_not_said_twice(self):
        self.assertEqual(placetypes.join("Testville", "Testville"), "Testville")

    def test_only_the_kinds_fields_are_kept(self):
        kept = placetypes.clean("home", {"whose": "nobody", "since": "98", "until": "2004", "town": " Testville ", "secret": "x"})
        self.assertEqual(kept, {"until": "2004", "town": "Testville"})

    def test_homes_and_rentals_are_private(self):
        self.assertTrue(placetypes.private("home", {}))
        self.assertTrue(placetypes.private("stay", {"what": "rental"}))
        self.assertFalse(placetypes.private("stay", {"what": "hotel"}))
        self.assertFalse(placetypes.private("nature", {"what": "beach"}))

    def test_an_older_name_suggests_its_kind(self):
        self.assertEqual(placetypes.guess("Grandparents' home (mother's side), Testfields", True),
                         ("home", {"whose": "family", "who": "Grandparents (mother's side)"}))
        self.assertEqual(placetypes.guess("Home on Avenue Test, Testville", True), ("home", {"whose": "ours", "street": "Avenue Test"}))
        self.assertEqual(placetypes.guess("Testville beach, Testville", False), ("nature", {"what": "beach", "map_name": "Testville beach"}))
        self.assertEqual(placetypes.guess("Place Test (the square), Testville", False), ("street", {"map_name": "Place Test (the square)"}))

    def test_the_catalogue_lists_every_kind(self):
        keys = [k["key"] for k in placetypes.catalogue()["kinds"]]
        self.assertEqual(keys, list(placetypes.KINDS))


class Saved(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_place_named_by_its_kind_follows_its_details(self):
        made = myplaces.save(self.c, "", 45.5, -7.25, 10, "test", kind="home", details={"whose": "ours", "street": "Rue A", "town": "Testville"},
                             auto_name=True)
        self.assertEqual(made["name"], "Home on Rue A, Testville")
        place = myplaces.search(self.c)[0]
        self.assertTrue(place["private"])
        self.assertEqual(place["icon"], "house")
        done = myplaces.update(self.c, made["id"], details={"whose": "ours", "street": "Rue B", "town": "Testville"})
        self.assertEqual(done["name"], "Home on Rue B, Testville")

    def test_two_alike_get_their_year(self):
        details = {"whose": "ours", "street": "Rue A", "town": "Testville"}
        myplaces.save(self.c, "", 45.5, -7.25, 10, "test", kind="home", details=details, auto_name=True)
        second = myplaces.save(self.c, "", 45.6, -7.25, 10, "test", kind="home", details={**details, "since": "2004"}, auto_name=True)
        self.assertEqual(second["name"], "Home on Rue A, Testville (2004)")

    def test_a_name_given_by_hand_stays(self):
        made = myplaces.save(self.c, "Old name", 45.5, -7.25, 10, "test")
        myplaces.update(self.c, made["id"], kind="nature", details={"what": "beach", "town": "Testville"}, auto_name=False)
        self.assertEqual(myplaces.search(self.c)[0]["name"], "Old name")
        self.assertEqual(myplaces.search(self.c)[0]["suggested"], "Beach, Testville")

    def test_the_json_export_comes_back_with_its_kind(self):
        myplaces.save(self.c, "", 45.5, -7.25, 10, "test", kind="nature", details={"what": "beach", "town": "Testville"}, auto_name=True)
        text = myplaces.export(self.c, "json")
        other = db.connect(os.path.join(self.tmp, "other.db"))
        try:
            myplaces.import_(other, text, "test")
            got = myplaces.search(other)[0]
            self.assertEqual((got["kind"], got["details"]["what"]), ("nature", "beach"))
        finally:
            other.close()


class Lines(unittest.TestCase):
    def test_a_point_on_a_segment_is_0_m_away(self):
        self.assertLess(address._to_segment_m(45.0, 7.0, (45.0, 6.99), (45.0, 7.01)), 0.5)
        self.assertAlmostEqual(address._to_segment_m(45.001, 7.0, (45.0, 6.99), (45.0, 7.01)), 111.3, delta=1)

    def test_geometry_commands_make_lines(self):
        # MoveTo (1, 1), LineTo (+2, 0): one line of two points.
        lines = address._paths([9, 2, 2, 10, 4, 0], 0, 0, 0, 4096)
        self.assertEqual(len(lines), 1)
        self.assertEqual(len(lines[0]), 2)

    def test_no_map_still_gives_the_town(self):
        found = address.at(48.8566, 2.3522)
        self.assertEqual(found["town"], "Paris")


if __name__ == "__main__":
    unittest.main()


class FromMapTest(unittest.TestCase):
    def test_every_kind_from_the_map_is_one_of_the_forms_choices(self):
        from photoindex import placetypes
        for (category, type_), (kind, what) in placetypes.FROM_MAP.items():
            spec = placetypes.KINDS[kind]
            choices = [c[0] for f in spec.fields if f.key == "what" for c in f.choices]
            self.assertTrue(not what or what in choices, (category, type_, kind, what))
        self.assertEqual(placetypes.from_map("man_made", "lighthouse"), {"kind": "landmark", "what": "tower"})
        self.assertEqual(placetypes.from_map("shop", "bakery"), {"kind": "venue", "what": "shop"})
        self.assertEqual(placetypes.from_map("boundary", "x"), {"kind": "", "what": ""})
