"""The timeline's photos: one for every second recorded, 640x360, for the page
to show while a finger moves through the days. Nothing decides what is worth
one: every moment recorded gets its own.

They are packed: a part is at most 600 photos (ten minutes) as a small H.264
video of 8 photos a second, so photo n of a part is at (n + 0.5) / 8 s of it
and shows the second `start + n`. Beside each part is a strip, a JPEG of ten
little pictures, one a minute, which the timeline is drawn with. About 20 GB
for everything the DVR holds (measured 2026-12-25); as single JPEGs it would
be ten times that.

Two makers:
- the past: each of the DVR's blocks is downloaded once, straight into ffmpeg,
  which decodes its key frames (one a second) on the iGPU. The day somebody
  looks at goes first, then the newest. It waits while somebody watches, while
  a video is made, and while lab2 is hot.
- live: one ffmpeg per camera reads the DVR's sub stream, for the block still
  being written. Its parts are a minute long and a second or so off; the
  block's own replace them once it is finished.

The files' names are the index (<start>-<photos>.mp4, live ones l<start>-…):
nothing else to keep in step with them. A part goes when the DVR has
overwritten what it shows."""

import asyncio
import contextlib
import logging
import re
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

from .archive import Archive
from .config import Camera, Config
from .dvr import Block, Dvr, DvrError
from .jobs import OPEN
from .feed import Feed
from .media import FFMPEG, MediaError, frames_in
from .times import Clock

log = logging.getLogger("camclips.pictures")

# Photos in a part, and in one second of its video.
PART = 600
RATE = 8
LIVE_PART = 60
SIZE = (640, 360)
# The strip: a little picture a minute.
EVERY = 60
TILE = (192, 108)
# Two of the DVR's blocks this close are one recording, and a block's photos
# may be this many short of it (its last pictures).
JOINED = 3
# The live picture is this old when it gets here.
LATE = 1
REST = 5
TRIES = 3
# What failed that often is tried again after this long (seconds): nothing is left out for good.
AGAIN = 6 * 3600
# While somebody watches, a block half done waits this long before it is given up (seconds).
PATIENCE = 900
# After the page asks the DVR for a picture, the DVR is left to it this long (seconds).
ASKED = 4.0
NAME = re.compile(r"(l?)([0-9]{9,11})-([0-9]{1,3})\.mp4")


def heat() -> float | None:
    """The hottest of the machine's sensors, in °C."""
    found = []
    for zone in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        with contextlib.suppress(OSError, ValueError):
            found.append(int(zone.read_text()) / 1000)
    return max(found) if found else None


@dataclass(frozen=True, order=True)
class Part:
    # UTC seconds of its first photo, and how many it has.
    start: int
    length: int
    live: bool = False

    @property
    def end(self) -> int:
        return self.start + self.length

    @property
    def name(self) -> str:
        return f"{'l' if self.live else ''}{self.start}-{self.length}"


def merge(spans: list[tuple[int, int]], gap: int = JOINED) -> list[tuple[int, int]]:
    """Spans (sorted or not) with those at most `gap` apart made one."""
    out: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if out and start - out[-1][1] <= gap:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def within(spans: list[tuple[int, int]], first: int, last: int) -> int:
    """How many seconds of [first, last) the merged spans cover."""
    return sum(max(0, min(end, last) - max(start, first)) for start, end in spans)


class Store:
    def __init__(self, folder: Path):
        self.folder = folder
        self._lock = threading.RLock()
        self._parts: dict[str, set[Part]] = {}
        self._spans: dict[tuple[str, bool], list[tuple[int, int]]] = {}
        folder.mkdir(parents=True, exist_ok=True)

    def read(self) -> None:
        """The index, from what is on the disk."""
        with self._lock:
            self._parts.clear()
            self._spans.clear()
            for path in self.folder.glob("*/*/*.mp4"):
                if found := NAME.fullmatch(path.name):
                    self._parts.setdefault(path.parent.parent.name, set()).add(
                        Part(int(found[2]), int(found[3]), bool(found[1])))

    def path(self, camera: str, part: Part, kind: str = ".mp4") -> Path:
        # A folder a day: thousands of files in one would be slow to list.
        day = datetime.fromtimestamp(part.start, timezone.utc).strftime("%Y-%m-%d")
        return self.folder / camera / day / f"{part.name}{kind}"

    def _changed(self, camera: str) -> None:
        self._spans.pop((camera, False), None)
        self._spans.pop((camera, True), None)

    def add(self, camera: str, part: Part, video: Path, strip: Path) -> None:
        """Takes the two files in (they are moved)."""
        dest = self.path(camera, part)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if strip.exists():
            strip.replace(self.path(camera, part, ".jpg"))
        video.replace(dest)
        with self._lock:
            self._parts.setdefault(camera, set()).add(part)
            self._changed(camera)

    def remove(self, camera: str, part: Part) -> None:
        with self._lock:
            self._parts.get(camera, set()).discard(part)
            self._changed(camera)
        for kind in (".mp4", ".jpg"):
            self.path(camera, part, kind).unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            self.path(camera, part).parent.rmdir()  # its last one

    def spans(self, camera: str, live: bool = True) -> list[tuple[int, int]]:
        """What has its photos, joined; live=False: only the final ones."""
        with self._lock:
            known = self._spans.get((camera, live))
            if known is None:
                known = merge([(p.start, p.end) for p in self._parts.get(camera, ()) if live or not p.live])
                self._spans[camera, live] = known
            return known

    def between(self, camera: str, first: int, last: int) -> list[Part]:
        """The parts that show some of [first, last), oldest first; live ones only where there is nothing better."""
        final = self.spans(camera, live=False)
        with self._lock:
            found = [p for p in self._parts.get(camera, ()) if p.end > first and p.start < last]
        return sorted(p for p in found if not p.live or within(final, p.start, p.end) < p.length)

    def find(self, camera: str, name: str) -> Part | None:
        found = NAME.fullmatch(f"{name}.mp4")
        part = Part(int(found[2]), int(found[3]), bool(found[1])) if found else None
        with self._lock:
            return part if part in self._parts.get(camera, ()) else None

    def tidy(self, camera: str, before: int) -> None:
        """Removes what the DVR no longer has, and the live parts whose final ones are there."""
        final = self.spans(camera, live=False)
        with self._lock:
            parts = list(self._parts.get(camera, ()))
        for part in parts:
            if part.end <= before or (part.live and within(final, part.start, part.end) >= part.length):
                self.remove(camera, part)

    def used(self) -> int:
        return sum(p.stat().st_size for p in self.folder.glob("*/*/*.*"))


# ---- ffmpeg ---------------------------------------------------------------------------------------

def _outputs(folder: Path, part: int, cuts: list[str], scaled: str) -> list[str]:
    """One photo a second in [v]: the parts (v%05d.mp4) and their strips (t%05d.jpg) in folder."""
    tiles = part // EVERY
    # The last picture again, twice: a block that ends within a second still has a photo for it.
    graph = (f"{scaled},tpad=stop_mode=clone:stop=2,split=2[big][small];[big]settb=1/{RATE},setpts=N[v];"
             f"[small]select='not(mod(n,{EVERY}))',scale={TILE[0]}:{TILE[1]}:out_range=pc,format=yuvj420p,"
             f"tile={tiles}x1[t]")
    return ["-filter_complex", graph,
            "-map", "[v]", "-an", "-r", str(RATE), "-c:v", "libx264", "-preset", "veryfast", "-crf", "27",
            # A key frame every 60 photos and nowhere else: each part starts on one, and any photo is near one.
            "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-bf", "0", "-threads", "2", "-color_range", "tv",
            "-f", "segment", *cuts, "-reset_timestamps", "1", "-segment_format", "mp4",
            "-segment_format_options", "movflags=+faststart", str(folder / "v%05d.mp4"),
            "-map", "[t]", "-an", "-fps_mode", "passthrough", "-c:v", "mjpeg", "-q:v", "6", "-start_number", "0",
            "-f", "image2", str(folder / "t%05d.jpg")]


def past_args(device: str | None, seconds: int, folder: Path) -> list[str]:
    """A block on stdin → its photos. Only key frames are decoded."""
    head = ["nice", "-n", "15", FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-skip_frame", "nokey"]
    size = f"w={SIZE[0]}:h={SIZE[1]}"
    if device:
        head += ["-init_hw_device", f"vaapi=gpu:{device}", "-hwaccel", "vaapi", "-hwaccel_device", "gpu",
                 "-hwaccel_output_format", "vaapi"]
        scale = f"scale_vaapi={size}:format=nv12:out_range=tv,hwdownload,format=nv12"
    else:
        head += ["-threads", "1"]
        scale = f"scale={size}:out_range=tv,format=yuv420p"
    cuts = ",".join(str(n) for n in range(PART, seconds + PART, PART))
    return [*head, "-i", "pipe:0", *_outputs(folder, PART, ["-segment_frames", cuts], f"[0:v:0]fps=1:eof_action=pass,{scale}")]


def live_args(source: str, folder: Path) -> list[str]:
    """The sub stream → a part a minute, forever, and on stdout the stream itself for who
    watches live (feed.py). The pictures are dated by when they get here; showinfo says
    the first one's time (stderr)."""
    return [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "info", "-nostats", "-y",
            "-rtsp_transport", "tcp", "-timeout", "10000000", "-allowed_media_types", "video", "-use_wallclock_as_timestamps", "1", "-copyts",
            "-threads", "1", "-i", source,
            *_outputs(folder, LIVE_PART, ["-segment_time", str(LIVE_PART / RATE), "-segment_time_delta", "0.05"],
                      # The first picture may come without a time, as if from 1970: fps would fill the years between.
                      f"[0:v:0]select='gt(t,1e9)',fps=1,showinfo=checksum=0,scale={SIZE[0]}:{SIZE[1]}:out_range=tv,format=yuv420p"),
            "-map", "0:v:0", "-c:v", "copy", "-f", "mpegts", "-mpegts_flags", "+pat_pmt_at_frames",
            "-muxdelay", "0", "-muxpreload", "0", "-flush_packets", "1", "pipe:1"]


FIRST = re.compile(rb"showinfo.* n: *0 .*pts_time:([0-9.]+)")


class Pictures:
    def __init__(self, config: Config, dvr: Dvr, clock: Clock, archive: Archive, encoder, busy: Callable[[], bool],
                 feeds: dict[str, Feed] | None = None):
        self.feeds = feeds or {}
        self.config = config
        self.dvr = dvr
        self.clock = clock
        self.archive = archive
        self.store = Store(config.pictures_dir)
        self._new = config.pictures_dir / ".new"
        self._encoder = encoder
        # Whether somebody watches or a video is being made.
        self._watching = busy
        # When the page last asked the DVR for a picture: that goes first.
        self.asked = -ASKED
        # The day looked at last: its photos are made first.
        self.wanted: date | None = None
        # What is being made: camera and when the block starts.
        self.making: tuple[str, datetime] | None = None
        # Why nothing is being made: "watching", "hot", "done", None.
        self.waiting: str | None = None
        self._failed: dict[str, int] = {}
        self._forgotten = time.monotonic()
        # When the heat was last read, and whether it was too much.
        self._felt = (0.0, False)
        self._tasks: list[asyncio.Task] = []

    def _busy(self) -> bool:
        return self._watching() or time.monotonic() - self.asked < ASKED

    def _wait_for(self) -> str | None:
        """Why the past's photos wait now. The heat is read once a second at most: this is asked for every
        piece of a download."""
        if self._busy():
            return "watching"
        if time.monotonic() - self._felt[0] > 1:
            self._felt = time.monotonic(), (heat() or 0) > self.config.hot
        return "hot" if self._felt[1] else None

    def start(self) -> None:
        self._tasks = [asyncio.create_task(self._live(c), name=f"camclips-live-{c.id}") for c in self.config.cameras]
        self._tasks.append(asyncio.create_task(self._past(), name="camclips-past"))

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def _folder(self, name: str) -> Path:
        folder = self._new / name
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        return folder

    # ---- now --------------------------------------------------------------------------------------

    async def _live(self, camera: Camera) -> None:
        source = self.dvr.live(camera.channel, sub=True)
        while True:
            began = time.monotonic()
            try:
                await self._live_run(camera, source)
            except Exception:  # noqa: BLE001
                log.exception("%s's live photos failed", camera.id)
            if time.monotonic() - began > 60:
                log.info("%s's live photos stopped; starting them again", camera.id)
            await asyncio.sleep(15)

    async def _live_run(self, camera: Camera, source: str) -> None:
        folder = self._folder(f"live-{camera.id}")
        proc = await asyncio.create_subprocess_exec(
            *live_args(source, folder), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        feed = self.feeds.get(camera.id)
        origin: int | None = None

        async def listen() -> None:
            nonlocal origin
            while line := await proc.stderr.readline():
                if origin is None and (found := FIRST.search(line)):
                    origin = round(float(found[1])) - LATE

        async def share() -> None:
            # Always read, or ffmpeg would wait and the photos with it.
            while data := await proc.stdout.read(1 << 16):
                if feed:
                    feed.push(data)

        listener = asyncio.gather(listen(), share())
        try:
            done, last = 0, time.monotonic()
            while proc.returncode is None and time.monotonic() - last < 3 * LIVE_PART:
                await asyncio.sleep(2)
                if origin is not None and origin + done * LIVE_PART > time.time() + LIVE_PART:
                    log.warning("%s's live photos run ahead of the clock; starting them again", camera.id)
                    return
                # The next one begun: this one is whole.
                while (folder / f"v{done + 1:05d}.mp4").exists() and origin is not None:
                    part = Part(origin + done * LIVE_PART, LIVE_PART, live=True)
                    await asyncio.to_thread(self.store.add, camera.id, part, folder / f"v{done:05d}.mp4",
                                            folder / f"t{done:05d}.jpg")
                    done, last = done + 1, time.monotonic()
        finally:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            if feed:
                feed.end()
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)

    # ---- the past ---------------------------------------------------------------------------------

    @staticmethod
    def _span(block: Block) -> tuple[int, int]:
        return int(block.start.timestamp()), int(block.end.timestamp())

    async def _next(self) -> tuple[Camera, Block] | None:
        """The block to do next: of the day looked at, else the newest."""
        settled = datetime.now(timezone.utc) - OPEN
        left: list[tuple[Camera, Block]] = []
        for camera in self.config.cameras:
            blocks = await self.archive.blocks(camera)
            if blocks:
                await asyncio.to_thread(self.store.tidy, camera.id, self._span(blocks[0])[0])
            final = self.store.spans(camera.id, live=False)
            for block in blocks:
                first, last = self._span(block)
                # A clipped one is there whole too (archive.py); the newest is still being written.
                if (block.clipped or block.end > settled or within(final, first, last) >= last - first - JOINED
                        or self._failed.get(f"{camera.id}/{block.key}", 0) >= TRIES):
                    continue
                left.append((camera, block))
        if not left:
            return None
        if self.wanted:
            start, end = self.clock.day_bounds(self.wanted)
            opened = [item for item in left if item[1].end > start and item[1].start < end]
            left = opened or left
        return max(left, key=lambda item: item[1].start)

    async def _past(self) -> None:
        while True:
            rest: float = REST
            try:
                self.waiting = self._wait_for()
                if self.waiting:
                    await asyncio.sleep(10)
                    continue
                if time.monotonic() - self._forgotten > AGAIN:
                    self._failed.clear()
                    self._forgotten = time.monotonic()
                found = await self._next()
                if not found:
                    self.waiting = "done"
                    await asyncio.sleep(60)
                    continue
                self.waiting = None
                camera, block = found
                began = time.monotonic()
                try:
                    self.making = (camera.id, block.start)
                    made = await self._block(camera, block)
                except (DvrError, MediaError, httpx.HTTPError, OSError) as exc:
                    key = f"{camera.id}/{block.key}"
                    self._failed[key] = self._failed.get(key, 0) + 1
                    log.warning("%s's photos from %s failed: %s", camera.id, self.clock.wall(block.start),
                                self.dvr.scrub(str(exc)) or type(exc).__name__)
                    await asyncio.sleep(60)
                    continue
                finally:
                    self.making = None
                if made is not None:
                    log.info("%s: %d photos from %s in %.0f s", camera.id, made, self.clock.wall(block.start),
                             time.monotonic() - began)
            except DvrError as exc:
                log.info("the DVR doesn't list its recordings: %s", exc)
                rest = 60
            except Exception:  # noqa: BLE001
                log.exception("making the past's photos failed")
                rest = 60
            await asyncio.sleep(rest)

    async def _block(self, camera: Camera, block: Block) -> int | None:
        """A block's photos; how many, or None when it gave way to somebody watching."""
        encoder = self._encoder()
        device = self.config.vaapi_device if encoder and encoder.name.startswith("vaapi") else None
        first, last = self._span(block)
        folder = self._folder("past")
        paused = False
        with (folder / "log").open("wb") as said:
            proc = await asyncio.create_subprocess_exec(
                *past_args(device, last - first, folder), stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL, stderr=said)
        try:
            async for chunk in self.dvr.stream(block):
                if why := self._wait_for():
                    # Not read, the DVR stops sending; it goes on from there.
                    held = time.monotonic()
                    while why:
                        self.waiting = why
                        # Too long, or the DVR refused somebody: this connection counts too.
                        if time.monotonic() - held > PATIENCE or self.dvr.refused > held:
                            return None
                        await asyncio.sleep(1)
                        why = self._wait_for()
                    paused, self.waiting = True, None
                try:
                    proc.stdin.write(chunk)
                    await proc.stdin.drain()
                except (BrokenPipeError, ConnectionResetError):
                    break  # ffmpeg ended: why, below
            proc.stdin.close()
            await asyncio.wait_for(proc.wait(), 300)
            parts, second = [], first
            for video in sorted(folder.glob("v*.mp4")):
                # Counted, not assumed: a photo missing would shift all after it.
                many = min(await frames_in(video), last - second)
                if many <= 0:
                    break
                parts.append((Part(second, many), video))
                second += many
            if last - second > JOINED or not parts:
                lines = self.dvr.scrub((folder / "log").read_text(errors="replace")).strip().splitlines()
                if not parts:
                    raise MediaError("no photo came out: " + " / ".join(lines[-3:]))
                key = f"{camera.id}/{block.key}"
                self._failed[key] = self._failed.get(key, 0) + 1
                log.warning("%s: the block from %s has photos for %d of its %d s%s", camera.id,
                            self.clock.wall(block.start), second - first, last - first,
                            ": " + " / ".join(lines[-3:]) if lines else "")
            for part, video in parts:
                await asyncio.to_thread(self.store.add, camera.id, part, video, video.with_name(
                    f"t{video.stem[1:]}.jpg"))
            return second - first
        except TimeoutError as exc:
            raise DvrError("ffmpeg took too long.") from exc
        except (DvrError, MediaError, httpx.HTTPError):
            if paused:  # the DVR got tired of waiting: again from the start, and not a failure
                return None
            raise
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            shutil.rmtree(folder, ignore_errors=True)
