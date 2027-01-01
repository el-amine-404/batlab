import os
import shutil
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient
from PIL import Image

from photoindex import config, dashboard, db


def add(connection, path, kind="photo", size=1000, md5="m", taken=None, offset=None, lat=None, lon=None, error=None,
        make=None, model=None, side_date=None, side_lat=None, side_lon=None, verified=None, vision=None, faces=0):
    ext = path.rsplit(".", 1)[-1]
    cursor = connection.execute(
        "INSERT INTO files (path, kind, ext, size, mtime_ns, ctime_ns, inode, dev, first_seen, last_seen, data_md5, "
        "hashed_at, verified_at, meta_stamp) VALUES (?, ?, ?, ?, 1, 1, ?, 1, 'x', 'x', ?, ?, ?, 's')",
        (path, kind, ext, size, abs(hash(path)) % 10**9, md5 and f"{md5}-{path}", md5 and "2026-01-01T00:00:00+00:00",
         verified or (md5 and "2026-01-01T00:00:00+00:00")))
    fid = cursor.lastrowid
    connection.execute("INSERT INTO meta (file_id, date_taken, date_offset, gps_lat, gps_lon, gps_error_m, make, model) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (fid, taken, offset, lat, lon, error, make, model))
    if side_date or side_lat is not None:
        side = connection.execute(
            "INSERT INTO files (path, kind, ext, size, mtime_ns, ctime_ns, inode, dev, first_seen, last_seen, sidecar_of) "
            "VALUES (?, 'sidecar', 'xmp', 10, 1, 1, ?, 1, 'x', 'x', ?)", (path + ".xmp", abs(hash(path + "x")) % 10**9, fid))
        connection.execute("INSERT INTO meta (file_id, date_taken, gps_lat, gps_lon) VALUES (?, ?, ?, ?)",
                           (side.lastrowid, side_date, side_lat, side_lon))
    if vision:
        connection.execute("INSERT INTO pictures (file_id, data_md5, faces, at) VALUES (?, ?, ?, 'x')",
                           (fid, f"{md5}-{path}", faces))
    return fid


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        add(self.c, "01 Family/Eid/a.jpg", taken="2019:06:12 14:00:00", offset="+01:00", lat=34.02, lon=-6.84,
            make="Apple", model="iPhone 12 Pro", vision=True, faces=2, verified=db.now())
        add(self.c, "01 Family/Eid/b.heic", taken="2019:06:12 14:00:05", lat=34.021, lon=-6.841, error=5000,
            make="Apple", model="iPhone 12 Pro", vision=True)
        add(self.c, "01 Family/Eid/c.mov", kind="video", size=9000, taken="2019:06:13 10:00:00+01:00")
        add(self.c, "13 Old/scan.jpg", taken="0000:00:00 00:00:00", side_lat=48.86, side_lon=2.35)
        add(self.c, "13 Old/scan2.jpg", side_date="1995:07:01 00:00:00")
        add(self.c, "13 Old/scan3.jpg", md5=None)
        self.s = dashboard.Snapshot(self.c)

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def ring(self, key):
        return next(r for r in self.s.coverage() if r["key"] == key)

    def parts(self, key):
        return {p["key"]: p["count"] for p in self.ring(key)["parts"]}

    def test_overview(self):
        o = self.s.overview()
        self.assertEqual((o["files"], o["photos"], o["videos"], o["bytes"]), (6, 5, 1, 14000))
        self.assertEqual((o["first_year"], o["last_year"]), (1995, 2019))

    def test_gps_precision_comes_from_the_error_tag_and_the_sidecar_wins(self):
        self.assertEqual(self.parts("gps"), {"exact": 2, "1km": 0, "5km": 1, "50km": 0, "none": 3})
        self.assertIn("1 place was set by hand.", self.ring("gps")["note"])

    def test_dates_zones_and_sidecars(self):
        self.assertEqual(self.parts("date"), {"zone": 2, "nozone": 1, "hand": 1, "none": 2})

    def test_hash_vision_and_faces(self):
        self.assertEqual(self.parts("hash"), {"checked": 1, "once": 4, "failed": 0, "waiting": 1})
        self.assertEqual(self.parts("fp")["done"], 2)
        self.assertEqual(self.parts("faces"), {"with": 1, "without": 1, "waiting": 4})

    def test_fix_lists_group_by_folder_and_export_every_file(self):
        gps = self.s.fix_folders("gps")["rows"]
        self.assertEqual([(r["folder"], r["missing"], r["approximate"]) for r in gps],
                         [("13 Old", 2, 0), ("01 Family/Eid", 1, 1)])
        export = self.s.fix_export("date")
        self.assertEqual(export["kind"], "missing-date")
        self.assertEqual(export["files"], 2)
        self.assertEqual([f["path"] for g in export["folders"] for f in g["files"]],
                         ["13 Old/scan.jpg", "13 Old/scan3.jpg"])

    def test_places_are_named_after_the_nearest_town(self):
        places = self.s.places()
        self.assertEqual(places["with_place"], 3)
        self.assertEqual(places["top"][0]["name"], "Rabat, Morocco")
        self.assertIn("Paris", " ".join(t["name"] for t in places["top"]))

    def test_spots_keep_street_detail_and_formats_list_every_kind(self):
        found = self.s.spots()
        spots = {(s[0], s[1]): s for s in found["spots"]}
        self.assertEqual(found["towns"][spots[(-6.84, 34.02)][9]], "Rabat, Morocco")
        self.assertEqual(len(spots), 3)
        self.assertEqual(spots[(-6.84, 34.02)][2:5], [1, 0, "exact"])
        self.assertEqual(spots[(-6.841, 34.021)][4:6], ["5km", 5000])
        add(self.c, "13 Old/scan.jpg.xmp.bak", kind="other")
        formats = {f["format"]: f for f in dashboard.Snapshot(self.c).formats()}
        self.assertEqual(formats["XMP"]["kind"], "sidecar")
        self.assertEqual(formats["BAK"]["kind"], "other")

    def test_the_job_names_its_steps(self):
        self.c.execute("INSERT INTO runs (started, status, phase, done, total) VALUES (?, 'running', 'vision', 5, 10)",
                       (db.now(),))
        heat = dashboard.Heat(os.path.join(self.tmp, "index.db"), None)
        heat.samples.extend([("2026-01-01T00:00:00+00:00", 80, False, "vision"),
                             ("2026-01-01T00:00:30+00:00", 86, True, "vision"),
                             ("2026-01-01T00:01:00+00:00", 85, True, "vision")])
        self.c.execute("UPDATE runs SET paused = '86 °C'")
        job = dashboard.job(self.c, None, heat)
        # The whole step: 2 of the 6 photos and videos have their fingerprints, whatever this run did.
        self.assertEqual((job["step"], job["steps_total"], job["pct"]), (4, 12, 33.3))
        self.assertEqual(job["overall"], {"done": 2, "total": 6, "unit": "files"})
        self.assertEqual([s["state"] for s in job["steps"]][2:5], ["done", "now", "next"])
        self.assertEqual(job["paused_since"], "2026-01-01T00:00:30+00:00")

    def test_charts(self):
        t = self.s.timeline()
        self.assertEqual((t["months"][0], t["months"][-1], t["busiest"]), ("1995-07", "2019-06", 2019))
        self.assertEqual(sum(t["photos"]) + sum(t["videos"]), 4)
        self.assertEqual(sum(p + v for _, p, v in t["days"]), 4)
        spot = self.s.spot_files(-6.84, 34.02, "exact")
        self.assertEqual((spot["total"], spot["files"][0]["name"]), (1, "a.jpg"))
        self.assertEqual(self.s.spot_files(-6.84, 34.02, "exact", "videos")["total"], 0)
        self.assertEqual(t["days"][-2:], [["2019-06-12", 2, 0], ["2019-06-13", 0, 1]])
        cal = self.s.calendar(2019)
        self.assertEqual(cal["days"], [("2019-06-12", 2), ("2019-06-13", 1)])
        self.assertEqual((self.s.cameras()[0]["camera"], self.s.cameras()[0]["files"]), ("Apple iPhone 12 Pro", 2))
        add(self.c, "x/1.jpg", make="samsung", model="SM-G530H")
        add(self.c, "x/2.jpg", make="SAMSUNG", model="SAMSUNG SM-G530H")
        self.assertIn(("Samsung SM-G530H", 2), [(c["camera"], c["files"]) for c in dashboard.Snapshot(self.c).cameras()])
        self.assertEqual(self.s.formats()[0]["format"], "JPG")
        top = self.s.folders()
        self.assertEqual([f["name"] for f in top["folders"]], ["01 Family", "13 Old"])
        self.assertTrue(next(f for f in top["folders"] if f["name"] == "01 Family")["deeper"])
        inside = self.s.folders("01 Family")
        self.assertEqual((inside["folders"][0]["name"], inside["folders"][0]["path"], inside["files"]), ("Eid", "01 Family/Eid", 3))
        self.assertEqual(self.s.folders("01 Family/Eid")["folders"][0]["name"], "(files right here)")
        cam = self.s.cameras()[0]
        self.assertEqual((cam["camera"], cam["maker"], cam["from"], cam["to"]), ("Apple iPhone 12 Pro", "Apple", 2019, 2019))


class WebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "static", "assets"))
        with open(os.path.join(self.tmp, "static", "index.html"), "w") as f:
            f.write("<!doctype html><title>page</title>")
        env = {"PHOTOINDEX_CONFIG_DIR": os.path.join(self.tmp, "config"), "PHOTOINDEX_LIBRARY": os.path.join(self.tmp, "lib"),
               "PHOTOINDEX_STATIC": os.path.join(self.tmp, "static"), "PHOTOINDEX_TEMPERATURE": ""}
        with mock.patch.dict(os.environ, env):
            self.settings = config.load()
        c = db.connect(self.settings.database)
        os.makedirs(os.path.join(self.tmp, "lib", "a"))
        Image.new("RGB", (400, 300), (120, 90, 60)).save(os.path.join(self.tmp, "lib", "a", "p.jpg"))
        fid = add(c, "a/p.jpg", taken="2020:01:01 10:00:00", vision=True, faces=1)
        c.execute("INSERT INTO faces (file_id, t, x1, y1, x2, y2, landmarks, score, size_px, vector) "
                  "VALUES (?, -1, .3, .3, .6, .7, '[]', .95, 120, x'00')", (fid,))
        c.close()
        from photoindex.web import create_app
        self.client = TestClient(create_app(self.settings, schedule=False))
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        shutil.rmtree(self.tmp)

    def test_to_do_lists_what_is_left_and_search_by_words_says_when_not_set_up(self):
        c = db.connect(self.settings.database)
        add(c, "b/2013-01-28_15h-48m-50s.jpg")  # a date its name says: a sure one to set
        add(c, "b/x.jpg", taken="2014:01:01 10:00:00")
        c.close()
        self.sign_in()
        r = self.client.get("/api/v1/todo")
        self.assertEqual(r.status_code, 200, r.text)
        got = r.json()
        self.assertIn("fill-dates", [t["key"] for t in got["tasks"]])
        self.assertEqual({s["key"] for s in got["summary"]} >= {"date", "gps"}, True)
        self.assertEqual(self.client.get("/api/v1/library/files", params={"look": "a cake"}).status_code, 503)  # no text model here
        self.assertEqual(self.client.get("/api/v1/search/shows", params={"warm": "true"}).status_code, 200)

    def test_typing_a_place_never_asks_the_internet_unless_asked(self):
        self.sign_in()
        from photoindex import lookup
        with mock.patch.object(lookup, "search", side_effect=AssertionError("asked online")) as online:
            r = self.client.get("/api/v1/where/search", params={"q": "nothing like it here"})
            self.assertEqual(r.status_code, 200)
            self.assertFalse(r.json()["asked"])
            self.assertEqual(r.json()["used"], [])
            online.assert_not_called()
        with mock.patch.object(lookup, "search", return_value={"found": []}) as online:
            r = self.client.get("/api/v1/where/search", params={"q": "nothing like it here", "online": "yes"})
            self.assertTrue(r.json()["asked"])
            online.assert_called_once()

    def test_the_known_places_near_a_point_of_a_map_are_read_on_lab2_only_unless_asked(self):
        self.sign_in()
        from photoindex import nearby
        school = {"key": "m1", "source": "map", "qid": "", "name": "Testville School", "about": "school", "picture": None,
                  "lat": 45.5004, "lon": -7.25, "url": "", "metres": 44, "rank": 14}
        real = nearby.near
        with mock.patch.object(nearby, "near", side_effect=lambda *a, **k: real(a[0], a[1], a[2], object(), a[4], **k)), \
             mock.patch.object(nearby, "from_map", return_value=[school]), \
             mock.patch.object(nearby, "from_wikipedia", side_effect=AssertionError("asked online")):
            r = self.client.get("/api/v1/places/near", params={"lat": 45.5, "lon": -7.25})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([(f["name"], f["metres"]) for f in r.json()["found"]], [("Testville School", 44)])
        self.assertEqual(self.client.get("/api/v1/places/near", params={"lat": 95, "lon": 0}).status_code, 422)

    def test_an_event_says_which_of_its_files_have_no_place_and_its_place_and_dates_are_set_as_one(self):
        c = db.connect(self.settings.database)
        ids = [add(c, f"a/2019-07-20_TESTVILLE_FAIR/{k}.jpg", taken=f"2019:07:20 1{k}:00:00", lat=45.5 if k == 0 else None,
                   lon=-7.25 if k == 0 else None, error=8 if k == 0 else None) for k in range(4)]
        c.close()
        self.sign_in()
        page = {"X-Photoindex-Page": "1"}
        found = self.client.get("/api/v1/events").json()["events"]
        one = next(e for e in found if e["folder"].endswith("TESTVILLE_FAIR"))
        got = self.client.get(f"/api/v1/events/{one['id']}").json()
        self.assertEqual((sorted(got["files"]), sorted(got["no_place"])), (sorted(ids), sorted(ids[1:])))
        r = self.client.post("/api/v1/files/place", json={"files": got["no_place"], "lat": 45.5001, "lon": -7.2501, "error_m": 50, "how": "map"}, headers=page)
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.post("/api/v1/files/date", json={"files": got["files"], "shift_s": -3600}, headers=page)
        self.assertEqual(r.status_code, 200, r.text)
        c = db.connect(self.settings.database)
        self.assertEqual(len(c.execute("SELECT file_id FROM gps_set").fetchall()), 3)
        self.assertEqual(len(c.execute("SELECT file_id FROM date_set").fetchall()), 4)
        c.close()
        again = next(e for e in self.client.get("/api/v1/events").json()["events"] if e["folder"].endswith("TESTVILLE_FAIR"))
        self.assertEqual(self.client.get(f"/api/v1/events/{again['id']}").json()["no_place"], [])

    def test_a_spot_found_is_saved_as_a_point_and_its_photos_set_to_it(self):
        c = db.connect(self.settings.database)
        ids = [add(c, f"a/2024-02-18_FAMILY_CAP_TESTEL/{k}.jpg", lat=45.5 + k * 0.0001, lon=-7.25 - k * 0.0001, error=8) for k in range(4)]
        c.close()
        self.sign_in()
        page = {"X-Photoindex-Page": "1"}
        r = self.client.get("/api/v1/places/found").json()
        g = r["groups"][0]
        self.assertEqual((len(r["groups"]), g["photos"], g["names"][0]["name"], len(g["points"])), (1, 4, "Cap Testel", 4))
        self.assertNotIn("ids", g)
        self.assertEqual(self.client.get("/api/v1/library/files", params={"at": "g" + g["key"], "limit": 0}).json()["total"], 4)
        # Three of them picked, the point put on the map: those three are set to it, exactly.
        made = self.client.post("/api/v1/places/found/save", json={"key": g["key"], "name": "Cap Testel", "lat": 45.5001, "lon": -7.2501,
                                                                  "ids": ids[:3] + [999]}, headers=page)
        self.assertEqual(made.status_code, 200, made.text)
        made = made.json()
        self.assertEqual(made["photos"], 3)
        r = self.client.get("/api/v1/places/found").json()
        self.assertEqual([(p["name"], p["photos"], p["near"]) for p in r["saved"]], [("Cap Testel", 3, 1)])
        self.assertEqual(r["groups"], [])
        c = db.connect(self.settings.database)
        self.assertEqual({tuple(x) for x in c.execute("SELECT lat, lon, error_m, saved_id FROM gps_set")}, {(45.5001, -7.2501, 10.0, made["id"])})
        c.close()
        # Ticked on a page read before another set: the ones ticked are set, not refused for having moved since.
        self.client.post(f"/api/v1/places/{made['id']}/assign", json={"ids": [ids[3]]}, headers=page)
        done = self.client.post(f"/api/v1/places/{made['id']}/assign", json={"from": f"n{made['id']}", "ids": [ids[3]]}, headers=page)
        self.assertEqual((done.status_code, done.json()["photos"]), (200, 1), done.text)
        self.assertEqual(self.client.post(f"/api/v1/places/{made['id']}/assign", json={"from": f"n{made['id']}", "ids": []}, headers=page).status_code, 422)
        self.assertEqual(self.client.get("/api/v1/library/files", params={"at": f"p{made['id']}", "limit": 0}).json()["total"], 4)
        self.assertEqual(self.client.post("/api/v1/places/found/save", json={"key": g["key"], "name": "x"}, headers=page).status_code, 409)

    def test_the_place_search_says_where_it_looked_and_the_towns_and_countries_complete(self):
        self.sign_in()
        r = self.client.get("/api/v1/where/search", params={"q": "testel corner", "lat": 45.5, "lon": -7.25, "radius": 2000}).json()
        self.assertEqual((r["around"]["kind"], r["map"], r["schools"]), ("view", [], []))  # no map here: nothing, and no school named so
        countries = self.client.get("/api/v1/where/countries").json()
        self.assertGreater(len(countries), 150)
        self.assertEqual(set(countries[0]), {"name", "code", "towns", "lat", "lon"})
        towns = self.client.get("/api/v1/where/towns", params={"q": "zzzzqx"}).json()
        self.assertEqual(towns["towns"], [])
        self.assertEqual(self.client.get("/api/v1/where/school/999999").status_code, 404)
        self.assertIn(self.client.get("/api/v1/where/near", params={"lat": 45.5, "lon": -7.25}).status_code, (503,))
        self.assertEqual(self.client.get("/api/v1/where/near", params={"lat": 95, "lon": 0}).status_code, 422)

    def test_the_spots_picked_on_the_map_list_their_files_together_and_their_ids_to_set_them(self):
        c = db.connect(self.settings.database)
        here = [add(c, f"a/2024-03-01_TESTVILLE/{k}.jpg", lat=45.5, lon=-7.25, error=8) for k in range(3)]
        there = [add(c, f"a/2024-03-02_TESTVILLE/{k}.jpg", lat=45.5003, lon=-7.2504, error=8) for k in range(2)]
        add(c, "a/2024-03-03_FARLAND/x.jpg", lat=46.5, lon=-8.25, error=8)
        c.close()
        self.sign_in()
        page = {"X-Photoindex-Page": "1"}
        spots = [[-7.25, 45.5, "exact"], [-7.2504, 45.5003, "exact"]]
        r = self.client.post("/api/v1/places/spots/files", json={"spots": spots, "limit": 2}, headers=page)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["total"], len(r.json()["files"]), "ids" in r.json()), (5, 2, False))
        r = self.client.post("/api/v1/places/spots/files", json={"spots": spots, "ids": True}, headers=page).json()
        self.assertEqual(sorted(r["ids"]), sorted(here + there))
        self.assertEqual(self.client.post("/api/v1/places/spots/files", json={"spots": []}, headers=page).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/places/spots/files", json={"spots": [[1, 2, "far"]]}, headers=page).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/places/spots/files", json={"spots": [[-7.25, 45.5, "exact"]] * 2001}, headers=page).status_code, 422)

    def test_a_place_s_map_shows_the_points_near_it_and_its_photos_own_gps_and_a_move_takes_them(self):
        c = db.connect(self.settings.database)
        ids = [add(c, f"a/2024-02-18_TRIP_TESTVILLE/{k}.jpg", lat=(45.5, 45.5, 45.5002, 45.5002, 45.5028)[k], lon=-7.25, error=8) for k in range(5)]
        c.close()
        self.sign_in()
        page = {"X-Photoindex-Page": "1"}
        made = self.client.post("/api/v1/saved-places", json={"name": "Testville Square", "lat": 45.5, "lon": -7.25, "error_m": 10},
                                headers=page).json()
        other = self.client.post("/api/v1/saved-places", json={"name": "Testville Port", "lat": 45.503, "lon": -7.25, "error_m": 10},
                                 headers=page).json()
        self.client.post(f"/api/v1/places/{made['id']}/assign", json={"ids": ids[:1]}, headers=page)
        r = self.client.get(f"/api/v1/saved-places/{made['id']}/around").json()
        # Near it, set to none: two points of 1 and 2 (the fifth photo is 310 m off, near the port).
        self.assertEqual(sorted(len(p["ids"]) for p in r["near"]), [1, 2])
        self.assertEqual((r["own_total"], [(p["lat"], p["lon"]) for p in r["own"]]), (1, [(45.5, -7.25)]))
        self.assertEqual([(o["name"], o["metres"]) for o in r["others"]], [("Testville Port", 334)])
        self.assertEqual(self.client.get("/api/v1/saved-places/99999/around").status_code, 404)
        # Moved, the place takes its photo with it.
        moved = self.client.post(f"/api/v1/saved-places/{made['id']}/edit", json={"lat": 45.5001, "lon": -7.2501}, headers=page).json()
        self.assertEqual(moved["moved"], 1)
        c = db.connect(self.settings.database)
        self.assertEqual(c.execute("SELECT lat, lon, saved_id FROM gps_set WHERE file_id = ?", (ids[0],)).fetchone()[:], (45.5001, -7.2501, made["id"]))
        c.close()
        self.assertNotIn("moved", self.client.post(f"/api/v1/saved-places/{other['id']}/edit", json={"note": "x"}, headers=page).json())

    def test_only_a_key_that_reports_edits_may_send_them(self):
        from photoindex.accounts import open_accounts
        accounts, database = open_accounts(self.settings.accounts)
        self.sign_in()
        tools, _ = accounts.create_key("photo-tools", ["changes"], None)
        reader, _ = accounts.create_key("Homepage", [], None)
        database.close()
        self.client.cookies.clear()
        body = {"paths": ["a/p.jpg"]}
        self.assertEqual(self.client.post("/api/v1/changes", json=body, headers={"X-Api-Key": reader}).status_code, 403)
        r = self.client.post("/api/v1/changes", json=body, headers={"X-Api-Key": tools})
        self.assertEqual(r.json(), {"queued": 1, "refused": []})
        self.assertEqual(self.client.post("/api/v1/changes", json={"paths": "a/p.jpg"},
                                          headers={"X-Api-Key": tools}).status_code, 422)
        self.assertEqual(self.client.get("/api/v1/changes", headers={"X-Api-Key": tools}).json()["waiting"], 1)

    def sign_in(self):
        from photoindex.accounts import open_accounts
        accounts, database = open_accounts(self.settings.accounts)
        code = accounts.setup_code()
        database.close()
        r = self.client.post("/api/v1/auth/setup", json={"code": code, "username": "me", "name": "Me",
                                                         "password": "a long password"},
                             headers={"X-Photoindex-Page": "1"})
        self.assertEqual(r.status_code, 200, r.text)

    def test_everything_but_health_needs_someone(self):
        self.assertEqual(self.client.get("/api/v1/health").json(), {"ok": True})
        self.assertEqual(self.client.get("/api/v1/overview").status_code, 401)
        self.assertTrue(self.client.get("/api/v1/auth/state").json()["setup"])

    def test_signed_in_reads_the_numbers_exports_and_faces(self):
        self.sign_in()
        self.assertEqual(self.client.get("/api/v1/overview").json()["photos"], 1)
        r = self.client.get("/api/v1/fix/gps/export.csv")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["content-disposition"])
        self.assertIn("p.jpg", r.text)
        self.assertEqual(self.client.get("/api/v1/fix/nope").status_code, 404)
        faces = self.client.get("/api/v1/faces").json()
        self.assertEqual(faces["total"], 1)
        image = self.client.get(f"/api/v1/faces/{faces['faces'][0]['id']}.jpg")
        self.assertEqual(image.headers["content-type"], "image/jpeg")
        self.assertTrue(os.path.isfile(os.path.join(self.settings.face_cache, f"{faces['faces'][0]['id']}.jpg")))
        self.assertEqual(self.client.get("/api/v1/job").json()["running"], False)

    def test_map_files_are_read_in_ranges_and_thumbnails_are_kept(self):
        self.sign_in()
        os.makedirs(self.settings.maps)
        with open(os.path.join(self.settings.maps, "world.pmtiles"), "wb") as f:
            f.write(bytes(range(256)) * 4)
        r = self.client.get("/api/v1/map/world.pmtiles", headers={"Range": "bytes=10-19"})
        self.assertEqual((r.status_code, r.content), (206, bytes(range(10, 20))))
        self.assertEqual(self.client.get("/api/v1/map/../index.db").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/places/spots").json(), {"spots": [], "towns": []})
        r = self.client.get("/api/v1/files/1/thumb.jpg")
        self.assertEqual(r.headers["content-type"], "image/jpeg")
        self.assertTrue(os.path.isfile(os.path.join(self.settings.thumb_cache, "1.jpg")))
        # A browser that takes WebP gets it (made once, kept, turned as asked); the big ones stay JPEG.
        webp = self.client.get("/api/v1/files/1/thumb.jpg?turn=1", headers={"Accept": "image/avif,image/webp,*/*"})
        self.assertEqual((webp.headers["content-type"], webp.content[8:12]), ("image/webp", b"WEBP"))
        self.assertTrue(os.path.isfile(os.path.join(self.settings.thumb_cache, "webp", "1-1.webp")))
        big = self.client.get("/api/v1/files/1/thumb.jpg?big=true", headers={"Accept": "image/webp"})
        self.assertEqual(big.headers["content-type"], "image/jpeg")
        self.assertEqual(self.client.get("/api/v1/files/999/thumb.jpg").status_code, 404)
        self.assertIn("pause_at", self.client.get("/api/v1/heat").json())
        os.remove(os.path.join(self.settings.thumb_cache, "1.jpg"))
        from photoindex import faces as faces_module
        c = db.connect(self.settings.database)
        add(c, "a/missing.jpg")
        made = faces_module.prepare_thumbnails(c, self.settings.library, self.settings.thumb_cache)
        c.close()
        self.assertEqual((made["made"], made["failed"]), (1, 1))
        self.assertTrue(os.path.isfile(os.path.join(self.settings.thumb_cache, "1.jpg")))
        self.assertTrue(os.path.isfile(os.path.join(self.settings.thumb_cache, "webp", "1-0.webp")))
        c = db.connect(self.settings.database)  # all made: nothing waits, the WebP included
        again = faces_module.prepare_thumbnails(c, self.settings.library, self.settings.thumb_cache)
        c.close()
        self.assertEqual(again["made"], 0)
        self.assertEqual(self.client.get("/api/v1/settings").json(), {"copy_root": ""})

    def test_duplicate_choices_need_someone_and_the_page(self):
        self.assertEqual(self.client.put("/api/v1/dupes/copies/abc", json={"keep": [1]}).status_code, 401)
        self.sign_in()
        self.assertEqual(self.client.get("/api/v1/dupes").json()["tabs"][0]["tab"], "exact")
        self.assertEqual(self.client.get("/api/v1/dupes/copies").json()["total"], 0)
        self.assertEqual(self.client.get("/api/v1/dupes/nope").status_code, 404)
        self.assertEqual(self.client.put("/api/v1/dupes/copies/abc", json={"keep": [1]}).status_code, 403)
        r = self.client.put("/api/v1/dupes/copies/abc", json={"keep": [1]}, headers={"X-Photoindex-Page": "1"})
        self.assertEqual(r.status_code, 409)
        r = self.client.get("/api/v1/files/1/thumb.jpg?big=true")
        self.assertEqual(r.headers["content-type"], "image/jpeg")
        self.assertTrue(os.path.isfile(os.path.join(self.settings.thumb_cache, "big", "1.jpg")))

    def test_the_page_is_served_for_its_own_routes(self):
        r = self.client.get("/map")
        self.assertIn("<title>page</title>", r.text)
        self.assertIn("default-src 'self'", r.headers["content-security-policy"])


if __name__ == "__main__":
    unittest.main()


class HeatWatchTest(unittest.TestCase):
    def setUp(self):
        from photoindex import notices
        self.now = 0.0
        self.cards = []
        self.watch = notices.HeatWatch(90, 86, lambda: "Fingerprints and faces: 10 of 20", lambda *a: self.cards.append(a),
                                       clock=lambda: self.now)

    def cycle(self, work, wait, degrees=91):
        self.now += work
        self.watch(degrees)
        self.now += wait
        self.watch(None)

    def test_a_few_pauses_say_nothing(self):
        for _ in range(4):
            self.cycle(60, 40)
        self.assertEqual(self.cards, [])

    def test_short_pauses_say_nothing_either(self):
        for _ in range(10):
            self.cycle(50, 10)
        self.assertEqual(self.cards, [])

    def test_stopping_all_the_time_sends_one_card_then_waits(self):
        for _ in range(8):
            self.cycle(30, 45)
        self.assertEqual(len(self.cards), 1)
        title, fields, kind = self.cards[0]
        self.assertEqual((title, kind), ("Photo index keeps stopping for heat", "warning"))
        self.assertIn("in the last 10 minutes", dict(fields)["Pauses"])
        self.assertIn("pauses above 90 °C and goes on below 86 °C", dict(fields)["Temperature"])
        for _ in range(60):
            self.cycle(30, 45)
        self.assertEqual(len(self.cards), 1)
        for _ in range(60):
            self.cycle(30, 45)
        self.assertEqual(len(self.cards), 2)
