"""Keeps the DVR's clock on Morocco's time, by itself.

The DVR takes its time from NTP (right to the second) but its time zone is a
fixed offset, set by hand. Morocco's offset changes: it was UTC+1 with UTC+0
during Ramadan until 2026-09-20, UTC+0 since (tzdata 2026e). The system's
tzdata knows each change, and the image's is kept current by Renovate's base
image bumps. Every ten minutes:

- the DVR's offset is read. One not in the history (someone set it on the
  DVR) goes in, from now: its recordings are read with it from then on.
- if it differs from the home's offset now, the DVR is set to the home's,
  read again, and the change goes in the history (times.Offsets) and to
  Discord. Once in 6 hours at most, so a DVR that refuses isn't asked all day.

CAMCLIPS_SYNC_DVR_CLOCK=false turns the setting off (the reading stays). It
is off on lab2: the DVR (V4.25.001) took a time zone set this way in what it
reports but not in its on-screen clock nor its recordings (2026-12-18)."""

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from batlab_common import notify

from .dvr import Dvr, DvrError
from .times import Clock, Offsets

log = logging.getLogger("camclips.clock")

EVERY = 600
RETRY = 6 * 3600


def utc_text(offset: timedelta) -> str:
    minutes = int(offset.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    hours, rest = divmod(abs(minutes), 60)
    return f"UTC{sign}{hours}" + (f":{rest:02d}" if rest else "")


class ClockKeeper:
    def __init__(self, dvr: Dvr, offsets: Offsets, clock: Clock, *, enabled: bool, notify_url: str, tag: str):
        self.dvr = dvr
        self.offsets = offsets
        self.clock = clock
        self.enabled = enabled
        self.notify_url = notify_url
        self.tag = tag
        self._tried_at = 0.0
        self._task: asyncio.Task | None = None
        # For the status: what was seen last.
        self.dvr_offset: timedelta | None = None
        self.checked_at: float | None = None
        self.problem: str | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name="camclips-clock")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    def home_offset(self, moment: datetime | None = None) -> timedelta:
        return (moment or datetime.now(timezone.utc)).astimezone(self.clock.zone).utcoffset() or timedelta()

    async def _loop(self) -> None:
        while True:
            try:
                await self.check()
                self.problem = None
            except DvrError as exc:
                self.problem = str(exc)
                log.warning("couldn't check the DVR's clock: %s", exc)
            except Exception:  # noqa: BLE001
                log.exception("checking the DVR's clock failed")
            await asyncio.sleep(EVERY)

    async def check(self) -> None:
        await self.dvr.ensure_offsets()
        offset, zone, mode = await self.dvr.clock()
        self.dvr_offset, self.checked_at = offset, time.time()
        if offset != self.offsets.current():
            log.warning("the DVR's offset changed to %s (%s) outside camclips: recordings from now are read with it",
                        utc_text(offset), zone)
            self.offsets.add(time.time(), offset)
        home = self.home_offset()
        if offset == home or not self.enabled:
            return
        if time.time() - self._tried_at < RETRY:
            return
        self._tried_at = time.time()
        if mode.upper() != "NTP":
            log.warning("the DVR's clock is set by hand (%s), not by NTP; its time zone is left alone", mode)
            return
        log.info("the DVR is on %s, Morocco on %s: setting the DVR", utc_text(offset), utc_text(home))
        moment = time.time()
        now_reads = await self.dvr.set_zone(home)
        if now_reads != home:
            await self._tell("Couldn't set the DVR's clock", "warning", [
                ("DVR", f"{utc_text(now_reads)}, Morocco is {utc_text(home)}"),
                ("Effect", "the DVR's on-screen time is off; camclips still finds recordings at the right time"),
                ("Fix", "DVR web page > Configuration > System > Time Settings > Time Zone"),
            ])
            return
        self.offsets.add(moment, home)
        self.dvr_offset = home
        await self._tell("DVR clock set to Morocco time", "info", [
            ("Was", utc_text(offset)),
            ("Now", utc_text(home)),
            ("Since", self.clock.wall(datetime.fromtimestamp(moment, timezone.utc)).replace("T", " ")),
        ])

    async def _tell(self, title: str, kind: str, fields: list[tuple[str, str]]) -> None:
        if not self.notify_url:
            return
        try:
            await asyncio.to_thread(notify.send, self.notify_url, title, notify.fields_text(fields), self.tag, kind)
        except Exception as exc:  # noqa: BLE001 (a message that doesn't go out is logged, nothing more)
            log.warning("couldn't send %r: %s", title, exc)
