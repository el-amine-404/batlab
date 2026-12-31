"""Where by its look (lookalike.py), the web's image search (byimage.py) and towns found by their other names, on
made-up data: Testville at 45.5, -7.25, its fort and its viewpoint."""

import gzip
import io
import os
import sqlite3
import tempfile
import unittest

import numpy as np
from PIL import Image

from photoindex import byimage, dashboard, lookalike

TOWN = (45.5, -7.25)
FORT = (45.5030, -7.2480)
VIEW = (45.4950, -7.2560)


def vector(seed, near=None, how_near=0.0):
    """A vector of length 1; near: one so alike (cosine about 1 - how_near)."""
    v = np.random.default_rng(seed).normal(size=768)
    v /= np.linalg.norm(v)
    if near is not None:
        v = near * (1 - how_near) + v * how_near
        v /= np.linalg.norm(v)
    return v.astype(np.float32)


class Looks:
    """Stands for SigLIP 2: each picture's vector by its colour (red: the fort, green: the view)."""

    def __init__(self):
        self.fort, self.view, self.calls = vector(1), vector(2), 0

    def describe(self, images):
        self.calls += 1
        out = []
        for i, image in enumerate(images):
            r, g, _ = image.getpixel((0, 0))
            out.append(vector(10 + i, self.fort, 0.3) if r > 200 else vector(20 + i, self.view, 0.3) if g > 200 else vector(99 + r + g))
        return np.stack(out)


def jpeg(colour):
    out = io.BytesIO()
    Image.new("RGB", (64, 48), colour).save(out, "JPEG")
    return out.getvalue()


def commons(files):
    """A fake Commons: geosearch gives files, imageinfo their pictures."""
    asked = []

    def get(url, params):
        asked.append(params)
        if params.get("list") == "geosearch":
            return {"query": {"geosearch": [{"pageid": i, "title": f"File:Test {i}.jpg", "lat": la, "lon": lo} for i, (la, lo, _) in files.items()]}}
        ids = [int(x) for x in params["pageids"].split("|")]
        return {"query": {"pages": {str(i): {"imageinfo": [{"thumburl": f"https://upload.wikimedia.org/t/{i}.jpg", "mime": "image/jpeg"}]} for i in ids}}}
    colours = {f"https://upload.wikimedia.org/t/{i}.jpg": c for i, (_, _, c) in files.items()}
    return get, (lambda url: jpeg(colours[url])), asked


def offset(point, north_m=0.0, east_m=0.0):
    return point[0] + north_m / 111320, point[1] + east_m / 78000


class LookalikeTest(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(":memory:")
        self.looks = Looks()
        files = {1: (*FORT, (255, 0, 0)), 2: (*offset(FORT, 20, 10), (255, 0, 0)), 3: (*offset(FORT, -30), (255, 0, 0)),
                 4: (*VIEW, (0, 255, 0)), 5: (*offset(TOWN, 400, 400), (0, 0, 255)), 6: (*offset(TOWN, -900), (10, 10, 10))}
        self.get, self.picture, self.asked = commons(files)

    def tearDown(self):
        self.c.close()

    def test_the_town_s_public_photos_are_fetched_once_with_only_its_point_sent(self):
        n = lookalike.fetch(self.c, *TOWN, self.looks, get=self.get, picture=self.picture)
        self.assertEqual(n, 6)
        self.assertTrue(lookalike.fresh(self.c, *TOWN))
        self.assertTrue(lookalike.fresh(self.c, TOWN[0] + 0.004, TOWN[1]))  # the same area: not asked again
        sent = [v for p in self.asked for k, v in p.items() if k in ("gscoord",)]
        self.assertEqual(sent, [f"{TOWN[0]:.4f}|{TOWN[1]:.4f}"])
        calls = self.looks.calls
        lookalike.fetch(self.c, *TOWN, self.looks, get=self.get, picture=self.picture)  # asked again: none described again
        self.assertEqual(self.looks.calls, calls)

    def test_the_fort_s_photos_are_one_place_first(self):
        lookalike.fetch(self.c, *TOWN, self.looks, get=self.get, picture=self.picture)
        mine = self.looks.describe(lookalike.views(Image.new("RGB", (80, 60), (255, 0, 0))))
        places = lookalike.match(self.c, mine, *TOWN)
        self.assertLess(lookalike.metres(places[0]["lat"], places[0]["lon"], *FORT), 40)
        self.assertEqual(len(places[0]["pictures"]), 3)
        self.assertNotIn("sure", places[0])  # no claim of how sure: it is to check by eye
        self.assertTrue(places[0]["pictures"][0]["page"].startswith("https://commons.wikimedia.org/wiki/File:Test_"))
        self.assertNotIn("Test 4.jpg", [p["title"] for p in places[0]["pictures"]])
        # Nothing alike: nothing shown as alike.
        other = lookalike.match(self.c, [vector(500)], *TOWN)
        self.assertFalse([p for p in other if p["alike"]])

    def test_a_busy_answer_is_said_and_never_kept_as_a_town_with_no_photos(self):
        busy = lambda url, params: {"error": {"code": "cirrussearch-too-busy-error"}}  # noqa: E731
        with self.assertRaises(lookalike.lookup.Unreachable):
            lookalike.fetch(self.c, *TOWN, self.looks, get=busy, picture=self.picture)
        self.assertFalse(lookalike.fresh(self.c, *TOWN))

    def test_a_photo_with_nothing_public_round_it_gets_nothing(self):
        self.assertEqual(lookalike.match(self.c, [vector(1)], 10.0, 10.0), [])

    def test_the_fort_on_the_map_is_named_before_the_cafe_beside_it(self):
        class Archive:
            pass
        import photoindex.nearby as nearby
        real = nearby.from_map
        nearby.from_map = lambda archive, lat, lon, radius: [
            {"name": "Café Test", "about": "Cafe", "kind": "cafe", "metres": 10, "lat": lat, "lon": lon, "url": ""},
            {"name": "Borj Testel", "about": "Fort", "kind": "fort", "metres": 40, "lat": lat, "lon": lon, "url": ""}]
        try:
            names = lookalike.name_on_map(Archive(), *FORT)
        finally:
            nearby.from_map = real
        self.assertEqual([n["name"] for n in names], ["Borj Testel", "Café Test"])
        self.assertEqual((names[0]["place_kind"], names[0]["what"]), ("landmark", "castle"))

    def test_places_of_the_same_name_are_one(self):
        def place(lat, name, alike):
            return {"lat": lat, "lon": 0, "alike": alike, "pictures": [{"page": f"p{lat}{k}"} for k in range(3)],
                    "map": [], "wikipedia": [{"title": name, "metres": 50}] if name else []}
        out = lookalike.merged([place(1, "Testel Tower", 5), place(2, "Testel Bridge", 2), place(3, "Testel Tower", 4), place(4, "", 1), place(5, "", 1)])
        self.assertEqual([p["lat"] for p in out], [1, 2, 4, 5])
        self.assertEqual(out[0]["alike"], 9)
        self.assertEqual(len(out[0]["pictures"]), lookalike.SHOWN)

    def test_wikipedia_s_first_lines_lose_the_pronunciation(self):
        self.assertEqual(lookalike._first_lines("The Testel Tower (  TES-təl; Testish: Tour Testel [tɛstɛl] ) is a tower."),
                         "The Testel Tower is a tower.")

    def test_each_name_has_its_own_kind_and_note(self):
        mosque = {"title": "Grand Mosque of Testville", "url": "https://en.wikipedia.org/wiki/Grand_Mosque_of_Testville", "metres": 74,
                  "about": "The Grand Mosque of Testville is the main mosque of the old town."}
        fort = {"title": "Borj El Testeli", "url": "https://en.wikipedia.org/wiki/Borj_El_Testeli", "metres": 30,
                "about": "Borj El Testeli is a bastion with cannons over the port. It was built in the 18th century."}
        place = {"lat": 45.5, "lon": -7.25, "pictures": [{"page": "https://commons.wikimedia.org/wiki/File:Test_1.jpg"}],
                 "map": [{"name": "Borj Testel", "about": "Fort", "place_kind": "landmark", "what": "castle", "metres": 33, "lat": 45.5, "lon": -7.25},
                         {"name": "Terrasse Borj Testel", "about": "Street", "place_kind": "street", "what": "", "metres": 40, "lat": 45.5, "lon": -7.25}],
                 "wikipedia": [mosque, fort]}
        out = {c["name"]: c for c in lookalike.choices_of(place)}
        self.assertEqual(list(out), ["Borj Testel", "Terrasse Borj Testel", "Grand Mosque of Testville"])
        # The fort's article goes with the fort's map name (nearly the same name), never with the street beside it.
        self.assertEqual(out["Borj Testel"]["note"], f"{fort['about']} Wikipedia: {fort['url']}")
        self.assertEqual((out["Borj Testel"]["place_kind"], out["Borj Testel"]["what"]), ("landmark", "castle"))
        self.assertNotIn("Mosque", out["Terrasse Borj Testel"]["note"])
        self.assertEqual(out["Terrasse Borj Testel"]["note"], "Street (OpenStreetMap). Matching public photo: https://commons.wikimedia.org/wiki/File:Test_1.jpg")
        self.assertEqual(out["Grand Mosque of Testville"]["source"], "wikipedia")
        self.assertIn(mosque["url"], out["Grand Mosque of Testville"]["note"])

    def test_the_note_is_whole_sentences_and_keeps_its_link(self):
        long = "A fort of Testville. " * 30
        note = lookalike.note_for({"wikipedia": {"about": long, "url": "https://en.wikipedia.org/wiki/Borj_Testel"}})
        self.assertLessEqual(len(note), 300)
        self.assertTrue(note.startswith("A fort of Testville. A fort"))
        self.assertTrue(note.endswith("Testville. Wikipedia: https://en.wikipedia.org/wiki/Borj_Testel"))
        self.assertTrue(lookalike.same_name("Borj Testelul", "Borj El Testelui"))
        self.assertFalse(lookalike.same_name("Borj Testel", "Grand Mosque of Testville"))
        self.assertFalse(lookalike.same_name("Borj Testel", "Terrasse Borj Testel"))

    def test_the_same_visit_is_the_folder_s_photos_within_ten_minutes(self):
        c = sqlite3.connect(":memory:")
        self.addCleanup(c.close)
        c.executescript("CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT, present INTEGER, kind TEXT);"
                        "CREATE TABLE meta (file_id INTEGER, date_taken TEXT);")
        rows = [(1, "06_TRIPS/TESTVILLE/DAY/a.jpg", "2013:07:26 17:13:01"), (2, "06_TRIPS/TESTVILLE/DAY/b.jpg", "2013:07:26 17:13:08"),
                (3, "06_TRIPS/TESTVILLE/DAY/c.jpg", "2013:07:26 16:54:51"), (4, "06_TRIPS/TESTVILLE/DAY/MORE/d.jpg", "2013:07:26 17:13:02"),
                (5, "06_TRIPS/TESTVILLE/DAY2/e.jpg", "2013:07:26 17:13:03"), (6, "06_TRIPS/TESTVILLE/DAY/f.jpg", "2013:07:26 17:20:00")]
        for i, path, when in rows:
            c.execute("INSERT INTO files VALUES (?, ?, 1, 'photo')", (i, path))
            c.execute("INSERT INTO meta VALUES (?, ?)", (i, when))
        self.assertEqual(lookalike.visit(c, 1), [2, 6])

    def test_one_photo_is_looked_at_at_a_time(self):
        import threading
        go = threading.Event()

        def work(file_id, progress):
            progress(1, 2, "half")
            go.wait(5)
            return {"places": [file_id]}
        jobs = lookalike.Jobs(work)
        self.assertEqual(jobs.start(1)["state"], "working")
        self.assertIsNone(jobs.start(2))
        self.assertEqual(jobs.start(1)["state"], "working")  # asked twice: the same one, not two
        go.set()
        for _ in range(100):
            if jobs.get(1)["state"] == "done":
                break
            threading.Event().wait(0.02)
        self.assertEqual(jobs.get(1)["result"], {"places": [1]})
        self.assertEqual(jobs.get(2), {"state": "none"})


class ByImageTest(unittest.TestCase):
    def test_the_photo_to_send_has_no_tag_and_is_1600_px(self):
        image = Image.new("RGB", (3000, 2000), (200, 100, 50))
        exif = Image.Exif()
        exif[0x8825] = {2: (45.0, 30.0, 0.0)}  # a GPS block
        exif[0x0110] = "Test camera"
        raw = io.BytesIO()
        image.save(raw, "JPEG", exif=exif)
        data = byimage.prepared(raw.getvalue())
        self.assertNotIn(b"Exif", data)
        self.assertNotIn(b"Test camera", data)
        with Image.open(io.BytesIO(data)) as small:
            self.assertEqual(max(small.size), byimage.LONG_SIDE)
            self.assertFalse(small.getexif())

    def test_the_page_may_post_to_the_engines_sites_and_nowhere_else(self):
        from photoindex import web
        allowed = web.PAGE_POLICY.split("form-action ")[1].split(";")[0].split()
        self.assertEqual(allowed, ["'self'", "https://lens.google.com", "https://tineye.com", "https://www.google.com"])
        self.assertTrue(all(e["action"].startswith(tuple(allowed[1:])) for e in byimage.ENGINES if e["how"] == "form"))
        self.assertEqual([e["name"] for e in byimage.ENGINES], ["Google Lens", "Yandex", "Bing", "TinEye"])


class OtherNamesTest(unittest.TestCase):
    def towns(self, rows):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "cities.tsv.gz")
        with gzip.open(path, "wt", encoding="utf-8") as f:
            f.write("".join("\t".join(r) + "\n" for r in rows))
        return dashboard.Towns(path)

    def test_a_town_is_found_by_its_other_names_and_its_own_name_wins(self):
        t = self.towns([("Testville", "Testland", "45.500", "-7.250", "900", "Testeville|Tesvila|تستفيل"),
                        ("Testeville", "Testland", "40.000", "-3.000", "20", ""),
                        ("Pacs", "Testland", "46.000", "18.000", "140", "Pets"),
                        ("Romo", "Testland", "41.900", "12.500", "2800", "Roma")])
        self.assertEqual(t.named("TESVILA")[2], "Testville")
        self.assertEqual(t.named("تستفيل")[2], "Testville")
        self.assertEqual(t.named("Testeville")[2], "Testeville")  # a town's own name before another's other name
        self.assertIsNone(t.named("PETS"))  # a short other name unlike its own: a folder of pets is no town
        self.assertEqual(t.named("ROMA")[2], "Romo")

    def test_the_old_five_column_file_still_reads(self):
        t = self.towns([("Testville", "Testland", "45.500", "-7.250", "900")])
        self.assertEqual(t.named("testville")[:2], (45.5, -7.25))


if __name__ == "__main__":
    unittest.main()
