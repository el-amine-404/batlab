"""Who someone is besides the tree (a friend of someone, a known figure), and the places shown in photos: made-up
people and photos only."""
import unittest

from photoindex import lookup, notyet, people, shown as places, tree
from tests import test_people
from tests.test_dashboard import add


class KindsTest(unittest.TestCase):
    _face = test_people.PeopleTest._face
    tearDown = test_people.PeopleTest.tearDown
    group_of = test_people.PeopleTest.group_of

    def setUp(self):
        test_people.PeopleTest.setUp(self)
        people.ensure(self.c)
        tree.ensure(self.c)
        self.anna = people.name(self.c, f"g{self.group_of(self.faces['A'][0])}", "Anna Test", "", "t")
        self.bilal = people.name(self.c, f"g{self.group_of(self.faces['B'][0])}", "Bilal Test", "", "t")
        self.c.execute("UPDATE people SET gramps_id = 'I0001' WHERE id = ?", (int(self.anna[1:]),))

    def row(self, key):
        return self.c.execute("SELECT kind, note, met, gramps_id FROM people WHERE id = ?", (int(key[1:]),)).fetchone()

    def test_a_friend_of_someone_with_a_note(self):
        key = people.set_about(self.c, self.bilal, "t", kind="friend", note="Met at school.\n  Same  class.", met="2015",
                               ties=[{"rel": "friend_of", "to": str(self.anna)}])
        self.assertEqual(tuple(self.row(self.bilal))[:3], ("friend", "Met at school.\nSame class.", "2015"))
        # Tied to Anna's person in the tree, so it holds when her photos are joined or relinked.
        mine, _ = people.ties_of(self.c, int(self.bilal[1:]))
        self.assertEqual((mine[0]["to"], mine[0]["key"], mine[0]["name"]), ("I0001", str(self.anna), "Anna Test"))
        _, theirs = people.ties_of(self.c, int(self.anna[1:]))
        self.assertEqual([(t["key"], t["kind"]) for t in theirs], [(str(self.bilal), "friend")])
        self.assertIn("Bilal Test: a friend", people.history(self.c)[0]["what"])
        # Not to be added to the tree; not linked to it either.
        self.assertNotIn(str(self.bilal), [p["key"] for p in notyet.overview(self.c)["people"]])
        with self.assertRaises(people.Refused):
            people.name(self.c, str(self.bilal), "Bilal Test", "I0002", "t")
        with self.assertRaises(people.Refused):  # someone of the tree is family
            people.set_about(self.c, self.anna, "t", kind="friend")
        with self.assertRaises(people.Refused):
            people.set_about(self.c, self.bilal, "t", ties=[{"rel": "friend_of", "to": str(self.bilal)}])
        # Undone: as before.
        people.undo(self.c, key.change, "t")
        self.assertEqual(tuple(self.row(self.bilal))[:3], ("", "", ""))
        self.assertEqual(people.ties_of(self.c, int(self.bilal[1:]))[0], [])

    def test_no_longer_a_friend_no_ties_and_a_known_figure(self):
        people.set_about(self.c, self.bilal, "t", kind="friend", ties=[{"rel": "friend_of", "to": "I0007"}])
        people.set_about(self.c, self.bilal, "t", kind="figure", note="Seen at the airport, 2019.")
        self.assertEqual(people.ties_of(self.c, int(self.bilal[1:]))[0], [])
        with self.assertRaises(people.Refused):  # a figure is no one's friend
            people.set_about(self.c, self.bilal, "t", ties=[{"rel": "friend_of", "to": "I0007"}])
        self.assertEqual(next(p for p in people.overview(self.c)["people"] if p["key"] == str(self.bilal))["kind"], "figure")

    def test_joined_people_keep_kind_note_and_ties(self):
        people.set_about(self.c, self.bilal, "t", kind="friend", note="School.", ties=[{"rel": "friend_of", "to": "I0001"}])
        cara = people.name(self.c, f"g{self.group_of(self.faces['C'][0])}", "Cara Test", "", "t")
        people.set_about(self.c, cara, "t", note="Football.")
        joined = people.merge(self.c, [str(self.bilal), str(cara)], str(cara), "t", sure=True)
        self.assertEqual(tuple(self.row(cara))[:2], ("friend", "Football.\n\nSchool."))
        self.assertEqual(people.ties_of(self.c, int(cara[1:]))[0][0]["to"], "I0001")
        people.undo(self.c, joined.change, "t")
        self.assertEqual(people.ties_of(self.c, int(self.bilal[1:]))[0][0]["to"], "I0001")
        self.assertEqual(tuple(self.row(cara))[:2], ("", "Football."))

    def test_a_change_from_before_kinds_is_still_undone(self):
        key = people.name(self.c, str(self.bilal), "Bilal Testi", "", "t")
        # As the history kept it before kinds: people rows of 6, no ties.
        row = self.c.execute("SELECT before, after FROM people_changes WHERE id = ?", (key.change,)).fetchone()
        old = [people._unpack(row[0]), people._unpack(row[1])]
        for snap in old:
            snap["people"] = [r[:6] for r in snap["people"]]
            del snap["ties"]
        self.c.execute("UPDATE people_changes SET before = ?, after = ? WHERE id = ?",
                       (people._pack(old[0]), people._pack(old[1]), key.change))
        people.set_about(self.c, self.bilal, "t", note="Kept.")
        self.c.execute("DELETE FROM people_changes WHERE id > ?", (key.change,))  # as if set before that change
        people.undo(self.c, key.change, "t")
        self.assertEqual(self.c.execute("SELECT name, note FROM people WHERE id = ?", (int(self.bilal[1:]),)).fetchone()[:],
                         ("Bilal Test", "Kept."))


class PlacesTest(unittest.TestCase):
    tearDown = test_people.PeopleTest.tearDown

    def setUp(self):
        import os
        import tempfile
        from photoindex import db
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        self.a = add(self.c, "02 Trip/a.jpg")
        self.b = add(self.c, "02 Trip/b.jpg")
        places.ensure(self.c)

    def test_a_place_shown_found_undone(self):
        pid, key = places.label(self.c, [self.a], "t", name="Old  Tower", city="Testville", country="Testland")
        self.assertEqual(people.history(self.c)[0]["what"], "Place shown in a.jpg: Old Tower")
        same, _ = places.label(self.c, [self.a, self.b], "t", place_id=pid)
        self.assertEqual(same, pid)
        found = places.search(self.c, "old tow")
        self.assertEqual([(p["name"], p["photos"]) for p in found], [("Old Tower", 2)])
        self.assertEqual(places.search(self.c, "testland")[0]["id"], pid)
        self.assertEqual(places.search(self.c, "nothing"), [])
        self.assertEqual([p["file_id"] for p in places.photos(self.c, pid)["photos"]], [self.a, self.b])
        with self.assertRaises(people.Refused):  # the same name and town: pick it
            places.label(self.c, [self.b], "t", name="old tower", city="testville")
        gone = places.unlabel(self.c, self.b, pid, "t")
        self.assertEqual(places.of_photo(self.c, self.b), [])
        people.undo(self.c, gone.change, "t")
        self.assertEqual([p["name"] for p in places.of_photo(self.c, self.b)], ["Old Tower"])
        with self.assertRaises(people.Refused):  # changed since (b's label is back): undo that first
            people.undo(self.c, key.change, "t")

    def test_a_known_place_once(self):
        pid, _ = places.label(self.c, [self.a], "t", name="Old Tower", city="Testville", wikidata="Q1", lat=1.5, lon=2.5)
        again, _ = places.label(self.c, [self.b], "t", name="Old Tower", wikidata="Q1")  # the one here for it
        self.assertEqual(again, pid)
        self.assertEqual((places.get(self.c, pid)["wikidata"], places.get(self.c, pid)["photos"]), ("Q1", 2))
        self.assertEqual(places.by_wikidata(self.c, ["Q1", "Q2"]), {"Q1": pid})

    def test_renamed_joined_deleted(self):
        pid, _ = places.label(self.c, [self.a], "t", name="Old Tower")
        other, _ = places.label(self.c, [self.b], "t", name="Old Towr")
        renamed = places.edit(self.c, pid, "t", city="Testville", note="Seen from the hill.")
        self.assertEqual(places.get(self.c, pid)["city"], "Testville")
        people.undo(self.c, renamed.change, "t")
        self.assertEqual(places.get(self.c, pid)["city"], "")
        with self.assertRaises(people.Refused):
            places.delete(self.c, other, "t")
        joined = places.join(self.c, other, pid, "t")
        self.assertIsNone(places.get(self.c, other))
        self.assertEqual(places.get(self.c, pid)["photos"], 2)
        people.undo(self.c, joined.change, "t")
        self.assertEqual(places.get(self.c, other)["photos"], 1)
        places.unlabel(self.c, self.b, other, "t")
        places.delete(self.c, other, "t")
        self.assertIsNone(places.get(self.c, other))


class LookupTest(unittest.TestCase):
    """Wikipedia and Wikidata as they answer (made-up places), no network."""

    def page(self, i, title, qid, point=True, about=""):
        return {"index": i, "title": title, "description": about, "fullurl": f"https://en.wikipedia.org/wiki/{title}",
                "pageprops": {"wikibase_item": qid}, "thumbnail": {"source": "https://upload.wikimedia.org/x.jpg"},
                **({"coordinates": [{"lat": 1.5, "lon": 2.5}]} if point else {})}

    def test_search_puts_the_better_spelling_first_and_only_places(self):
        asked = []

        def get(url, params):
            if url == lookup.NOMINATIM:
                return []
            asked.append(params["gsrsearch"])
            if params["gsrsearch"] == "old towr":
                return {"query": {"searchinfo": {"suggestion": "old tower"}, "pages": [
                    self.page(1, "Old Towr Race", "Q3", point=False), self.page(2, "Old Towr Hill", "Q4")]}}
            return {"query": {"pages": [self.page(1, "Old Tower", "Q1", about="Tower in Testville"), self.page(2, "Old Towr Hill", "Q4")]}}
        out = lookup.search("old  towr", get=get)
        self.assertEqual(asked, ["old towr", "old tower"])
        self.assertEqual(out["suggestion"], "old tower")
        self.assertEqual([f["name"] for f in out["found"]], ["Old Tower", "Old Towr Hill"])  # a race has no point
        self.assertTrue(out["found"][0]["picture"].startswith("/api/v1/shown/picture?u=https%3A%2F%2Fupload"))

    def test_the_map_tried_in_other_spellings_and_unlike_names_left_out(self):
        tried = []

        def get(url, params):
            if url != lookup.NOMINATIM:
                return {"query": {"pages": [self.page(1, "Testville", "Q7", about="City in Testland")]}}
            tried.append((params["q"], params.get("countrycodes")))
            if params["q"] != "elmill":
                return []
            return [{"osm_type": "node", "osm_id": 5, "category": "natural", "type": "beach", "lat": "1.5", "lon": "2.5",
                     "namedetails": {"name": "Plage Elmill شاطئ"}, "address": {"village": "Sandy Bay", "country": "Morocco"}},
                    {"osm_type": "way", "osm_id": 6, "category": "highway", "type": "residential", "lat": "1", "lon": "2",
                     "namedetails": {"name": "Elmill Street"}, "address": {}}]
        out = lookup.search("el mill beach", country="Morocco", get=get)
        self.assertEqual(tried, [("el mill beach", "ma"), ("elmill beach", "ma"), ("elmill", "ma")])
        self.assertEqual([(f["name"], f["city"], f["source"]) for f in out["found"]], [("Plage Elmill", "Sandy Bay", "osm")])
        self.assertEqual(out["found"][0]["url"], "https://www.openstreetmap.org/node/5")
        self.assertEqual(out["suggestion"], "")

    def test_a_rough_wikipedia_point_takes_the_maps_point_and_facts(self):
        def get(url, params):
            if url == lookup.NOMINATIM:
                return [{"osm_type": "node", "osm_id": 9, "category": "man_made", "type": "lighthouse", "lat": "1.508", "lon": "2.509",
                         "namedetails": {"name": "Cap Testel"}, "address": {"city": "Testville", "country": "Testland"},
                         "extratags": {"website": "https://example.org", "start_date": "1864", "height": "24", "wikidata": "Q99"}}]
            return {"query": {"pages": [self.page(1, "Cape Testel", "Q8", about="Promontory in Testland")]}}
        out = lookup.search("cap testel", get=get)
        self.assertEqual(len(out["found"]), 1)  # one place, not two 1.3 km apart
        found = out["found"][0]
        self.assertEqual((found["lat"], found["lon"], found["source"]), (1.508, 2.509, "wikipedia"))
        self.assertTrue(found["picture"] and found["map_point"])
        self.assertGreater(found["rough_m"], 1000)
        self.assertEqual((found["kind"], found["what"]), ("landmark", "tower"))
        self.assertEqual([(f["label"], f["value"]) for f in found["facts"]], [("Website", "https://example.org"), ("Built", "1864"), ("Height", "24 m")])
        self.assertEqual(found["error_m"], 10)  # the map's point of a lighthouse: the spot

    def test_a_wikipedia_point_alone_is_said_rough(self):
        def get(url, params):
            return [] if url == lookup.NOMINATIM else {"query": {"pages": [self.page(1, "Old Tower", "Q1")]}}
        found = lookup.search("old tower", get=get)["found"][0]
        self.assertEqual((found["error_m"], found["kind"]), (1000, ""))

    def test_one_source_down_still_answers(self):
        def get(url, params):
            if url == lookup.NOMINATIM:
                raise lookup.Unreachable("OpenStreetMap can't be reached just now.")
            return {"query": {"pages": [self.page(1, "Old Tower", "Q1")]}}
        out = lookup.search("old tower", get=get)
        self.assertEqual([f["name"] for f in out["found"]], ["Old Tower"])
        self.assertIn("OpenStreetMap", out["problem"])

    def test_details_walk_up_to_the_town(self):
        def item(label, p31=(), p131=None, p17=None, point=None):
            claims = {"P31": [{"mainsnak": {"datavalue": {"value": {"id": q}}}} for q in p31]}
            if p131:
                claims["P131"] = [{"mainsnak": {"datavalue": {"value": {"id": p131}}}}]
            if p17:
                claims["P17"] = [{"mainsnak": {"datavalue": {"value": {"id": p17}}}}]
            if point:
                claims["P625"] = [{"mainsnak": {"datavalue": {"value": {"latitude": point[0], "longitude": point[1]}}}}]
            return {"labels": {"en": {"value": label}}, "claims": claims}
        items = {"Q1": item("Old Tower", p131="Q10", p17="Q99", point=(1.5, 2.5)),
                 "Q10": item("7th district", ["Q702842"], p131="Q20"), "Q20": item("Testville", ["Q484170"], p131="Q99"),
                 "Q99": item("Testland", ["Q6256"])}

        def get(url, params):
            return {"entities": {i: items[i] for i in params["ids"].split("|")}}
        out = lookup.details("Q1", get=get)
        self.assertEqual((out["name"], out["city"], out["country"], out["lat"]), ("Old Tower", "Testville", "Testland", 1.5))
        with self.assertRaises(ValueError):
            lookup.details("x; drop", get=get)

    def test_pictures_only_from_wikimedia(self):
        self.assertIsNone(lookup.picture("https://example.org/a.jpg", "/nonexistent"))
        self.assertIsNone(lookup.picture("http://upload.wikimedia.org/a.jpg", "/nonexistent"))


if __name__ == "__main__":
    unittest.main()
