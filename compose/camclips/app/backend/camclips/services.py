"""Everything the routes use, made once from the config."""

import asyncio
import logging
import os
from dataclasses import dataclass

from .accounts import make_first_admin, open_accounts
from .clips import Clips
from .config import Config
from .db import Database
from .dvr import Dvr, DvrError
from .jobs import Jobs
from .keeper import ClockKeeper
from .times import Clock, Offsets

log = logging.getLogger("camclips")
TIDY_EVERY = 3600


@dataclass
class Services:
    config: Config
    db: Database
    accounts: object
    clock: Clock
    offsets: Offsets
    dvr: Dvr
    clips: Clips
    jobs: Jobs
    keeper: ClockKeeper
    _tidier: asyncio.Task | None = None

    def camera(self, camera_id: str):
        return next((c for c in self.config.cameras if c.id == camera_id), None)

    async def start(self) -> None:
        try:
            await self.dvr.ensure_offsets()
        except DvrError as exc:
            # Read later, at the first search, when the DVR answers.
            log.warning("the DVR doesn't answer at start: %s", exc)
        await self.jobs.start()
        self.keeper.start()
        self._tidier = asyncio.create_task(self._tidy(), name="camclips-tidy")

    async def stop(self) -> None:
        await self.keeper.stop()
        await self.jobs.stop()
        if self._tidier:
            self._tidier.cancel()
        await self.dvr.close()
        self.db.close()

    async def _tidy(self) -> None:
        while True:
            try:
                self.clips.tidy()
            except Exception:  # noqa: BLE001
                log.exception("tidying the videos failed")
            await asyncio.sleep(TIDY_EVERY)


def build(config: Config) -> Services:
    db = Database(config.database)
    accounts = open_accounts(db)
    make_first_admin(accounts, db, config.admin_user, config.admin_password)
    clock = Clock(config.zone)
    offsets = Offsets(db)
    dvr = Dvr(config, offsets)
    clips = Clips(db, config.clips_dir, config.keep_days, config.clips_bytes)
    jobs = Jobs(config, dvr, clips, clock)
    keeper = ClockKeeper(dvr, offsets, clock, enabled=os.environ.get("CAMCLIPS_SYNC_DVR_CLOCK", "true").lower()
                         not in ("0", "false", "no", "off"),
                         notify_url=os.environ.get("CAMCLIPS_APPRISE_URL", "").strip(),
                         tag=os.environ.get("CAMCLIPS_APPRISE_TAG", "").strip() or None)
    return Services(config, db, accounts, clock, offsets, dvr, clips, jobs, keeper)
