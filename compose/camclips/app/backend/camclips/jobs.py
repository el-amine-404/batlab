"""Making a video, one at a time, in steps the page shows as they go:

1. finding: which of the DVR's blocks hold the stretch (dvr.py);
2. downloading: each block not kept from an earlier video, whole;
3. preparing: the block made seekable (media.py);
4. encoding: the stretch of each block copied ("original") or converted to
   H.264 at the size asked;
5. finishing: the parts joined, its picture, the row (clips.py).

A video is one camera's, of one or more stretches. The other kind of job
converts an H.265 video already made, for a browser that can't play it.

Blocks are kept for the next video (work/blocks, up to cache_bytes, the
least recently used going first): a second video of the same hour skips the
download. The block being written now is never kept: it grows.

What the person reads on failure is a sentence that says what to do; the log
has the detail. A stretch can't be asked of a time not recorded yet, nor be
longer than max_minutes."""

import asyncio
import logging
import os
import shutil
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .clips import Clip, Clips
from .config import Camera, Config
from .dvr import Block, Dvr, DvrError
from .media import ENCODERS, Cancelled, Encoder, MediaError, cut, encode, join, make_seekable, pick_encoder, poster, probe
from .times import Clock

log = logging.getLogger("camclips.jobs")

STEPS = ("queued", "finding", "downloading", "preparing", "encoding", "finishing")
# The DVR writes a few seconds late: the newest moment a video may reach.
LAG = timedelta(seconds=30)
# A block that ended this recently may still be the one being written.
OPEN = timedelta(minutes=10)
KEEP_JOBS = 30
MOST_WAITING = 20
# Free space left on the disk after a download, at the least.
MARGIN = 2 * 1024**3


class Refused(Exception):
    """A video that can't be asked for: said to the person (422)."""


@dataclass
class Job:
    id: str
    camera: Camera
    # What it shows, UTC, in the order it plays.
    stretches: list[tuple[datetime, datetime]]
    quality: str
    # Whether the file says when and which camera, in its name and inside.
    named: bool
    by: str
    # The video to convert for browsers without H.265, for that kind of job.
    convert: Clip | None = None
    created_at: float = field(default_factory=time.time)
    state: str = "queued"  # queued, running, done, failed, cancelled
    step: str = "queued"
    # Of the current step, 0 to 1; None when it can't be told.
    progress: float | None = None
    detail: str = "Waiting for the video before it."
    error: str | None = None
    clip_id: str | None = None
    skipped: float = 0.0
    bytes_done: int = 0
    bytes_total: int = 0
    finished_at: float | None = None
    cancel: bool = False

    @property
    def start(self) -> datetime:
        return self.stretches[0][0]

    @property
    def end(self) -> datetime:
        return self.stretches[-1][1]

    @property
    def length(self) -> float:
        return sum((end - start).total_seconds() for start, end in self.stretches)

    def say(self, step: str, detail: str, progress: float | None = None) -> None:
        self.step, self.detail, self.progress = step, detail, progress


@dataclass(frozen=True)
class Part:
    block: Block
    # Seconds into the block, and how long.
    offset: float
    length: float
    start: datetime


def _human(seconds: float) -> str:
    seconds = round(seconds)
    if seconds < 60:
        return f"{seconds} s"
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min {rest} s" if rest else f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min"


def _gb(size: int) -> str:
    return f"{size / 1024**3:.1f} GB"


class Jobs:
    def __init__(self, config: Config, dvr: Dvr, clips: Clips, clock: Clock):
        self.config = config
        self.dvr = dvr
        self.clips = clips
        self.clock = clock
        self.jobs: dict[str, Job] = {}
        self._queue: asyncio.Queue[Job] = asyncio.Queue()
        self._worker: asyncio.Task | None = None
        self.encoder: Encoder | None = None
        self.blocks = config.work_dir / "blocks"
        self.scratch = config.work_dir / "jobs"
        # Blocks a running job reads: never evicted under it.
        self._in_use: set[Path] = set()

    # ---- life ---------------------------------------------------------------------------------

    async def start(self) -> None:
        for folder in (self.blocks, self.scratch):
            folder.mkdir(parents=True, exist_ok=True)
        # What a stop left half done.
        shutil.rmtree(self.scratch, ignore_errors=True)
        self.scratch.mkdir(parents=True, exist_ok=True)
        for path in self.blocks.iterdir():
            if path.suffix != ".mkv":
                path.unlink(missing_ok=True)
        self.encoder = await pick_encoder(self.config.vaapi_device)
        log.info("videos are encoded by: %s", self.encoder.label)
        self._worker = asyncio.create_task(self._work(), name="camclips-jobs")

    async def stop(self) -> None:
        for job in self.jobs.values():
            job.cancel = True
        if self._worker:
            self._worker.cancel()
            try:
                await self._worker
            except (asyncio.CancelledError, Exception):
                pass

    # ---- asking -------------------------------------------------------------------------------

    async def ask(self, camera: Camera, stretches: list[tuple[datetime, datetime]], quality: str, named: bool,
                  by: str) -> Job:
        newest = datetime.now(timezone.utc) - LAG
        if not stretches:
            raise Refused("There is nothing to save.")
        for start, end in stretches:
            length = (end - start).total_seconds()
            if length <= 0:
                raise Refused("The end must be after the start.")
            if length > self.config.max_minutes * 60:
                raise Refused(f"A part is at most {_human(self.config.max_minutes * 60)} long; this is {_human(length)}.")
            if end > newest:
                raise Refused(f"The end is still to come: the DVR has recorded up to {self.clock.wall(newest)[11:]}.")
        return self._add(Job(uuid.uuid4().hex[:12], camera, stretches, quality, named, by))

    def ask_watchable(self, camera: Camera, clip: Clip, by: str) -> Job:
        """The converted copy of an H.265 video; the job already doing it when there is one."""
        for job in self.jobs.values():
            if job.convert and job.convert.id == clip.id and job.state in ("queued", "running"):
                return job
        start = datetime.fromtimestamp(clip.start_at, timezone.utc)
        return self._add(Job(uuid.uuid4().hex[:12], camera, [(start, start + timedelta(seconds=clip.duration))],
                             "hd", False, by, convert=clip))

    def _add(self, job: Job) -> Job:
        if sum(j.state in ("queued", "running") for j in self.jobs.values()) >= MOST_WAITING:
            raise Refused(f"{MOST_WAITING} videos are waiting already. Let some finish first.")
        self.jobs[job.id] = job
        self._forget_old()
        self._queue.put_nowait(job)
        return job

    def cancel(self, job_id: str) -> Job | None:
        job = self.jobs.get(job_id)
        if job and job.state in ("queued", "running"):
            job.cancel = True
            if job.state == "queued":
                self._end(job, "cancelled", "Cancelled.")
        return job

    def position(self, job: Job) -> int:
        """How many are before it."""
        if job.state != "queued":
            return 0
        return sum(1 for j in self.jobs.values() if j.state in ("queued", "running") and j.created_at < job.created_at)

    def _forget_old(self) -> None:
        ended = sorted((j for j in self.jobs.values() if j.state not in ("queued", "running")),
                       key=lambda j: j.created_at)
        for job in ended[:-KEEP_JOBS] if len(ended) > KEEP_JOBS else []:
            del self.jobs[job.id]

    def _end(self, job: Job, state: str, detail: str, error: str | None = None) -> None:
        job.state, job.detail, job.error = state, detail, error
        job.progress = None
        job.finished_at = time.time()

    # ---- the work -----------------------------------------------------------------------------

    async def _work(self) -> None:
        while True:
            job = await self._queue.get()
            if job.state != "queued":
                continue
            job.state = "running"
            folder = self.scratch / job.id
            folder.mkdir(parents=True, exist_ok=True)
            try:
                await (self._convert(job, folder) if job.convert else self._make(job, folder))
            except Cancelled:
                self._end(job, "cancelled", "Cancelled.")
            except (DvrError, MediaError, Refused) as exc:
                message = self.dvr.scrub(str(exc))
                if isinstance(exc, MediaError):
                    log.error("video %s failed: %s", job.id, message)
                    message = "ffmpeg couldn't make the video. Try again; if it fails again, camclips' log says why."
                else:
                    log.warning("video %s failed: %s", job.id, message)
                self._end(job, "failed", message, message)
            except Exception as exc:  # noqa: BLE001 (a job must never stop the worker)
                log.exception("video %s failed", job.id)
                self._end(job, "failed", "Something went wrong on the server; camclips' log says what.",
                          self.dvr.scrub(f"{type(exc).__name__}: {exc}"))
            finally:
                shutil.rmtree(folder, ignore_errors=True)
                self._in_use.clear()
                self._trim_cache()

    def _check(self, job: Job) -> None:
        if job.cancel:
            raise Cancelled

    async def _make(self, job: Job, folder: Path) -> None:
        camera = job.camera
        job.say("finding", "Asking the DVR where this was recorded.")
        parts = []
        for start, end in job.stretches:
            for block in await self.dvr.blocks_for(camera.track, start, end):
                first, last = max(start, block.start), min(end, block.end)
                if (last - first).total_seconds() >= 1:
                    parts.append(Part(block, (first - block.start).total_seconds(), (last - first).total_seconds(),
                                      first))
            self._check(job)
        if not parts:
            earliest = await self.dvr.earliest(camera.track)
            if earliest and job.end <= earliest:
                raise Refused(f"The DVR no longer has this: its oldest recording of {camera.name} is from "
                              f"{self.clock.wall(earliest).replace('T', ' at ')[:-3]}.")
            raise Refused(f"Nothing was recorded on {camera.name} between {self.clock.wall(job.start)[11:]} "
                          f"and {self.clock.wall(job.end)[11:]} (the camera or the DVR was off).")

        # ---- download what isn't kept ----
        now = datetime.now(timezone.utc)
        needed = {p.block.key: p.block for p in parts}
        files: dict[str, Path] = {}
        missing = []
        for key, block in needed.items():
            kept = self.blocks / f"{key}.mkv"
            if kept.exists() and block.end < now - OPEN:
                os.utime(kept)
                files[key] = kept
                self._in_use.add(kept)
            else:
                missing.append(block)
        job.bytes_total = sum(b.size for b in missing)
        if missing:
            self._make_room(job.bytes_total * 2)
            free = shutil.disk_usage(self.config.work_dir).free
            if free < job.bytes_total * 2 + MARGIN:
                raise Refused(f"Not enough free disk space on the server: {_gb(free)} free, "
                              f"{_gb(job.bytes_total * 2 + MARGIN)} needed. Remove old videos or try a shorter one.")
        done_before = 0
        for n, block in enumerate(missing, start=1):
            raw = folder / f"{block.key}.ps"
            what = f"block {n} of {len(missing)}" if len(missing) > 1 else "the recording"
            job.say("downloading", f"Downloading {what} from the DVR.", 0.0)

            def progress(done: int, base=done_before) -> None:
                job.bytes_done = base + done
                job.progress = min(1.0, job.bytes_done / job.bytes_total) if job.bytes_total else None

            await self.dvr.download(block, raw, progress, lambda: job.cancel)
            done_before += raw.stat().st_size
            self._check(job)
            job.say("preparing", "Preparing the recording.", None)
            still_open = block.end >= now - OPEN
            target = (folder if still_open else self.blocks) / f"{block.key}.mkv"
            temporary = target.with_suffix(".part")
            await make_seekable(raw, temporary, lambda: job.cancel)
            raw.unlink(missing_ok=True)
            temporary.rename(target)
            files[block.key] = target
            self._in_use.add(target)

        # ---- encode each part ----
        total = sum(p.length for p in parts)
        made: list[Path] = []
        done = 0.0
        for n, part in enumerate(parts):
            source = files[part.block.key]
            info = await probe(source)
            length = min(part.length, max(0.0, info.duration - part.offset))
            if length < 1:
                continue
            dest = folder / f"part{n}.mp4"
            job.say("encoding", "Copying it." if job.quality == "original" else "Converting it.", done / total)

            def progress(seconds: float, base=done) -> None:
                job.progress = min(1.0, (base + seconds) / total)

            if job.quality == "original":
                await cut(source, part.offset, length, dest, progress, lambda: job.cancel)
            else:
                await self._encode(job, source, part.offset, length, dest, progress, job.quality)
            made.append(dest)
            done += length
            self._check(job)
        if not made:
            raise Refused(f"Nothing was recorded on {camera.name} at that time.")

        # ---- finish ----
        job.say("finishing", "Finishing.", None)
        clip_id = self.clips.new_id()
        final = folder / "final.mp4"
        first = parts[0].start
        tags = {}
        if job.named:
            tags = {"title": f"{camera.name}, {self.clock.wall(first).replace('T', ' ')}",
                    "creation_time": first.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "comment": self.clock.said(first, self.dvr.offsets)}
        if len(made) == 1 and not tags:
            made[0].rename(final)
        else:
            await join(made, final, lambda: job.cancel, tags)
        for path in made:
            path.unlink(missing_ok=True)
        info = await probe(final)
        picture = folder / "final.jpg"
        try:
            await poster(final, picture)
        except MediaError as exc:
            log.warning("no picture for video %s: %s", job.id, exc)
        # To another disk: a big one takes a while.
        await self._keep(final, self.clips.video(clip_id))
        if picture.exists():
            await self._keep(picture, self.clips.picture(clip_id))
        job.skipped = max(0.0, job.length - done)
        name = f"{camera.id}-{self.clock.file_stamp(first)}.mp4" if job.named else f"video-{clip_id[:6]}.mp4"
        clip = Clip(clip_id, camera.id, name, first.timestamp(), job.end.timestamp(), info.duration,
                    self.clips.video(clip_id).stat().st_size, info.width, info.height, job.skipped, time.time(), job.by,
                    job.quality, info.codec)
        self.clips.add(clip)
        self.clips.tidy()
        job.clip_id = clip_id
        note = f" ({_human(job.skipped)} weren't recorded and are skipped)" if job.skipped >= 2 else ""
        self._end(job, "done", f"Ready{note}.")
        log.info("video %s: %s, %s of %s, %.1f MB", clip_id, clip.quality, _human(info.duration), camera.name,
                 clip.size / 1e6)

    @staticmethod
    async def _keep(path: Path, dest: Path) -> None:
        temporary = dest.with_name(dest.name + ".part")
        await asyncio.to_thread(shutil.move, path, temporary)
        temporary.rename(dest)

    async def _encode(self, job: Job, source: Path, offset: float, length: float, dest: Path, progress,
                      quality: str) -> None:
        try:
            await encode(self.encoder, self.config.vaapi_device, source, offset, length, dest, progress,
                         lambda: job.cancel, quality)
        except MediaError as exc:
            if self.encoder.name == "cpu":
                raise
            log.warning("the iGPU failed on video %s (%s); the CPU does it", job.id, self.dvr.scrub(str(exc)))
            await encode(ENCODERS["cpu"], "", source, offset, length, dest, progress, lambda: job.cancel, quality)

    async def _convert(self, job: Job, folder: Path) -> None:
        """The copy of an H.265 video that every browser plays."""
        clip = job.convert
        source = self.clips.video(clip.id)
        if not source.exists():
            raise Refused("That video was deleted.")
        job.say("encoding", "Converting it for watching.", 0.0)

        def progress(seconds: float) -> None:
            job.progress = min(1.0, seconds / clip.duration) if clip.duration else None

        dest = folder / "watch.mp4"
        await self._encode(job, source, 0, clip.duration, dest, progress, "hd")
        size = dest.stat().st_size
        await self._keep(dest, self.clips.watch(clip.id))
        if self.clips.get(clip.id):
            self.clips.watchable(clip.id, size)
        else:
            self.clips.watch(clip.id).unlink(missing_ok=True)  # deleted meanwhile
        job.clip_id = clip.id
        self._end(job, "done", "Ready.")

    # ---- the kept blocks ------------------------------------------------------------------------

    def _kept(self) -> list[Path]:
        return sorted((p for p in self.blocks.glob("*.mkv")), key=lambda p: p.stat().st_mtime)

    def _trim_cache(self, extra: int = 0) -> None:
        kept = self._kept()
        total = sum(p.stat().st_size for p in kept)
        for path in kept:
            if total + extra <= self.config.cache_bytes:
                break
            if path in self._in_use:
                continue
            total -= path.stat().st_size
            path.unlink(missing_ok=True)

    def _make_room(self, wanted: int) -> None:
        """Kept blocks go, oldest first, while the disk lacks wanted bytes."""
        for path in self._kept():
            if shutil.disk_usage(self.config.work_dir).free >= wanted + MARGIN:
                return
            if path not in self._in_use:
                path.unlink(missing_ok=True)
        self._trim_cache(wanted)

    def cache_used(self) -> int:
        return sum(p.stat().st_size for p in self._kept())
