"""The line at the door (guard.Admit): busy said at once past the line, a page that left dropped before any work."""
import asyncio
import unittest

from photoindex import guard


def app_taking(seconds, ran):
    async def app(scope, receive, send):
        ran.append(scope["path"])
        await asyncio.sleep(seconds)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})
    return app


async def ask(admit, path="/api/v1/overview", leave_after=None):
    sent, left = [], asyncio.Event()

    async def receive():
        if not hasattr(receive, "first"):
            receive.first = True
            return {"type": "http.request", "body": b"", "more_body": False}
        if leave_after is not None:
            await asyncio.sleep(leave_after)
        else:
            await left.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    await admit({"type": "http", "method": "GET", "path": path, "headers": []}, receive, send)
    left.set()
    start = next(m for m in sent if m["type"] == "http.response.start")
    return start["status"], dict(start["headers"])


class Admit(unittest.TestCase):
    def test_past_the_line_busy_at_once_and_said_not_started(self):
        async def main():
            ran = []
            admit = guard.Admit(app_taking(0.3, ran), lanes={"pages": (2, 2, 5.0), "pictures": (1, 1, 1.0), "videos": (1, 1, 1.0)})
            got = await asyncio.gather(*(ask(admit) for _ in range(6)))
            return ran, got
        ran, got = asyncio.run(main())
        statuses = sorted(s for s, _ in got)
        self.assertEqual(statuses, [200, 200, 200, 200, 503, 503])  # 2 run, 2 wait their turn, 2 told at once
        busy = [h for s, h in got if s == 503][0]
        self.assertEqual(busy[b"x-not-started"], b"1")
        self.assertEqual(busy[b"retry-after"], b"2")
        self.assertEqual(len(ran), 4)

    def test_waiting_too_long_is_busy(self):
        async def main():
            admit = guard.Admit(app_taking(1.0, []), lanes={"pages": (1, 5, 0.2), "pictures": (1, 1, 1.0), "videos": (1, 1, 1.0)})
            return await asyncio.gather(ask(admit), ask(admit))
        self.assertEqual(sorted(s for s, _ in asyncio.run(main())), [200, 503])

    def test_a_page_that_left_while_waiting_costs_nothing(self):
        async def main():
            ran = []
            admit = guard.Admit(app_taking(0.4, ran), lanes={"pages": (1, 5, 5.0), "pictures": (1, 1, 1.0), "videos": (1, 1, 1.0)})
            first = asyncio.ensure_future(ask(admit, "/api/v1/a"))
            await asyncio.sleep(0.01)
            await asyncio.gather(*(ask(admit, f"/api/v1/gone{i}", leave_after=0.05) for i in range(3)))
            await first
            report = admit.report()["pages"]
            return ran, report
        ran, report = asyncio.run(main())
        self.assertEqual(ran, ["/api/v1/a"])
        self.assertEqual(report["dropped"], 3)
        self.assertEqual(report["running"], 0)

    def test_health_and_the_page_itself_are_never_held(self):
        self.assertIsNone(guard.lane_of("/api/v1/health"))
        self.assertIsNone(guard.lane_of("/assets/index.js"))
        self.assertIsNone(guard.lane_of("/api/v1/auth/login"))
        self.assertEqual(guard.lane_of("/api/v1/files/3/thumb.jpg"), "pictures")
        self.assertEqual(guard.lane_of("/api/v1/faces/3.jpg"), "pictures")
        self.assertEqual(guard.lane_of("/api/v1/files/3/play.mp4"), "videos")
        self.assertEqual(guard.lane_of("/api/v1/library/files"), "pages")


class Kept(unittest.TestCase):
    def test_made_once_for_many_and_again_for_a_new_key(self):
        import threading
        made, key = [], [1]
        kept = guard.Kept(lambda: made.append(1) or len(made), 60, key=lambda: key[0])
        threads = [threading.Thread(target=kept) for _ in range(20)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(made), 1)
        key[0] = 2
        self.assertEqual(kept(), 2)
        kept.forget()
        self.assertEqual(kept(), 3)


if __name__ == "__main__":
    unittest.main()
