"""Watching: a camera now, or the DVR's playback of a moment, sent on as HLS,
which every phone and browser plays.

The DVR records only its main streams (H.265, 3K and 4K); it could record the
sub streams too, but that would take days off what its disk holds, and there
would be none for the past. So lab2 plays the main stream from the DVR and
the iGPU makes it H.264 at the size asked (QUALITIES), only while somebody
watches. Live, the smallest is the camera's sub stream, H.264 already: it is
sent on as it is. Playback runs in real time: three or four seconds before
the first picture, then as long as one likes.

One ffmpeg per viewer (a page picks its own id, one for each camera it shows):
asking for another moment replaces it. It ends by itself when nobody has
fetched anything for IDLE seconds, where the recording stops (a gap), or after
LONGEST; the page then asks for what comes next.

Live comes another way (Player.live): one MP4 without end, each picture sent
as it comes, about a second behind the camera. HLS, with its files of a
second, was five behind; UDP instead of TCP changed nothing (measured
2026-12-25). HLS stays for the browsers that take nothing else.

The playlist holds the last WINDOW seconds, so it stays small, and says the
time of its first segment (EXT-X-PROGRAM-DATE-TIME), from which the page
knows what moment it is showing. That time is the home's wall clock written
as if it were UTC, as the page counts (lib/time.ts)."""

import asyncio
import contextlib
import logging
import re
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import IO, AsyncIterator

from .config import Camera, Config
from .dvr import Dvr, DvrError
from .feed import Feed
from .jobs import LAG, Refused
from .media import FFMPEG, reach
from .times import Clock

log = logging.getLogger("camclips.player")

IDLE = 20.0
# When every place is taken, one that has fetched nothing for this long is a
# closed page's (a player asks every second): it gives its place up.
GONE = 6.0
LONGEST = timedelta(hours=1)
# At once (two people with both cameras): lab2 runs hot, and the DVR plays only a few streams.
MOST = 4
WINDOW = 30
# Segments ready before the page is told to play: fewer and it stalls at once.
READY = 2
READY_WITHIN = 20.0
# Live: the camera sends about ten pictures a second. None for this long, and it is started again.
LIVE_WITHIN = 8.0
# A recording that reaches this close to now is still being written.
GROWING = timedelta(minutes=1)
# Two of the DVR's blocks this close are one recording.
JOINED = timedelta(seconds=3)

# The DVR refused, busy with other things: asked again after these many seconds.
CROWDED_WAITS = (1.0, 2.0)

DATE_TAG = "#EXT-X-PROGRAM-DATE-TIME:"
SEGMENT = re.compile(r"(init\.mp4|s[0-9]{1,6}\.m4s)")


class Crowded(DvrError):
    """The DVR sends all it can already."""


@dataclass(frozen=True)
class Quality:
    # None: the camera's own.
    size: tuple[int, int] | None
    # kbit/s of picture: the average aimed at, and the most. None: a fixed quality.
    rate: tuple[int, int] | None
    # Pictures a second at most; None: the camera's.
    fps: int | None = None
    # The fixed quality, when there is no rate: smaller is better and bigger.
    qp: int = 26


QUALITIES = {
    "sd": Quality((640, 360), (300, 500), 12),
    "hd": Quality((1920, 1080), (2500, 4000)),
    # 3K and 4K: 3.5 and 1.5 Mbit/s of these cameras (measured 2026-12-25).
    "full": Quality(None, None),
}


# Live is a fixed quality: a street where nothing moves then costs next to nothing (SD about 100 kbit/s a
# camera, where the DVR's own stream is always 500; measured 2026-12-25). SD keeps the sub stream's size.
LIVE = {"sd": Quality(None, None, qp=28), "hd": Quality((1920, 1080), None), "full": Quality(None, None)}
# Seconds between key pictures, live. They are most of the data; nobody seeks, and the connection loses nothing.
# The bigger ones more often: after a hiccup the page decodes from the last one.
KEYS = {"sd": 10, "hd": 4, "full": 4}


@dataclass
class Session:
    id: str
    viewer: str
    camera: Camera
    folder: Path
    start: datetime
    # None: live.
    until: datetime | None
    proc: asyncio.subprocess.Process | None = None
    # ffmpeg dates the segments from when it started: its date for the first one.
    origin: datetime | None = None
    seen: float = field(default_factory=time.monotonic)
    closed: bool = False


def play_args(encoder: str, device: str, source: str, quality: Quality | None, seconds: float | None,
              folder: Path | None, keys: int = 1) -> list[str]:
    """source → HLS in folder; None: → one MP4 without end on stdout, each picture sent as it comes.
    quality None: the pictures are sent on as they are. keys: seconds between key pictures."""
    head = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
    if folder is None:
        head += ["-flags", "low_delay"]
        if source != "pipe:0":  # it drops what was read to know the stream: from a feed, that is the start
            head += ["-fflags", "nobuffer"]
    if quality is None:
        video = ["-c:v", "copy"]
    else:
        slower = f"fps={quality.fps}," if quality.fps else ""
        size = "w={}:h={}:".format(*quality.size) if quality.size else ""
        rates = ["-b:v", f"{quality.rate[0]}k", "-maxrate", f"{quality.rate[1]}k",
                 "-bufsize", f"{quality.rate[1] * 2}k"] if quality.rate else []
        if encoder.startswith("vaapi"):
            video = ["-vf", f"{slower}scale_vaapi={size}format=nv12:out_range=tv", "-c:v", "h264_vaapi",
                     *(["-bf", "0", "-async_depth", "1"] if folder is None else []), "-profile:v", "high", "-sei", "0", *(["-low_power", "1"] if encoder == "vaapi-lp" else []),
                     *(["-rc_mode", "VBR", *rates] if rates else ["-rc_mode", "CQP", "-qp", str(quality.qp)])]
            head += ["-init_hw_device", f"vaapi=gpu:{device}", "-hwaccel", "vaapi", "-hwaccel_device", "gpu",
                     "-hwaccel_output_format", "vaapi"]
        else:
            video = ["-vf", f"{slower}scale={size}in_range=pc:out_range=tv,format=yuv420p", "-c:v", "libx264",
                     "-preset", "superfast", "-profile:v", "high", "-x264-params", "threads=2",
                     *(rates or ["-crf", str(quality.qp)])]
            head += ["-threads", "2"]
        # HLS: a segment a second, each starting on a key frame.
        video += ["-g", "250", "-force_key_frames", f"expr:gte(t,n_forced*{keys})"]
    if source == "pipe:0":  # a feed (feed.py)
        head += ["-f", "mpegts", "-probesize", "200000", "-analyzeduration", "200000"]
    out = [*head, *reach(source), "-i", source, *(["-t", f"{seconds:.3f}"] if seconds else []), "-map", "0:v:0", "-an",
           *video, "-map_metadata", "-1"]
    if folder is None:
        return [*out, "-f", "mp4", "-movflags", "empty_moov+default_base_moof+frag_every_frame",
                "-flush_packets", "1", "pipe:1"]
    return [*out, "-f", "hls", "-hls_time", "1", "-hls_list_size", str(WINDOW), "-hls_segment_type", "fmp4",
            "-hls_fmp4_init_filename", "init.mp4", "-hls_segment_filename", str(folder / "s%d.m4s"),
            "-hls_flags", "independent_segments+delete_segments+program_date_time+temp_file",
            str(folder / "index.m3u8")]


@dataclass(eq=False)
class Live:
    """A camera now, for one viewer: ffmpeg's output as it comes."""

    viewer: str
    # Whether the DVR sends its main stream for it, which it does badly while the photos download.
    heavy: bool
    said: IO[bytes]
    proc: asyncio.subprocess.Process | None = None
    first: bytes = b""
    feeding: asyncio.Task | None = None
    seen: float = field(default_factory=time.monotonic)


def _date(line: str) -> datetime:
    return datetime.strptime(line.removeprefix(DATE_TAG).strip(), "%Y-%m-%dT%H:%M:%S.%f%z")


async def _stop(proc: asyncio.subprocess.Process) -> None:
    # Asked first: ffmpeg then tells the DVR to stop playing.
    with contextlib.suppress(ProcessLookupError):
        proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), 2)
    except TimeoutError:
        proc.kill()
        await proc.wait()


class Player:
    def __init__(self, config: Config, dvr: Dvr, clock: Clock, encoder, feeds: dict[str, Feed] | None = None):
        self.feeds = feeds or {}
        self._stopping: set[asyncio.Task] = set()
        self.config = config
        self.dvr = dvr
        self.clock = clock
        # What the videos are encoded with, once known (jobs.py picks it at the start).
        self._encoder = encoder
        self.root = config.state_dir / "play"
        self.sessions: dict[str, Session] = {}
        self.lives: dict[str, Live] = {}
        self._gate = asyncio.Lock()
        self._sweeper: asyncio.Task | None = None

    async def start(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir(parents=True, exist_ok=True)
        self._sweeper = asyncio.create_task(self._sweep(), name="camclips-player")

    async def stop(self) -> None:
        if self._sweeper:
            self._sweeper.cancel()
        for session in list(self.sessions.values()):
            await self._close(session)
        for live in list(self.lives.values()):
            await self._end(live)

    def watched(self) -> bool:
        """Whether somebody needs the DVR to themselves. The cameras' small live streams don't: they come as
        steadily while the photos download (measured 2026-12-25); its main streams it then often refuses."""
        return bool(self.sessions) or any(live.heavy for live in self.lives.values())

    # ---- now --------------------------------------------------------------------------------------

    async def live(self, viewer: str, camera: Camera, quality: str) -> AsyncIterator[bytes]:
        """The camera now, about a second behind it. Returns once the first bytes are there."""
        for wait in (*CROWDED_WAITS, None):
            try:
                return self._send(await self._live(viewer, camera, quality))
            except Crowded:
                if wait is None:
                    raise
                await asyncio.sleep(wait)
        raise AssertionError

    async def _live(self, viewer: str, camera: Camera, quality: str) -> Live:
        heavy = quality != "sd"
        async with self._gate:
            if viewer in self.lives:
                await self._end(self.lives[viewer])
            await self._room()
            live = self.lives[viewer] = Live(viewer, heavy, tempfile.TemporaryFile())
        try:
            encoder = self._encoder()
            feed = None if heavy else self.feeds.get(camera.id)
            if feed and not feed.fresh:
                feed = None
            source = "pipe:0" if feed else self.dvr.live(camera.channel, sub=not heavy)
            live.proc = await asyncio.create_subprocess_exec(
                *play_args(encoder.name if encoder else "cpu", self.config.vaapi_device, source, LIVE[quality],
                           None, None, KEYS[quality]),
                stdin=asyncio.subprocess.PIPE if feed else asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=live.said)
            if feed:
                live.feeding = asyncio.create_task(self._give(live.proc, feed))
            with contextlib.suppress(TimeoutError):
                live.first = await asyncio.wait_for(live.proc.stdout.read(1 << 16), LIVE_WITHIN)
            if not live.first:
                live.said.seek(0)
                said = self.dvr.scrub(live.said.read().decode(errors="replace")).strip()
                log.warning("%s live failed: %s", camera.id, " / ".join(said.splitlines()[-3:]) or "no picture in time")
                if self.dvr.crowded(said):
                    raise Crowded("The DVR is sending too much at once. Try again in a moment.")
                raise DvrError("The camera's live picture doesn't come. Try again.")
        except BaseException:
            await self._end(live)
            raise
        return live

    @staticmethod
    async def _give(proc: asyncio.subprocess.Process, feed: Feed) -> None:
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            async with contextlib.aclosing(feed.follow()) as pieces:
                async for data in pieces:
                    proc.stdin.write(data)
                    await proc.stdin.drain()
        proc.stdin.close()

    async def _send(self, live: Live) -> AsyncIterator[bytes]:
        try:
            chunk = live.first
            while chunk:
                live.seen = time.monotonic()
                yield chunk
                chunk = await asyncio.wait_for(live.proc.stdout.read(1 << 16), LIVE_WITHIN)
        except TimeoutError:
            pass  # the camera went silent: the page asks again
        finally:
            await self._end(live)

    async def _end(self, live: Live) -> None:
        if self.lives.get(live.viewer) is live:
            del self.lives[live.viewer]
        if live.feeding:
            live.feeding.cancel()
        live.said.close()
        if live.proc and live.proc.returncode is None:
            if live.feeding:  # waiting for its feed, ffmpeg doesn't hear a polite stop; the DVR has no part in it
                with contextlib.suppress(ProcessLookupError):
                    live.proc.kill()
            # In a task of its own: a viewer who leaves cancels this one, at every wait.
            stopping = asyncio.create_task(_stop(live.proc))
            self._stopping.add(stopping)
            stopping.add_done_callback(self._stopping.discard)
            await asyncio.shield(stopping)

    async def _room(self) -> None:
        """Makes sure there is place for one more."""
        if len(self.sessions) + len(self.lives) >= MOST:
            for other in list(self.sessions.values()):
                if other.origin and time.monotonic() - other.seen > GONE:
                    await self._close(other)
        if len(self.sessions) + len(self.lives) >= MOST:
            raise Refused("Too many people are watching already for the server. "
                          "Try again when one of them stops.")

    # ---- the past, and now for browsers that only play HLS ----------------------------------------

    async def play(self, viewer: str, camera: Camera, moment: datetime | None, quality: str) -> Session:
        """A session playing camera from moment (None: now, live), once its first pictures are there."""
        for wait in (*CROWDED_WAITS, None):
            try:
                return await self._play(viewer, camera, moment, quality)
            except Crowded:
                if wait is None:
                    raise
                await asyncio.sleep(wait)
                if viewer in self.sessions:
                    raise Refused("Another moment was asked for since.") from None
        raise AssertionError

    async def _play(self, viewer: str, camera: Camera, moment: datetime | None, quality: str) -> Session:
        until: datetime | None = None
        shape: Quality | None = QUALITIES[quality]
        seconds: float | None = None
        if moment is None:
            source = self.dvr.live(camera.channel, sub=quality == "sd")
            if quality == "sd":
                shape = None  # H.264 already
        else:
            newest = datetime.now(timezone.utc) - LAG
            if moment > newest:
                raise Refused("That time hasn't been recorded yet.")
            wall, until = await self._stretch(camera, moment, newest)
            source, seconds = self.dvr.rtsp(camera.track, wall), max(2.0, (until - moment).total_seconds())
        async with self._gate:
            before = self.sessions.get(viewer)
            if before:
                await self._close(before)
            await self._room()
            session = Session(uuid.uuid4().hex, viewer, camera, self.root / uuid.uuid4().hex,
                              moment or datetime.now(timezone.utc), until)
            session.folder.mkdir(parents=True)
            self.sessions[viewer] = session
            encoder = self._encoder()
            args = play_args(encoder.name if encoder else "cpu", self.config.vaapi_device,
                             source, shape, seconds, session.folder)
            try:
                with (session.folder / "log").open("wb") as said:
                    session.proc = await asyncio.create_subprocess_exec(
                        *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=said)
            except BaseException:
                await self._close(session)
                raise
        try:
            await self._ready(session)
        except BaseException:
            # The page went away, too, while waiting.
            await self._close(session)
            raise
        return session

    async def _stretch(self, camera: Camera, moment: datetime, newest: datetime) -> tuple[datetime, datetime]:
        """Where moment is on the DVR's clock, and how far the recording goes on
        from it without a gap: LONGEST at most, and that when it is still being
        written (played in real time, it never catches up with now)."""
        furthest = moment + LONGEST
        last = min(furthest, newest)
        wall = end = None
        for block in await self.dvr.search(camera.track, moment - timedelta(seconds=1), last):
            if end is None:
                if block.start <= moment < block.end:
                    wall, end = block.wall_at(moment), block.end
            elif block.start - end <= JOINED:
                end = max(end, block.end)
            else:
                break
        if wall is None or end is None:
            raise Refused("Nothing was recorded then (the camera or the DVR was off).")
        return wall, furthest if last < furthest and end >= newest - GROWING else min(end, last)

    async def _ready(self, session: Session) -> None:
        index = session.folder / "index.m3u8"
        by = time.monotonic() + READY_WITHIN
        while True:
            if session.closed:
                raise Refused("Another moment was asked for since.")
            # Read first: an ffmpeg that has just ended has written all it will.
            ended = session.proc.returncode is not None
            text = index.read_text() if index.exists() else ""
            if text.count("#EXTINF") >= READY or (ended and "#EXTINF" in text):
                dates = [line for line in text.splitlines() if line.startswith(DATE_TAG)]
                session.origin = _date(dates[0])
                session.seen = time.monotonic()
                if session.until is None:
                    # Live, the first picture shows when it got here, not when it was asked for.
                    session.start = datetime.now(timezone.utc) - timedelta(seconds=text.count("#EXTINF") + 1)
                return
            if ended or time.monotonic() > by:
                said = self.dvr.scrub((session.folder / "log").read_text(errors="replace")).strip()
                log.warning("playing %s from %s failed: %s", session.camera.id, session.start.isoformat(),
                            " / ".join(said.splitlines()[-4:]) or "no picture in time")
                if self.dvr.crowded(said):
                    raise Crowded("The DVR is sending too much at once. Try again in a moment.")
                raise DvrError("The DVR didn't play that moment. Try again, or a little later in the recording."
                               if session.until else "The camera's live picture doesn't come. Try again.")
            await asyncio.sleep(0.1)

    # ---- what the page fetches ----------------------------------------------------------------

    def _session(self, session_id: str) -> Session | None:
        found = next((s for s in self.sessions.values() if s.id == session_id and not s.closed), None)
        if found:
            found.seen = time.monotonic()
        return found

    def playlist(self, session_id: str) -> str | None:
        """ffmpeg's playlist, its first segment dated with the moment it shows (the others follow from it)."""
        session = self._session(session_id)
        if not session or not session.origin:
            return None
        lines, dated = [], False
        for line in (session.folder / "index.m3u8").read_text().splitlines():
            if line.startswith(DATE_TAG):
                if dated:
                    continue
                dated = True
                shown = session.start + (_date(line) - session.origin)
                wall = shown.astimezone(self.clock.zone).replace(tzinfo=None)
                line = f"{DATE_TAG}{wall.isoformat(timespec='milliseconds')}Z"
            lines.append(line)
        return "\n".join(lines) + "\n"

    def segment(self, session_id: str, name: str) -> Path | None:
        session = self._session(session_id)
        if not session or not SEGMENT.fullmatch(name):
            return None
        path = session.folder / name
        return path if path.is_file() else None

    # ---- ending -------------------------------------------------------------------------------

    async def leave(self, viewer: str) -> None:
        session = self.sessions.get(viewer)
        if session:
            await self._close(session)

    async def _close(self, session: Session) -> None:
        if session.closed:
            return
        session.closed = True
        if self.sessions.get(session.viewer) is session:
            del self.sessions[session.viewer]
        if session.proc and session.proc.returncode is None:
            await _stop(session.proc)
        shutil.rmtree(session.folder, ignore_errors=True)

    async def _sweep(self) -> None:
        while True:
            await asyncio.sleep(2)
            for live in list(self.lives.values()):
                # A page that vanished without a word, or takes nothing any more.
                if live.first and time.monotonic() - live.seen > IDLE:
                    await self._end(live)
            for session in list(self.sessions.values()):
                if session.origin and time.monotonic() - session.seen > IDLE:
                    try:
                        await self._close(session)
                    except Exception:  # noqa: BLE001
                        log.exception("ending a playback failed")
