"""camclips' tests: the clocks, the accounts, ffmpeg's output (run for real,
on the CPU), and the API against a DVR played by a fake."""

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("CAMCLIPS_DVR_HOST", "dvr.invalid")

from camclips import media  # noqa: E402
from batlab_common.accounts import Refusal  # noqa: E402
from camclips.accounts import make_first_admin, open_accounts  # noqa: E402
from camclips.config import load  # noqa: E402
from camclips.db import Database  # noqa: E402
from camclips.dvr import Block, Dvr  # noqa: E402
from camclips.times import Clock, Offsets, hik_zone, parse_dvr_wall  # noqa: E402

H = timedelta(hours=1)


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


class TimesTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.db = Database(Path(self.folder) / "t.db")
        self.offsets = Offsets(self.db)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.folder)

    def test_hik_zone(self):
        self.assertEqual(hik_zone(H), "CST-1:00:00")
        self.assertEqual(hik_zone(timedelta()), "CST+0:00:00")
        self.assertEqual(hik_zone(-timedelta(hours=3, minutes=30)), "CST+3:30:00")

    def test_home_clock(self):
        clock = Clock("Africa/Casablanca")
        moment = clock.parse_wall("2026-12-18T14:30:05")
        self.assertEqual(moment, utc(2026, 12, 18, 14, 30, 5))  # UTC+0 since 2026-09-20
        self.assertEqual(clock.file_name(moment), "2026-12-18 14-30-05.mp4")
        summer = clock.parse_wall("2026-08-01T12:00:00")
        self.assertEqual(summer, utc(2026, 8, 1, 11, 0))  # UTC+1 then
        with self.assertRaises(ValueError):
            clock.parse_wall("2026-12-18T14:30:00+01:00")

    def test_one_offset(self):
        self.offsets.add(0, H)
        self.assertEqual(self.offsets.to_wall(utc(2026, 12, 17, 8, 29, 9)), datetime(2026, 12, 17, 9, 29, 9))
        back = self.offsets.from_wall(parse_dvr_wall("2026-12-17T09:29:09Z"), (utc(2026, 12, 17), utc(2026, 12, 18)))
        self.assertEqual(back, utc(2026, 12, 17, 8, 29, 9))

    def test_clock_set_back(self):
        """The DVR went from UTC+1 to UTC+0 at 10:00 UTC: its wall time 10:30
        happened twice (09:30 and 10:30 UTC); the window asked about decides."""
        switch = utc(2026, 12, 18, 10, 0)
        self.offsets.add(0, H)
        self.offsets.add(switch.timestamp(), timedelta())
        wall = datetime(2026, 12, 18, 10, 30)
        self.assertEqual(self.offsets.from_wall(wall, (utc(2026, 12, 18, 9, 20), utc(2026, 12, 18, 9, 40))),
                         utc(2026, 12, 18, 9, 30))
        self.assertEqual(self.offsets.from_wall(wall, (utc(2026, 12, 18, 10, 20), utc(2026, 12, 18, 10, 40))),
                         utc(2026, 12, 18, 10, 30))
        self.assertEqual(self.offsets.to_wall(utc(2026, 12, 18, 9, 59)), datetime(2026, 12, 18, 10, 59))
        self.assertEqual(self.offsets.to_wall(utc(2026, 12, 18, 10, 1)), datetime(2026, 12, 18, 10, 1))
        # A window across the change covers the DVR's wall times up to 10:59:59, not only to its end's 10:30.
        self.assertEqual(self.offsets.wall_span(utc(2026, 12, 18, 9, 0), utc(2026, 12, 18, 10, 30)),
                         (datetime(2026, 12, 18, 10, 0), datetime(2026, 12, 18, 10, 59, 59)))
        self.assertEqual(self.offsets.spread(), H)

    def test_block_keeps_its_start_clock(self):
        """The block recording when the DVR went back an hour goes on with the
        old clock: 01:36 UTC in it is 02:36 on its index, not 01:36."""
        self.offsets.add(0, H)
        self.offsets.add(utc(2026, 12, 18, 1, 33, 54).timestamp(), timedelta())
        block = Block("177", 1, utc(2026, 12, 18, 0, 6, 6), utc(2026, 12, 18, 1, 36, 34), "",
                      datetime(2026, 12, 18, 1, 6, 6))
        self.assertEqual(block.wall_at(utc(2026, 12, 18, 1, 36)), datetime(2026, 12, 18, 2, 36))


class AccountsTest(unittest.TestCase):
    def test_short_admin_password_signs_in(self):
        folder = tempfile.mkdtemp()
        db = Database(Path(folder) / "t.db")
        try:
            accounts = open_accounts(db)
            self.assertTrue(make_first_admin(accounts, db, "admin", "nimda"))
            self.assertFalse(make_first_admin(accounts, db, "admin", "nimda"))
            _token, user = accounts.sign_in("admin", "nimda", "127.0.0.1", "test")
            self.assertEqual(user["permissions"], ["admin"])
            with self.assertRaises(Refusal):
                accounts.sign_in("admin", "wrong", "127.0.0.1", "test")
        finally:
            db.close()
            shutil.rmtree(folder)


def make_source(path: Path, seconds: int, fmt: str = "matroska") -> None:
    """A camera-like recording: full-range 4:2:0 at 20 fps, G.711 audio at 8 kHz, a title tag."""
    audio = ["-c:a", "pcm_mulaw"] if fmt == "matroska" else ["-c:a", "mp2", "-ar", "32000"]
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size=1280x720:rate=20:duration={seconds}", "-f", "lavfi", "-i",
                    f"sine=frequency=440:sample_rate=8000:duration={seconds}", "-c:v", "libx264", "-preset",
                    "ultrafast", "-pix_fmt", "yuvj420p", *audio, "-metadata", "title=Camera 01",
                    "-f", fmt, str(path)], check=True)


def ffprobe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)


class SizeTest(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(media._size(media.Info(2960, 1664, 1, True)), (1920, 1080))
        self.assertEqual(media._size(media.Info(3840, 2160, 1, True)), (1920, 1080))
        self.assertEqual(media._size(media.Info(1280, 720, 1, True)), (1280, 720))
        self.assertEqual(media._size(media.Info(2560, 1920, 1, True)), (1920, 1440))


class MediaTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.folder)

    def test_phone_video_without_metadata(self):
        src = self.folder / "src.mkv"
        make_source(src, 6)
        encoder = asyncio.run(media.pick_encoder(""))
        self.assertEqual(encoder.name, "cpu")
        parts = []
        for n, (start, length) in enumerate(((1.0, 2.0), (3.0, 2.0))):
            dest = self.folder / f"part{n}.mp4"
            asyncio.run(media.encode(encoder, "", src, start, length, dest, lambda _s: None, lambda: False))
            parts.append(dest)
        final = self.folder / "final.mp4"
        asyncio.run(media.join(parts, final, lambda: False))
        # One part is a video as it is (jobs.py): it must be as clean as a joined one.
        for path in (parts[0], final):
            data = path.read_bytes()
            for word in (b"x264", b"Lavf", b"Lavc", b"Camera 01"):
                self.assertNotIn(word, data, (path.name, word))
        info = ffprobe(final)
        video = next(s for s in info["streams"] if s["codec_type"] == "video")
        audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
        self.assertEqual((video["codec_name"], video["profile"], video["pix_fmt"]), ("h264", "High", "yuv420p"))
        self.assertEqual(video.get("color_range"), "tv")
        self.assertEqual((audio["codec_name"], audio["sample_rate"]), ("aac", "48000"))
        self.assertAlmostEqual(float(info["format"]["duration"]), 4.0, delta=0.3)
        # Nothing about where it comes from.
        tags = {k.lower(): v for k, v in info["format"].get("tags", {}).items()}
        self.assertNotIn("title", tags)
        self.assertNotIn("encoder", tags)
        self.assertNotIn("creation_time", tags)
        for stream in info["streams"]:
            # What every MP4 has (a track's generic handler, a zero vendor) and says nothing.
            left = {k: v for k, v in stream.get("tags", {}).items() if v.strip()
                    if not (k == "language" or (k == "handler_name" and v in ("VideoHandler", "SoundHandler"))
                            or (k == "vendor_id" and v == "[0][0][0][0]"))}
            self.assertFalse(left, stream)
        data = final.read_bytes()
        for word in (b"x264", b"Lavf", b"Lavc", b"Camera 01"):
            self.assertNotIn(word, data, word)
        # The index first: it plays while it loads.
        self.assertLess(data.find(b"moov"), data.find(b"mdat"))


class FakeDvr(Dvr):
    """The DVR: one block from 09:00 to 12:00 (UTC) on 2026-12-17, its clock on UTC+1."""

    def __init__(self, config, offsets, source: Path):
        super().__init__(config, offsets)
        self.source = source
        self.zone = H
        self.set_to: list[timedelta] = []
        self.block_start = utc(2026, 12, 17, 9, 0)

    async def clock(self):
        return self.zone, hik_zone(self.zone), "NTP"

    async def set_zone(self, offset):
        self.set_to.append(offset)
        self.zone = offset
        return offset

    async def search(self, track, start, end):
        await self.ensure_offsets()
        first, last = max(start, self.block_start), min(end, self.block_start + 3 * H)
        if last <= first:
            return []
        wall = self.offsets.to_wall(first)
        return [Block("00000000147000000", 1000, first, last, "rtsp://x/?name=00000000147000000&size=1000", wall)]

    async def snapshot(self, channel):
        return b"\xff\xd8 picture"

    async def download(self, block, dest, progress, cancelled):
        shutil.copy(self.source, dest)
        progress(dest.stat().st_size)
        return dest.stat().st_size


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.source = cls.folder / "block.ps"
        # 3 hours would be slow to make: the "block" is 40 s, so only its first 40 s exist.
        make_source(cls.source, 40, fmt="mpeg")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder)

    def setUp(self):
        from fastapi.testclient import TestClient

        from camclips.api.app import create_app
        from camclips.services import build

        self.state = Path(tempfile.mkdtemp())
        config = load({"CAMCLIPS_DVR_HOST": "dvr.invalid", "CAMCLIPS_STATE": str(self.state),
                       "CAMCLIPS_STATIC": str(self.state / "static"), "TZ": "Africa/Casablanca",
                       "CAMCLIPS_ADMIN_USER": "admin", "CAMCLIPS_ADMIN_PASSWORD": "nimda",
                       "CAMCLIPS_VAAPI_DEVICE": ""})
        services = build(config)
        services.dvr = FakeDvr(config, services.offsets, self.source)
        services.jobs.dvr = services.dvr
        services.keeper.dvr = services.dvr
        self.services = services
        self.client = TestClient(create_app(services))
        self.client.__enter__()
        self.page = {"X-Camclips-Page": "1"}

    def tearDown(self):
        self.client.__exit__(None, None, None)
        shutil.rmtree(self.state)

    def sign_in(self):
        answer = self.client.post("/api/v1/auth/login", json={"username": "admin", "password": "nimda"})
        self.assertEqual(answer.status_code, 200, answer.text)

    def test_needs_signing_in(self):
        self.assertEqual(self.client.get("/api/v1/health").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/clips").status_code, 401)

    def test_keeper_sets_dvr_to_morocco(self):
        for _ in range(50):
            if self.services.dvr.set_to:
                break
            time.sleep(0.1)
        self.assertEqual(self.services.dvr.set_to, [timedelta()])
        rows = self.services.offsets.rows()
        self.assertEqual([r[1] for r in rows], [H, timedelta()])

    def test_day_and_refusals(self):
        self.sign_in()
        day = self.client.get("/api/v1/cameras/rooftop/day", params={"date": "2026-12-17"}).json()
        self.assertEqual(day["spans"], [{"start": 9 * 3600, "end": 12 * 3600}])
        self.assertEqual(day["length"], 86400)
        answer = self.client.post("/api/v1/jobs", headers=self.page,
                                  json={"camera": "rooftop", "start": "2026-12-17T09:00:00",
                                        "end": "2026-12-17T10:00:00"})
        self.assertEqual(answer.status_code, 422)
        self.assertIn("at most 30 minutes", answer.json()["detail"])
        future = (datetime.now(timezone.utc) + H).strftime("%Y-%m-%dT%H:%M:%S")
        answer = self.client.post("/api/v1/jobs", headers=self.page,
                                  json={"camera": "rooftop", "start": future, "end": future[:-2] + "59"})
        self.assertEqual(answer.status_code, 422)
        self.assertEqual(self.client.post("/api/v1/jobs", json={"camera": "rooftop", "start": "x", "end": "y"}
                                          ).status_code, 403)  # the page's header is missing

    def test_video_end_to_end(self):
        self.sign_in()
        answer = self.client.post("/api/v1/jobs", headers=self.page,
                                  json={"camera": "rooftop", "start": "2026-12-17T09:00:05",
                                        "end": "2026-12-17T09:00:15"})
        self.assertEqual(answer.status_code, 202, answer.text)
        job_id = answer.json()["id"]
        for _ in range(300):
            job = self.client.get(f"/api/v1/jobs/{job_id}").json()
            if job["state"] not in ("queued", "running"):
                break
            time.sleep(0.2)
        self.assertEqual(job["state"], "done", job)
        clips = self.client.get("/api/v1/clips").json()
        self.assertEqual(len(clips), 1)
        clip = clips[0]
        self.assertEqual(clip["file_name"], "2026-12-17 09-00-05.mp4")
        self.assertAlmostEqual(clip["duration"], 10, delta=0.5)
        got = self.client.get(f"/api/v1/clips/{clip['id']}/video", params={"download": 1})
        self.assertEqual(got.status_code, 200)
        self.assertIn('filename="2026-12-17 09-00-05.mp4"', got.headers["content-disposition"])
        self.assertTrue(got.headers["content-disposition"].startswith("attachment"))
        self.assertEqual(self.client.get(f"/api/v1/clips/{clip['id']}/picture.jpg").status_code, 200)
        # The block was kept: a second video skips the download.
        self.assertEqual(len(list((self.state / "work" / "blocks").glob("*.mkv"))), 1)
        self.assertEqual(self.client.delete(f"/api/v1/clips/{clip['id']}", headers=self.page).status_code, 204)
        self.assertEqual(self.client.get("/api/v1/clips").json(), [])


if __name__ == "__main__":
    unittest.main()
