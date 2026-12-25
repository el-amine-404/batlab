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
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("CAMCLIPS_DVR_HOST", "dvr.invalid")

from camclips import media  # noqa: E402
from batlab_common.accounts import Refusal  # noqa: E402
from camclips.accounts import make_first_admin, open_accounts  # noqa: E402
from camclips.config import load  # noqa: E402
from camclips.db import Database  # noqa: E402
from camclips.dvr import Block, Dvr, DvrError  # noqa: E402
from camclips.pictures import Part, Pictures, live_args  # noqa: E402
from camclips.health import Health  # noqa: E402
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
        self.assertEqual(clock.file_stamp(moment), "2026-12-18-14.30.05")
        self.assertEqual(clock.wall_seconds(moment.timestamp()), moment.timestamp())
        summer = clock.parse_wall("2026-08-01T12:00:00")
        self.assertEqual(summer, utc(2026, 8, 1, 11, 0))  # UTC+1 then
        self.assertEqual(clock.wall_seconds(summer.timestamp()), utc(2026, 8, 1, 12, 0).timestamp())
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

    def test_the_hour_that_happened_twice(self):
        """2026-12-25: the DVR's clock went from 14:58 back to 13:58. Its recordings around that, by its clock."""
        self.offsets.add(0, H)
        self.offsets.add(utc(2026, 12, 25, 13, 58, 10).timestamp(), timedelta())

        def wall(*at):
            return datetime(2026, 12, 25, *at)

        before = (wall(11, 49, 53), wall(14, 29, 13))
        last = (wall(14, 29, 13), wall(14, 58, 12))
        want = [utc(2026, 12, 25, 10, 49, 53), utc(2026, 12, 25, 13, 58, 17), utc(2026, 12, 25, 13, 29, 13)]
        for end, now in ((wall(13, 58, 45), utc(2026, 12, 25, 13, 58, 47)), (wall(14, 20), utc(2026, 12, 25, 14, 20)),
                         (wall(15, 40), utc(2026, 12, 27))):
            for hour in (11, 12, 13, 14, 15):  # whatever is asked about
                near = (utc(2026, 12, 25, hour), utc(2026, 12, 25, hour, 1))
                self.assertEqual(self.offsets.starts([before, (wall(13, 58, 17), end), last], near, now), want)
        # Cut by the search to its window, as the DVR does.
        near = (utc(2026, 12, 25, 15, 20), utc(2026, 12, 25, 15, 21))
        cut = [(wall(14, 15), wall(14, 29, 13)), (wall(14, 15), wall(15, 40)), last]
        self.assertEqual(self.offsets.starts(cut, near, utc(2026, 12, 27)),
                         [utc(2026, 12, 25, 13, 15), utc(2026, 12, 25, 14, 15), utc(2026, 12, 25, 13, 29, 13)])

    def test_when_the_printed_time_was_wrong(self):
        """The DVR on UTC+1 until 2026-12-25 13:58:10 UTC, Morocco on UTC+0 since 2026-09-20 01:00 UTC."""
        clock, change = Clock("Africa/Casablanca"), utc(2026, 12, 25, 13, 58, 10)
        self.offsets.add(0, H)
        start, end = utc(2026, 9, 1).timestamp(), utc(2026, 12, 25, 12).timestamp()
        since = utc(2026, 9, 20, 1).timestamp()
        self.assertEqual(self.offsets.ahead(clock.zone, start, end), [(since, None, H)])
        self.assertIn("(UTC+0). The time printed on the picture is UTC+1, 1 h ahead.",
                      clock.said(utc(2026, 12, 25, 12), self.offsets))
        self.offsets.add(change.timestamp(), timedelta())
        end = utc(2026, 12, 26).timestamp()
        self.assertEqual(self.offsets.ahead(clock.zone, start, end), [(since, change.timestamp(), H)])
        self.assertEqual(self.offsets.ahead(clock.zone, change.timestamp() + 1, end), [])
        self.assertEqual(clock.said(utc(2026, 12, 25, 14), self.offsets), "Recorded 2026-12-25 14:00:00 Morocco time (UTC+0).")

    def test_any_difference_is_said_as_it_is(self):
        clock, moment = Clock("Africa/Casablanca"), utc(2026, 12, 25, 12)
        for minutes, printed, words in ((120, "UTC+2", "2 h ahead"), (-60, "UTC-1", "1 h behind"),
                                        (90, "UTC+1:30", "1 h 30 min ahead"), (7, "UTC+0:07", "7 min ahead")):
            self.offsets.add(0, timedelta(minutes=minutes))
            self.assertEqual(self.offsets.ahead(clock.zone, moment.timestamp(), moment.timestamp() + 9999),
                             [(moment.timestamp(), None, timedelta(minutes=minutes))])
            self.assertIn(f"is {printed}, {words}.", clock.said(moment, self.offsets))
        # Morocco itself moves two hours, the DVR doesn't.
        with mock.patch.object(clock, "zone", timezone(2 * H)):
            self.offsets.add(0, timedelta())
            self.assertIn("(UTC+2). The time printed on the picture is UTC+0, 2 h behind.", clock.said(moment, self.offsets))

    def test_the_clock_is_measured_not_believed(self):
        """The DVR says UTC+0 while its clock shows something else (2026-12-18)."""
        dvr = Dvr(load({"CAMCLIPS_DVR_HOST": "dvr.invalid", "CAMCLIPS_DVR_USER": "u", "CAMCLIPS_DVR_PASSWORD": "p"}), self.offsets)

        def reads(by):
            shows = (datetime.now(timezone.utc) + by).strftime("%Y-%m-%dT%H:%M:%S")
            answer = mock.Mock(content=f"<T><timeMode>NTP</timeMode><localTime>{shows}+00:00</localTime></T>".encode())
            with mock.patch.object(dvr, "_request", mock.AsyncMock(return_value=answer)):
                return asyncio.run(dvr.clock())[0]

        self.assertEqual(reads(2 * H), 2 * H)
        self.offsets.add(0, H)
        self.assertEqual(reads(H - timedelta(seconds=2)), H)
        self.assertEqual(reads(timedelta(minutes=9)), timedelta(minutes=9))
        with self.assertRaises(DvrError):
            reads(-400 * timedelta(days=1))

    def test_the_pictures_say_the_offset(self):
        config = load({"CAMCLIPS_DVR_HOST": "dvr.invalid", "CAMCLIPS_DVR_USER": "u", "CAMCLIPS_DVR_PASSWORD": "p"})
        dvr, put = Dvr(config, self.offsets), []
        own = "<TextOverlay><id>1</id><displayText>Gate</displayText></TextOverlay>"
        state = {c.channel: f'<V><fontSize opt="16*16,32*32">32*32</fontSize><TextOverlayList size="6">{own}</TextOverlayList></V>'
                 for c in config.cameras}

        async def request(method, path, content=b"", **_more):
            channel = int(path.split("/")[-2])
            if method == "PUT":
                state[channel] = content.decode()
                put.append(channel)
            return mock.Mock(content=state[channel].encode())

        with mock.patch.object(dvr, "_request", request):
            for offset, text, writes in ((timedelta(), "UTC+0", 2), (timedelta(), "UTC+0", 2), (2 * H, "UTC+2", 4)):
                asyncio.run(dvr.print_offset(offset))
                self.assertEqual(len(put), writes)
                for said in state.values():
                    self.assertEqual((said.count(f"<displayText>{text}<"), said.count("displayText>UTC")), (1, 1))
                    self.assertIn(own, said)
                    self.assertIn(">32*32<", said)
                    self.assertIn("<id>2</id>", said)

    def test_setting_the_zone_moves_the_clock(self):
        """The DVR's clock only follows its zone at its next sync, asked for by a changed interval; if it doesn't
        follow, the zone is put back."""
        config = load({"CAMCLIPS_DVR_HOST": "dvr.invalid", "CAMCLIPS_DVR_USER": "u", "CAMCLIPS_DVR_PASSWORD": "p"})
        for follows in (True, False):
            state = {"zone": H, "clock": H, "every": "60"}

            async def request(_method, path, content=b"", **_more):
                said = content.decode()
                if "ntpServers" in path and said:
                    every = said.split("<synchronizeInterval>")[1].split("<")[0]
                    if every != state["every"] and follows:
                        state["clock"] = state["zone"]
                    state["every"] = every
                elif said:
                    state["zone"] = timedelta() if "CST+0:00:00" in said else H
                if "ntpServers" in path:
                    body = f"<L><synchronizeInterval>{state['every']}</synchronizeInterval></L>"
                else:
                    now = (datetime.now(timezone.utc) + state["clock"]).strftime("%Y-%m-%dT%H:%M:%S")
                    sign = "+01:00" if state["zone"] else "+00:00"
                    body = f"<T><timeMode>NTP</timeMode><localTime>{now}{sign}</localTime><timeZone>x</timeZone></T>"
                return mock.Mock(content=body.encode())

            async def run():
                dvr = Dvr(config, self.offsets)
                with mock.patch.object(dvr, "_request", request), mock.patch("camclips.dvr.asyncio.sleep", mock.AsyncMock()):
                    return await dvr.set_zone(timedelta())

            self.assertEqual(asyncio.run(run()), timedelta() if follows else H)
            want = timedelta() if follows else H
            self.assertEqual(state, {"zone": want, "clock": want, "every": "60"})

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


def tags_of(info: dict) -> dict:
    """What an MP4 says beyond what every one has (a track's generic handler, a zero vendor)."""
    found = {k.lower(): v for k, v in info["format"].get("tags", {}).items()
             if k not in ("major_brand", "minor_version", "compatible_brands")}
    for stream in info["streams"]:
        found |= {k: v for k, v in stream.get("tags", {}).items() if v.strip()
                  if not (k == "language" or (k == "handler_name" and v in ("VideoHandler", "SoundHandler"))
                          or (k == "vendor_id" and v == "[0][0][0][0]"))}
    return found


class SizeTest(unittest.TestCase):
    def test_sizes(self):
        rooftop, street = media.Info(2960, 1664, 1, "hevc"), media.Info(3840, 2160, 1, "hevc")
        self.assertEqual([media._size(rooftop, q) for q in ("full", "hd", "sd")],
                         [(2960, 1664), (1920, 1080), (640, 360)])
        self.assertEqual([media._size(street, q) for q in ("full", "hd", "sd")],
                         [(3840, 2160), (1920, 1080), (640, 360)])
        self.assertEqual(media._size(media.Info(1280, 720, 1, "h264"), "hd"), (1280, 720))
        self.assertEqual(media._size(media.Info(2560, 1920, 1, "h264"), "hd"), (1920, 1440))


class MediaTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.folder)

    def clean(self, path: Path) -> dict:
        """Its probe, once sure it says nothing about where it comes from."""
        data = path.read_bytes()
        for word in (b"x264", b"x265", b"Lavf", b"Lavc", b"Camera 01"):
            self.assertNotIn(word, data, (path.name, word))
        # The index first: it plays while it loads.
        self.assertLess(data.find(b"moov"), data.find(b"mdat"))
        info = ffprobe(path)
        self.assertFalse(tags_of(info), path.name)
        self.assertEqual([s["codec_type"] for s in info["streams"]], ["video"])
        return info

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
        self.clean(parts[0])
        info = self.clean(final)
        video = info["streams"][0]
        self.assertEqual((video["codec_name"], video["profile"], video["pix_fmt"]), ("h264", "High", "yuv420p"))
        self.assertEqual(video.get("color_range"), "tv")
        self.assertAlmostEqual(float(info["format"]["duration"]), 4.0, delta=0.3)

    def test_original(self):
        """The DVR's H.265 copied: from the key frame before, to the second asked, and as clean."""
        src = self.folder / "src.mkv"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=size=320x180:rate=20:duration=8", "-c:v", "libx265", "-preset", "ultrafast",
                        "-x265-params", "keyint=20:min-keyint=20:scenecut=0:open-gop=0:bframes=0:info=0:log-level=none", "-metadata",
                        "title=Camera 01", str(src)], check=True)
        parts = [self.folder / "a.mp4", self.folder / "b.mp4"]
        for path, start in zip(parts, (2.5, 5.0)):
            asyncio.run(media.cut(src, start, 2.0, path, lambda _s: None, lambda: False))
            info = self.clean(path)
            self.assertEqual(info["streams"][0]["codec_tag_string"], "hvc1")
            self.assertGreaterEqual(float(info["format"]["duration"]), 1.95)
            self.assertLessEqual(float(info["format"]["duration"]), 3.15)
        final = self.folder / "final.mp4"
        asyncio.run(media.join(parts, final, lambda: False, {"title": "Rooftop, 2026-12-23 12:43:40",
                                                            "creation_time": "2026-12-23T12:43:40Z"}))
        info = ffprobe(final)
        self.assertEqual(info["format"]["tags"]["title"], "Rooftop, 2026-12-23 12:43:40")
        self.assertIn("2026-12-23T12:43:40", info["format"]["tags"]["creation_time"])
        # Every picture decodes.
        said = subprocess.run(["ffmpeg", "-v", "error", "-i", str(final), "-f", "null", "-"], capture_output=True)
        self.assertEqual((said.returncode, said.stderr), (0, b""))

    def test_photo_says_when(self):
        src = self.folder / "src.mkv"
        make_source(src, 1)
        for png in (False, True):
            plain = asyncio.run(media.frame(str(src), None, png))
            for word in (b"Lavc", b"Exif", b"eXIf"):
                self.assertNotIn(word, plain)
            said = media.with_exif(plain, datetime(2026, 12, 23, 12, 43, 40), "Rooftop")
            path = self.folder / ("p.png" if png else "p.jpg")
            path.write_bytes(said)
            tags = json.loads(subprocess.run(
                ["ffprobe", "-v", "error", "-show_frames", "-of", "json", str(path)],
                check=True, capture_output=True, text=True).stdout)["frames"][0].get("tags", {})
            if not png:  # ffmpeg reads a PNG's only since 7.1
                self.assertEqual(tags.get("DateTimeOriginal"), "2026:12:23 12:43:40")
                self.assertEqual(tags.get("ImageDescription"), "Rooftop")
                path.write_bytes(media.with_exif(plain, datetime(2026, 12, 23, 12, 43, 40, tzinfo=timezone.utc), "Rooftop", "UTC+1."))
                tags = json.loads(subprocess.run(
                    ["ffprobe", "-v", "error", "-show_frames", "-of", "json", str(path)],
                    check=True, capture_output=True, text=True).stdout)["frames"][0]["tags"]
                self.assertEqual((tags["DateTimeOriginal"], tags["ImageDescription"]), ("2026:12:23 12:43:40", "Rooftop. UTC+1."))
                self.assertIn("+00:00", str(tags))


BITS = 11


def numbered(path: Path, seconds: int) -> None:
    """A recording that shows its own second, as black and white columns: bit n of it is column n."""
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"nullsrc=size={BITS * 16}x32:rate=4:duration={seconds},format=gray,"
                    "geq=lum='if(mod(floor(floor(T)/pow(2,floor(X/16))),2),255,0)',scale=iw*4:ih*4:flags=neighbor,"
                    # Pictures big enough to have a packet, so a time, each, as the cameras' do.
                    "noise=alls=40,format=yuvj420p", "-c:v", "libx264", "-preset", "ultrafast", "-g", "4", "-sc_threshold", "0", "-f", "mpegts",
                    str(path)], check=True)


def seconds_shown(video: Path) -> list[int]:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"scale={BITS}:1:flags=area,format=gray",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    return [sum((raw[at + bit] > 127) << bit for bit in range(BITS)) for at in range(0, len(raw), BITS)]


class PhotosTest(unittest.TestCase):
    """Every second of a recording has its photo, and it is that second's."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        config = load({"CAMCLIPS_DVR_HOST": "dvr.invalid", "CAMCLIPS_STATE": str(self.folder),
                       "CAMCLIPS_VAAPI_DEVICE": ""})
        self.db = Database(config.database)
        self.length = 1323  # two whole parts and a bit
        self.source = self.folder / "block.ps"
        numbered(self.source, self.length)
        dvr = FakeDvr(config, Offsets(self.db), self.source)
        self.pictures = Pictures(config, dvr, Clock("Africa/Casablanca"), None, lambda: None, lambda: False)
        self.camera = config.cameras[0]

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.folder)

    def test_no_second_is_missing(self):
        start = utc(2026, 12, 17, 9)
        block = Block("1", 1000, start, start + timedelta(seconds=self.length), "rtsp://x", datetime(2026, 12, 17, 10))
        first, last = int(start.timestamp()), int(start.timestamp()) + self.length
        self.assertEqual(asyncio.run(self.pictures._block(self.camera, block)), self.length)
        store = self.pictures.store
        parts = store.between("rooftop", first, last)
        self.assertEqual([(p.start - first, p.length) for p in parts], [(0, 600), (600, 600), (1200, 123)])
        self.assertEqual(store.spans("rooftop"), [(first, last)])
        shown = []
        for part in parts:
            seconds = seconds_shown(store.path("rooftop", part))
            self.assertLessEqual(len(seconds) - part.length, 2)
            shown += seconds[:part.length]
            strip = ffprobe(store.path("rooftop", part, ".jpg"))["streams"][0]
            self.assertEqual((strip["width"], strip["height"]), (1920, 108))
        # The page asks for photo n to see second n.
        self.assertEqual(shown, list(range(self.length)))

        # A restart finds them again; the DVR losing the day removes them.
        store.read()
        self.assertEqual(store.between("rooftop", first, last), parts)
        live = Part(first + 60, 60, live=True)
        for name in ("a.mp4", "a.jpg"):
            (self.folder / name).write_bytes(b"x")
        store.add("rooftop", live, self.folder / "a.mp4", self.folder / "a.jpg")
        self.assertEqual(store.between("rooftop", first, last), parts)  # the final ones win
        store.tidy("rooftop", first + 600)
        self.assertEqual(store.between("rooftop", first, last), parts[1:])
        store.tidy("rooftop", last)
        self.assertEqual(list(store.folder.glob("rooftop/*")), [])

    def test_live(self):
        """What is being recorded has its photos a minute later."""
        async def run():
            task = asyncio.create_task(self.pictures._live_run(self.camera, "source"))
            await asyncio.wait_for(task, 60)

        # A file instead of the camera: it comes at once, so the photos are dated by the file.
        def args(_source, folder):
            made = live_args(str(self.source), folder)
            for option in ("-rtsp_transport", "-timeout", "-allowed_media_types", "-use_wallclock_as_timestamps"):
                at = made.index(option)
                del made[at:at + 2]
            made[made.index("-i"):made.index("-i")] = ["-readrate", "150", "-itsoffset", "1766700000"]
            return made

        with mock.patch("camclips.pictures.live_args", args), mock.patch("time.time", lambda: 1766700000 + 5000):
            asyncio.run(run())
        parts = sorted(self.pictures.store._parts["rooftop"])
        self.assertGreater(len(parts), 3)
        for n, part in enumerate(parts):
            self.assertTrue(part.live)
            self.assertAlmostEqual(part.start, 1766700000 + 60 * n - 1, delta=2)
            self.assertEqual(seconds_shown(self.pictures.store.path("rooftop", part)),
                             list(range(60 * n, 60 * n + 60)))


class HealthTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.db = Database(Path(self.folder) / "t.db")
        self.config = load({"CAMCLIPS_DVR_HOST": "dvr.invalid", "CAMCLIPS_DVR_USER": "u", "CAMCLIPS_DVR_PASSWORD": "p"})
        self.dvr = mock.Mock(without_video=mock.AsyncMock(return_value={3, 4}), search=mock.AsyncMock(),
                             disks=mock.AsyncMock(return_value={1: "ok"}),
                             smart=mock.AsyncMock(return_value={"ok": True, "counts": {5: 0, 9: 104016}}))
        self.told, self.now = [], 1798214400.0
        for patch in (mock.patch("camclips.health.time.time", lambda: self.now),
                      mock.patch("camclips.health.notify.send", self.send)):
            patch.start()
            self.addCleanup(patch.stop)
        self.works = True
        self.health = self.fresh()

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.folder)

    def fresh(self):
        return Health(self.config, self.db, self.dvr, Clock("Africa/Casablanca"), notify_url="http://x", tag="cameras")

    def send(self, _url, title, body, _tag, kind):
        if not self.works:
            raise OSError("Apprise is down")
        self.told.append((title, kind, body))

    def look(self, kind, times=1):
        for _ in range(times):
            asyncio.run(self.health.look(kind, getattr(self.health, kind)))
            self.now += 60
        told, self.told = self.told, []
        return told

    def test_no_video(self):
        self.assertEqual(self.look("video", 5), [])  # the inputs without a camera are nobody's
        self.dvr.without_video.return_value = {2, 3, 4}
        self.assertEqual(self.look("video", 2), [])
        self.dvr.without_video.return_value = {3, 4}  # a flicker
        self.assertEqual(self.look("video"), [])
        self.dvr.without_video.return_value = {2, 3, 4}
        told = self.look("video", 30)
        self.assertEqual([t[:2] for t in told], [("No video from Street", "failure")])
        self.assertIn("input 2 of the DVR", told[0][2])
        self.dvr.without_video.side_effect = DvrError("off")  # no answer: neither over nor new
        self.assertEqual(self.look("video", 5), [])
        self.dvr.without_video.side_effect = None
        self.health = self.fresh()  # a restart
        self.assertEqual(self.look("video", 5), [])
        self.now += 24 * 3600
        self.assertEqual(len(self.look("video", 5)), 1)
        self.dvr.without_video.return_value = {3, 4}
        told = self.look("video", 3)
        self.assertEqual([t[:2] for t in told], [("Video is back from Street", "success")])
        self.assertIn("25 h", told[0][2])

    def test_a_message_that_failed_goes_out_later(self):
        self.dvr.without_video.return_value, self.works = {1, 2}, False
        self.assertEqual(self.look("video", 5), [])
        self.works = True
        self.assertEqual([t[0] for t in self.look("video", 5)], ["No video from Rooftop, Street"])

    def test_recording_stopped(self):
        now = datetime.now(timezone.utc)
        going = [Block("1", 1, now - H, now, "", datetime(2026, 12, 25))]
        self.dvr.search.return_value = going
        self.assertEqual(self.look("recording", 4), [])
        self.dvr.search.side_effect = lambda track, *_a: going if track == self.config.cameras[0].track else []
        told = self.look("recording", 6)
        self.assertEqual([t[:2] for t in told], [("The DVR stopped recording Street", "failure")])
        self.assertIn(Clock("Africa/Casablanca").wall(now)[11:16], told[0][2])
        self.dvr.search.side_effect = None
        self.assertEqual([t[0] for t in self.look("recording", 3)], ["The DVR records Street again"])

    def test_no_camera_no_recording_is_one_problem(self):
        self.dvr.without_video.return_value, self.dvr.search.return_value = {1, 2}, []
        self.look("video", 3)
        self.assertEqual(self.look("recording", 5), [])

    def test_disk(self):
        self.assertEqual(self.look("disk", 4) + self.look("smart", 4), [])
        self.dvr.disks.return_value = {1: "error"}
        self.assertIn("error", self.look("disk", 6)[0][2])
        self.dvr.disks.return_value = {1: "ok"}
        self.assertEqual([t[0] for t in self.look("disk", 2)], ["The DVR's disk is fine again"])
        self.dvr.smart.return_value = {"ok": True, "counts": {5: 8, 197: 0}}
        told = self.look("smart", 6)
        self.assertEqual([t[0] for t in told], ["The DVR's disk is failing"])
        self.assertIn("8 replaced sectors", told[0][2])
        self.dvr.smart.return_value = {"ok": True, "counts": {5: 40, 197: 0}}  # worse: with the next day's message
        self.assertEqual(self.look("smart", 4), [])
        self.now += 24 * 3600
        self.assertIn("40 replaced sectors", self.look("smart", 2)[0][2])
        self.dvr.disks.return_value = {}
        self.assertIn("no disk", self.look("disk", 3)[0][2])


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

    async def print_offset(self, offset):
        self.printed = offset

    async def search(self, track, start, end, pages=200):
        await self.ensure_offsets()
        first, last = max(start, self.block_start), min(end, self.block_start + 3 * H)
        if last <= first:
            return []
        wall = self.offsets.to_wall(first)
        return [Block("00000000147000000", 1000, first, last, "rtsp://x/?name=00000000147000000&size=1000", wall)]

    async def earliest(self, track):
        return self.block_start

    def rtsp(self, track, wall):
        return str(self.source)

    def live(self, channel, sub):
        return str(self.source)

    async def stream(self, block):
        yield self.source.read_bytes()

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
        services.player.dvr = services.dvr
        services.archive.dvr = services.dvr
        services.pictures.dvr = services.dvr
        services.pictures._live = services.pictures._past = self.nothing
        self.services = services
        self.client = TestClient(create_app(services))
        self.client.__enter__()
        self.page = {"X-Camclips-Page": "1"}

    async def nothing(self, *_):
        pass

    def tearDown(self):
        self.client.__exit__(None, None, None)
        shutil.rmtree(self.state)

    def sign_in(self):
        answer = self.client.post("/api/v1/auth/login", json={"username": "admin", "password": "nimda"})
        self.assertEqual(answer.status_code, 200, answer.text)

    def test_needs_signing_in(self):
        self.assertEqual(self.client.get("/api/v1/health").status_code, 200)
        self.assertEqual(self.client.head("/api/v1/health").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/clips").status_code, 401)

    def test_keeper_sets_dvr_to_morocco(self):
        for _ in range(50):
            if self.services.dvr.set_to:
                break
            time.sleep(0.1)
        self.assertEqual(self.services.dvr.set_to, [timedelta()])
        rows = self.services.offsets.rows()
        self.assertEqual([r[1] for r in rows], [H, timedelta()])
        self.assertEqual(self.services.dvr.printed, timedelta())

    def ask(self, start, end, camera="rooftop", **more):
        return self.client.post("/api/v1/jobs", headers=self.page, json={
            "camera": camera, "parts": [{"start": start, "end": end}], **more})

    def test_refusals(self):
        self.sign_in()
        answer = self.ask("2026-12-17T07:00:00", "2026-12-17T11:00:01")
        self.assertEqual(answer.status_code, 422)
        self.assertIn("at most 4 h", answer.json()["detail"])
        answer = self.ask("2026-12-17T10:00:00", "2026-12-17T10:00:00")
        self.assertEqual(answer.json()["detail"], "The end must be after the start.")
        future = (datetime.now(timezone.utc) + H).strftime("%Y-%m-%dT%H:%M:%S")
        self.assertEqual(self.ask("2026-12-17T10:00:00", future).status_code, 422)
        self.assertEqual(self.ask("x", "y").status_code, 422)
        self.assertEqual(self.client.post("/api/v1/jobs", json={}).status_code, 403)  # the page's header is missing

    def test_timeline(self):
        self.sign_in()
        nine = 1797498000  # 2026-12-17 09:00
        got = self.client.get("/api/v1/timeline").json()
        self.assertEqual(got["cameras"][0], {
            "id": "rooftop", "first": nine, "recorded": [[nine, nine + 10800]], "ready": [],
            "days": [{"date": "2026-12-17", "recorded": 10800, "ready": 0}]})
        store = self.services.pictures.store
        for name in ("a.mp4", "a.jpg"):
            (self.state / name).write_bytes(b"x" * 10)
        store.add("rooftop", Part(nine + 60, 600), self.state / "a.mp4", self.state / "a.jpg")
        got = self.client.get("/api/v1/timeline").json()["cameras"][0]
        self.assertEqual((got["ready"], got["days"][0]["ready"]), ([[nine + 60, nine + 660]], 600))
        parts = self.client.get("/api/v1/cameras/rooftop/parts", params={"date": "2026-12-17"}).json()
        self.assertEqual(parts, [{"name": f"{nine + 60}-600", "start": nine + 60, "length": 600}])
        base = "/api/v1/cameras/rooftop/parts"
        self.assertEqual(self.client.get(f"{base}/{nine + 60}-600.mp4").content, b"x" * 10)
        self.assertEqual(self.client.get(f"{base}/{nine + 60}-600.jpg").status_code, 200)
        for name in (f"{nine}-600.mp4", "..%2F..%2Fcamclips.mp4", "x.db"):
            self.assertIn(self.client.get(f"{base}/{name}").status_code, (404, 422), name)

    def test_photo_of_a_moment(self):
        self.sign_in()
        url = "/api/v1/cameras/rooftop/photo"
        got = self.client.get(url, params={"at": "2026-12-17T09:00:20"})
        self.assertEqual((got.status_code, got.content[:2]), (200, b"\xff\xd8"))
        self.assertEqual(got.headers["content-disposition"], 'attachment; filename="photo.jpg"')
        got = self.client.get(url, params={"at": "2026-12-17T09:00:20", "quality": "png", "named": True})
        self.assertIn('"rooftop-2026-12-17-09.00.20.png"', got.headers["content-disposition"])
        self.assertIn(b"2026:12:17 09:00:20", got.content)
        small = self.client.get("/api/v1/cameras/rooftop/frame.jpg", params={"at": "2026-12-17T09:00:20"})
        self.assertEqual(small.status_code, 200)
        self.assertEqual(self.client.get(url, params={"at": "2026-12-17T08:00:00"}).status_code, 404)

    def test_camera_model(self):
        self.sign_in()
        self.assertEqual(self.client.put("/api/v1/cameras/street/model", headers=self.page,
                                         json={"model": " DS-2CE16 "}).status_code, 204)
        self.assertEqual(self.services.db.one("SELECT model FROM cameras WHERE id='street'")["model"], "DS-2CE16")

    def play(self, at, viewer="viewer-one", quality="sd"):
        return self.client.post("/api/v1/play", headers=self.page,
                                json={"viewer": viewer, "camera": "rooftop", "at": at, "quality": quality})

    def test_watching(self):
        self.sign_in()
        self.assertEqual(self.play("2026-12-17T08:00:00").status_code, 422)  # nothing recorded
        answer = self.play("2026-12-17T09:30:00")
        self.assertEqual(answer.status_code, 200, answer.text)
        first = answer.json()
        self.assertEqual(first["until"], "2026-12-17T10:30:00")
        text = self.client.get(first["url"]).text
        self.assertEqual(text.count("#EXT-X-PROGRAM-DATE-TIME"), 1)
        folder = first["url"].rsplit("/", 1)[0]
        if "#EXT-X-MEDIA-SEQUENCE:0\n" in text:
            self.assertIn("#EXT-X-PROGRAM-DATE-TIME:2026-12-17T09:30:00.000Z", text)
        init = self.client.get(f"{folder}/init.mp4")
        self.assertEqual(init.status_code, 200)
        self.assertIn(b"avc1", init.content)
        for name in ("log", "..%2Flog", "index.m3u8.tmp"):
            self.assertEqual(self.client.get(f"{folder}/{name}").status_code, 404, name)
        # Another moment replaces it; leaving ends it, and leaves nothing on the disk.
        second = self.play("2026-12-17T10:00:00").json()
        self.assertEqual(self.client.get(first["url"]).status_code, 404)
        self.assertEqual(self.client.get(second["url"]).status_code, 200)
        self.assertEqual(self.play("2026-12-17T10:00:00", "viewer-two").status_code, 200)
        for viewer in ("viewer-four", "viewer-five"):
            self.assertEqual(self.play("2026-12-17T10:00:00", viewer).status_code, 200)
        crowd = self.play("2026-12-17T10:00:00", "viewer-three")
        self.assertEqual(crowd.status_code, 422)
        self.assertIn("watching already", crowd.json()["detail"])
        # A page closed without a word gives its place up.
        self.services.player.sessions["viewer-one"].seen -= 7
        self.assertEqual(self.play("2026-12-17T10:00:00", "viewer-three").status_code, 200)
        self.assertEqual(self.client.get(second["url"]).status_code, 404)
        for viewer in ("viewer-two", "viewer-three", "viewer-four", "viewer-five"):
            self.assertEqual(self.client.delete(f"/api/v1/play/{viewer}", headers=self.page).status_code, 204)
        self.assertEqual(self.client.get(second["url"]).status_code, 404)
        self.assertEqual(list((self.state / "play").iterdir()), [])

    def test_watching_now(self):
        self.sign_in()
        for quality in ("sd", "full"):
            got = self.client.post("/api/v1/play", headers=self.page,
                                   json={"viewer": "viewer-one", "camera": "street", "quality": quality})
            self.assertEqual(got.status_code, 200, got.text)
            self.assertIsNone(got.json()["until"])
            text = self.client.get(got.json()["url"]).text
            shown = datetime.fromisoformat(text.split("DATE-TIME:")[1].split()[0])
            self.assertLess(abs((datetime.now(timezone.utc) - shown).total_seconds()), 60)
        self.client.delete("/api/v1/play/viewer-one", headers=self.page)

    def test_live_without_end(self):
        """One MP4, picture by picture; only the main streams make the photos wait."""
        self.sign_in()
        player = self.services.player
        for quality in ("sd", "full"):
            url = f"/api/v1/cameras/street/live.mp4?viewer=viewer-one&quality={quality}"
            with self.client.stream("GET", url) as got:
                self.assertEqual(got.status_code, 200)
                self.assertEqual(got.headers["content-type"], "video/mp4")
                data = b"".join(got.iter_bytes())
            self.assertIn(b"avcC", data[:4000])
            self.assertGreater(data.count(b"moof"), 5)
            self.assertEqual(player.lives, {})
        self.assertEqual(self.client.get("/api/v1/cameras/street/live.mp4?viewer=x").status_code, 422)
        module = __import__("camclips.player", fromlist=["Live"])
        for heavy in (False, True):
            player.lives = {"v": module.Live("v", heavy, None)}
            self.assertEqual(player.watched(), heavy)
        player.lives = {}

    def test_live_joins_the_feed(self):
        """Who watches live joins the reader there is, from the last key picture; the DVR isn't asked."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source = Path(folder.name) / "feed.ts"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x192:rate=12:duration=6", "-c:v",
                        "libx264", "-pix_fmt", "yuv420p", "-g", "12", "-bf", "0", "-f", "mpegts", "-mpegts_flags",
                        "+pat_pmt_at_frames", str(source)], check=True)
        data, player = source.read_bytes(), self.services.player

        async def run():
            feed = player.feeds["street"]
            self.assertFalse(feed.fresh)
            for n in range(0, len(data) // 2, 1000):  # never cut where the packets are
                feed.push(data[n:n + 1000])
            self.assertTrue(feed.fresh)
            self.assertLess(len(feed._recent), len(data) // 4)
            half = len(range(0, len(data) // 2, 1000)) * 1000
            got = b""
            with mock.patch.object(self.services.dvr, "live", side_effect=AssertionError):
                async def rest():
                    await asyncio.sleep(0.2)
                    feed.push(data[half:])
                    await asyncio.sleep(0.2)
                    feed.end()
                other = asyncio.create_task(rest())
                async for piece in await player.live("viewer-one", self.services.camera("street"), "sd"):
                    got += piece
                await other
            self.assertGreater(got.count(b"moof"), 30)
            self.assertFalse(feed.fresh or feed._viewers or player.lives)

        asyncio.run(run())

    def test_who_leaves_live_leaves_nothing_running(self):
        """The page closed: the server cancels the answer, again at each wait, as Starlette does."""
        import anyio
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source = Path(folder.name) / "feed.ts"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x192:rate=12:duration=6", "-c:v",
                        "libx264", "-pix_fmt", "yuv420p", "-g", "12", "-bf", "0", "-f", "mpegts", "-mpegts_flags",
                        "+pat_pmt_at_frames", str(source)], check=True)
        player = self.services.player

        async def run():
            feed = player.feeds["street"]
            feed.push(source.read_bytes())
            feed._recent = bytearray(source.read_bytes())
            pieces = await player.live("viewer-one", self.services.camera("street"), "sd")
            proc = player.lives["viewer-one"].proc

            async def watch():
                async for _ in pieces:
                    pass

            async with anyio.create_task_group() as group:
                group.start_soon(watch)
                await asyncio.sleep(0.5)
                self.assertIsNone(proc.returncode)
                group.cancel_scope.cancel()
            await asyncio.wait_for(proc.wait(), 2)
            await asyncio.sleep(0.1)
            self.assertFalse(player.lives or feed._viewers)

        asyncio.run(run())

    def test_watching_what_is_being_recorded(self):
        self.services.dvr.block_start = datetime.now(timezone.utc) - H
        asyncio.run(self.services.dvr.ensure_offsets())
        newest = datetime.now(timezone.utc) - timedelta(seconds=30)
        moment = newest - timedelta(minutes=1)
        _wall, until = asyncio.run(self.services.player._stretch(self.services.camera("rooftop"), moment, newest))
        self.assertEqual(until, moment + H)

    def finished(self, job_id):
        for _ in range(300):
            job = self.client.get(f"/api/v1/jobs/{job_id}").json()
            if job["state"] not in ("queued", "running"):
                return job
            time.sleep(0.2)
        self.fail(job)

    def test_video_end_to_end(self):
        self.sign_in()
        answer = self.client.post("/api/v1/jobs", headers=self.page, json={
            "camera": "rooftop", "quality": "sd", "named": True,
            "parts": [{"start": "2026-12-17T09:00:05", "end": "2026-12-17T09:00:10"},
                      {"start": "2026-12-17T09:00:20", "end": "2026-12-17T09:00:25"}]})
        self.assertEqual(answer.status_code, 202, answer.text)
        job = self.finished(answer.json()["id"])
        self.assertEqual(job["state"], "done", job)
        [clip] = self.client.get("/api/v1/clips").json()
        self.assertEqual((clip["file_name"], clip["width"], clip["quality"], clip["downloads"], clip["watchable"]),
                         ("rooftop-2026-12-17-09.00.05.mp4", 640, "sd", 0, True))
        self.assertAlmostEqual(clip["duration"], 10, delta=0.5)
        self.assertAlmostEqual((clip["expires_at"] - clip["created_at"]) / 86400, 30, delta=0.1)
        url = f"/api/v1/clips/{clip['id']}/video"
        got = self.client.get(url, params={"download": 1})
        self.assertEqual(got.status_code, 200)
        self.assertIn(f'filename="{clip["file_name"]}"', got.headers["content-disposition"])
        self.assertTrue(got.headers["content-disposition"].startswith("attachment"))
        # Watching isn't downloading, nor is the rest of a download.
        self.client.get(url)
        self.client.get(url, params={"download": 1}, headers={"Range": "bytes=100-"})
        self.assertEqual(self.client.get("/api/v1/clips").json()[0]["downloads"], 1)
        self.assertEqual(self.client.get(f"/api/v1/clips/{clip['id']}/picture.jpg").status_code, 200)
        # The block was kept: a second video skips the download.
        self.assertEqual(len(list((self.state / "work" / "blocks").glob("*.mkv"))), 1)

        # The link opens without an account, until the video goes.
        link = self.client.post(f"/api/v1/clips/{clip['id']}/link", headers=self.page).json()["path"]
        self.assertGreaterEqual(len(link), 32)
        self.assertEqual(self.client.post(f"/api/v1/clips/{clip['id']}/link", headers=self.page).json()["path"], link)
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/v1/clips").status_code, 401)
        page = self.client.get(link)
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("Rooftop", page.text)
        self.assertEqual(self.client.get(f"{link}/video", params={"download": 1}).status_code, 200)
        self.assertEqual(self.client.get(f"{link}/picture.jpg").status_code, 200)
        for wrong in ("/s/x", "/s/None", "/s/x/video", "/s/x/picture.jpg"):
            self.assertEqual(self.client.get(wrong).status_code, 404, wrong)
        self.sign_in()
        self.assertEqual(self.client.get("/api/v1/clips").json()[0]["downloads"], 2)
        self.assertEqual(self.client.delete(f"/api/v1/clips/{clip['id']}", headers=self.page).status_code, 204)
        self.assertEqual(self.client.get("/api/v1/clips").json(), [])
        self.assertEqual(self.client.get(link).status_code, 404)
        self.assertEqual(self.client.get(f"{link}/video").status_code, 404)

    def test_original_and_its_copy_for_watching(self):
        self.sign_in()
        job = self.finished(self.ask("2026-12-17T09:00:05", "2026-12-17T09:00:15").json()["id"])
        self.assertEqual(job["state"], "done", job)
        [clip] = self.client.get("/api/v1/clips").json()
        self.assertEqual((clip["quality"], clip["width"], clip["file_name"]),
                         ("original", 1280, f"video-{clip['id'][:6]}.mp4"))
        # The test's recording is H.264; the DVR's is H.265.
        self.services.db.run("UPDATE clips SET codec='hevc'")
        job = self.client.post(f"/api/v1/clips/{clip['id']}/watchable", headers=self.page).json()
        self.assertEqual(self.finished(job["id"])["state"], "done")
        self.assertTrue(self.client.get("/api/v1/clips").json()[0]["watchable"])
        url = f"/api/v1/clips/{clip['id']}/video"
        self.assertNotEqual(self.client.get(url, params={"converted": 1}).content, self.client.get(url).content)
        self.client.delete(f"/api/v1/clips/{clip['id']}", headers=self.page)
        self.assertEqual(list((self.state / "clips").iterdir()), [])

    def test_old_videos_move(self):
        old, new = self.state / "old", self.services.clips
        old.mkdir()
        (old / "abc.mp4").write_bytes(b"x")
        new.move_from(old)
        self.assertEqual((new.video("abc").read_bytes(), old.exists()), (b"x", False))


class CrowdedTest(unittest.TestCase):
    def test_play_asks_again(self):
        """The DVR refusing for lack of bandwidth isn't said at once: it is asked again, three times in all."""
        from camclips import player as module

        asked = []

        class Busy(module.Player):
            def __init__(self, refusals):
                self.sessions, self.lives, self.refusals = {}, {}, refusals

            async def _play(self, *_):
                asked.append(1)
                if len(asked) <= self.refusals:
                    raise module.Crowded("busy")
                return "playing"

        with mock.patch.object(module, "CROWDED_WAITS", (0, 0)):
            self.assertEqual(asyncio.run(Busy(2).play("v", None, None, "sd")), "playing")
            self.assertEqual(len(asked), 3)
            asked.clear()
            with self.assertRaises(module.Crowded):
                asyncio.run(Busy(9).play("v", None, None, "sd"))
            self.assertEqual(len(asked), 3)


if __name__ == "__main__":
    unittest.main()


class WaitTest(unittest.TestCase):
    def test_waits_when_hot_or_watched(self):
        from types import SimpleNamespace

        from camclips import pictures as module

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        watched = [False]
        photos = module.Pictures(SimpleNamespace(pictures_dir=Path(folder.name), hot=80), None, None, None, None,
                                 lambda: watched[0])
        photos.asked = -1e9
        for degrees, expected in ((80, None), (81, "hot"), (None, None)):
            photos._felt = (-1e9, False)
            with mock.patch.object(module, "heat", return_value=degrees):
                self.assertEqual(photos._wait_for(), expected)
        watched[0] = True
        self.assertEqual(photos._wait_for(), "watching")
