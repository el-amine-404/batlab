"""Nothing one request does can stop the site: statements on a budget, the same change not twice at once, work
that follows a change done aside once; and the queries the pages use stay fast on a library of the real size."""
import asyncio
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest

import httpx
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from photoindex import dashboard, db, dupes, filtered, fixes, guard, people, trash

FILES = 25_000  # about the library's size: a query that reads every file for every file shows here


def big_library(path, files=FILES, filtered_photos=20):
    """An index of the real size: files, their dates (bursts share a second), a few filtered, a few sidecars."""
    c = db.connect(path)
    now = db.now()
    c.executemany(
        "INSERT INTO files (id, path, present, kind, ext, size, mtime_ns, ctime_ns, inode, dev, first_seen, last_seen, sidecar_of) "
        "VALUES (?, ?, 1, ?, ?, 1000, 1, 1, ?, 1, ?, ?, ?)",
        [(i, f"01_FAMILY/{i // 100:04d}/IMG_{i:05d}.{'xmp' if i % 50 == 0 else 'jpg'}", "sidecar" if i % 50 == 0 else "photo",
          "xmp" if i % 50 == 0 else "jpg", i, now, now, i - 1 if i % 50 == 0 else None) for i in range(1, files + 1)])
    c.executemany("INSERT INTO meta (file_id, date_taken) VALUES (?, ?)",
                  [(i, f"20{10 + i % 15}-0{1 + i % 9}-1{i % 9} 1{i % 10}:{i % 60:02d}:{(i // 3) % 60:02d}") for i in range(1, files + 1)])
    filtered.ensure(c)
    c.executemany("INSERT INTO photo_filter (file_id, found, at) VALUES (?, ?, ?)",
                  [(i, 1 if i % (files // filtered_photos) == 1 else 0, now) for i in range(1, files + 1, 2)])
    people.ensure(c)
    return c


class Budget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = guard.budget(db.connect(os.path.join(self.tmp, "index.db")), statement_s=0.3, request_s=5)

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_statement_past_its_budget_is_stopped_and_said_so(self):
        started = time.monotonic()
        with self.assertRaises(sqlite3.OperationalError) as caught:
            self.c.execute("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n").fetchone()
        self.assertTrue(guard.stopped(caught.exception))
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(self.c.execute("SELECT 1").fetchone()[0], 1)  # the next one runs as usual

    def test_a_change_stopped_is_rolled_back(self):
        self.c.execute("CREATE TABLE t (x)")
        with self.assertRaises(sqlite3.OperationalError):
            with db.transaction(self.c):
                self.c.execute("INSERT INTO t VALUES (1)")
                self.c.execute("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n").fetchone()
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM t").fetchone()[0], 0)


class Once(unittest.TestCase):
    def app(self, seconds=0.4):
        async def slow(request):
            await asyncio.sleep(seconds)
            return JSONResponse({"got": (await request.json())})
        return guard.Once(Starlette(routes=[Route("/api/v1/x", slow, methods=["POST"]), Route("/api/v1/auth/x", slow, methods=["POST"])]),
                          at_once=2, wait_s=0.1)

    def send(self, app, bodies, path="/api/v1/x"):
        async def all_at_once():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
                return await asyncio.gather(*[client.post(path, json=b) for b in bodies])
        return [r.status_code for r in asyncio.run(all_at_once())]

    def test_the_same_change_twice_at_once_is_refused_once(self):
        self.assertEqual(sorted(self.send(self.app(), [{"a": 1}, {"a": 1}])), [200, 409])

    def test_other_changes_run_two_at_a_time_and_the_next_is_told_lab2_is_busy(self):
        self.assertEqual(sorted(self.send(self.app(), [{"a": 1}, {"a": 2}, {"a": 3}])), [200, 200, 503])

    def test_the_body_still_reaches_the_page_and_signing_in_is_left_alone(self):
        self.assertEqual(sorted(self.send(self.app(), [{"a": 1}, {"a": 1}], path="/api/v1/auth/x")), [200, 200])


class Later(unittest.TestCase):
    def test_asked_many_times_while_busy_done_once_more(self):
        ran, gate = [], threading.Event()

        def work():
            ran.append(1)
            gate.wait(2)
        guard.later("t", work)
        time.sleep(0.05)
        for _ in range(5):
            guard.later("t", work)
        gate.set()
        self.assertTrue(guard.settle())
        self.assertEqual(len(ran), 2)

    def test_a_failure_does_not_stop_the_rest(self):
        ran = []
        with self.assertLogs("photoindex.guard", "ERROR"):
            guard.later("bad", lambda: 1 / 0)
            guard.later("good", lambda: ran.append(1))
            self.assertTrue(guard.settle())
        self.assertEqual(ran, [1])


class AtTheRealSize(unittest.TestCase):
    """The queries behind the pages, on 25,000 files, each on a budget far under what would be felt: one that
    reads a table once per row of another fails here, not on lab2. No ANALYZE: the worst case, a new index."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.path = os.path.join(cls.tmp, "index.db")
        big_library(cls.path).close()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        # A table read once per row of another takes minutes here; the real queries 0.4 s on the laptop, up to
        # 1.5 s and more on lab2 while its image is built (nice 15, the page built beside): 5 s tells them apart
        # without failing a build on a busy machine.
        self.c = guard.budget(db.connect(self.path), statement_s=5, request_s=15)

    def tearDown(self):
        self.c.close()

    def test_filtered_photos_paired(self):
        filtered.pair(self.c)

    def test_the_snapshot_every_page_uses(self):
        self.assertGreater(len(dashboard.Snapshot(self.c).items), FILES // 2)

    def test_duplicates_and_what_is_to_go(self):
        dupes.ensure(self.c)
        dupes.tabs(self.c)
        dupes.page(self.c, dashboard.Snapshot(self.c).items, "copies")

    def test_what_step_7_writes_and_the_trash(self):
        fixes.pending(self.c)
        trash.listing(self.c)

    def test_after_analyze_too(self):
        db.analyze(self.c)
        filtered.pair(self.c)
        dashboard.Snapshot(self.c)


if __name__ == "__main__":
    unittest.main()
