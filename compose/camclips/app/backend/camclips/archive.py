"""Every block the DVR holds. The DVR takes 10 to 15 s to list ten weeks of
them, so those from before yesterday are asked for at the start and every
REFRESH seconds, and kept: they don't change, except that the oldest go. The
last two days are asked for again after FRESH seconds."""

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from .config import Camera, Config
from .dvr import Block, Dvr, DvrError
from .times import Clock

log = logging.getLogger("camclips.archive")

REFRESH = 1800
RETRY = 60
FRESH = 20


class Archive:
    def __init__(self, config: Config, dvr: Dvr, clock: Clock):
        self.config = config
        self.dvr = dvr
        self.clock = clock
        # Camera → until when its old blocks go, and they.
        self._old: dict[str, tuple[datetime, list[Block]]] = {}
        # Camera → when it was put together, and all its blocks.
        self._all: dict[str, tuple[float, list[Block]]] = {}
        self._gates = {c.id: asyncio.Lock() for c in config.cameras}
        self._reader: asyncio.Task | None = None

    def start(self) -> None:
        self._reader = asyncio.create_task(self._read(), name="camclips-archive")

    def stop(self) -> None:
        if self._reader:
            self._reader.cancel()

    async def _read(self) -> None:
        while True:
            wait = REFRESH
            for camera in self.config.cameras:
                try:
                    await self._refresh(camera)
                except DvrError as exc:
                    log.info("listing %s's recordings failed: %s", camera.id, exc)
                    wait = RETRY
                except Exception:  # noqa: BLE001
                    log.exception("listing %s's recordings failed", camera.id)
            await asyncio.sleep(wait)

    async def _refresh(self, camera: Camera) -> tuple[datetime, list[Block]]:
        until = self.clock.day_bounds(self.clock.today() - timedelta(days=1))[0]
        earliest = await self.dvr.earliest(camera.track)
        old = await self.dvr.search(camera.track, earliest, until) if earliest and earliest < until else []
        self._old[camera.id] = (until, old)
        return until, old

    async def blocks(self, camera: Camera) -> list[Block]:
        """Oldest first, each once."""
        async with self._gates[camera.id]:
            made, known = self._all.get(camera.id, (0.0, []))
            if known and time.monotonic() - made < FRESH:
                return known
            until, old = self._old.get(camera.id) or await self._refresh(camera)
            whole: dict[str, Block] = {}
            for block in [*old, *await self.dvr.search(camera.track, until, datetime.now(timezone.utc))]:
                # One across `until` is in both, cut by one of the searches: the longest is it.
                before = whole.get(block.key)
                if before is None or block.end - block.start > before.end - before.start:
                    whole[block.key] = block
            blocks = sorted(whole.values(), key=lambda b: b.start)
            self._all[camera.id] = (time.monotonic(), blocks)
            return blocks

    async def wall_of(self, camera: Camera, moment: datetime) -> datetime | None:
        """Where a moment is on the DVR's clock; None when nothing was recorded then."""
        blocks = await self.blocks(camera)
        for block in reversed(blocks):
            if block.start <= moment < block.end:
                return block.wall_at(moment)
        if blocks and moment >= blocks[-1].end:
            # Being written since the last search.
            return blocks[-1].wall_at(moment)
        return None
