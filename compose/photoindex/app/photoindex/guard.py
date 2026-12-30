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

    def __init__(self, app, prefix="/api/v1/", skip=("/api/v1/auth/", "/api/v1/health"), at_once=CHANGES_AT_ONCE, wait_s=WAIT_S):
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
                return await _answer(send, 503, "lab2 is busy with other changes: try again in a moment.")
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


async def _answer(send, status, detail):
    import json
    body = json.dumps({"detail": detail}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            (b"cache-control", b"no-store")]})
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
