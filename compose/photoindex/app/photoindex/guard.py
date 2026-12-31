"""What keeps one request from stopping the site: every part of it bounded.

  - A time budget on the web's database connections (budget): a statement still running after
    STATEMENT_S, or a request's statements after REQUEST_S in all, is stopped by SQLite (the change rolled
    back, nothing half done) and the request answers 503 "took too long"; one past SLOW_S is logged with
    its plan, to be fixed before it grows.
  - Changes one at a time per kind (Once, an ASGI middleware): the same change (who, path, body) sent again
    while the first is still running is refused (409); at most CHANGES_AT_ONCE changes run together, the next
    waits up to WAIT_S, then is told lab2 is busy (503). Reading pages and pictures is not held up by it.
  - Work that follows a change and can come a moment later (Duplicates' pairs after a photo is said to be
    filtered) is done aside by one worker (later), each kind once however many times it was asked for.

The nightly run and the jobs use their own connections: no budget (they pause for the heat instead).
"""

import collections
import hashlib
import logging
import sqlite3
import threading
import time

log = logging.getLogger("photoindex.guard")

STATEMENT_S = 8.0
REQUEST_S = 20.0
SLOW_S = 1.0
CHANGES_AT_ONCE = 2
WAIT_S = 15.0
STEPS = 20_000  # SQLite instructions between two looks at the clock (well under a millisecond)

TOO_LONG = ("This took too long on lab2 and was stopped: nothing was changed. Try again in a moment; if it "
            "happens again, tell Claude what you pressed.")


class TooLong(Exception):
    """A statement was stopped by its budget."""


def budget(connection, statement_s=STATEMENT_S, request_s=REQUEST_S, slow_s=SLOW_S):
    """Bounds every statement run on this connection (see the module's doc). Returns it."""
    began = time.monotonic()
    now = {"sql": "", "at": began, "said": False}

    def started(sql):
        now["sql"], now["at"], now["said"] = sql, time.monotonic(), False

    def check():
        t = time.monotonic()
        took = t - now["at"]
        if took > slow_s and not now["said"]:
            now["said"] = True
            log.warning("slow statement (%.1f s so far): %s", took, " ".join(now["sql"].split())[:400])
        return 1 if took > statement_s or t - began > request_s else 0

    connection.set_trace_callback(started)
    connection.set_progress_handler(check, STEPS)
    return connection


def stopped(error):
    """Whether this error is a statement stopped by its budget."""
    return isinstance(error, sqlite3.OperationalError) and "interrupted" in str(error)


# ---- changes one at a time --------------------------------------------------------------------------------------

CHANGES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class Once:
    """ASGI middleware: the same change refused while it runs, and a few changes at once (see the module's doc).
    paths: the prefix it looks after (the API); the sign-in and the health check are left alone."""

    def __init__(self, app, prefix="/api/v1/", skip=("/api/v1/auth/", "/api/v1/health", "/api/v1/client-errors"), at_once=CHANGES_AT_ONCE, wait_s=WAIT_S):
        self.app, self.prefix, self.skip, self.wait_s = app, prefix, skip, wait_s
        self.slots = threading.BoundedSemaphore(at_once)
        self.running, self.lock = set(), threading.Lock()

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or scope["method"] not in CHANGES or not path.startswith(self.prefix) or path.startswith(self.skip):
            return await self.app(scope, receive, send)
        import anyio
        body, more = [], True
        while more:
            message = await receive()
            body.append(message.get("body", b""))
            more = message.get("more_body", False)
        data = b"".join(body)
        headers = dict(scope.get("headers") or [])
        who = headers.get(b"cookie", b"") + headers.get(b"authorization", b"")
        key = hashlib.sha256(b"\0".join([who, scope["method"].encode(), path.encode(), scope.get("query_string", b""), data])).hexdigest()
        with self.lock:
            twice = key in self.running
            if not twice:
                self.running.add(key)
        if twice:
            return await _answer(send, 409, "Already being done: wait for it to finish.")
        try:
            got = await anyio.to_thread.run_sync(self.slots.acquire, True, self.wait_s)
            if not got:
                return await _answer(send, 503, "lab2 is busy with other changes: try again in a moment.",
                                     [(b"retry-after", b"3"), (b"x-not-started", b"1")], busy=True)
            try:
                sent = False

                async def replay():
                    nonlocal sent
                    if sent:
                        return await receive()
                    sent = True
                    return {"type": "http.request", "body": data, "more_body": False}

                await self.app(scope, replay, send)
            finally:
                self.slots.release()
        finally:
            with self.lock:
                self.running.discard(key)


async def _answer(send, status, detail, extra=(), busy=False):
    import json
    body = json.dumps({"detail": detail, **({"busy": True} if busy else {})}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            (b"cache-control", b"no-store"), *extra]})
    await send({"type": "http.response.body", "body": body})


# ---- work done aside --------------------------------------------------------------------------------------------

_pending, _wake, _lock = {}, threading.Event(), threading.Lock()
_state = {"worker": None, "running": 0}


def later(name, work):
    """work() done aside, soon; asked again before it ran: done once. One worker for all, in order of asking."""
    with _lock:
        _pending.pop(name, None)
        _pending[name] = work
        worker = _state["worker"]
        if worker is None or not worker.is_alive():
            _state["worker"] = threading.Thread(target=_loop, name="later", daemon=True)
            _state["worker"].start()
    _wake.set()


def _loop():
    while True:
        _wake.wait(30)
        _wake.clear()
        while True:
            with _lock:
                if not _pending:
                    break
                name = next(iter(_pending))
                work = _pending.pop(name)
                _state["running"] += 1
            started = time.monotonic()
            try:
                work()
            except Exception:  # noqa: BLE001 - one failed piece of work must not stop the others
                log.exception("work done aside failed: %s", name)
            finally:
                with _lock:
                    _state["running"] -= 1
            took = time.monotonic() - started
            if took > SLOW_S * 5:
                log.warning("work done aside took %.1f s: %s", took, name)


def settle(timeout=10.0):
    """Waits until all the work asked for is done (tests, and before the nightly run). True when it is."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with _lock:
            if not _pending and not _state["running"]:
                return True
        time.sleep(0.01)
    return False


# ---- a line at the door: never more work queued than can be done soon ------------------------------------------
#
# Every page and picture asked for (GET) goes through a lane: at most `at_once` of them run, at most `waiting`
# wait, each at most `wait_s`. Past that the answer is at once 503 "busy" with Retry-After and X-Not-Started
# (nothing was done: the page may ask again), not a place in a queue that grows for minutes. One whose page left
# (the tab closed, the browser gave up) while it waited is dropped before any work is done for it: with 1000
# people at once and no line, lab2 went on for five minutes on answers nobody would read.
# The health check, the page itself (/, /assets) and changes (Once) are not in a lane.


class Lane:
    """at_once run, `waiting` wait in order, each up to wait_s. One event loop: no lock needed."""

    def __init__(self, name, at_once, waiting, wait_s):
        self.name, self.at_once, self.waiting, self.wait_s = name, at_once, waiting, wait_s
        self.free, self.queue = at_once, collections.deque()
        self.done, self.refused, self.dropped, self.last_done = 0, 0, 0, time.monotonic()

    async def enter(self, gone):
        """'in' (call leave() after), 'full', 'late' (waited wait_s) or 'gone' (the page left)."""
        import asyncio
        if self.free > 0 and not self.queue:
            self.free -= 1
            return "in"
        if len(self.queue) >= self.waiting:
            self.refused += 1
            return "full"
        turn = asyncio.get_running_loop().create_future()
        self.queue.append(turn)
        try:
            await asyncio.wait([turn] + ([gone] if gone else []), timeout=self.wait_s, return_when=asyncio.FIRST_COMPLETED)
        finally:
            if not turn.done():
                turn.cancel()
                try:
                    self.queue.remove(turn)
                except ValueError:
                    pass
        if turn.cancelled():
            if gone is not None and gone.done():
                self.dropped += 1
                return "gone"
            self.refused += 1
            return "late"
        if gone is not None and gone.done():  # its turn came as it left: the turn goes to the next one
            self.dropped += 1
            self.leave(finished=False)
            return "gone"
        return "in"

    def leave(self, finished=True):
        if finished:
            self.done += 1
            self.last_done = time.monotonic()
        while self.queue:
            turn = self.queue.popleft()
            if not turn.done():
                turn.set_result(True)
                return
        self.free += 1

    def report(self):
        running = self.at_once - self.free
        return {"running": running, "at_once": self.at_once, "waiting": len(self.queue), "done": self.done,
                "refused": self.refused, "dropped": self.dropped,
                "stuck": running >= self.at_once and time.monotonic() - self.last_done > STUCK_S}


STUCK_S = 90.0  # every place taken and none finished for this long: hung (a statement stops after REQUEST_S)
BUSY = "lab2 is busy right now: nothing was done. The page asks again by itself in a moment."


def lane_of(path):
    """Which lane a GET goes in, or None (not held: the health check, the page's own files)."""
    if not path.startswith("/api/v1/") or path == "/api/v1/health" or path.startswith("/api/v1/auth/"):
        return None
    if path.endswith(("/play.mp4", "/video")):
        return "videos"
    if path.endswith((".jpg", ".webp", ".mvt", ".png")) or path.startswith(("/api/v1/satellite/", "/api/v1/map/", "/api/v1/tiles/")):
        return "pictures"
    return "pages"


class Admit:
    """ASGI middleware: the lanes (see above). lanes: {name: (at_once, waiting, wait_s)}."""

    LANES = {"pages": (8, 48, 6.0), "pictures": (16, 400, 8.0), "videos": (4, 8, 4.0)}

    def __init__(self, app, lanes=None):
        self.app = app
        self.lanes = {name: Lane(name, *spec) for name, spec in (lanes or self.LANES).items()}
        self.said = 0.0
        Admit.current = self

    async def __call__(self, scope, receive, send):
        import asyncio
        if scope["type"] != "http" or scope["method"] not in ("GET", "HEAD"):
            return await self.app(scope, receive, send)
        name = lane_of(scope.get("path", ""))
        lane = self.lanes.get(name) if name else None
        if lane is None:
            return await self.app(scope, receive, send)
        # A GET has no body: its first message is read now; the next one only comes when the page leaves.
        first = await receive()
        gone = asyncio.ensure_future(receive())
        try:
            state = await lane.enter(gone)
            if state != "in":
                self._say(lane, state)
                return await _answer(send, 503, BUSY if state != "gone" else "The page left before its turn.",
                                     [(b"retry-after", b"2"), (b"x-not-started", b"1")], busy=True)
            given = False

            async def replay():
                nonlocal given
                if not given:
                    given = True
                    return first
                return await gone

            try:
                await self.app(scope, replay, send)
            finally:
                lane.leave()
        finally:
            if not gone.done():
                gone.cancel()

    def _say(self, lane, state):
        now = time.monotonic()
        if now - self.said > 10:
            self.said = now
            log.warning("busy: %s refused or dropped (%s); %s", lane.name, state,
                        ", ".join(f"{n} {r['running']}/{r['at_once']} running, {r['waiting']} waiting, {r['refused']} refused, "
                                  f"{r['dropped']} dropped" for n, r in self.report().items()))

    def report(self):
        return {name: lane.report() for name, lane in self.lanes.items()}


Admit.current = None


def lanes():
    """The lanes now ({} before the app runs): for the health check."""
    return Admit.current.report() if Admit.current else {}


# ---- answers kept a moment: the same costly page for many at once is made once --------------------------------

class Kept:
    """fn() kept ttl_s; made by one caller while the others wait for it, then kept for all (no hundred copies of
    the same 100 ms answer). key(): a new key makes it again at once (a new snapshot)."""

    def __init__(self, fn, ttl_s, key=lambda: None):
        self.fn, self.ttl_s, self.key = fn, ttl_s, key
        self.value, self.at, self.of = None, -1e9, object()
        self.lock = threading.Lock()

    def __call__(self):
        key = self.key()
        if key == self.of and time.monotonic() - self.at < self.ttl_s:
            return self.value
        with self.lock:
            if key == self.of and time.monotonic() - self.at < self.ttl_s:
                return self.value
            value = self.fn()
            self.value, self.at, self.of = value, time.monotonic(), key
            return value

    def forget(self):
        self.at = -1e9
