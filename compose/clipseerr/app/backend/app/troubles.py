"""Tells #alerts what broke in clipseerr itself, so a bug is known without
someone opening the log: a page that crashed, an error on the server, videos
that no way of playing plays, YouTube refusing this address.

Real events only. What has another explanation than a bug (a slow line, one
private video, a failure the next try got past) never comes here, or must be
seen more than once (sure). One thing is told once a day, with how often it
happened; and never more than MOST a day, whatever breaks."""

import asyncio
import logging
import re
import time
from collections import OrderedDict

from batlab_common import notify

from .db import Database

log = logging.getLogger("clipseerr.troubles")

AGAIN = 24 * 3600
MOST = 10
# Videos nothing could play, different ones within PLAYER_WINDOW, before it is told.
PLAYER_VIDEOS, PLAYER_WINDOW = 3, 3600
# Reports the page may send in an hour; the rest are dropped.
REPORTS = 60


def clean(text: str, most: int = 300) -> str:
    """Said safely: addresses without what follows their path (a stream's
    holds its key), no mention that would ring anyone, one line."""
    text = re.sub(r"(https?://[^\s?#]+)[?#]\S*", r"\1", text or "")
    text = re.sub(r"\s+", " ", text).replace("@", "(at)").replace("`", "'").strip()
    return text if len(text) <= most else text[:most - 1] + "…"


class Troubles:
    def __init__(self, db: Database, *, url: str, tag: str, version: str, send=notify.send):
        self._db, self._url, self._tag, self._version, self._send = db, url, tag, version, send
        self._seen: OrderedDict[str, list[float]] = OrderedDict()
        self._unplayed: dict[str, tuple[float, str]] = {}
        self._reports: list[float] = []
        self._sending: set[asyncio.Task] = set()

    def tell(self, key: str, subject: str, lines: dict[str, str], sure: int = 1) -> None:
        """Something broke. key: what makes it the same trouble as the last
        one; sure: how often it must be seen in a day before it is told."""
        now = time.time()
        times = [t for t in self._seen.pop(key, []) if now - t < AGAIN] + [now]
        self._seen[key] = times[-1000:]
        while len(self._seen) > 200:
            self._seen.popitem(last=False)
        if not self._url or len(times) < sure:
            return
        told = {k: t for k, t in self._db.get("troubles", {}).items() if now - t < AGAIN}
        if key in told or len(told) >= MOST:
            return
        # Marked first: what breaks again while this is sent isn't told twice.
        self._db.put("troubles", {**told, key: now})
        body = {**lines, "Version": self._version, "Times": str(len(times))}
        text = "\n".join(f"**{name}** {clean(value)}" for name, value in body.items() if value)
        task = asyncio.get_running_loop().create_task(self._deliver(key, subject, text))
        self._sending.add(task)
        task.add_done_callback(self._sending.discard)

    async def _deliver(self, key: str, subject: str, text: str) -> None:
        try:
            await asyncio.to_thread(self._send, self._url, subject, text, tag=self._tag or None, kind="failure")
            log.info("told: %s", subject)
        except Exception as error:  # an alert that can't leave must not break anything else
            log.warning("couldn't tell %r: %s", subject, error)
            # Next time it happens, tried again.
            self._db.put("troubles", {k: t for k, t in self._db.get("troubles", {}).items() if k != key})

    def reported(self) -> bool:
        """Whether one more report from the page is taken this hour."""
        now = time.time()
        self._reports = [t for t in self._reports if now - t < 3600]
        if len(self._reports) >= REPORTS:
            return False
        self._reports.append(now)
        return True

    def unplayed(self, video: str, name: str, why: str) -> None:
        """No way of playing played this video. One is the video's own fault; several are ours, or YouTube's."""
        now = time.time()
        self._unplayed = {v: seen for v, seen in self._unplayed.items() if now - seen[0] < PLAYER_WINDOW}
        self._unplayed[video] = (now, name)
        if len(self._unplayed) >= PLAYER_VIDEOS:
            self.tell("player", "Videos don't play", {
                "Videos": ", ".join(name for _, name in list(self._unplayed.values())[-PLAYER_VIDEOS:]), "Error": why})

    async def drain(self) -> None:
        if self._sending:
            await asyncio.wait(self._sending, timeout=5)
