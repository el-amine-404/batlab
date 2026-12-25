"""python -m unittest discover -s tests (in the image, see docs/music.md)."""

import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import outbound, seed  # noqa: E402
from app.catalog import match  # noqa: E402
from app.db import Database  # noqa: E402
from app.integrations import Integrations, Invalid  # noqa: E402
from app.services import TYPES, Context, Update  # noqa: E402
from app.services.aurral import from_activity  # noqa: E402
from app.tracker.engine import Engine  # noqa: E402
from app.tracker.store import Requests  # noqa: E402


class Titles(unittest.TestCase):
    def test_upload_words_go(self):
        self.assertEqual(match.clean("Levitating (Official Music Video)", "Dua Lipa"), ("Levitating", None))
        self.assertEqual(match.clean("PIRATE [4K] | Stormy", "Stormy"), ("PIRATE", None))

    def test_artist_in_title_is_the_credit(self):
        self.assertEqual(match.clean("Bulin 47 X Kevin Wai - Dame Hombro (Video Oficial)", "Bulin 47 Oficial"),
                         ("Dame Hombro", "Bulin 47 X Kevin Wai"))

    def test_a_dash_inside_a_title_stays(self):
        self.assertEqual(match.clean("Love - Live at Wembley", "Some Band")[0], "Love - Live at Wembley")

    def test_channel_suffixes(self):
        self.assertEqual(match.channel_artist("DuaLipaVEVO"), "DuaLipa")
        self.assertEqual(match.channel_artist("Bulin 47 Oficial"), "Bulin 47")
        self.assertEqual(match.channel_artist("Stormy - Topic"), "Stormy")


class YouTubeLists(unittest.TestCase):
    def test_a_length_read_as_the_artist(self):
        from app.catalog import youtube

        video = youtube.to_video({"videoId": "1Iprh25owE8", "title": "Night Paradox",
                                  "artists": [{"name": "3 min 42 sec", "id": None}], "views": "Vaelissed"})
        self.assertEqual((video.artist, video.duration, video.views), ("Vaelissed", 222, None))


def _song(title, artist, seconds, video_id="x", kind="song"):
    return {"resultType": kind, "videoId": video_id, "title": title, "artists": [{"name": artist}],
            "duration_seconds": seconds}


class Matching(unittest.TestCase):
    def test_the_original_over_a_version(self):
        results = [_song("Patient Zero (Piano Version)", "Taylor Swift", 227, "piano"),
                   _song("Patient Zero", "Taylor Swift", 226, "original"),
                   _song("Patient Zero (Acoustic Version)", "Taylor Swift", 236, "acoustic")]
        self.assertEqual(match.best_audio("Patient Zero", "Taylor Swift", 312, results)["videoId"], "original")

    def test_another_artist_is_never_it(self):
        results = [_song("Patient Zero", "Luna Rae", 226)]
        self.assertIsNone(match.best_audio("Patient Zero", "Taylor Swift", 230, results))

    def test_a_short_film_holds_its_song(self):
        results = [_song("Thriller", "Michael Jackson", 357, "song")]
        self.assertEqual(match.best_audio("Thriller", "Michael Jackson", 822, results)["videoId"], "song")

    def test_a_song_longer_than_its_video_is_another(self):
        results = [_song("Intro", "Someone", 400)]
        self.assertIsNone(match.best_audio("Intro", "Someone", 120, results))

    def test_the_official_video_first(self):
        results = [{"videoId": "fan", "title": "Levitating", "artists": [{"name": "Dua Lipa"}],
                    "duration_seconds": 230, "videoType": "MUSIC_VIDEO_TYPE_UGC"},
                   {"videoId": "omv", "title": "Levitating (Official Video)", "artists": [{"name": "Dua Lipa"}],
                    "duration_seconds": 231, "videoType": "MUSIC_VIDEO_TYPE_OMV"}]
        self.assertEqual(match.best_video("Levitating", "Dua Lipa", 229, results)["videoId"], "omv")


def _video(title, source="youtube", released=None, explicit=False, youtube_id=None):
    from app.catalog.models import ArtistRef, Video

    return Video(id=f"{source[:2]}:{title}", source=source, title=title, artist="Shakira",
                 artists=[ArtistRef(name="Shakira")], released=released, explicit=explicit,
                 youtube_id=youtube_id)


class ArtistDates(unittest.TestCase):
    def test_apple_dates_the_same_take_only(self):
        from app.catalog.service import _with_apple

        youtube = [_video("Hips Don't Lie (feat. Wyclef Jean)"), _video("The Making of 'Dai Dai'"),
                   _video("Agua (Live from LMYNL World Tour)")]
        apple = [_video("Hips Don't Lie", "apple", "2006-02-01"), _video("Dai Dai", "apple", "2026-05-23"),
                 _video("AGUA", "apple", "2026-09-17"), _video("Hips Don't Lie", "apple", "2025-11-21")]
        merged = _with_apple(youtube, apple)
        self.assertEqual([v.released for v in merged[:3]], ["2006-02-01", None, None])
        self.assertEqual([v.title for v in merged[3:]], ["Dai Dai", "AGUA"])


class Versions(unittest.TestCase):
    def test_labels(self):
        from app.catalog.service import _label

        self.assertEqual(_label("Gnarly (Clean Edit)", False), "Clean")
        self.assertEqual(_label("Gnarly", True), "Explicit")
        self.assertEqual(_label("Gnarly (Ice Spice Remix)", True), "Remix")
        self.assertEqual(_label("Gnarly (Dance Practice)", False), "Dance Practice")
        self.assertEqual(_label("Gnarly", False), "Original")

    def test_same_song_same_artist_only(self):
        from app.catalog.models import VideoDetail
        from app.catalog.service import _versions

        detail = VideoDetail(id="yt:mv", source="youtube", youtube_id="mv", title="Gnarly (Clean Edit)",
                             artist="KATSEYE", artists=[])
        results = [_song("Gnarly", "KATSEYE", 138, "explicit"), _song("Gnarly (Clean Edit)", "KATSEYE", 138, "clean"),
                   _song("Gnarly", "Someone Else", 140, "cover"), _song("Gnarly Night", "KATSEYE", 140, "other")]
        results[0]["isExplicit"] = True
        found = _versions(results, "song", "Gnarly", detail)
        self.assertEqual([(v.youtube_id, v.label) for v in found], [("explicit", "Explicit"), ("clean", "Clean")])


class Pages(unittest.TestCase):
    def test_pages_count_what_is_shown(self):
        from app.catalog.models import Shelf

        # The routes module opens clipseerr's database: a throwaway one.
        os.environ.setdefault("CLIPSEERR_STATE", tempfile.mkdtemp())
        import importlib

        routes = importlib.import_module("app.routes.catalog")

        shelf = Shelf(id="s", title="S", source="youtube", items=[_video(f"v{i}", explicit=i % 2 == 0)
                                                                    for i in range(10)], total=10)
        with mock.patch.object(routes, "settings", lambda: {"hide_explicit": True}):
            page = asyncio.run(routes._page(shelf, limit=3, offset=3))
        self.assertEqual((page.total, [v.title for v in page.items]), (5, ["v7", "v9"]))


class Sorting(unittest.TestCase):
    def test_a_list_sorts_whole_before_its_pages(self):
        os.environ.setdefault("CLIPSEERR_STATE", tempfile.mkdtemp())
        import importlib

        routes = importlib.import_module("app.routes.catalog")
        videos = [_video("b"), _video("C"), _video("a")]
        for video, views in zip(videos, ("2.1K", "1.2M", None)):
            video.views = views
        self.assertEqual([v.title for v in asyncio.run(routes._sorted(videos, "title"))], ["a", "b", "C"])
        # Most viewed first; a count YouTube didn't give, last.
        self.assertEqual([v.title for v in asyncio.run(routes._sorted(videos, "views"))], ["C", "b", "a"])
        self.assertEqual([v.title for v in asyncio.run(routes._sorted(videos, "default"))], ["b", "C", "a"])


class Previews(unittest.TestCase):
    def test_clip_starts_a_third_in_without_running_short(self):
        from app.catalog import preview

        self.assertEqual(preview.start_of(None), 0.0)
        self.assertEqual(preview.start_of(18), 0.0)
        self.assertEqual(preview.start_of(180), 60.0)
        self.assertEqual(preview.start_of(30), 10.0)
        self.assertEqual(preview.start_of(400), 133.3)

    def test_ffmpeg_complaint_without_addresses(self):
        from app.catalog import preview

        said = b"[https @ 0x1] HTTP error 403 Forbidden\nhttps://rr1.googlevideo.com/videoplayback?x=1: Server returned 403\n"
        self.assertEqual(preview._quiet(said), "[https @ 0x1] HTTP error 403 Forbidden / <stream> Server returned 403")

    def test_least_recently_played_clips_pruned_first(self):
        from app.catalog import preview

        folder = Path(tempfile.mkdtemp())
        for i, name in enumerate(("old", "mid", "new")):
            clip = folder / f"{name}.mp4"
            clip.write_bytes(b"x" * 100)
            os.utime(clip, (1000 + i, 1000 + i))
        preview.prune(folder, 250)
        self.assertEqual(sorted(p.stem for p in folder.glob("*.mp4")), ["mid", "new"])

    def test_failure_tried_both_ways_then_not_again_at_once(self):
        from app.catalog import preview

        reader = _Reader()
        clips = preview.Clips(Path(tempfile.mkdtemp()), reader)
        with _cutting(_broken):
            for _ in range(2):
                with self.assertRaises(LookupError):
                    asyncio.run(clips.get("aaaaaaaaaaa"))
        self.assertEqual(reader.asked, [("aaaaaaaaaaa", "light"), ("aaaaaaaaaaa", "full")])

    def test_newest_card_goes_first(self):
        from app.catalog import preview

        async def run():
            gate, order = preview.NewestFirst(1), []

            async def card(name):
                async with gate:
                    order.append(name)
                    await asyncio.sleep(0)

            async with gate:
                cards = [asyncio.create_task(card(n)) for n in "abcd"]
                await asyncio.sleep(0)
                cards[3].cancel()
                await asyncio.sleep(0)
            await asyncio.gather(*cards, return_exceptions=True)
            # The place is free again.
            await asyncio.wait_for(card("e"), 1)
            return order

        self.assertEqual(asyncio.run(run()), ["c", "b", "a", "e"])

    def test_a_card_left_costs_nothing(self):
        from app.catalog import preview

        reader = _Reader()
        stopped = []

        async def slow(found, out):
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                stopped.append(out.stem)
                raise

        async def run():
            clips = preview.Clips(Path(tempfile.mkdtemp()), reader)
            clips.AT_ONCE, clips.BUDGET = 2, 4
            with _cutting(slow):
                # Forty cards passed over: two begin, the others wait, then all are left.
                cards = [asyncio.create_task(clips.get(f"{n:011d}")) for n in range(40)]
                two = [asyncio.create_task(clips.get("0" * 11)) for _ in range(2)]
                await asyncio.sleep(0.05)
                for card in cards:
                    card.cancel()
                await asyncio.gather(*cards, return_exceptions=True)
                await asyncio.sleep(0.05)
                # The first is still wanted by two others: not stopped.
                self.assertEqual((len(clips._cutting), len(clips._started)), (1, 2))
                for task in two:
                    task.cancel()
                await asyncio.gather(*two, return_exceptions=True)
                await asyncio.sleep(0.05)
            self.assertEqual((clips._cutting, clips._waiting, clips._gate._free), ({}, {}, 2))
            self.assertEqual(len(reader.asked), 2)
            self.assertEqual(len(stopped), 2)
            with _cutting(_made):
                self.assertTrue((await clips.get("a" * 11)).exists())

        asyncio.run(run())

    def test_a_command_left_is_killed(self):
        from app.catalog import preview

        async def run():
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                await preview._run("sleep", "30", timeout=0.1)
            self.assertLess(time.monotonic() - started, 5)

        asyncio.run(run())

    def test_a_clip_that_stopped_half_way_is_refused(self):
        import subprocess

        from app.catalog import preview

        folder = Path(tempfile.mkdtemp())

        def clip(name, picture, sound):
            out = folder / name
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-t", str(picture), "-i", "color=s=64x36:r=5",
                            "-f", "lavfi", "-t", str(sound), "-i", "anullsrc", "-c:v", "mpeg4", out], check=True)
            return out

        self.assertTrue(asyncio.run(preview._whole(clip("whole.mp4", 15, 15), 15)))
        self.assertFalse(asyncio.run(preview._whole(clip("sound.mp4", 15, 2), 15)))
        self.assertFalse(asyncio.run(preview._whole(clip("picture.mp4", 2, 15), 15)))
        (folder / "no.mp4").write_bytes(b"x")
        self.assertFalse(asyncio.run(preview._whole(folder / "no.mp4", 15)))


class _Reader:
    """reader.py's, without YouTube: remembers what it was asked."""

    def __init__(self):
        self.asked = []

    async def read(self, youtube_id, way="light", admit=None, fresh=False):
        if admit:
            admit()
        self.asked.append((youtube_id, way))
        return {"duration": 200, "streams": [], "board": None}


async def _broken(found, out):
    raise RuntimeError("no clip")


async def _made(found, out):
    out.write_bytes(b"clip")


def _cutting(cut):
    return mock.patch("app.catalog.preview.cut", cut)


class VideoReader(unittest.TestCase):
    """The helper yt-dlp runs in, played here by a few lines of Python."""

    HELPER = """
import json, os, sys, time
for line in sys.stdin:
    q = json.loads(line)
    if q["id"] == "dies": sys.exit(1)
    if q["id"] == "hangs": time.sleep(60)
    if q["id"] == "bot": a = {"error": "Sign in to confirm you\u2019re not a bot."}
    elif q["id"].startswith("private"): a = {"error": "Private video."}
    elif q["id"].startswith("bad"): a = {"error": "Unable to extract"}
    elif q["id"] == "age": a = {"error": "Sign in to confirm your age."}
    else: a = {"duration": 1, "streams": [], "board": None, "pid": os.getpid()}
    print(json.dumps(a), flush=True)
"""

    def reading(self, scenario):
        from app.catalog import reader

        async def run():
            r = reader.Reader([sys.executable, "-c", self.HELPER])
            try:
                return await scenario(r, reader)
            finally:
                await r.close()

        return asyncio.run(run())

    def test_one_helper_answers_many_and_is_replaced(self):
        async def scenario(r, _):
            r.READS = 2
            return [a["pid"] for a in await asyncio.gather(*(r.read(v) for v in "abc"))]

        first, second, third = self.reading(scenario)
        self.assertEqual(first, second)
        self.assertNotEqual(second, third)

    def test_an_answer_is_kept_a_while(self):
        async def scenario(r, _):
            r.READS = 1
            return (await r.read("a"))["pid"], (await r.read("a"))["pid"], (await r.read("a", "full"))["pid"]

        first, kept, asked = self.reading(scenario)
        self.assertEqual(first, kept)
        self.assertNotEqual(kept, asked)

    def test_a_dead_or_hung_helper_fails_one_video_only(self):
        async def scenario(r, _):
            r.TIMEOUT = {"light": 1}
            for bad in ("dies", "hangs"):
                with self.assertRaises(LookupError):
                    await r.read(bad)
                r.TIMEOUT = {"light": 10}
                self.assertEqual((await r.read(f"after {bad}"))["duration"], 1)
                r.TIMEOUT = {"light": 1}

        self.reading(scenario)

    def test_an_idle_helper_ends(self):
        async def scenario(r, _):
            r.IDLE = 0.05
            await r.read("a")
            helper = r._helper
            await asyncio.wait_for(helper.wait(), 5)
            self.assertIsNone(r._helper)

        self.reading(scenario)

    def test_whoever_leaves_does_not_stop_the_helper(self):
        async def scenario(r, _):
            pid = (await r.read("first"))["pid"]
            counted = []
            left, waiting = (asyncio.create_task(r.read(v, admit=lambda v=v: counted.append(v)))
                             for v in ("left", "never begun"))
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            left.cancel()
            waiting.cancel()
            await asyncio.gather(left, waiting, return_exceptions=True)
            self.assertEqual(counted, ["left"])
            self.assertEqual((await r.read("next"))["pid"], pid)
            self.assertIn(("left", "light"), r._kept)
            self.assertNotIn("never begun", r._kept)

        self.reading(scenario)

    def test_browsing_starts_the_helper_once(self):
        async def scenario(r, _):
            r.wake()
            r.wake()
            await r._waking
            helper = r._helper
            self.assertIsNotNone(helper)
            r.wake()
            self.assertEqual((await r.read("a"))["pid"], helper.pid)
            # Ended a moment ago: not started again at once by every page asked for.
            await r.close()
            r.wake()
            self.assertFalse(r._one.locked() or r._helper)
            self.assertTrue(r._waking.done())

        self.reading(scenario)

    def test_the_bot_check_leaves_youtube_alone_but_an_age_limit_does_not(self):
        async def scenario(r, reader):
            with self.assertRaises(LookupError):
                await r.read("age")
            await r.read("a")
            with self.assertRaises(reader.Busy):
                await r.read("bot")
            with self.assertRaises(reader.Busy):
                await r.read("b")
            # What is known already is still answered.
            self.assertEqual((await r.read("a"))["duration"], 1)

        self.reading(scenario)

    def test_a_refused_visitor_is_replaced_and_a_good_one_kept(self):
        from app.catalog import reader

        made = []

        class Session:
            def __init__(self):
                made.append(self)
                self.number = len(made)

            def extract_info(self, url, download):
                return {"visitor": self.number}

            def close(self):
                pass

        with mock.patch.object(reader, "refused", lambda info: info["visitor"] < 3):
            visitor = reader.Visitor(Session)
            self.assertEqual([visitor.read("a")["visitor"], visitor.read("b")["visitor"]], [3, 3])
        with mock.patch.object(reader, "refused", lambda info: True), self.assertRaises(LookupError):
            visitor.read("c")

    def test_only_a_403_further_in_means_refused(self):
        import urllib.error

        from app.catalog import reader

        info = {"requested_formats": [{"url": "http://x/", "filesize": 1000}]}
        for answer, refused in ((urllib.error.HTTPError("", 403, "", {}, None), True),
                                (urllib.error.HTTPError("", 503, "", {}, None), False),
                                (TimeoutError(), False)):
            with mock.patch("urllib.request.urlopen", side_effect=answer) as asked:
                self.assertEqual(reader.refused(info), refused)
            self.assertEqual(asked.call_args[0][0].headers["Range"], "bytes=600-601")
        self.assertFalse(reader.refused({"requested_formats": [{"url": "http://x/"}]}))

    def test_only_what_is_used_is_answered(self):
        from app.catalog import reader

        found = reader.digest({
            "duration": 9, "title": "x",
            "requested_formats": [{"url": "u", "http_headers": {"Accept": "a", "User-Agent": "b"}}],
            "formats": [{"format_note": "storyboard", "format_id": f"sb{i}", "width": i, "height": 1, "columns": 3,
                         "rows": 3, "fps": 1, "fragments": [{"url": f"s{i}"}]} for i in (1, 0)]})
        self.assertEqual(found["streams"], [{"url": "u", "headers": {"User-Agent": "b"}}])
        self.assertEqual((found["board"]["width"], found["board"]["sheets"]), (0, ["s0"]))
        self.assertIsNone(reader.digest({"duration": 9})["board"])

    def test_the_one_file_a_browser_plays(self):
        from app.catalog import reader

        def fmt(height, ext="mp4", protocol="https", audio="mp4a", url="https://x/v?expire=1700&k=1"):
            return {"url": url, "height": height, "ext": ext, "protocol": protocol, "vcodec": "avc1", "acodec": audio}

        found = reader.digest({"formats": [fmt(360), fmt(1080, audio="none"), fmt(720, protocol="m3u8_native"),
                                           fmt(480, ext="webm"), fmt(144)]})["single"]
        self.assertEqual((found["height"], found["expires_at"]), (360, 1700))
        self.assertIsNone(reader.digest({"formats": [fmt(1080, audio="none")]})["single"])

    def test_a_full_answer_serves_both_ways_unless_a_fresh_one_is_asked(self):
        async def scenario(r, _):
            r.READS = 1
            asked = [("a", "full", False), ("a", "light", False), ("a", "full", False), ("a", "full", True)]
            return [(await r.read(v, way, fresh=fresh))["pid"] for v, way, fresh in asked]

        first, light, full, fresh = self.reading(scenario)
        self.assertEqual((first, first), (light, full))
        self.assertNotEqual(first, fresh)

    def test_one_file_the_quick_way_then_the_full_one(self):
        from app.catalog import reader

        async def scenario(r, _):
            asked = []

            async def read(youtube_id, way, fresh=False):
                asked.append(way)
                if youtube_id == "private":
                    raise LookupError("Private video")
                if way == "single" and youtube_id != "quick":
                    raise LookupError("no such format")
                return {"single": {"url": way}}

            r.read = read
            self.assertEqual((await r.single("quick"))["url"], "single")
            self.assertEqual((await r.single("slow"))["url"], "full")
            with self.assertRaises(LookupError):
                await r.single("private")
            self.assertEqual(asked, ["single", "single", "full", "single"])
            self.assertIsNone(reader.GONE.search("Requested format is not available. Use --list-formats"))

        self.reading(scenario)

    def test_failures_of_several_videos_are_a_trouble_private_ones_are_not(self):
        async def scenario(r, _):
            told = []
            r.on_trouble = lambda key, *_: told.append(key)
            r.TROUBLE, r.TIMEOUT = 2, {"light": 10}
            for v in ("age", "private1", "private2", "bad1"):
                with self.assertRaises(LookupError):
                    await r.read(v)
            await r.read("fine")
            with self.assertRaises(LookupError):
                await r.read("bad2")
            self.assertEqual(told, [])
            with self.assertRaises(LookupError):
                await r.read("bad3")
            self.assertEqual(told, ["reader"])

        self.reading(scenario)


class TroublesTold(unittest.TestCase):
    def setUp(self):
        from app import troubles

        self.sent = []
        self.db = Database(Path(tempfile.mkdtemp()) / "t.db")
        self.addCleanup(self.db.close)
        self.make = lambda send=None: troubles.Troubles(
            self.db, url="http://x/notify/y", tag="alerts", version="1.2.3",
            send=send or (lambda url, title, body, **more: self.sent.append((title, body, more["tag"]))))

    def run_with(self, *steps, send=None):
        async def run():
            t = self.make(send)
            for step in steps:
                step(t)
            await t.drain()

        asyncio.run(run())

    def test_told_once_a_day_even_after_a_restart(self):
        bug = lambda t: t.tell("k", "The server had an error", {"Error": "boom"})
        self.run_with(bug, bug)
        self.run_with(bug)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][0], "The server had an error")
        self.assertIn("**Version** 1.2.3", self.sent[0][1])

    def test_only_when_sure_and_never_a_flood(self):
        self.run_with(*[lambda t: t.tell("k", "s", {}, sure=3)] * 2)
        self.assertEqual(self.sent, [])
        self.run_with(*[lambda t, n=n: t.tell(f"k{n}", "s", {}) for n in range(40)])
        self.assertEqual(len(self.sent), 10)

    def test_one_video_is_not_a_trouble_several_are(self):
        self.run_with(*[lambda t: t.unplayed("a", "A", "why")] * 5, lambda t: t.unplayed("b", "B", "why"))
        self.assertEqual(self.sent, [])
        self.run_with(*[lambda t, v=v: t.unplayed(v, v.upper(), "why") for v in "abc"])
        self.assertIn("**Videos** A, B, C", self.sent[0][1])

    def test_no_address_key_nor_mention_goes_out(self):
        from app.troubles import clean

        self.assertEqual(clean("GET https://r1.googlevideo.com/videoplayback?sig=SECRET failed\n@everyone"),
                         "GET https://r1.googlevideo.com/videoplayback failed (at)everyone")

    def test_not_sent_is_tried_again_next_time(self):
        def down(*_, **__):
            raise RuntimeError("Apprise is down")

        bug = lambda t: t.tell("k", "s", {})
        self.run_with(bug, send=down)
        self.run_with(bug)
        self.assertEqual(len(self.sent), 1)


class HdStream(unittest.TestCase):
    """YouTube's files handed on as HLS, against a YouTube made here."""

    @staticmethod
    def file(parts, version=0, pad=0):
        import struct

        sidx = struct.pack(">BxxxII", version, 1, 1000) + struct.pack(">QQ" if version else ">II", 0, 0)
        sidx += struct.pack(">HH", 0, len(parts)) + b"".join(struct.pack(">III", len(p), 5000, 0) for p in parts)
        moov = b"m" * (20 + pad)
        return (struct.pack(">I4s", 8 + len(moov), b"moov") + moov + struct.pack(">I4s", 8 + len(sidx), b"sidx") + sidx
                + b"".join(parts))

    def setUp(self):
        import httpx

        from app.catalog import hd

        self.hd = hd
        self.parts = [bytes([n]) * (700_000 + n) for n in range(4)]
        self.data = self.file(self.parts)
        self.bad, self.asked, self.reads = set(), [], []

        def youtube(request):
            start, end = map(int, request.headers["range"].removeprefix("bytes=").split("-"))
            self.asked.append(end - start + 1)
            if request.url.path in self.bad:
                return httpx.Response(403)
            piece = self.data[start:end + 1]
            return httpx.Response(206, stream=Arrives(piece),
                                  headers={"Content-Range": f"bytes {start}-{start + len(piece) - 1}/{len(self.data)}"})

        test = self
        self.cut = []

        class Arrives(httpx.AsyncByteStream):
            """An answer that comes bit by bit; one of those in cut stops short."""

            def __init__(self, data):
                self.data = data

            async def __aiter__(self):
                for at in range(0, len(self.data), 65536):
                    if at and test.cut:
                        test.cut.pop()
                        raise httpx.ReadError("cut off")
                    yield self.data[at:at + 65536]

        class Reads:
            async def read(self, youtube_id, way, admit=None, fresh=False):
                test.reads.append(fresh)
                n = len(test.reads)
                return {"tracks": [{"id": name, "height": h, "width": h * 2, "fps": 24, "codec": "c", "rate": 100.5, "size": 9,
                                    "url": f"https://yt/{n}/{name}?expire={int(time.time()) + 9999}", "headers": {}}
                                   for name, h in (("137", 1080), ("134", 360), ("140", 0))]}

        self.make = lambda: hd.Hd(Reads(), httpx.AsyncClient(transport=httpx.MockTransport(youtube)))

    def test_the_lists(self):
        async def run():
            h = self.make()
            return await h.master("v"), await h.playlist("v", "134")

        qualities, one = asyncio.run(run())
        self.assertLess(qualities.index("134.m3u8"), qualities.index("137.m3u8"))
        self.assertIn('URI="140.m3u8"', qualities)
        begin = len(self.data) - sum(map(len, self.parts))
        self.assertIn(f"#EXT-X-BYTERANGE:700000@{begin}\n134.mp4", one)
        self.assertIn(f"#EXT-X-BYTERANGE:700001@{begin + 700000}\n", one)
        self.assertIn("#EXT-X-TARGETDURATION:6", one)
        self.assertEqual(self.reads, [False])

    def test_an_index_of_either_kind_even_far_in(self):
        for version, pad in ((1, 0), (0, 200_000)):
            data = self.file([b"x" * 50], version, pad)
            found = self.hd.index(data)
            self.assertEqual((data[found.begin:], found.parts), (b"x" * 50, [(50, 5.0)]))
            if pad:
                self.assertGreater(self.hd.index(data[:65536]), pad)
        with self.assertRaises(LookupError):
            self.hd.index(b"\0\0\0\x08free")

    def test_the_bytes_in_pieces_and_past_a_refused_address(self):
        async def run():
            h = self.make()
            last, size, pieces = await h.read("v", "134", 10, 2_500_000)
            got = b""
            async for piece in pieces:
                got += piece
                # Half way through, YouTube stops taking the address.
                if not self.bad:
                    self.bad.add("/1/134")
                    h._videos["v"].read_at -= 60
            return last, size, got

        last, size, got = asyncio.run(run())
        self.assertEqual((last, size), (2_500_000, len(self.data)))
        self.assertEqual(got, self.data[10:2_500_001])
        self.assertLessEqual(max(self.asked), self.hd.PIECE)
        self.assertEqual(self.reads, [False, True])

    def test_an_answer_cut_off_goes_on_from_there(self):
        async def run():
            _, _, pieces = await self.make().read("v", "134", 0, None)
            self.cut += [1, 1]
            return b"".join([piece async for piece in pieces])

        self.assertEqual(asyncio.run(run()), self.data)

    def test_refused_for_good_ends_soon(self):
        self.bad = {f"/{n}/134" for n in range(9)}
        with self.assertRaises(LookupError):
            asyncio.run(self.make().read("v", "134", 0, None))
        self.assertLessEqual(len(self.reads), 2)

    def test_which_files_are_handed_on(self):
        from app.catalog import reader

        def fmt(name, height, vcodec="avc1.4d", acodec="none", tbr=100, **more):
            return {"format_id": name, "url": "https://x", "protocol": "https", "height": height, "width": height and height * 2,
                    "vcodec": vcodec, "acodec": acodec, "tbr": tbr, **more}

        found = reader._tracks({"formats": [
            fmt("134", 360), fmt("134b", 360, tbr=200), fmt("137", 1080), fmt("400", 1440, "av01"), fmt("264", 1440), fmt("18", 360, acodec="mp4a"),
            fmt("140", None, "none", "mp4a.40.2"), fmt("140-1", None, "none", "mp4a.40.2", 200, language_preference=-5),
            fmt("251", None, "none", "opus")]})
        self.assertEqual([(t["id"], t["height"]) for t in found], [("134b", 360), ("137", 1080), ("140", 0)])


class PreviewRelay(unittest.TestCase):
    """ffmpeg's open reads, asked of a YouTube that refuses more than a piece at once."""

    def test_reads_served_whole_from_pieces(self):
        import http.server
        import re
        import threading
        import urllib.request

        from app.catalog import preview

        data = bytes(range(256)) * 12_000  # about 3 MB
        asked = []

        class YouTube(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                start, end = map(int, re.match(r"bytes=(\d+)-(\d+)", self.headers["Range"]).groups())
                asked.append(end - start + 1)
                if end - start + 1 > preview.PIECE:
                    self.send_error(403)
                    return
                end = min(end, len(data) - 1)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                self.send_header("Content-Length", str(end - start + 1))
                self.end_headers()
                self.wfile.write(data[start:end + 1])

        upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), YouTube)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        name = "test-stream"
        preview.STREAMS[name] = (f"http://127.0.0.1:{upstream.server_address[1]}/v", {})
        relay = f"http://127.0.0.1:{preview._relay_port()}/{name}"
        try:
            for rng, want in ((None, data), ("bytes=1500000-", data[1500000:]),
                              ("bytes=10-2500000", data[10:2500001])):
                headers = {"Range": rng} if rng else {}
                got = urllib.request.urlopen(urllib.request.Request(relay, headers=headers), timeout=10).read()
                self.assertEqual(got, want, rng)
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(relay.replace(name, "unknown"), timeout=10)
        finally:
            preview.STREAMS.pop(name, None)
            upstream.shutdown()
        self.assertLessEqual(max(asked), preview.PIECE)


class PreviewBudget(unittest.TestCase):
    def test_new_clips_stop_at_the_budget_but_cut_ones_are_served(self):
        from app.catalog import preview

        clips = preview.Clips(Path(tempfile.mkdtemp()), _Reader())
        clips.BUDGET = 2
        with _cutting(_made):
            for vid in ("aaaaaaaaaaa", "bbbbbbbbbbb"):
                asyncio.run(clips.get(vid))
            with self.assertRaises(preview.Busy):
                asyncio.run(clips.get("ccccccccccc"))
            self.assertTrue(asyncio.run(clips.get("aaaaaaaaaaa")).exists())


class HotFeeds(unittest.TestCase):
    def test_a_json_feed_gives_its_real_songs(self):
        import httpx

        from app.cache import Cache
        from app.catalog import verdicts
        from app.catalog.service import Catalog

        body = {"version": "https://jsonfeed.org/version/1.1", "title": "r/X", "items": [
            # subfeed names its videos…
            {"id": "1", "url": "https://www.reddit.com/1", "title": "Ellize - Mystika - Official Music Video",
             "_subfeed": {"videos": [{"provider": "youtube", "id": "fLCd0tXSLZU"}]}},
            # …any other JSON Feed links to them.
            {"id": "2", "url": "https://www.reddit.com/2", "title": "Crush", "external_url": "https://youtu.be/bbbbbbbbbbb"},
            {"id": "3", "url": "https://www.reddit.com/3", "title": "Not judged yet",
             "external_url": "https://www.youtube.com/watch?v=ccccccccccc"},
            {"id": "4", "url": "https://www.reddit.com/4", "title": "A clip", "external_url": "https://v.redd.it/x"},
            "not an item"]}
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
        judged, told = [], []

        async def judge(youtube_id):
            judged.append(youtube_id)
            return verdicts.Verdict("official", "music_video", "Newer", "Someone", 200, "2026-10-17",
                                    checked_at=time.time())

        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "t.db")
            cache = Cache(db)
            judge_of = verdicts.Verdicts(cache, on_judged=lambda: told.append(True), judge=judge)
            judge_of.keep("fLCd0tXSLZU", verdicts.Verdict("likely", "upload", "Mystika", "Ellize", 180, "2026-10-16",
                                                          checked_at=time.time()))
            judge_of.keep("bbbbbbbbbbb", verdicts.Verdict("unofficial", "upload", "Crush (Cover)", "Fan",
                                                          checked_at=time.time()))

            async def run():
                async with httpx.AsyncClient(transport=transport) as http:
                    catalog = Catalog(cache, http, lambda: {})
                    catalog.verdicts = judge_of
                    first = await catalog._feed("http://subfeed:8830/api/v1/feeds/x/feed.json")
                    await judge_of.drain()
                    return first, await catalog._feed("http://subfeed:8830/api/v1/feeds/x/feed.json")

            first, second = asyncio.run(run())
            db.close()
        self.assertEqual([(v["id"], v["title"], v["artist"], v["released"]) for v in first],
                         [("yt:fLCd0tXSLZU", "Mystika", "Ellize", "2026-10-16")])
        # The one not judged was judged in the background, once, and Hot told.
        self.assertEqual((judged, told), (["ccccccccccc"], [True]))
        self.assertEqual([v["id"] for v in second], ["yt:fLCd0tXSLZU", "yt:ccccccccccc"])

    def test_something_else_than_a_json_feed_fails(self):
        import httpx

        from app.cache import Cache
        from app.catalog.service import Catalog

        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=["no"]))
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "t.db")

            async def run():
                async with httpx.AsyncClient(transport=transport) as http:
                    return await Catalog(Cache(db), http, lambda: {})._feed("http://x/feed.json")

            with self.assertRaises(ValueError):
                asyncio.run(run())
            db.close()


class VerdictRules(unittest.TestCase):
    def test_uploads(self):
        from app.catalog.verdicts import song_of

        self.assertEqual(song_of("Ellize - Mystika - Official Music Video", "Utopia Records"), ("Mystika", "Ellize"))
        self.assertEqual(song_of('Madeline Monet - "PQTG" Official Music Video', "x"), ("PQTG", "Madeline Monet"))
        self.assertEqual(song_of("Frozen (Official Video)", "Suzy Clue VEVO"), ("Frozen", "Suzy Clue"))

    def test_the_artists_own_channel(self):
        from app.catalog.verdicts import song_of

        self.assertEqual(song_of("Tate McRae - Housewife (Official Video)", "Tate McRae", trusted=True),
                         ("Housewife", "Tate McRae"))
        self.assertEqual(song_of("Love - Live at Wembley", "Some Band", trusted=True),
                         ("Love - Live at Wembley", "Some Band"))

    def test_claims(self):
        from app.catalog.verdicts import claims_official

        self.assertTrue(claims_official("Orel - SABRA (video oficial)"))
        self.assertFalse(claims_official("Lulu Liz Cohen - Crush (Cover)"))
        self.assertFalse(claims_official("X - Song (Official Lyric Video)"))
        self.assertFalse(claims_official("Megan Thee Stallion - Tina Tuesday Freestyle"))

    def test_judging(self):
        from app.catalog import verdicts, youtube

        answers = {
            "omv": {"title": "Tate McRae - Housewife (Official Video)", "author": "Tate McRae", "kind": "MUSIC_VIDEO_TYPE_OMV",
                    "seconds": 200, "published": "2026-10-01", "playable": True},
            "upload": {"title": "Orel - SABRA (video oficial)", "author": "Orel Music", "kind": None, "seconds": 180,
                       "published": "2026-10-02", "playable": True},
            "gone": {"title": "", "author": "", "kind": None, "seconds": None, "published": None, "playable": False},
        }

        async def song(region, youtube_id):
            return answers[youtube_id]

        async def search_raw(region, query, kind, limit=10):
            return []

        with mock.patch.object(youtube, "song", song), mock.patch.object(youtube, "search_raw", search_raw):
            found = {key: asyncio.run(verdicts.judge(key)) for key in answers}
        self.assertEqual({k: (v.verdict, v.title, v.artist) for k, v in found.items()},
                         {"omv": ("official", "Housewife", "Tate McRae"), "upload": ("likely", "SABRA", "Orel"),
                          "gone": ("unavailable", None, None)})


class Views(unittest.TestCase):
    def test_views_are_looked_up_once_and_filled_in(self):
        import httpx

        from app.cache import Cache
        from app.catalog import youtube
        from app.catalog.service import Catalog

        asked = []

        async def song(region, youtube_id):
            asked.append(youtube_id)
            if youtube_id == "broken00000":
                raise RuntimeError("no answer")
            return {"views": 1_234_567, "published": "2026-10-01"}

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(youtube, "song", song):
            db = Database(Path(folder) / "t.db")

            async def run():
                async with httpx.AsyncClient() as http:
                    catalog = Catalog(Cache(db), http, lambda: {"region": "US"})
                    first = await catalog.views(["aaaaaaaaaaa", "broken00000"])
                    again = await catalog.views(["aaaaaaaaaaa"])
                    listed = [_video("A", youtube_id="aaaaaaaaaaa"), _video("B", youtube_id="bbbbbbbbbbb")]
                    catalog.known_views(listed)
                    return first, again, [(v.views, v.released) for v in listed]

            first, again, listed = asyncio.run(run())
            db.close()
        both = {"views": {"aaaaaaaaaaa": "1.2M"}, "released": {"aaaaaaaaaaa": "2026-10-01"}}
        self.assertEqual((first, again, listed), (both, both, [("1.2M", "2026-10-01"), (None, None)]))
        self.assertEqual(asked, ["aaaaaaaaaaa", "broken00000"])


class KnownSearch(unittest.TestCase):
    def test_what_was_shown_is_found_by_the_start_of_its_words(self):
        from app.catalog.models import ArtistRef, ArtistSummary, Video
        from app.known import Known

        def video(vid, title, artist, artist_id=None):
            return Video(id=f"yt:{vid}", source="youtube", youtube_id=vid, title=title, artist=artist,
                         artists=[ArtistRef(name=artist, id=artist_id)])

        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "t.db")
            known = Known(db)
            known.saw([video("a", "Soltera", "Shakira", "UCshak"), video("b", "Café con Ron", "Bad Bunny")],
                      [ArtistSummary(id="UCshak", name="Shakira", thumbnail="pic")], list_id="hot")
            # Seen again in a list, the credit alone doesn't take the picture away.
            known.saw([video("a", "Soltera", "Shakira", "UCshak")])
            artists, videos = known.search("shak sol")
            self.assertEqual(([(a.name, a.thumbnail) for a in artists], [v.title for v in videos]),
                             ([("Shakira", "pic")], ["Soltera"]))
            self.assertEqual([v.title for v in known.search("cafe")[1]], ["Café con Ron"])
            self.assertEqual(known.search('"OR*'), ([], []))
            # A title changed: the index follows.
            known.saw([video("b", "Cafe con Ron (Remix)", "Bad Bunny")])
            self.assertEqual([v.title for v in known.search("remix")[1]], ["Cafe con Ron (Remix)"])
            # The same song from Apple: once, as YouTube's; a fan upload's channel isn't an artist.
            known.saw([Video(id="am:1", source="apple", title="Soltera", artist="Shakira", artists=[]),
                       video("c", "Soltera (cover)", "Fan Channel", "UCfan").model_copy(update={"official": False})])
            self.assertEqual([v.id for v in known.search("soltera shakira")[1]], ["yt:a"])
            self.assertEqual(known.search("fan")[0], [])
            self.assertEqual(Known(db).count(), {"videos": 4, "artists": 1})
            db.close()


class Official(unittest.TestCase):
    def test_the_artists_own_channel_is_official(self):
        from app.catalog.models import ArtistRef
        from app.catalog.service import _official

        artists = [ArtistRef(name="aggelina", id="UCanZ2RWpbgoz7VoDBlr6z1w")]
        own = {"kind": "MUSIC_VIDEO_TYPE_UGC", "channel_id": "UCanZ2RWpbgoz7VoDBlr6z1w"}
        fan = {"kind": "MUSIC_VIDEO_TYPE_UGC", "channel_id": "UCsomeoneelse0000000000"}
        label = {"kind": "MUSIC_VIDEO_TYPE_OMV", "channel_id": "UCvevo000000000000000000"}
        self.assertEqual([_official(s, artists) for s in (own, fan, label)], [True, False, True])
        # Her other channel, a VEVO one, an album's track: the artist's own too. A fan's is not.
        other = {"kind": "MUSIC_VIDEO_TYPE_UGC", "channel_id": "UCother00000000000000000", "author": "aggelina"}
        vevo = {"kind": "MUSIC_VIDEO_TYPE_UGC", "channel_id": "UCvevo", "author": "aggelinaVEVO"}
        track = {"kind": "MUSIC_VIDEO_TYPE_ATV", "channel_id": "UCtopic"}
        fan["author"] = "Greek Music Fan"
        self.assertEqual([_official(s, artists) for s in (other, vevo, track, fan)], [True, True, True, False])


class Tags(unittest.TestCase):
    def test_a_video_carries_what_its_badges_say(self):
        from app import tags

        video = _video("Soltera", source="apple", released="2999-01-01", explicit=True)
        video.official, video.genre = False, "Latin"
        self.assertEqual(tags.tags_of(video, "es"),
                         {"explicit", "fan-upload", "apple", "soon", "genre:Latin", "lang:es"})
        self.assertEqual(tags.describe("lang:el")["label"], "Greek")
        self.assertIsNone(tags.describe("lang:xx"))
        self.assertIsNone(tags.describe("nonsense"))


class Language(unittest.TestCase):
    def test_lyrics_say_their_language_when_sure(self):
        from app.catalog import language

        greek = ("Θέλω να φορέσω κάτι που να μη σ' αρέσει, να μη σου αρέσω, να φύγεις μακριά. "
                 "Κάθε βράδυ περιμένω στο παράθυρο, η πόλη κοιμάται και εγώ ακόμα σε σκέφτομαι, "
                 "δεν ξέρω πώς να σε ξεχάσω, πες μου τι να κάνω τώρα.")
        self.assertEqual(language.detect(greek), "el")
        self.assertEqual(language.name("el"), "Greek")
        self.assertIsNone(language.detect("Too short to tell"))


class LibraryFiles(unittest.TestCase):
    def test_files_are_found_and_only_those_handed_over(self):
        from app.libraries.base import FileRef
        from app.libraries.folder import Folder, scan

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Tate McRae - Housewife [DPEodkHzH-s].mp4").write_bytes(b"video" * 10)
            found = scan(root, "videos", library="lib1")
            file = found.files[("yt", "DPEodkHzH-s")][0]
            self.assertEqual((file.library, file.kind, file.size), ("lib1", "video", 50))
            self.assertIn(file, found.files[("video", "housewife", "tatemcrae")])

            async def read(ref):
                chunks, size = await Folder().open(None, {"path": folder}, ref)
                return b"".join([c async for c in chunks]), size

            self.assertEqual(asyncio.run(read(file)), (b"video" * 10, 50))
            outside = FileRef(library="lib1", kind="video", ref="../../etc/passwd", name="passwd")
            with self.assertRaises(OSError):
                asyncio.run(read(outside))


class ListAge(unittest.TestCase):
    def test_a_list_is_as_old_as_its_oldest_part(self):
        from app.cache import Cache, tracking

        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "t.db")
            cache = Cache(db)

            async def value():
                return "x"

            async def run():
                with tracking() as reads:
                    await cache.get("list", value, fresh=600)
                    await cache.get("release-day", value, fresh=365 * 86400)
                return reads

            reads = asyncio.run(run())
            db.close()
        # The year-long release day doesn't count; the list does.
        self.assertEqual(len(reads), 1)


class Credit(unittest.TestCase):
    def test_the_fullest_credit_of_the_same_artists(self):
        from app.catalog.service import _fuller_credit

        self.assertEqual(_fuller_credit("bludnymph", "Jayelle & bludnymph", "Jayelle & bludnymph"),
                         "Jayelle & bludnymph")
        # Another song's credit, however long, is not this one's.
        self.assertEqual(_fuller_credit("Tate McRae", None, "Luna Rae & Someone"), "Tate McRae")


class Libraries(unittest.TestCase):
    def test_a_folder_of_music_videos(self):
        from app.libraries.folder import scan

        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "Tate McRae"
            folder.mkdir()
            (folder / "Tate McRae - Housewife (Official Video) [DPEodkHzH-s].mp4").touch()
            (folder / "Blue Moon.mkv").touch()
            (folder / "cover.jpg").touch()
            found = scan(Path(root), "videos")
        self.assertEqual(found.videos, {"DPEodkHzH-s"})
        self.assertEqual(found.video_songs, {("housewife", "tatemcrae"), ("bluemoon", "tatemcrae")})
        self.assertEqual(found.songs, set())

    def test_marks(self):
        from app.libraries import LibraryIndex, Snapshot

        index = LibraryIndex(None, None)
        snapshot = Snapshot()
        snapshot.add_song("Gnarly", "KATSEYE")
        snapshot.add_video("Housewife", "Tate McRae", "DPEodkHzH-s")
        index._snapshot = snapshot
        self.assertEqual(index.held("x", "Gnarly (Clean Edit)", "KATSEYE & Ice Spice"), ["audio"])
        self.assertEqual(index.held("DPEodkHzH-s", "Housewife (Live)", "Someone"), ["video"])
        self.assertEqual(index.held("other", "Housewife", "Tate McRae"), ["video"])
        self.assertEqual(index.held("other", "Gnarly Night", "KATSEYE"), [])


class LyricsChoice(unittest.TestCase):
    def test_the_right_take_timed_first(self):
        from app.catalog import lrclib

        entries = [
            {"trackName": "Gnarly", "artistName": "KATSEYE", "duration": 137.3, "instrumental": True},
            {"trackName": "Gnarly", "artistName": "KATSEYE", "duration": 2.0, "syncedLyrics": "[00:01.00] x"},
            {"trackName": "Gnarly", "artistName": "KATSEYE", "duration": 142.0, "plainLyrics": "plain"},
            {"trackName": "Gnarly", "artistName": "KATSEYE", "duration": 139.0, "syncedLyrics": "[00:01.00] y"},
            {"trackName": "Gnarly (Ice Spice Remix)", "artistName": "KATSEYE", "duration": 138.0,
             "syncedLyrics": "[00:01.00] z"}]
        self.assertEqual(lrclib.best(entries, "Gnarly", "KATSEYE", 138)["syncedLyrics"], "[00:01.00] y")

    def test_lrc(self):
        from app.catalog import lrclib

        self.assertEqual(lrclib.parse_lrc("[ar:x]\n[00:12.50]Hello\n[01:02.00][00:05.00]Twice\n"),
                         [{"start": 5.0, "text": "Twice"}, {"start": 12.5, "text": "Hello"},
                          {"start": 62.0, "text": "Twice"}])


class HotListTests(unittest.TestCase):
    def test_artists_stay_and_resolve(self):
        from app.hotlist import HotList

        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "t.db")
            hot = HotList(db)
            hot.saw([{"artists": [{"name": "Jayelle", "id": None}, {"name": "bludnymph", "id": None}]},
                     {"artists": [{"name": "TateMcRaeVEVO", "id": "UCvevo"}]},
                     {"artists": [{"name": "Jayelle"}]}])
            hot.saw([])
            names = [(a["name"], a["videos"], a["id"]) for a in hot.artists()]
            self.assertEqual(names[0], ("Jayelle", 2, None))
            # A VEVO channel is not the artist's page.
            self.assertIn(("TateMcRae", 1, None), names)
            hot.resolved("Jayelle", "UCjayelle", None)
            self.assertNotIn("Jayelle", hot.unresolved(10))
            hot.saw([{"artists": [{"name": "Jayelle"}]}])
            self.assertEqual(hot.artists()[0]["id"], "UCjayelle")
            hot.pick({"id": "yt:a", "title": "A"})
            hot.pick({"id": "yt:b", "title": "B"})
            hot.pick({"id": "yt:a", "title": "A"})
            self.assertEqual(hot.pick_ids(), ["yt:a", "yt:b"])
            db.close()

    def test_artists_are_bounded_the_oldest_going_first(self):
        from unittest import mock

        from app import hotlist

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(hotlist, "MAX_ARTISTS", 3):
            db = Database(Path(folder) / "t.db")
            hot = hotlist.HotList(db)
            for n, name in enumerate(["A", "B", "C", "D"]):
                with mock.patch.object(hotlist.time, "time", return_value=1000.0 + n):
                    hot.saw([{"artists": [{"name": name}]}])
            self.assertEqual(sorted(a["name"] for a in hot.artists()), ["B", "C", "D"])
            db.close()


class HotChecks(unittest.TestCase):
    def test_hot_counts_its_changes(self):
        from app.hotlist import HotList

        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "t.db")
            hot = HotList(db)
            self.assertEqual(hot.changes(["yt:a", "yt:b"]), {"changed_at": None, "added": 0, "removed": 0})
            self.assertEqual(hot.changes(["yt:b", "yt:a"])["changed_at"], None)
            changed = hot.changes(["yt:a", "yt:c", "yt:d"])
            self.assertEqual((changed["added"], changed["removed"]), (2, 1))
            self.assertIsNotNone(changed["changed_at"])
            # The same again: the last change stays, with its counts.
            self.assertEqual(hot.changes(["yt:d", "yt:c", "yt:a"]), changed)
            self.assertEqual(hot.last_changes(), changed)
            db.close()

    def test_next_check_and_a_subfeed_feeds_status(self):
        import httpx

        from app.cache import Cache
        from app.catalog.service import HOT_FRESH, Catalog

        status = {"slug": "x", "title": "r/X", "home_url": "https://www.reddit.com/r/X/",
                  "last": {"at": 100.0, "ok": True, "message": "0 new of Reddit's last 100 posts"},
                  "next_at": 1900.0, "changed_at": 50.0}
        asked, keys = [], []

        def answer(request):
            asked.append(str(request.url))
            keys.append(request.headers.get("x-api-key"))
            return httpx.Response(200, json=status)

        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "t.db")

            async def run():
                async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
                    catalog = Catalog(Cache(db), http, lambda: {})
                    catalog.feed_key = "sf_reads"
                    now = time.time()
                    # No warming known: when it goes stale.
                    self.assertEqual(catalog._next_check(now, HOT_FRESH), now + HOT_FRESH)
                    # Else the first warming once stale: every 20 min from 5 min on, stale at 30 → 45.
                    catalog.warm_every, catalog.next_warm_at = 1200, now + 300
                    self.assertEqual(catalog._next_check(now, HOT_FRESH), now + 300 + 2 * 1200)
                    # Stale already: the read that found it so is checking it.
                    self.assertEqual(catalog._next_check(now - 3600, HOT_FRESH), now - 3600 + HOT_FRESH)
                    found = await catalog._feed_check("http://subfeed:8830/api/v1/feeds/x/feed.json?video=youtube")
                    other = await catalog._feed_check("https://example.com/feed.xml")
                    return found, other

            found, other = asyncio.run(run())
            db.close()
        self.assertEqual(asked, ["http://subfeed:8830/api/v1/feeds/x"])
        self.assertEqual(keys, ["sf_reads"])  # subfeed's key, as it asks
        self.assertEqual((found.name, found.checked_at, found.next_at, found.changed_at, found.message),
                         ("r/X", 100.0, 1900.0, 50.0, "0 new of Reddit's last 100 posts"))
        self.assertIsNone(other)


class AurralFeed(unittest.TestCase):
    def entry(self, status, label, **more):
        return {"kind": "track_download", "jobId": "j", "status": status, "statusLabel": label, "source": "slskd",
                **more}

    def test_states(self):
        self.assertEqual(from_activity(self.entry("pending", "Queued")).state, "sent")
        self.assertEqual(from_activity(self.entry("processing", "Searching")).message, "Searching Soulseek.")
        self.assertEqual(from_activity(self.entry("processing", "Downloading")).state, "downloading")
        self.assertEqual(from_activity(self.entry("blocked", "Review")).state, "sent")
        failed = from_activity(self.entry("failed", "Failed", subtitle="No match on Soulseek"))
        self.assertEqual((failed.state, failed.message), ("failed", "No match on Soulseek"))

    def test_quality_from_the_file(self):
        done = from_activity(self.entry("completed", "Downloaded", sourceFilename="Artist/01 - Song.flac"))
        self.assertEqual((done.state, done.quality), ("completed", "FLAC"))


# ---- the engine, with services that answer as told ------------------------------------------

class Scripted:
    """A service type whose submit and poll answer from a script."""

    key = "scripted"
    label = "Scripted"
    description = ""
    fields = ()

    def __init__(self):
        self.submits = []
        self.answers: dict[str, list] = {}

    def kinds(self, config):
        return tuple(config.get("kinds", "audio").split(","))

    def check(self, config):
        return dict(config)

    def summary(self, config):
        return ""

    def _next(self, config, step):
        script = self.answers[config["name"]]
        answer = script.pop(0) if len(script) > 1 else script[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def submit(self, ctx, request, config):
        self.submits.append(config["name"])
        return self._next(config, "submit")

    async def poll(self, ctx, request, attempt, config):
        return self._next(config, "poll")


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.dir.name) / "t.db")
        self.scripted = Scripted()
        TYPES["scripted"] = self.scripted
        self.services = Integrations(self.db, "service", TYPES)
        self.requests = Requests(self.db)
        self.events = []
        self.engine = Engine(self.requests, self.services, self.events.append,
                             lambda: {"poll_seconds": 15, "attempt_timeout_hours": 12}, None, "http://c/api/v1", "")
        self.media = {"video_key": "yt:abc", "video_id": "abc", "audio_id": "def", "title": "Song",
                      "artist": "Artist", "album": None, "year": None, "duration": 200, "thumbnail": None,
                      "video_title": "Song", "artist_id": None, "links": {}}

    def tearDown(self):
        TYPES.pop("scripted", None)
        self.db.close()
        self.dir.cleanup()

    def add(self, name, *answers, kinds="audio"):
        self.services.create({"name": name, "type": "scripted", "config": {"name": name, "kinds": kinds}})
        self.scripted.answers[name] = list(answers)

    def run_round(self):
        asyncio.run(self.engine.run_round())

    def test_falls_back_to_the_next_service(self):
        from app.outbound import SendFailed

        self.add("first", SendFailed("down"))
        self.add("second", Update("sent", external_id="1"), Update("completed", quality="OPUS"))
        request = self.requests.create("audio", self.media)
        self.run_round()
        self.assertEqual(self.scripted.submits, ["first", "second"])
        self.assertEqual(self.requests.get(request["id"])["status"], "sent")
        self.run_round()
        done = self.requests.get(request["id"])
        self.assertEqual((done["status"], done["quality"]), ("completed", "OPUS"))
        self.assertEqual([e.name for e in self.events], ["request.completed"])

    def test_a_failure_while_downloading_moves_on(self):
        self.add("first", Update("sent", external_id="1"), Update("failed", "not found"))
        self.add("second", Update("completed", "had it", already=True))
        request = self.requests.create("audio", self.media)
        self.run_round()
        self.run_round()
        self.run_round()
        self.assertEqual(self.requests.get(request["id"])["status"], "completed")
        self.assertEqual(self.scripted.submits, ["first", "second"])

    def test_every_service_failed(self):
        self.add("only", Update("failed", "nothing on Soulseek"))
        request = self.requests.create("audio", self.media)
        self.run_round()
        failed = self.requests.get(request["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertIn("nothing on Soulseek", failed["message"])
        self.assertEqual(self.events[-1].name, "request.failed")

    def test_only_services_of_the_kind(self):
        self.add("audio only", Update("completed"))
        request = self.requests.create("video", self.media)
        self.run_round()
        self.assertEqual(self.scripted.submits, [])
        self.assertIn("No enabled service takes video", self.requests.get(request["id"])["message"])

    def test_retry_asks_again_from_the_first(self):
        self.add("only", Update("failed", "no"), Update("completed"))
        request = self.requests.create("audio", self.media)
        self.run_round()
        self.engine.retry(self.requests.get(request["id"]))
        self.run_round()
        self.assertEqual(self.requests.get(request["id"])["status"], "completed")
        self.assertEqual(self.scripted.submits, ["only", "only"])

    def test_order_decides(self):
        self.add("a", Update("completed"))
        self.add("b", Update("completed"))
        ids = [item["id"] for item in self.services.list()]
        self.services.reorder(list(reversed(ids)))
        self.requests.create("audio", self.media)
        self.run_round()
        self.assertEqual(self.scripted.submits, ["b"])


class Store(unittest.TestCase):
    def test_secrets_stay_and_never_show(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "t.db")
            self.assertEqual(oct(os.stat(Path(folder) / "t.db").st_mode & 0o777), "0o600")
            store = Integrations(db, "service", TYPES)
            item = store.create({"name": "Aurral", "type": "aurral",
                                 "config": {"base_url": "http://aurral:3001/", "api_key": "k" * 64}})
            self.assertNotIn("api_key", item["config"])
            self.assertEqual(item["secrets_set"], ["api_key"])
            self.assertEqual(item["config"]["base_url"], "http://aurral:3001")
            store.update(item["id"], {"name": "Aurral", "type": "aurral",
                                      "config": {"base_url": "http://aurral:3001", "api_key": ""}})
            self.assertEqual(store.find(item["id"])["config"]["api_key"], "k" * 64)
            with self.assertRaises(Invalid):
                store.create({"name": "x", "type": "aurral", "config": {"base_url": "aurral"}})
            db.close()


class VideodropService(unittest.TestCase):
    """clipseerr asks videodrop for the video and follows the job."""

    def run_with(self, answers: dict, call):
        import httpx

        sent = []

        def handle(request):
            sent.append(request)
            status, content = answers[(request.method, request.url.path)]
            return httpx.Response(status, **content)

        async def go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
                return await call(Context(http, "http://clipseerr:8820/api/v1"))

        return asyncio.run(go()), sent

    def test_songdrops_test_checks_the_key(self):
        kind = TYPES["songdrop"]
        config = {"base_url": "http://songdrop:8810", "api_key": "sd_key"}
        health = {"json": {"ok": True, "version": "1.1.0"}}
        me = {"json": {"me": {"kind": "key", "id": "k", "name": "clipseerr", "permissions": ["download"]},
                       "username": "clipseerr", "sessions": []}}
        said, sent = self.run_with({("GET", "/api/v1/health"): (200, health), ("GET", "/api/v1/auth/me"): (200, me)},
                                   lambda ctx: kind.test(ctx, config))
        self.assertEqual(said, "songdrop answers, and takes downloads from clipseerr.")
        self.assertEqual(sent[1].headers["x-api-key"], "sd_key")
        reader = {"json": {**me["json"], "me": {**me["json"]["me"], "permissions": []}}}
        for answer, clue in (((401, {"json": {"detail": "no"}}), "wants an API key"), ((200, reader), "may not ask")):
            with self.assertRaises(outbound.SendFailed) as caught:
                self.run_with({("GET", "/api/v1/health"): (200, health), ("GET", "/api/v1/auth/me"): answer},
                              lambda ctx: kind.test(ctx, config))
            self.assertIn(clue, str(caught.exception))

    def test_submit_names_the_destination(self):
        kind = TYPES["videodrop"]
        config = {"base_url": "http://videodrop:8840", "destination": "music-videos", "quality": "1080"}
        request = {"id": "r1", "media": {"video_id": "DPEodkHzH-s", "artist": "Tate McRae", "title": "Housewife"}}
        update, sent = self.run_with({("POST", "/api/v1/jobs"): (201, {"json": {"id": "j1"}})},
                                     lambda ctx: kind.submit(ctx, request, config))
        self.assertEqual((update.state, update.external_id), ("sent", "j1"))
        body = json.loads(sent[0].content)
        self.assertEqual((body["url"], body["destination"], body["options"]["quality"], body["client"]),
                         ("https://www.youtube.com/watch?v=DPEodkHzH-s", "music-videos", "1080", "clipseerr"))
        self.assertEqual(body["callback_url"], "http://clipseerr:8820/api/v1/hooks/videodrop?request=r1")
        self.assertEqual(body["song"], {"artist": "Tate McRae", "title": "Housewife"})
        self.assertNotIn("lyrics", body["options"], "left to the destination")

    def test_poll_follows_the_job(self):
        kind = TYPES["videodrop"]
        config = {"base_url": "http://videodrop:8840"}
        attempt = {"external_id": "j1"}

        def poll(job):
            answers = {("GET", "/api/v1/jobs/j1"): (200, {"json": job})}
            return self.run_with(answers, lambda ctx: kind.poll(ctx, {}, attempt, config))[0]

        self.assertEqual(poll({"status": "running", "progress": {"percent": 40.0}}).progress, 0.4)
        done = poll({"status": "finished", "options": {"quality": "best", "container": "mp4"},
                     "files": [{"kind": "video", "name": "A [x].mp4", "existed": True}]})
        self.assertEqual((done.state, done.already, done.quality), ("completed", True, "MP4 best"))
        failed = poll({"status": "failed", "error": "Video unavailable"})
        self.assertEqual((failed.state, failed.message), ("failed", "Video unavailable"))
        gone = self.run_with({("GET", "/api/v1/jobs/j1"): (404, {"json": {"detail": "no"}})},
                             lambda ctx: kind.poll(ctx, {}, attempt, config))[0]
        self.assertEqual(gone.state, "failed")

    def test_metube_service_becomes_videodrop_once(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "t.db")
            db.run("INSERT INTO integrations (id, family, name, type, enabled, position, config, created_at) "
                   "VALUES ('m1', 'service', 'MeTube (videos)', 'metube', 1, 2, ?, 0)",
                   (json.dumps({"base_url": "http://metube-videos:8081"}),))
            db.put(seed.KEY, True)
            db.put(seed.LIBRARIES_KEY, True)
            services = Integrations(db, "service", TYPES)
            db.run("INSERT INTO integrations (id, family, name, type, enabled, position, config, created_at) "
                   "VALUES ('s1', 'service', 'songdrop', 'songdrop', 1, 1, ?, 0)",
                   (json.dumps({"base_url": "http://songdrop:8810"}),))
            conf = mock.Mock(videodrop_url="http://videodrop:8840", videodrop_api_key="vd_key", songdrop_api_key="sd_key")
            seed.run(db, conf, services, mock.Mock(), mock.Mock())
            # songdrop's from the environment too.
            self.assertEqual(services.find("s1")["config"]["api_key"], "sd_key")
            services.delete("s1")
            [item] = services.items()
            self.assertEqual((item["id"], item["type"], item["position"], item["config"]["destination"]),
                             ("m1", "videodrop", 2, "music-videos"))
            # Its API key from the environment, at every start, unless it has one.
            self.assertEqual(item["config"]["api_key"], "vd_key")
            services.update("m1", {"name": item["name"], "type": item["type"],
                                   "config": {**item["config"], "api_key": "vd_own"}})
            seed.run(db, conf, services, mock.Mock(), mock.Mock())
            self.assertEqual(services.items()[0]["config"]["api_key"], "vd_own")
            services.delete("m1")
            seed.run(db, conf, services, mock.Mock(), mock.Mock())
            self.assertEqual(services.items(), [], "once: a removed videodrop isn't made again")
            db.close()



class Moments(unittest.TestCase):
    def test_frames_spread_along_the_video_and_only_the_sheets_needed(self):
        from app.catalog import frames
        board = {"columns": 3, "rows": 3, "fps": 0.51, "sheets": [f"u{i}" for i in range(9)]}
        planned, sheets = frames.plan(147, board)
        self.assertEqual(len(planned), frames.count(147))
        self.assertEqual(planned[0]["t"], round(147 / 10 / 2, 1))
        self.assertTrue(all(0 <= f["col"] < 3 and 0 <= f["row"] < 3 for f in planned))
        self.assertLessEqual(len(sheets), 9)
        self.assertEqual((frames.count(30), frames.count(3600)), (frames.MIN, frames.MAX))


class TitleLanguages(unittest.TestCase):
    def test_a_script_one_language_is_written_in(self):
        from app.catalog import language
        self.assertEqual(language.by_script("דורין פסטרנק - און אנד אוף"), "he")
        self.assertEqual(language.by_script("Καλημέρα"), "el")
        self.assertIsNone(language.by_script("Thin Ice"))
        self.assertIsNone(language.by_script("ليلة"), "Arabic letters write several languages")


class MusicBrainzCredits(unittest.TestCase):
    def test_relations_become_credits(self):
        from app.catalog import musicbrainz
        recording = {"artist-credit": [{"name": "Megan Thee Stallion", "artist": {"name": "Megan Thee Stallion"}}],
                     "relations": [
                         {"target-type": "artist", "type": "producer", "artist": {"name": "J. White Did It"}},
                         {"target-type": "artist", "type": "recording", "artist": {"name": "Eddie Hernández"}},
                         {"target-type": "work", "type": "performance", "work": {"relations": [
                             {"type": "writer", "artist": {"name": "J. White Did It"}},
                             {"type": "writer", "artist": {"name": "Megan Thee Stallion"}}]}}]}
        self.assertEqual(musicbrainz._credits(recording), [
            {"role": "Performed by", "names": ["Megan Thee Stallion"]},
            {"role": "Written by", "names": ["J. White Did It", "Megan Thee Stallion"]},
            {"role": "Produced by", "names": ["J. White Did It"]},
            {"role": "Engineered by", "names": ["Eddie Hernández"]}])
        self.assertEqual(musicbrainz._credits({"relations": []}), [])


class GeniusCredits(unittest.TestCase):
    def test_a_songs_credits(self):
        from app.catalog import genius
        song = {"primary_artist": {"name": "Megan Thee Stallion"}, "featured_artists": [],
                "writer_artists": [{"name": "Megan Thee Stallion"}], "producer_artists": [{"name": "Buddah Bless"}],
                "custom_performances": [{"label": "Mixing Engineer", "artists": [{"name": "Shawn \"Source\" Jarrett"}]}]}
        self.assertEqual(genius.credits_of(song), [
            {"role": "Performed by", "names": ["Megan Thee Stallion"]},
            {"role": "Written by", "names": ["Megan Thee Stallion"]},
            {"role": "Produced by", "names": ["Buddah Bless"]},
            {"role": "Mixing Engineer", "names": ['Shawn "Source" Jarrett']}])
        self.assertEqual(genius.credits_of({"primary_artist": {"name": "X"}}), [], "performers alone are no credits")



class DiscogsCredits(unittest.TestCase):
    def test_a_tracks_credits_and_the_releases_that_name_it(self):
        from app.credits import discogs_credits
        release = {"tracklist": [{"position": "A1", "title": "Other"},
                                 {"position": "A2", "title": "Get Lucky", "extraartists": [
                                     {"name": "Pharrell Williams", "role": "Vocals, Written-By"}]}],
                   "extraartists": [{"name": "Mick Guzauski (2)", "role": "Mixed By", "tracks": ""},
                                    {"name": "Someone", "role": "Producer", "tracks": "A1"},
                                    {"name": "Bob Ludwig", "role": "Mastered By", "tracks": "A1, A2"}]}
        self.assertEqual(discogs_credits(release, "Get Lucky"), [
            {"role": "Performed by", "names": ["Pharrell Williams"]},
            {"role": "Written by", "names": ["Pharrell Williams"]},
            {"role": "Mixed by", "names": ["Mick Guzauski"]},
            {"role": "Mastered by", "names": ["Bob Ludwig"]}])
        self.assertEqual(discogs_credits(release, "Not on it"), [])



if __name__ == "__main__":
    unittest.main()
