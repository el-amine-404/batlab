"""Many photos fixed at once (date, turn, people), picked by all their ids; folders; a camera's photos; points
read from pasted links; saved places; a device's specs; which videos get a copy made ahead. Made-up data only."""
import io
import json
import math
import os
import shutil
import tempfile
import unittest
import urllib.error

from photoindex import satellite, scene, browse, dashboard, db, details, devices, fixes, myplaces, nearby, people, play
from tests.test_dashboard import add


class FixesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        self.a = add(self.c, "01 Family/a/1.jpg", taken="2020:01:02 10:00:00", make="Testco", model="T1")
        self.b = add(self.c, "01 Family/a/2.jpg", make="Testco", model="T1")
        self.v = add(self.c, "02 Trips/x/3.mp4", kind="video", taken="2019:01:01 00:00:00")
        now = db.now()
        self.anna = self.c.execute("INSERT INTO people (name, created, changed) VALUES ('Anna Test', ?, ?)", (now, now)).lastrowid

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def snap(self):
        dashboard.forget()
        return dashboard.Snapshot(self.c)

    def find(self, **kw):
        s = self.snap()
        return browse.find(s, browse.extras(self.c, s), **kw)

    def test_a_date_set_for_all_or_each_moved(self):
        fixes.set_date(self.c, [self.a, self.b], "2013-11-02 21:45:49", "+01:00", "t")
        rows = {f["id"]: f["date"] for f in self.find()["files"]}
        self.assertEqual((rows[self.a], rows[self.b]), ("2013-11-02", "2013-11-02"))
        fixes.set_date(self.c, [self.a], None, "", "t", shift_s=86400)
        self.assertEqual({f["id"]: f["date"] for f in self.find()["files"]}[self.a], "2013-11-03")
        self.assertEqual(sorted(d["taken"][:10] for d in fixes.pending(self.c)["dates"]), ["2013-11-02", "2013-11-03"])

    def test_turns_add_up_and_four_quarters_are_none(self):
        fixes.set_turn(self.c, [self.a], 1, "t")
        fixes.set_turn(self.c, [self.a, self.b], 3, "t")
        self.assertEqual(fixes.turns(self.c), {self.b: 3})  # 1 + 3 = upright again: nothing kept
        self.assertEqual({f["id"]: f["turn"] for f in self.find()["files"]}[self.b], 3)

    def test_people_said_without_a_face_and_taken_out(self):
        key = f"p{self.anna}"
        fixes.add_people(self.c, [self.a, self.b], [key], "t")
        self.assertEqual(sorted(f["name"] for f in self.find(people=[key])["files"]), ["1.jpg", "2.jpg"])
        fixes.add_people(self.c, [self.b], [key], "t", remove=True)
        self.assertEqual([f["name"] for f in self.find(people=[key])["files"]], ["1.jpg"])

    def test_moved_shown_in_the_new_folder_checked_and_undone(self):
        side = add(self.c, "01 Family/a/2.xmp", kind="sidecar")
        self.c.execute("UPDATE files SET sidecar_of = ? WHERE id = ?", (self.b, side))
        add(self.c, "02 Trips/x/1.jpg")
        plan = fixes.plan_move(self.c, [self.a, self.b], " 02 Trips / Testville ")
        self.assertEqual((plan["folder"], plan["new"], plan["files"]), ("02 Trips/Testville", True, 2))
        fixes.move(self.c, [self.a, self.b], "02 Trips/Testville", "t")
        self.assertEqual(sorted(f["name"] for f in self.find(folder="02 Trips/Testville")["files"]), ["1.jpg", "2.jpg"])
        self.assertEqual(self.find(folder="01 Family")["total"], 0)
        row = next(f for f in self.find()["files"] if f["id"] == self.a)
        self.assertEqual((row["folder"], row["moved_from"], row["path"]), ("02 Trips/Testville", "01 Family/a", "01 Family/a/1.jpg"))
        self.assertIn({"name": "Testville", "path": "02 Trips/Testville", "files": 2, "folders": 0}, browse.folders(self.snap(), "02 Trips"))
        moves = {m["path"]: m for m in fixes.pending(self.c)["moves"]}
        self.assertEqual(moves["01 Family/a/2.jpg"], {"path": "01 Family/a/2.jpg", "to": "02 Trips/Testville", "sidecars": ["01 Family/a/2.xmp"]})
        # A 1.jpg is in 02 Trips/x already; and the top of the library, or a bad name, are refused.
        for folder, why in (("02 Trips/x", "same name"), ("Testville", "themes"), ("02 Trips/../x", "folder's name"), ("02 Trips/a:b", "folder's name")):
            with self.assertRaises(people.Refused) as said:
                fixes.move(self.c, [self.a], folder, "t")
            self.assertIn(why, str(said.exception))
        self.assertIn("02 Trips/Testville", [f["path"] for f in fixes.folders_all(self.c)])
        # Back to the folder it is in on disk: no move kept. Then the history undoes the first move.
        fixes.move(self.c, [self.b], "01 Family/a", "t")
        self.assertEqual([m["path"] for m in fixes.pending(self.c)["moves"]], ["01 Family/a/1.jpg"])
        later, first = [h["id"] for h in people.history(self.c)[:2]]
        with self.assertRaises(people.Refused):
            people.undo(self.c, first, "t")  # 2.jpg was moved since: that is undone first
        people.undo(self.c, later, "t")
        people.undo(self.c, first, "t")
        self.assertEqual(fixes.pending(self.c)["moves"], [])
        self.assertEqual(self.find(folder="01 Family/a")["total"], 2)

    def test_all_ids_folders_camera_and_only_some(self):
        everything = self.find(limit=0)
        self.assertEqual((everything["total"], sorted(everything["ids"])), (3, sorted([self.a, self.b, self.v])))
        self.assertEqual(browse.folders(self.snap()), [
            {"name": "01 Family", "path": "01 Family", "files": 2, "folders": 1},
            {"name": "02 Trips", "path": "02 Trips", "files": 1, "folders": 1}])
        self.assertEqual(browse.folders(self.snap(), "01 Family"), [{"name": "a", "path": "01 Family/a", "files": 2, "folders": 0}])
        self.assertEqual(self.find(camera="testco t1")["total"], 2)
        self.assertEqual([f["id"] for f in self.find(ids={self.b})["files"]], [self.b])

    def test_saved_places_found_by_their_words(self):
        myplaces.save(self.c, "House Testville", 45.5, -7.25, 10, "t")
        myplaces.save(self.c, "house testville", 45.6, -7.2, 10, "t")  # the same name: moved, not added
        found = myplaces.search(self.c, "testville hou")
        self.assertEqual([(p["name"], p["lat"]) for p in found], [("House Testville", 45.6)])
        myplaces.used(self.c, found[0]["id"])
        self.assertEqual(myplaces.search(self.c)[0]["used"], 1)
        with self.assertRaises(people.Refused):
            myplaces.save(self.c, "", 1, 1, 10, "t")
        with self.assertRaises(people.Refused):  # made new from the Places page: never moves the one of that name
            myplaces.save(self.c, "HOUSE TESTVILLE", 1, 1, 10, "t", only_new=True)
        self.assertEqual(myplaces.search(self.c)[0]["lat"], 45.6)
        myplaces.delete(self.c, found[0]["id"])
        self.assertEqual(myplaces.search(self.c), [])


class PointsTest(unittest.TestCase):
    def test_points_in_what_was_pasted(self):
        cases = {
            "45.5, -7.25": (45.5, -7.25),
            "48.858370 2.294481": (48.85837, 2.294481),
            "https://www.google.com/maps/place/X/@45.5012,-7.2501,17z/data=!3m1!4b1!4m6!8m2!3d45.501!4d-7.2499": (45.501, -7.2499),
            "https://www.google.com/maps?q=45.5,-7.25": (45.5, -7.25),
            "https://www.openstreetmap.org/?mlat=45.5&mlon=-7.25#map=17/45.5/-7.25": (45.5, -7.25),
            "https://www.openstreetmap.org/#map=17/45.5/-7.25": (45.5, -7.25),
            "https://maps.apple.com/?ll=45.5,-7.25&q=X": (45.5, -7.25),
            "geo:45.5,-7.25?z=17": (45.5, -7.25),
            # Where a short link to a dropped pin leads: /maps/search/<lat>,+<lon> (the + a space).
            "https://www.google.com/maps/search/45.123456,+-7.654321/data=!18m1!1e1?entry=tts": (45.123456, -7.654321),
            "https://www.google.com/maps/search/45.5%2C-7.25": (45.5, -7.25),
            "45°30'00.0\"N 7°15'00.0\"W": (45.5, -7.25),
        }
        for text, point in cases.items():
            self.assertEqual(myplaces.from_text(text), point, text)
        for text in ("House 12", "https://maps.app.goo.gl/abc", "0, 0", "120.5, 10.1", "2019 2020"):
            self.assertIsNone(myplaces.from_text(text), text)

    def test_a_short_link_opened_once(self):
        class Answer(io.BytesIO):
            def __init__(self, url, body=b""):
                super().__init__(body)
                self.url = url

            def geturl(self):
                return self.url

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        led = "https://www.google.com/maps/place/X/@45.5,-7.25,17z/data=!3d45.5001!4d-7.2501"
        self.assertEqual(myplaces.resolve("https://maps.app.goo.gl/x", opener=lambda r, timeout: Answer(led))[:2], (45.5001, -7.2501))
        consent = "https://consent.google.com/m?continue=" + led.replace("/", "%2F").replace("@", "%40").replace(",", "%2C").replace("!", "%21")
        self.assertEqual(myplaces.resolve("https://maps.app.goo.gl/x", opener=lambda r, timeout: Answer(consent))[:2], (45.5001, -7.2501))
        with self.assertRaisesRegex(myplaces.Problem, "no point was found"):
            myplaces.resolve("https://maps.app.goo.gl/x", opener=lambda r, timeout: Answer("https://www.google.com/maps", b"<html>"))

        def down(r, timeout):
            raise urllib.error.URLError("no route")
        with self.assertRaisesRegex(myplaces.Problem, "internet"):
            myplaces.resolve("https://maps.app.goo.gl/x", opener=down)
        with self.assertRaisesRegex(myplaces.Problem, "isn't a map link"):
            myplaces.resolve("https://example.com/x")

    def test_arabic_and_latin_names_compared_on_their_consonants(self):
        self.assertEqual(nearby._bones("nour"), "nwr")
        self.assertIn(nearby._bones("nour"), nearby._bones("النور"))
        self.assertEqual(nearby._bones("Chorfa"), nearby._bones("Shorfa"))


class DevicesTest(unittest.TestCase):
    def test_the_name_as_sold_from_the_list(self):
        tmp = tempfile.mkdtemp()
        try:
            csv = 'Retail Branding,Marketing Name,Device,Model\n"Testco","Galaxy T1","t1","TC-T100F"\n'.encode("utf-16")
            devices._names.update(at=0.0, by={})
            self.assertEqual(devices.sold_as("testco TC-T100F", tmp, fetch=lambda url: csv), ("Testco", "Galaxy T1"))
            self.assertEqual(devices.sold_as("Canon Canon EOS 9", tmp, fetch=lambda url: csv), ("Canon", "EOS 9"))
        finally:
            devices._names.update(at=0.0, by={})
            shutil.rmtree(tmp)

    def test_the_infobox_as_plain_words(self):
        text = ("{{Infobox mobile phone\n| name = Galaxy T1\n| released = {{Start date and age|2019|02|25}}\n"
                "| soc = Exynos 9610<ref>x</ref>\n| memory = 4&nbsp;GB, 6&nbsp;GB\n"
                "| weight = {{convert|166|g|oz|abbr=on}}\n| os = '''Original:''' [[Android (operating system)|Android]] 9<br>Current: [[Android 11]]\n"
                "| website = {{URL|https://example.com}}\n}}\nThe '''Galaxy T1''' is…")
        self.assertEqual(devices.specs(text), [
            {"label": "Released", "value": "2019-02-25"}, {"label": "Software", "value": "Original: Android 9; Current: Android 11"},
            {"label": "Chip", "value": "Exynos 9610"}, {"label": "Memory", "value": "4 GB, 6 GB"}, {"label": "Weight", "value": "166 g"}])


class MyPlacesFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def test_photo_tools_file_in_then_out_and_edited(self):
        tsv = "# name<TAB>lat<TAB>lon\nHouse Testville\t45.5\t-7.25\nPark – Testville\t45.51\t-7.26\t30\tthe big one\nbroken line\n"
        dry = myplaces.import_(self.c, tsv, "test", dry=True)
        self.assertEqual((dry["added"], dry["changed"], len(dry["problems"])), (2, 0, 1))
        self.assertEqual(myplaces.search(self.c), [])  # dry: nothing kept
        done = myplaces.import_(self.c, tsv, "test")
        self.assertEqual(done["added"], 2)
        self.assertEqual(myplaces.import_(self.c, tsv, "test")["same"], 2)  # again: the same
        park = [x for x in myplaces.search(self.c) if x["name"].startswith("Park")][0]
        self.assertEqual((park["error_m"], park["note"]), (30, "the big one"))
        myplaces.update(self.c, park["id"], name="Testville Park", lat=45.52, by="test")
        out = myplaces.export(self.c)
        self.assertIn("Testville Park\t45.520000\t-7.260000\t30\tthe big one", out)
        back = myplaces.parse(myplaces.export(self.c, "json"))
        self.assertEqual(sorted(r["name"] for r, _ in back), ["House Testville", "Testville Park"])
        with self.assertRaises(people.Refused):
            myplaces.update(self.c, park["id"], name="house testville")  # the name of another


class CacheTest(unittest.TestCase):
    """The snapshot is never made again inside a question once there is one: an edit is read in at once,
    another change made aside."""

    def test_edit_at_once_run_aside(self):
        import time
        from photoindex import taken
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "index.db")
            c = db.connect(path)
            people.ensure(c)
            a = add(c, "01 Family/a/1.jpg", taken="2020:01:02 10:00:00")
            cache = dashboard.Cache(path, seconds=0)
            first = cache.get()
            self.assertIs(cache.get(), first)  # nothing changed: the same one
            b = add(c, "01 Family/b/0.jpg", taken="2021:01:02 10:00:00")
            cache.forget([b])
            first = cache.get()
            for sort in ("date", "name", "date_desc"):
                browse.find(first, browse.extras(c, first), sort=sort)
            taken.set_place(c, [a], 45.5, -7.25, 10, "map", "", "test")
            edited = cache.get()
            self.assertEqual(next(i for i in edited.items if i.id == a).lat, 45.5)  # at once, read in
            # The list redone only for the edited file says what one made from nothing says.
            x = browse.extras(c, edited)
            quick = [browse.find(edited, x, {"place": ["exact"]}, sort=k) for k in ("date", "name", "date_desc")]
            self.assertIs(browse._tables[0].snap, edited)
            browse._tables.clear()
            self.assertEqual(quick, [browse.find(edited, x, {"place": ["exact"]}, sort=k) for k in ("date", "name", "date_desc")])
            self.assertEqual(quick[0]["total"], 1)
            add(c, "01 Family/a/2.jpg")  # as the nightly run would
            self.assertEqual(len(cache.get().items), 2)  # the old one answers while a new one is made
            for _ in range(100):  # made aside: a question or two later
                if len(cache.get().items) == 3:
                    break
                time.sleep(0.05)
            self.assertEqual(len(cache.get().items), 3)
            while cache.building:
                time.sleep(0.05)
            c.close()
            dashboard._caches.remove(cache)
        finally:
            shutil.rmtree(tmp)


class PrivatePlacesTest(unittest.TestCase):
    """Step 7 writes a place's name only when it is public: a home gives only its town and country."""

    def setUp(self):
        from photoindex import taken
        self.taken = taken
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        self.a = add(self.c, "01 Family/a/1.jpg")
        self.b = add(self.c, "01 Family/a/2.jpg")
        self.d = add(self.c, "01 Family/a/3.jpg")
        self.e = add(self.c, "01 Family/a/4.jpg")

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def test_only_public_names_go_into_the_files(self):
        home = myplaces.save(self.c, "House – Testville", 45.5, -7.25, 10, "test")
        park = myplaces.save(self.c, "Testville Park – Testville", 45.51, -7.26, 10, "test")
        self.assertTrue(myplaces.search(self.c, "house")[0]["private"])  # its name says it is a home
        self.assertFalse(myplaces.search(self.c, "park")[0]["private"])
        self.taken.set_place(self.c, [self.a], 45.5, -7.25, 10, "place", "House – Testville", "test", home["id"])
        self.taken.set_place(self.c, [self.b], 45.51, -7.26, 10, "place", "Testville Park – Testville", "test", park["id"])
        self.taken.set_place(self.c, [self.d], 45.52, -7.27, 10, "place", "grandma's house", "test")  # an older choice
        self.taken.set_place(self.c, [self.e], 45.53, -7.28, 10, "map", "", "test")
        out = {r["path"].rsplit("/", 1)[-1]: r for r in self.taken.to_write(self.c)}
        self.assertEqual(out["1.jpg"]["location_created"]["Sublocation"], "")
        self.assertTrue(out["1.jpg"]["private"])
        self.assertEqual(out["2.jpg"]["location_created"]["Sublocation"], "Testville Park")
        self.assertEqual(out["3.jpg"]["location_created"]["Sublocation"], "")
        self.assertEqual(out["4.jpg"]["location_created"]["Sublocation"], "")
        # Made public later, or forgotten: what is written follows.
        myplaces.update(self.c, home["id"], private=False)
        self.assertEqual({r["path"]: r for r in self.taken.to_write(self.c)}["01 Family/a/1.jpg"]["location_created"]["Sublocation"], "House")
        myplaces.delete(self.c, home["id"])
        self.assertEqual({r["path"]: r for r in self.taken.to_write(self.c)}["01 Family/a/1.jpg"]["location_created"]["Sublocation"], "")

    def test_the_flag_goes_out_and_comes_back(self):
        myplaces.import_(self.c, "Beach Testville\t45.5\t-7.25\t10\t\tprivate\nhome Testville\t45.6\t-7.3\n", "test")
        rows = {r["name"]: r["private"] for r in myplaces.search(self.c, "", 10)}
        self.assertEqual(rows, {"Beach Testville": True, "home Testville": True})
        self.assertIn("\tprivate", myplaces.export(self.c))
        again = myplaces.import_(self.c, "Beach Testville\t45.5\t-7.25\t10\t\tpublic\n", "test")
        self.assertEqual(again["changed"], 1)
        self.assertFalse(myplaces.search(self.c, "beach")[0]["private"])

    def test_undo_puts_back_the_place_it_came_from(self):
        first = myplaces.save(self.c, "Testville Park", 45.51, -7.26, 10, "test")
        self.taken.set_place(self.c, [self.a], 45.51, -7.26, 10, "place", "Testville Park", "test", first["id"])
        change = self.taken.set_place(self.c, [self.a], 45.53, -7.28, 10, "map", "", "test")
        people.undo(self.c, change.change, "test")
        self.assertEqual(self.c.execute("SELECT saved_id FROM gps_set WHERE file_id = ?", (self.a,)).fetchone()[0], first["id"])


class WithoutTownTest(unittest.TestCase):
    def test_the_town_comes_off_after_a_comma_only_when_it_is_the_town(self):
        from photoindex import taken
        self.assertEqual(taken.without_town("Place Testa (ساحة), Tèstville", "Testville"), "Place Testa (ساحة)")
        self.assertEqual(taken.without_town("Grandparents' house, mother's side", "Testville"), "Grandparents' house, mother's side")
        self.assertEqual(taken.without_town("Park – Testville", "Othertown"), "Park")
        self.assertEqual(taken.without_town("Beach, M’testa", "Mtesta"), "Beach")


class TurnedByHandTest(unittest.TestCase):
    def test_a_photo_turned_here_is_no_longer_maybe_turned(self):
        import collections
        import types
        x = types.SimpleNamespace(faces=collections.Counter(), to_name=collections.Counter(), filtered=set(), turned={1, 2}, turned_auto={}, shown=set())
        item = lambda i, by_hand: types.SimpleNamespace(id=i, lat=None, error_m=None, place_from="", date=None, date_by_hand=False,  # noqa: E731
                                                       zone=None, kind="photo", turn_by_hand=by_hand)
        self.assertEqual(browse._values(item(1, False), x)["turn"], "maybe")
        self.assertEqual(browse._values(item(2, True), x)["turn"], "ok")


class SatelliteTest(unittest.TestCase):
    def test_asked_once_then_kept(self):
        tmp = tempfile.mkdtemp()
        try:
            asked = []
            sky = satellite.Satellite(tmp, fetch=lambda z, x, y: asked.append((z, x, y)) or b"\xff\xd8jpeg")
            self.assertEqual(sky.tile(3, 2, 1), b"\xff\xd8jpeg")
            self.assertEqual(sky.tile(3, 2, 1), b"\xff\xd8jpeg")
            self.assertEqual(asked, [(3, 2, 1)])
            self.assertTrue(sky.valid(19, 0, 2 ** 19 - 1))
            self.assertFalse(sky.valid(20, 0, 0))
            self.assertFalse(sky.valid(3, 8, 0))
            none = satellite.Satellite(tmp, fetch=lambda z, x, y: None)
            self.assertIsNone(none.tile(4, 1, 1))
            small = satellite.Satellite(tmp, fetch=lambda z, x, y: b"x" * 1000, max_bytes=1500)
            for i in range(4):
                small.tile(5, i, 0)
            small.trim()
            kept = sum(len(f) for _, _, f in os.walk(tmp))
            self.assertLessEqual(kept, 2)
        finally:
            shutil.rmtree(tmp)


class SceneTest(unittest.TestCase):
    def test_a_face_far_away_by_its_size_and_placed_by_the_tilt(self):
        f = scene.focal_px(24, 4032, 3024)
        self.assertAlmostEqual(f, 24 * 5040 / math.hypot(36, 24), places=3)
        # Eyes 6.3 cm apart seen 100 px apart, in the middle: f * 0.063 / 100 metres ahead.
        eyes = [[0.5 - 50 / 4032, 0.5], [0.5 + 50 / 4032, 0.5], [0.5, 0.53], [0.49, 0.56], [0.51, 0.56]]
        one = scene.face((0.5 - 108 / 4032, 0.45, 0.5 + 108 / 4032, 0.6), eyes, 4032, 3024, f)
        self.assertEqual(one["how"], "eyes")
        self.assertAlmostEqual(one["z"], f * 0.063 / 100, places=3)
        # Turned away (the nose off to one side): from the box's width instead.
        turned = [[0.49, 0.5], [0.5, 0.5], [0.53, 0.53], [0.49, 0.56], [0.51, 0.56]]
        self.assertEqual(scene.face((0.45, 0.45, 0.55, 0.6), turned, 4032, 3024, f)["how"], "face")
        # Level: straight ahead; 30 degrees down: ahead cos 30, below sin 30.
        self.assertEqual(tuple(round(v, 6) for v in scene.place(0, 0, 2, 0, 0)), (2, 0, 0))
        ahead, left, up = scene.place(0, 0, 2, -30, 0)
        self.assertAlmostEqual(ahead, 2 * math.cos(math.radians(30)))
        self.assertAlmostEqual(up, -1)
        # Right of the middle is to the right (negative left); lower in the picture is lower in the room.
        self.assertLess(scene.place(1, 0, 2, 0, 0)[1], 0)
        self.assertLess(scene.place(0, 1, 2, 0, 0)[2], 0)
        self.assertIsNone(scene.depth_of("/nowhere/a.jpg", [], {}))


class HandWrittenDevicesTest(unittest.TestCase):
    def test_every_entry_is_complete_and_says_its_sources(self):
        with open(devices.HAND, encoding="utf-8") as f:
            hand = json.load(f)
        for camera, entry in hand.items():
            if "specs" in entry:
                self.assertTrue(entry["name"] and entry["about"] and entry["specs"] and entry["sources"], camera)
                self.assertTrue(all(x["url"] for x in entry["sources"]), camera)
            else:
                self.assertTrue(entry["page"], camera)
        self.assertEqual(devices.by_hand("nikon  COOLPIX A100")["name"], "Nikon Coolpix A100")
        self.assertIsNone(devices.by_hand("ASUS K012"))  # a page's name only: looked up there
        self.assertEqual(devices.page_hint("ASUS K012")[0], "Asus Fonepad")


class PlayAheadTest(unittest.TestCase):
    def test_which_videos_get_a_copy(self):
        def info(v, a="aac", pix="yuv420p"):
            streams = [{"codec_type": "video", "codec_name": v, "pix_fmt": pix}] + ([{"codec_type": "audio", "codec_name": a}] if a else [])
            return {"streams": streams}
        self.assertTrue(play.plays_as_stored(info("h264"), "a.mp4"))
        self.assertTrue(play.plays_as_stored(info("h264", None), "a.MP4"))
        self.assertFalse(play.plays_as_stored(info("hevc"), "a.mp4"))
        self.assertFalse(play.plays_as_stored(info("h264"), "a.mov"))
        self.assertFalse(play.plays_as_stored(info("h264", pix="yuv420p10le"), "a.mp4"))
        self.assertFalse(play.plays_as_stored(info("mpeg4"), "a.mp4"))

    def test_made_ahead_newest_first_once(self):
        tmp = tempfile.mkdtemp()
        try:
            c = db.connect(os.path.join(tmp, "index.db"))
            old = add(c, "v/old.mov", kind="video", taken="2015:01:01 00:00:00")
            new = add(c, "v/new.mov", kind="video", taken="2024:01:01 00:00:00")
            add(c, "v/fine.mp4", kind="video", taken="2023:01:01 00:00:00")
            made = []

            class FakeCopies(play.Copies):
                def _make(self, file_id, stamp, path, info):
                    made.append(file_id)
                    with open(self.name(file_id, stamp), "wb") as f:
                        f.write(b"x")

            def probe(path):
                return {"streams": [{"codec_type": "video", "codec_name": "hevc" if path.endswith(".mov") else "h264"}]}

            class Gate:
                def wait(self, should_stop=None):
                    pass

            class Progress:
                def phase(self, *a):
                    pass

                def __call__(self, *a, **k):
                    pass

            copies = FakeCopies(os.path.join(tmp, "play"))
            out = play.prepare(c, tmp, copies, Gate(), Progress(), None, probe_=probe)
            self.assertEqual((made, out["made"], out["left"]), ([new, old], 2, 0))
            again = play.prepare(c, tmp, copies, Gate(), Progress(), None, probe_=lambda p: self.fail("probed again"))
            self.assertEqual((made, again["made"], again["checked"]), ([new, old], 0, 0))
            with open(os.path.join(tmp, "play", "needs.json")) as f:
                self.assertEqual(len(json.load(f)), 3)
            c.close()
        finally:
            shutil.rmtree(tmp)


class DateTextTest(unittest.TestCase):
    def test_dates_as_people_write_them(self):
        self.assertEqual(details.nice_date("2013:11:02 21:45:49"), "2 Nov 2013, 21:45:49")
        self.assertEqual(details.nice_date("2026-11-22T08:43"), "22 Nov 2026, 08:43")
        self.assertEqual(details.nice_date("2013:11:02"), "2 Nov 2013")
        self.assertEqual(details.nice_date("sometime"), "sometime")


if __name__ == "__main__":
    unittest.main()
