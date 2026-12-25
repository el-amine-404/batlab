"""A video's preview for its card: a clip of a few seconds with its sound,
cut here and kept on disk, played by the page's own <video>, so no YouTube
player shows its title, logo or "Watch on YouTube" over it.

YouTube's separate streams, the 360p H.264 picture and the AAC sound, are found
by reader.py; ffmpeg reads just the clip's stretch of each (HTTP ranges, from a
third in) and joins them, copied, not re-encoded: about a megabyte, made in
about 3 seconds, then instant."""

import asyncio
import json
import logging
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .reader import FULL, LIGHT, Busy, Reader

log = logging.getLogger("clipseerr.preview")

# Seconds a clip plays, and where it starts: a third in, past the intro.
LENGTH = 15
START_AT = 1 / 3
# A clip this much shorter than it should be, in picture or sound, is a broken one.
SHORT = 3

# YouTube serves a read of 1 MB at full speed (about 200 Mbit/s here), an
# open or larger one at 1 Mbit/s, past a few MB not at all (403): ffmpeg's
# reads, always open, go through the relay below, which asks in pieces.
PIECE = 1024 * 1024
_RANGE = re.compile(r"bytes=(\d+)-(\d*)")


class _Relay(BaseHTTPRequestHandler):
    """ffmpeg's reads of a stream, asked of YouTube PIECE by PIECE. Only on
    127.0.0.1, and only for the streams of the cuts in progress, under names
    made for them (STREAMS)."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _piece(self, url: str, headers: dict, start: int, end: int):
        request = urllib.request.Request(url, headers={**headers, "Range": f"bytes={start}-{end}"})
        for attempt in range(2):
            try:
                return urllib.request.urlopen(request, timeout=20)
            except OSError:
                if attempt:
                    raise
                time.sleep(0.3)

    def do_GET(self):
        stream = STREAMS.get(self.path.lstrip("/"))
        if stream is None:
            self.send_error(404)
            return
        url, headers = stream
        asked = _RANGE.match(self.headers.get("Range") or "")
        start = int(asked[1]) if asked else 0
        try:
            first = self._piece(url, headers, start, start + PIECE - 1)
        except OSError:
            self.send_error(502)
            return
        total = int((first.headers.get("Content-Range") or "/0").rsplit("/", 1)[1] or 0)
        if not total:
            first.close()
            self.send_error(502)
            return
        end = total - 1
        if asked and asked[2]:
            end = min(end, int(asked[2]))
        self.send_response(206 if asked else 200)
        self.send_header("Content-Type", first.headers.get("Content-Type", "application/octet-stream"))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if asked:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
        self.end_headers()
        position, answer = start, first
        try:
            while position <= end:
                while chunk := answer.read(min(65536, end - position + 1)):
                    self.wfile.write(chunk)
                    position += len(chunk)
                    if position > end:
                        break
                answer.close()
                if position <= end:
                    answer = self._piece(url, headers, position, min(position + PIECE - 1, end))
        except OSError:
            # ffmpeg has what it wanted and hung up (it does, after a seek), or YouTube failed.
            self.close_connection = True
        finally:
            answer.close()


STREAMS: dict[str, tuple[str, dict]] = {}
_relay: ThreadingHTTPServer | None = None
_relay_lock = threading.Lock()


def _relay_port() -> int:
    global _relay
    with _relay_lock:
        if _relay is None:
            _relay = ThreadingHTTPServer(("127.0.0.1", 0), _Relay)
            _relay.daemon_threads = True
            threading.Thread(target=_relay.serve_forever, name="preview-relay", daemon=True).start()
        return _relay.server_address[1]


def start_of(duration: float | None) -> float:
    """Where the clip starts: a third in, but never so late that it would run short."""
    if not duration or duration <= LENGTH + 5:
        return 0.0
    return round(min(duration * START_AT, duration - LENGTH - 1), 1)


def _quiet(stderr: bytes) -> str:
    """ffmpeg's complaint, without the streams' long addresses."""
    text = re.sub(r"https?://\S+", "<stream>", stderr.decode(errors="replace"))
    return " / ".join(line.strip() for line in text.splitlines() if line.strip())[-300:]


async def _run(*command: str, timeout: float) -> tuple[int, bytes, bytes]:
    """command's exit code, output and complaint; killed when it takes too
    long, or when whoever waits for it leaves (is cancelled)."""
    process = await asyncio.create_subprocess_exec(*command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                   stderr=subprocess.PIPE)
    try:
        async with asyncio.timeout(timeout):
            said, complaint = await process.communicate()
        return process.returncode, said, complaint
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


async def _whole(clip: Path, seconds: float) -> bool:
    """Whether the clip has its picture and its sound, both about seconds long:
    ffmpeg calls a stream that stopped half way done, and exits happy."""
    _, said, _ = await _run("ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json",
                            str(clip), timeout=20)
    try:
        lasts = {s["codec_type"]: float(s["duration"]) for s in json.loads(said)["streams"]}
    except (ValueError, KeyError):
        return False
    return min(lasts.get("video", 0), lasts.get("audio", 0)) >= seconds - SHORT


async def cut(found: dict, out: Path, timeout: int = 60) -> None:
    """Makes out, the clip of what reader.py found; raises when YouTube or ffmpeg won't."""
    streams, duration = found["streams"], found.get("duration")
    if not streams:
        raise LookupError("no stream address")
    start = start_of(duration)
    command = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    port = _relay_port()
    names = []
    for stream in streams:
        name = secrets.token_urlsafe(16)
        STREAMS[name] = (stream["url"], stream["headers"])
        names.append(name)
        # Seeking each input before reading it: ffmpeg asks for the bytes of the clip's stretch only.
        command += ["-ss", str(start), "-t", str(LENGTH), "-i", f"http://127.0.0.1:{port}/{name}"]
    command += ["-map", "0:v:0", "-map", f"{len(streams) - 1}:a:0", "-c", "copy",
                # The index first: the page plays it before it has it all.
                "-movflags", "+faststart", "-f", "mp4"]
    # A name of its own: a cut stopped and one begun again never share it.
    partial = out.with_name(f"{out.stem}.{names[0]}.part")
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        code, _, complaint = await _run(*command, str(partial), timeout=timeout)
        if code or not partial.exists():
            raise RuntimeError(f"ffmpeg couldn't cut it: {_quiet(complaint) or 'no clip'}")
        if not await _whole(partial, min(LENGTH, duration - start) if duration else LENGTH):
            raise RuntimeError("the clip came out short: a stream stopped half way")
        os.replace(partial, out)
    finally:
        partial.unlink(missing_ok=True)
        for name in names:
            STREAMS.pop(name, None)


def prune(folder: Path, keep_bytes: int) -> None:
    """The clips least recently played go first, until the folder is under keep_bytes."""
    clips = sorted(folder.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in clips)
    for clip in clips:
        if total <= keep_bytes:
            break
        total -= clip.stat().st_size
        clip.unlink(missing_ok=True)


class NewestFirst:
    """A semaphore whose place, once free, goes to who came last: the card under
    the pointer now, before those it has left."""

    def __init__(self, places: int):
        self._free = places
        self._waiting: list[asyncio.Future] = []

    async def __aenter__(self):
        if self._free:
            self._free -= 1
            return
        turn = asyncio.get_running_loop().create_future()
        self._waiting.append(turn)
        try:
            await turn
        except asyncio.CancelledError:
            if turn in self._waiting:
                self._waiting.remove(turn)
            elif not turn.cancelled():
                self._next()
            raise

    async def __aexit__(self, *_):
        self._next()

    def _next(self):
        while self._waiting:
            turn = self._waiting.pop()
            if not turn.done():
                turn.set_result(None)
                return
        self._free += 1


class Clips:
    """The clips kept on disk (state/previews), made on demand: one cut per
    video at a time, a few at once, a failure not tried again for a while,
    and the folder kept under KEEP_BYTES (about 1 MB a clip). A clip nobody
    waits for any more (the pointer left its card) isn't made, nor counted
    when YouTube hadn't been asked.

    Gentle with YouTube, whose bot check would also stop songdrop and videodrop
    (same address): at most BUDGET new clips per WINDOW, and none while the
    reader leaves YouTube alone. Clips already cut are always served."""

    KEEP_BYTES = 500 * 1024 * 1024
    AT_ONCE = 2
    RETRY_AFTER = 30 * 60
    BUDGET = 12
    WINDOW = 10 * 60

    def __init__(self, folder: Path, reader: Reader):
        self.folder = folder
        self._reader = reader
        self._cutting: dict[str, "asyncio.Task[Path]"] = {}
        self._waiting: dict[asyncio.Task, int] = {}
        self._failed: dict[str, float] = {}
        self._started: list[float] = []
        self._gate = NewestFirst(self.AT_ONCE)
        # Left by a stop half way through a cut.
        for partial in folder.glob("*.part"):
            partial.unlink(missing_ok=True)

    def path(self, youtube_id: str) -> Path:
        return self.folder / f"{youtube_id}.mp4"

    def _admit(self) -> None:
        """Counts a new cut against the budget; raises Busy when there's none left."""
        now = time.monotonic()
        self._started = [t for t in self._started if now - t < self.WINDOW]
        if len(self._started) >= self.BUDGET:
            raise Busy(int(self.WINDOW - (now - self._started[0])) + 1)
        self._started.append(now)

    async def get(self, youtube_id: str) -> Path:
        """The video's clip, cut first if needed; raises LookupError when it
        can't be, Busy when not now."""
        out = self.path(youtube_id)
        if out.exists():
            # Recently played: the last pruned.
            os.utime(out)
            return out
        if time.monotonic() - self._failed.get(youtube_id, -1e9) < self.RETRY_AFTER:
            raise LookupError(f"no preview for {youtube_id} for now")
        task = self._cutting.get(youtube_id)
        if task is None:
            task = asyncio.create_task(self._cut(youtube_id, out))
            self._cutting[youtube_id] = task
            task.add_done_callback(lambda done: self._forget(youtube_id, done))
        self._waiting[task] = self._waiting.get(task, 0) + 1
        try:
            # Shielded: others may wait for the same clip.
            return await asyncio.shield(task)
        finally:
            self._waiting[task] -= 1
            if not self._waiting[task]:
                del self._waiting[task]
                if not task.done():
                    self._forget(youtube_id, task)
                    task.cancel()

    def _forget(self, youtube_id: str, task: asyncio.Task) -> None:
        if self._cutting.get(youtube_id) is task:
            del self._cutting[youtube_id]
        if task.done() and not task.cancelled():
            task.exception()

    async def _cut(self, youtube_id: str, out: Path) -> Path:
        async with self._gate:
            # YouTube refuses a stream now and then: the second time, asked the other way.
            for way in (LIGHT, FULL):
                try:
                    found = await self._reader.read(youtube_id, way, self._admit if way == LIGHT else None,
                                                    fresh=way == FULL)
                    await cut(found, out)
                    break
                except Busy:
                    raise
                except Exception as error:
                    log.warning("preview of %s (%s): %s", youtube_id, way, str(error)[:300])
                    if way == FULL:
                        self._failed[youtube_id] = time.monotonic()
                        raise LookupError(f"no preview for {youtube_id}") from error
        await asyncio.to_thread(prune, self.folder, self.KEEP_BYTES)
        return out
