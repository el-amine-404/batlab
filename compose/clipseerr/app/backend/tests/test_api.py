"""The API as the page and apps use it: who is let in, whose requests each
sees and changes, the open callbacks, and the headers. Requests are made in
the store (no catalog, no network); the server's loops never start (no
lifespan)."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = tempfile.mkdtemp(prefix="clipseerr-api-")
for name, value in (("CLIPSEERR_STATE", ROOT), ("CLIPSEERR_STATIC", f"{ROOT}/static")):
    os.environ[name] = value
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.context import accounts, requests  # noqa: E402
from app.main import app  # noqa: E402

PAGE = {"X-Clipseerr-Page": "1"}
# What media.snapshot() keeps of a video.
MEDIA = {"video_key": "yt:aaaaaaaaaaa", "video_id": "aaaaaaaaaaa", "audio_id": None, "title": "Song", "artist": "Artist",
         "album": None, "year": "2026", "duration": 200, "thumbnail": None, "video_title": "Song", "artist_id": None,
         "links": {}}


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        accounts.setup(accounts.setup_code(), "amine", "Amine", "a long password")
        sara = accounts.create_user("sara", "Sara", "another password", ["request"])
        cls.reader_key, _ = accounts.create_key("reader", [], None)
        cls.admin = cls.signed_in("amine", "a long password")
        cls.sara = cls.signed_in("sara", "another password")
        cls.hers = requests.create("audio", MEDIA, owner=f"user:{sara['id']}", owner_name="Sara")["id"]
        cls.old = requests.create("video", MEDIA)["id"]  # from before accounts: nobody's

    @staticmethod
    def signed_in(username: str, password: str) -> TestClient:
        client = TestClient(app)
        answer = client.post("/api/v1/auth/login", json={"username": username, "password": password})
        assert answer.status_code == 200, answer.text
        return client

    def test_nobody_unknown_is_let_in_but_the_callbacks(self):
        anonymous = TestClient(app)
        health = anonymous.get("/api/v1/health").json()
        self.assertTrue(health["ok"])
        self.assertEqual(anonymous.head("/api/v1/health").status_code, 200)
        self.assertRegex(health["version"], r"^\d+\.\d+\.\d+$")
        for path in ("/api/v1/requests", "/api/v1/home", "/api/v1/tags", "/api/v1/system/status", "/api/v1/settings",
                     "/api/v1/services", "/api/v1/users"):
            self.assertEqual(anonymous.get(path).status_code, 401, path)
        # The apps' callbacks only wake the engine: open.
        self.assertEqual(anonymous.post("/api/v1/hooks/songdrop?request=x").status_code, 200)

    def test_a_ready_preview_is_answered_at_once_and_a_left_one_dropped(self):
        """On a real server: only there does a page stay connected, or hang up."""
        import http.client
        import threading
        import time

        import uvicorn

        from app.context import clips

        clips.folder.mkdir(parents=True, exist_ok=True)
        clips.path("r" * 11).write_bytes(b"clip")
        begun, dropped = threading.Event(), threading.Event()

        async def endless(youtube_id, out):
            begun.set()
            try:
                await asyncio.sleep(60)
            finally:
                dropped.set()

        server = uvicorn.Server(uvicorn.Config(app, port=0, lifespan="off", log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]
        headers = {**PAGE, "Cookie": "; ".join(f"{k}={v}" for k, v in self.admin.cookies.items())}
        try:
            for _ in range(5):
                page = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                page.request("POST", f"/api/v1/previews/{'r' * 11}/prepare", headers=headers)
                self.assertEqual(page.getresponse().status, 204)
                page.close()
            with mock.patch.object(clips, "_cut", endless):
                page = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                page.request("POST", f"/api/v1/previews/{'s' * 11}/prepare", headers=headers)
                self.assertTrue(begun.wait(5))
                page.close()
                self.assertTrue(dropped.wait(5))
        finally:
            server.should_exit = True
            thread.join(5)

    def test_a_direct_video_and_why_there_is_none(self):
        from app.catalog.reader import Busy
        from app.context import reader

        async def single(youtube_id, fresh=False):
            if youtube_id[0] == "b":
                raise Busy(3600)
            if youtube_id[0] == "g":
                raise LookupError("gone")
            return {"url": "https://r1.googlevideo.com/v", "height": 360, "expires_at": 1} if youtube_id[0] == "v" else None

        with mock.patch.object(reader, "single", single):
            self.assertEqual(self.admin.get(f"/api/v1/streams/{'v' * 11}").json()["height"], 360)
            for first, status in (("n", 404), ("g", 404), ("b", 429)):
                self.assertEqual(self.admin.get(f"/api/v1/streams/{first * 11}").status_code, status)
            self.assertEqual(TestClient(app).get(f"/api/v1/streams/{'v' * 11}").status_code, 401)
        self.assertIn("media-src 'self' blob: https://*.googlevideo.com;", self.admin.get("/").headers["content-security-policy"])

    def test_hd_answers_ranges(self):
        from app.context import hd

        async def read(youtube_id, name, start, end):
            async def pieces():
                yield b"ab"
                yield b"c"
            return start + 2, 100, pieces()

        path = f"/api/v1/streams/{'v' * 11}/134.mp4"
        with mock.patch.object(hd, "read", read):
            part = self.admin.get(path, headers={"Range": "bytes=5-7"})
            self.assertEqual((part.status_code, part.content, part.headers["content-range"]), (206, b"abc", "bytes 5-7/100"))
            self.assertEqual(self.admin.get(path, headers={"Range": "bytes=9-3"}).status_code, 416)
        with mock.patch.object(hd, "master", mock.AsyncMock(return_value="#EXTM3U\n")):
            self.assertEqual(self.admin.get(f"/api/v1/streams/{'v' * 11}/hd.m3u8").headers["content-type"], "application/vnd.apple.mpegurl")
            self.assertEqual(TestClient(app).get(f"/api/v1/streams/{'v' * 11}/hd.m3u8").status_code, 401)

    def test_the_page_says_what_broke(self):
        from app.context import troubles

        told = []
        with mock.patch.object(troubles, "tell", lambda key, subject, lines, sure=1: told.append((subject, sure))):
            for kind in ("page", "script"):
                body = {"kind": kind, "message": "x is undefined", "where": "/watch/yt:a"}
                self.assertEqual(self.sara.post("/api/v1/reports", json=body, headers=PAGE).status_code, 204)
        self.assertEqual(told, [("A page crashed", 1), ("The page had an error", 3)])
        self.assertEqual(TestClient(app).post("/api/v1/reports", json=body, headers=PAGE).status_code, 401)

    def test_each_sees_their_own_requests(self):
        mine = self.sara.get("/api/v1/requests").json()
        self.assertEqual([r["id"] for r in mine["requests"]], [self.hers])
        self.assertEqual(mine["requests"][0]["asked_by"]["name"], "Sara")
        self.assertEqual(mine["counts"]["all"], 1)
        everything = {r["id"] for r in self.admin.get("/api/v1/requests").json()["requests"]}
        self.assertEqual(everything, {self.hers, self.old})
        self.assertEqual(self.sara.get(f"/api/v1/requests/{self.old}").status_code, 404)
        self.assertEqual(self.sara.delete(f"/api/v1/requests/{self.old}", headers=PAGE).status_code, 404)
        self.assertEqual(self.sara.get(f"/api/v1/requests/{self.hers}").status_code, 200)

    def test_a_key_does_what_it_may(self):
        reader = TestClient(app, headers={"X-Api-Key": self.reader_key})
        self.assertEqual(reader.get("/api/v1/requests").json()["requests"], [])
        refused = reader.post("/api/v1/requests", json={"video_id": "yt:aaaaaaaaaaa", "kind": "audio"})
        self.assertEqual(refused.status_code, 403)
        self.assertIn("reader may not ask for songs and videos", refused.json()["detail"])
        for path in ("/api/v1/settings", "/api/v1/services", "/api/v1/notifications", "/api/v1/libraries"):
            self.assertEqual(reader.get(path).status_code, 403, path)
        self.assertEqual(reader.put("/api/v1/hot/picks/yt:aaaaaaaaaaa").status_code, 403)
        # A change with the page's cookie carries the page's header.
        self.assertEqual(self.sara.post(f"/api/v1/requests/{self.hers}/retry").status_code, 403)

    def test_headers(self):
        page = TestClient(app).get("/")
        policy = page.headers["content-security-policy"]
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertIn("frame-src https://www.youtube-nocookie.com", policy)
        self.assertEqual(page.headers["x-frame-options"], "DENY")


if __name__ == "__main__":
    unittest.main()
