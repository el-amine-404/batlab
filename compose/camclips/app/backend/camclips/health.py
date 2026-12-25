"""Tells #cameras what the DVR knows and nobody would see: a camera that gives
no video, recording that stopped, a disk that fails.

A DVR that is off or sends nothing is camwatch's to say (compose/frigate); it
can't see these: an input whose camera is unplugged goes on sending pictures.
So when the DVR doesn't answer, nothing is concluded here.

Only small questions (6 to 90 ms each, the DVR's processor stays at 5%;
measured 2026-12-25): nothing is detected in the pictures. Each problem must be
seen three times in a row, is told once, again each day while it lasts, and
when it is over. What was told outlives a restart (table `troubles`)."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

from batlab_common import notify

from .config import Config
from .db import Database
from .dvr import Dvr, DvrError
from .times import Clock

log = logging.getLogger("camclips.health")

EVERY = 60
# How often each thing is asked, in rounds of EVERY.
RECORDING, DISK, SMART = 5, 5, 24 * 60
SURE = 3
AGAIN = 24 * 3600
# The newest recording is normally seconds old.
SILENT = timedelta(minutes=10)
# The disk's own counters of places it couldn't read or write: they only go up when it is dying.
BAD = {5: "replaced sectors", 197: "sectors waiting to be replaced", 198: "unreadable sectors"}

Trouble = tuple[str, str]  # its key ("video:rooftop"), and what to say of it


def lasted(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 120:
        return f"{minutes} min"
    return f"{round(minutes / 60)} h" if minutes < 2880 else f"{round(minutes / 1440)} days"


class Health:
    def __init__(self, config: Config, db: Database, dvr: Dvr, clock: Clock, *, notify_url: str, tag: str | None):
        self.config, self.db, self.dvr, self.clock = config, db, dvr, clock
        self.notify_url, self.tag = notify_url, tag
        self._names = {c.id: c.name for c in config.cameras}
        self._seen: dict[str, int] = {}
        self._since: dict[str, float] = {}
        self._recorded: dict[str, datetime] = {}
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self.notify_url:
            self._task = asyncio.create_task(self._loop(), name="camclips-health")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self) -> None:
        round_ = 0
        while True:
            for every, kind, look in ((1, "video", self.video), (RECORDING, "recording", self.recording),
                                      (DISK, "disk", self.disk), (SMART, "smart", self.smart)):
                # A doubt is looked at again soon: the disk's daily look too.
                if round_ % every == 0 or (round_ % RECORDING == 0 and self._doubt(kind)):
                    await self.look(kind, look)
            round_ += 1
            await asyncio.sleep(EVERY)

    def _doubt(self, kind: str) -> bool:
        return any(key.startswith(f"{kind}:") for key in self._seen)

    async def look(self, kind: str, ask: Callable[[], Awaitable[list[Trouble]]]) -> None:
        try:
            await self._judge(kind, await ask())
        except DvrError as exc:
            log.info("couldn't look at %s: %s", kind, exc)  # no answer proves nothing
        except Exception:  # noqa: BLE001
            log.exception("looking at %s failed", kind)

    # ---- what is asked ------------------------------------------------------------------------

    async def video(self) -> list[Trouble]:
        empty = await self.dvr.without_video()
        return [(f"video:{c.id}", str(c.channel)) for c in self.config.cameras if c.channel in empty]

    async def recording(self) -> list[Trouble]:
        now, found = datetime.now(timezone.utc), []
        for camera in self.config.cameras:
            if f"video:{camera.id}" in self._seen:
                continue  # nothing to record: that is told already
            blocks = await self.dvr.search(camera.track, now - SILENT, now + timedelta(minutes=1))
            if blocks:
                self._recorded[camera.id] = min(now, max(b.end for b in blocks))
            else:
                last = self._recorded.get(camera.id)
                found.append((f"recording:{camera.id}", self.clock.wall(last)[11:16] if last else ""))
        return found

    async def disk(self) -> list[Trouble]:
        disks = await self.dvr.disks()
        if not disks:
            return [("disk:0", "The DVR sees no disk")]
        return [(f"disk:{n}", f"The DVR says: {status or 'nothing'}") for n, status in disks.items()
                if status not in ("ok", "idle")]

    async def smart(self) -> list[Trouble]:
        found = []
        for n in await self.dvr.disks():
            health = await self.dvr.smart(n)
            said = [] if health["ok"] else ["It fails its own test"]
            for attribute, name in BAD.items():
                if count := health["counts"].get(attribute, 0):
                    said.append(f"{count} {name}")
            if said:
                found.append((f"smart:{n}", ", ".join(said)))
        return found

    # ---- what is told ---------------------------------------------------------------------------

    async def _judge(self, kind: str, found: list[Trouble]) -> None:
        now, seen = time.time(), dict(found)
        told = {r["key"]: r for r in self.db.all("SELECT * FROM troubles") if r["key"].startswith(f"{kind}:")}
        for key in [k for k in self._seen if k.startswith(f"{kind}:") and k not in seen]:
            del self._seen[key], self._since[key]
        due = []
        for key, what in found:
            self._seen[key] = self._seen.get(key, 0) + 1
            self._since.setdefault(key, told[key]["since"] if key in told else now)
            before = told.get(key)
            if self._seen[key] >= SURE and (before is None or now - before["told"] >= AGAIN):
                due.append(key)
        if due and await self._tell(*self._card(kind, due, seen)):
            for key in due:
                self.db.run("INSERT OR REPLACE INTO troubles (key, since, told, what) VALUES (?, ?, ?, ?)",
                            (key, self._since[key], now, seen[key]))
        over = [key for key in told if key not in seen]
        if over and await self._tell(*self._over(kind, over, now - min(told[k]["since"] for k in over))):
            for key in over:
                self.db.run("DELETE FROM troubles WHERE key = ?", (key,))

    def _cameras(self, keys: list[str]) -> str:
        return ", ".join(self._names.get(k.split(":")[1], k.split(":")[1]) for k in keys)

    def _card(self, kind: str, keys: list[str], what: dict[str, str]) -> tuple[str, str, list[tuple[str, str]]]:
        since = self.clock.wall(datetime.fromtimestamp(min(self._since[k] for k in keys), timezone.utc))
        when = since[11:16] if since[:10] == self.clock.today().isoformat() else since[:16].replace("T", " ")
        if kind == "video":
            inputs = " and ".join(what[k] for k in keys)
            return f"No video from {self._cameras(keys)}", "failure", [
                ("Since", when), ("Check", f"the camera's power and cable, input {inputs} of the DVR")]
        if kind == "recording":
            last = min((what[k] for k in keys if what[k]), default="")
            return f"The DVR stopped recording {self._cameras(keys)}", "failure", [
                *([("Last recording", last)] if last else []),
                ("Check", "the disk and the recording schedule, in the DVR's menu")]
        return "The DVR's disk is failing", "failure", [
            ("Found", "; ".join(what[k] for k in keys)), ("Since", when),
            ("Do", "save the videos you need, then replace the disk")]

    def _over(self, kind: str, keys: list[str], seconds: float) -> tuple[str, str, list[tuple[str, str]]]:
        title = {"video": f"Video is back from {self._cameras(keys)}",
                 "recording": f"The DVR records {self._cameras(keys)} again"}.get(kind, "The DVR's disk is fine again")
        return title, "success", [("Lasted", lasted(seconds))]

    async def _tell(self, title: str, kind: str, fields: list[tuple[str, str]]) -> bool:
        try:
            await asyncio.to_thread(notify.send, self.notify_url, title, notify.fields_text(fields), self.tag, kind)
        except Exception as exc:  # noqa: BLE001 (tried again at the next look)
            log.warning("couldn't send %r: %s", title, exc)
            return False
        log.info("told: %s %s", title, json.dumps(dict(fields), ensure_ascii=False))
        return True
