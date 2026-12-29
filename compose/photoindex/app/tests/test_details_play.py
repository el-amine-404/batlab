"""A file's details (details.py), playing videos (play.py) and where someone may have studied or worked
(orghints.py): made-up tags, probes and places."""
import io
import os
import sqlite3
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from photoindex import details, nearby, orghints, play

HEVC_HLG = {"format": {"duration": "6.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"}, "streams": [
    {"codec_type": "video", "codec_name": "hevc", "codec_tag_string": "hvc1", "profile": "Main 10", "level": 120,
     "width": 1920, "height": 1080, "color_transfer": "arib-std-b67", "r_frame_rate": "30/1", "bit_rate": "9000000",
     "side_data_list": [{"rotation": -90}]},
    {"codec_type": "audio", "codec_name": "aac", "channel_layout": "stereo", "sample_rate": "44100"}]}
H264 = {"format": {"duration": "3.0"}, "streams": [
    {"codec_type": "video", "codec_name": "h264", "profile": "High", "level": 40, "width": 1280, "height": 720}]}


class AnglesAndHoldTest(unittest.TestCase):
    def test_a_24_mm_phone_photo_upright(self):
        a = details.angles(24, 3024, 4032)
        self.assertAlmostEqual(a["diagonal"], 84.1, delta=0.2)
        self.assertLess(a["horizontal"], a["vertical"])  # portrait: narrower across
        self.assertIsNone(details.angles(None, 3024, 4032))

    def test_held_upright_and_tilted_down(self):
        self.assertEqual(details.held("0 -1 0"), {"pitch": 0.0, "tilt": 0.0})
        down = details.held("0 -0.95 -0.31")  # the back camera pointing a little down
        self.assertLess(down["pitch"], -15)
        self.assertGreater(details.held("0 -0.95 -0.31", front=True)["pitch"], 15)
        self.assertIsNone(details.held("0 0 -1")["tilt"])  # flat: no horizon
        self.assertIsNone(details.held("not numbers"))
        self.assertIsNone(details.held("0 -3 0"))  # moving

    def test_compass(self):
        self.assertEqual(details.compass(0), "north")
        self.assertEqual(details.compass(300), "north-west")


class DescribeTest(unittest.TestCase):
    def test_a_photo(self):
        tags = {"File:MIMEType": "image/heic", "IFD0:Make": "Apple", "IFD0:Model": "iPhone Test", "File:ImageWidth": 4032,
                "File:ImageHeight": 3024, "IFD0:Orientation": 6, "ExifIFD:FocalLength": 6.8, "ExifIFD:FocalLengthIn35mmFormat": 24,
                "ExifIFD:FNumber": 1.78, "ExifIFD:ExposureTime": 1 / 60, "ExifIFD:ISO": 320,
                "Apple:AccelerationVector": "0 -0.95 -0.31", "GPS:GPSImgDirection": 300}
        out = details.describe("photo", "Trip/IMG_1.HEIC", 3_000_000, time.time(), tags, meta={"date_taken": "2026-11-22T08:43:00"})
        titles = [s["title"] for s in out["sections"]]
        self.assertEqual(titles[0], "File")
        self.assertIn("Picture", titles)
        rows = {r["label"]: r["value"] for s in out["sections"] for r in s["rows"]}
        self.assertTrue(rows["Resolution"].startswith("3024 × 4032"))  # as shown: turned
        self.assertIn("24 mm", rows["Focal length"])
        self.assertEqual(rows["Shutter"], "1/60 s")
        self.assertIn("north-west", rows["Facing"])
        self.assertEqual(out["geometry"]["direction"], 300)
        self.assertLess(out["geometry"]["pitch"], 0)

    def test_a_video(self):
        out = details.describe("video", "Trip/IMG_2.MOV", 9_000_000, time.time(), {"File:MIMEType": "video/quicktime"}, HEVC_HLG)
        titles = [s["title"] for s in out["sections"]]
        self.assertIn("Frame", titles)
        self.assertIn("Video", titles)
        rows = {r["label"]: r["value"] for s in out["sections"] for r in s["rows"]}
        self.assertTrue(rows["Resolution"].startswith("1080 × 1920"))
        self.assertEqual(rows["Length"], "0:06")
        self.assertIn("HEVC", rows["Video codec"])


class PlayTest(unittest.TestCase):
    def test_codecs(self):
        self.assertEqual(play.codecs(HEVC_HLG), 'video/mp4; codecs="hvc1.2.4.L120.B0, mp4a.40.2"')
        self.assertEqual(play.codecs(H264), 'video/mp4; codecs="avc1.640028"')
        self.assertEqual(play.codecs({"streams": []}), "")

    def test_commands_coolest_first(self):
        with tempfile.NamedTemporaryFile() as device:
            ways = play.commands("in.mov", "out.mp4", HEVC_HLG, device=device.name)
            self.assertEqual(len(ways), 2)
            chip, cpu = (" ".join(w) for w in ways)
            self.assertIn("-hwaccel_output_format vaapi", chip)
            self.assertIn("hwdownload,format=p010le,scale=-2:1080", chip)  # 10 bits; the short side as stored
            self.assertIn("h264_vaapi", chip)
            self.assertNotIn("tonemap", chip)  # HLG: the colours converted only
            self.assertIn("libx264", cpu)
            self.assertIn("-noautorotate", cpu)  # the turn stays a tag
        pq = {**HEVC_HLG, "streams": [{**HEVC_HLG["streams"][0], "color_transfer": "smpte2084", "r_frame_rate": "120/1"}]}
        only = play.commands("in.mov", "out.mp4", pq, device="/no/such/device")
        self.assertEqual(len(only), 1)
        text = " ".join(only[0])
        self.assertIn("fps=30,scale=-2:1080", text)  # slow motion: 30 frames a second is enough
        self.assertIn("tonemap", text)
        self.assertIn("-an", text)  # no sound in it
        cpu = play.commands("in.mov", "out.mp4", H264, device="/no/such/device")[0]
        self.assertIn("scale=-2:720:flags=bicubic,format=yuv420p", cpu)
        self.assertEqual(cpu[-1], "out.mp4")

    def test_a_copy_made_and_kept_small(self):
        def run(args, **_):
            with open(args[-1], "wb") as f:
                f.write(b"x" * 100)
            return SimpleNamespace(stdout=io.StringIO("out_time_us=1500000\nprogress=end\n"), stderr=io.StringIO(""),
                                   wait=lambda: 0, poll=lambda: 0, send_signal=lambda s: None)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(play, "DEVICE", "/no/such/device"):
            copies = play.Copies(folder, most_bytes=150, run=run)
            self.assertEqual(copies.ask(1, "a", "in.mov", H264)["state"], "waiting")
            copies.worker.join(5)
            self.assertEqual(copies.ask(1, "a", "in.mov", H264)["state"], "ready")
            self.assertTrue(copies.ready(1, "a"))
            os.utime(copies.name(1, "a"), (1, 1))
            copies.ask(2, "b", "in.mov", H264)
            copies.worker.join(5)
            self.assertIsNone(copies.ready(1, "a"))  # the older one went, to keep under 150 bytes
            self.assertTrue(copies.ready(2, "b"))

    def test_a_failed_copy_says_why(self):
        def run(args, **_):
            return SimpleNamespace(stdout=io.StringIO(""), stderr=io.StringIO("Unknown codec\n"), wait=lambda: 1, poll=lambda: 1,
                                   send_signal=lambda s: None)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(play, "DEVICE", "/no/such/device"):
            copies = play.Copies(folder, run=run)
            with self.assertLogs(play.log, "WARNING"):
                copies.ask(1, "a", "in.mov", H264)
                copies.worker.join(5)
            state = copies.ask(1, "a", "in.mov", H264)
            self.assertEqual(state["state"], "failed")
            self.assertEqual(state["problem"], "Unknown codec")  # one way: no graphics chip


class OrgHintsTest(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        self.c.executescript("""
            CREATE TABLE faces (id INTEGER PRIMARY KEY, file_id INTEGER, person_id INTEGER, t INTEGER);
            CREATE TABLE places (id INTEGER PRIMARY KEY, name TEXT, city TEXT, country TEXT);
            CREATE TABLE photo_places (file_id INTEGER, place_id INTEGER);
            INSERT INTO places VALUES (1, 'Testville Library', 'Testville', 'Nowhere');
            INSERT INTO photo_places VALUES (1, 1);""")
        self.items = {}
        for i in range(1, 7):
            self.c.execute("INSERT INTO faces (file_id, person_id, t) VALUES (?, 7, -1)", (i,))
            self.items[i] = SimpleNamespace(lat=45.5 + i * 1e-5, lon=-7.25, error_m=5, date=(2020, 1, i))
        self.items[6].error_m = 5000  # too far off: not counted

    def tearDown(self):
        self.c.close()

    def test_schools_where_they_were_on_many_days_and_the_towns(self):
        school = {"name": "Lycée Test", "kind": "school", "about": "school", "lat": 45.5, "lon": -7.25}
        with mock.patch.object(nearby, "from_map", return_value=[school]) as asked:
            out = orghints.hints(self.c, self.items, 7, archive=object(), town_of=lambda lat, lon: "Testville")
        self.assertEqual(asked.call_args.kwargs["kinds"], orghints.ORG_KINDS)
        self.assertEqual(out["named"][0]["name"], "Testville Library")
        self.assertEqual(out["map"], [{"name": "Lycée Test", "kind": "School", "circle": "school", "lat": 45.5, "lon": -7.25,
                                       "days": 5, "town": "Testville"}])
        self.assertEqual(out["towns"], [{"name": "Testville", "days": 5}])
        self.assertEqual((out["photos"], out["with_place"]), (6, 5))


if __name__ == "__main__":
    unittest.main()
