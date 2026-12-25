"""What YouTube says of one video (its length, streams and storyboard), read by
yt-dlp in a helper process: the previews (preview.py) and the moments
(frames.py) both ask here.

yt-dlp leaves tens of MB behind in the process it runs in, and may start Deno,
which takes about 300 MB. So it runs apart (python -m app.catalog.reader, a
JSON line in, a JSON line out): one helper, one video at a time, so never two
Denos; ended when idle and replaced every so often, which gives its memory
back; and the first the kernel kills when memory runs out, not clipseerr.

Three ways to ask. LIGHT: a client of YouTube's whose streams need no JavaScript,
about 2 s. YouTube takes about half of its new visitors for bots, and refuses
them (403) every stream past its first 2 MB, whatever the video; the others
get every stream whole. So the helper tries a visitor's first, and keeps a good
one from video to video (Visitor). SINGLE: YouTube's mobile page, about 5 s
(Deno answers its challenge), for the one file with picture and sound that a
browser plays by itself (Reader.single), which LIGHT hasn't. FULL: yt-dlp's
default clients, about 8 s: for what the others couldn't give."""

import asyncio
import json
import logging
import os
import re
import signal
import sys
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from collections.abc import Callable
from contextlib import suppress

log = logging.getLogger("clipseerr.reader")

LIGHT, SINGLE, FULL = "light", "single", "full"
# What is the video's own fault, not ours nor YouTube's.
GONE = re.compile(r"private|unavailable|removed|terminated|(?<!format is )not available|members|confirm your age|premieres|live event", re.I)
# YouTube's answer once an address asks too much: "Sign in to confirm you're not a bot".
BOT_CHECK = re.compile(r"confirm you.re not a bot|sign in to confirm you.re not", re.I)


class Busy(Exception):
    """Nothing new for now: the budget is spent, or YouTube asked to prove we aren't a bot."""

    def __init__(self, seconds: int):
        super().__init__(f"YouTube left alone for {seconds} s")
        self.seconds = seconds


class Reader:
    # Seconds a reading may take, the helper's start included.
    TIMEOUT = {LIGHT: 30, SINGLE: 30, FULL: 60}
    # The helper is replaced after this many readings, and ended after this long without one.
    READS = 50
    IDLE = 5 * 60
    # No reading at all for this long once YouTube asks to sign in: its bot
    # check would also stop songdrop and videodrop (same address).
    PAUSE = 60 * 60
    # Answers kept a while: a card's preview, then its page's moments, ask YouTube once.
    KEEP = 20 * 60
    KEPT = 64
    # The video wake() asks for, to find a visitor YouTube serves; and the least time between two tries.
    READY = "dQw4w9WgXcQ"
    WAKE_EVERY = 60
    # Different videos failing in a row, none read between, before it is a trouble.
    TROUBLE = 5

    def __init__(self, command: list[str] | None = None):
        self._command = command or [sys.executable, "-m", "app.catalog.reader"]
        # Bound to the loop when first waited on (Python 3.10+), not here.
        self._one = asyncio.Lock()
        self._helper: asyncio.subprocess.Process | None = None
        self._reads = 0
        self._idle: asyncio.TimerHandle | None = None
        self._paused_until = 0.0
        self._kept: OrderedDict[tuple[str, str], tuple[float, dict]] = OrderedDict()
        # Told of what isn't one video's fault: (key, subject, lines) (troubles.py).
        self.on_trouble: Callable[[str, str, dict], None] = lambda *_: None
        self._failing: set[str] = set()
        self._waking: asyncio.Task | None = None
        self._woken = -1e9

    def wake(self) -> None:
        """Someone browses: the helper started now, with a visitor YouTube
        serves, so the first card rested on doesn't wait for it (about 3 s)."""
        now = time.monotonic()
        if self._helper or self._one.locked() or now < self._paused_until or now - self._woken < self.WAKE_EVERY:
            return
        self._woken = now
        self._waking = asyncio.get_running_loop().create_task(self._ready())

    async def _ready(self) -> None:
        self._kept.pop((self.READY, LIGHT), None)
        with suppress(LookupError, Busy):
            await self.read(self.READY)

    async def read(self, youtube_id: str, way: str = LIGHT, admit: Callable[[], None] | None = None,
                   fresh: bool = False) -> dict:
        """{"duration", "streams": [{"url", "headers"}], "single", "board"}; raises
        LookupError when YouTube won't, Busy when it is left alone.

        Whoever asked may leave (be cancelled): a reading not begun is dropped,
        one under way ends by itself, within 2 s or so, and is kept. Stopping
        it would cost the helper and its good visitor. admit is called just
        before YouTube is asked, and may refuse (raise). fresh: not what was kept."""
        await self._one.acquire()
        reading = asyncio.create_task(self._read(youtube_id, way, admit, fresh))
        reading.add_done_callback(self._read_done)
        return await asyncio.shield(reading)

    async def single(self, youtube_id: str, fresh: bool = False) -> dict | None:
        """The video in one file a browser plays by itself: {"url", "height",
        "expires_at"}; None when YouTube has none. Raises as read does."""
        try:
            found = await self.read(youtube_id, SINGLE, fresh=fresh)
            if found["single"]:
                return found["single"]
        except LookupError as error:
            if GONE.search(str(error)):
                raise
        return (await self.read(youtube_id, FULL, fresh=fresh))["single"]

    def _read_done(self, reading: asyncio.Task) -> None:
        self._one.release()
        if not reading.cancelled():
            # Nobody may be waiting any more: don't let the task log "never retrieved".
            reading.exception()

    async def _read(self, youtube_id: str, way: str, admit: Callable[[], None] | None, fresh: bool) -> dict:
        # FULL's answer holds all of the others', and more.
        for kept in () if fresh else (self._kept.get((youtube_id, way)), self._kept.get((youtube_id, FULL))):
            if kept and time.monotonic() - kept[0] < self.KEEP:
                return kept[1]
        left = self._paused_until - time.monotonic()
        if left > 0:
            raise Busy(int(left) + 1)
        if admit:
            admit()
        answer = await self._ask({"id": youtube_id, "way": way}, self.TIMEOUT[way])
        if error := answer.get("error"):
            if BOT_CHECK.search(error):
                self._paused_until = time.monotonic() + self.PAUSE
                log.warning("YouTube asks to prove clipseerr isn't a bot: left alone for %d min", self.PAUSE // 60)
                self.on_trouble("blocked", "YouTube blocks this address", {
                    "Error": "It asks to prove clipseerr isn't a bot.",
                    "Impact": f"No new preview or direct video for {self.PAUSE // 60} min; songdrop and videodrop may fail too."})
                raise Busy(self.PAUSE)
            if not GONE.search(error):
                self._failing.add(youtube_id)
                if len(self._failing) >= self.TROUBLE:
                    self.on_trouble("reader", "YouTube can't be read", {
                        "Error": error, "Impact": "No new preview or direct video.",
                        "Fix": "A newer yt-dlp is usually the fix."})
            raise LookupError(error)
        self._failing.clear()
        self._kept[youtube_id, way] = (time.monotonic(), answer)
        self._kept.move_to_end((youtube_id, way))
        while len(self._kept) > self.KEPT:
            self._kept.popitem(last=False)
        return answer

    async def _ask(self, question: dict, timeout: float) -> dict:
        if self._idle:
            self._idle.cancel()
        done = False
        try:
            async with asyncio.timeout(timeout):
                if self._helper is None or self._helper.returncode is not None:
                    self._reads = 0
                    self._helper = await asyncio.create_subprocess_exec(
                        *self._command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                        limit=4 * 1024 * 1024, start_new_session=True)
                self._helper.stdin.write(json.dumps(question).encode() + b"\n")
                await self._helper.stdin.drain()
                line = await self._helper.stdout.readline()
            if not line:
                raise LookupError("the helper ended without an answer")
            answer = json.loads(line)
            done = True
            return answer
        except TimeoutError:
            raise LookupError(f"no answer within {timeout:g} s") from None
        except OSError as error:
            raise LookupError(f"the helper failed: {error}") from error
        finally:
            self._reads += 1
            # Not answered (even if whoever asked left): its answer must not be taken for the next one's.
            if not done or self._reads >= self.READS:
                await self.close()
            else:
                self._idle = asyncio.get_running_loop().call_later(self.IDLE, self._end)

    def _end(self) -> asyncio.subprocess.Process | None:
        """Ends the helper, and Deno with it."""
        helper, self._helper = self._helper, None
        if helper and helper.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(helper.pid, signal.SIGKILL)
        return helper

    async def stop(self) -> None:
        if self._waking:
            self._waking.cancel()
            with suppress(asyncio.CancelledError):
                await self._waking
        await self.close()

    async def close(self) -> None:
        if self._idle:
            self._idle.cancel()
        if helper := self._end():
            await helper.wait()


# ---- the helper ------------------------------------------------------------------------

OPTIONS = {
    "quiet": True,
    "no_warnings": True,
    "noprogress": True,
    "noplaylist": True,
    "skip_download": True,
    # The 360p H.264 picture and the AAC sound, both plain HTTPS (ranges); a
    # smaller picture, or the one-file stream, when a video lacks it.
    "format": ("bv*[height<=360][vcodec^=avc1][protocol=https]+ba[ext=m4a][protocol=https]"
               "/bv*[height<=480][vcodec^=avc1][protocol=https]+ba[protocol=https]"
               "/b[height<=480][protocol=https]"),
}
WAYS = {
    LIGHT: {**OPTIONS, "extractor_args": {"youtube": {"player_client": ["visionos"]}}},
    SINGLE: {**OPTIONS, "format": "b[ext=mp4][protocol=https]", "extractor_args": {"youtube": {"player_client": ["mweb"]}}},
    FULL: OPTIONS,
}


def _storyboard(info: dict) -> dict | None:
    """The sharpest storyboard: sb0 first (frames of 262x180 or so)."""
    boards = [f for f in info.get("formats") or [] if f.get("format_note") == "storyboard" and f.get("fragments")]
    return min(boards, key=lambda f: f.get("format_id") or "sb9") if boards else None


def _single(info: dict) -> dict | None:
    """The sharpest MP4 with its picture and sound in one file (360p, mostly):
    the only kind a browser plays by itself, straight from YouTube."""
    files = [f for f in info.get("formats") or []
             if f.get("url") and f.get("ext") == "mp4" and f.get("protocol") == "https"
             and "none" not in (f.get("vcodec") or "none", f.get("acodec") or "none")]
    if not files:
        return None
    best = max(files, key=lambda f: f.get("height") or 0)
    expires = re.search(r"[?&]expire=(\d+)", best["url"])
    return {"url": best["url"], "height": best.get("height"), "expires_at": int(expires[1]) if expires else None}


def _headers(stream: dict) -> dict:
    """The headers to ask for a stream as yt-dlp would."""
    return {k: v for k, v in (stream.get("http_headers") or {}).items() if k.lower() != "accept"}


def _tracks(info: dict) -> list[dict]:
    """The files hd.py hands on: H.264 pictures (every browser plays them), one
    a quality, up to 1080p, and the AAC sound, the original one first."""
    files = [f for f in info.get("formats") or [] if f.get("url") and f.get("protocol") == "https"]
    pictures: dict[int, dict] = {}
    for f in files:
        if (f.get("vcodec") or "").startswith("avc1") and f.get("acodec") == "none" and 0 < (f.get("height") or 0) <= 1920:
            # A portrait video's quality is its width.
            quality = min(f["height"], f.get("width") or f["height"])
            if quality <= 1080 and (f.get("tbr") or 0) > (pictures.get(quality, {}).get("tbr") or 0):
                pictures[quality] = f
    sounds = [f for f in files if (f.get("acodec") or "").startswith("mp4a") and f.get("vcodec") == "none"]
    if not pictures or not sounds:
        return []
    sound = max(sounds, key=lambda f: (f.get("language_preference") or -1, f.get("tbr") or 0))
    return [{"id": re.sub(r"[^A-Za-z0-9_-]", "", str(f["format_id"])), "height": 0 if f is sound else f["height"],
             "width": f.get("width"), "fps": f.get("fps"), "codec": f["acodec"] if f is sound else f["vcodec"],
             "rate": f.get("tbr") or 0, "size": f.get("filesize"), "url": f["url"], "headers": _headers(f)}
            for f in (*pictures.values(), sound)]


def digest(info: dict) -> dict:
    """The little of yt-dlp's answer that is used."""
    board = _storyboard(info)
    return {
        "duration": info.get("duration"),
        "streams": [{"url": s["url"], "headers": _headers(s)}
                    for s in info.get("requested_formats") or [info] if s.get("url")],
        "single": _single(info),
        "tracks": _tracks(info),
        "board": board and {**{k: board.get(k) for k in ("width", "height", "columns", "rows", "fps")},
                            "sheets": [f["url"] for f in board["fragments"]]},
    }


def refused(info: dict) -> bool:
    """Whether YouTube refuses these streams past their start: two bytes of each, asked further in."""
    for stream in info.get("requested_formats") or [info]:
        size = stream.get("filesize") or stream.get("filesize_approx")
        if not size or not stream.get("url"):
            continue
        at = int(size * 0.6)
        request = urllib.request.Request(stream["url"], headers={**(stream.get("http_headers") or {}),
                                                                 "Range": f"bytes={at}-{at + 1}"})
        try:
            urllib.request.urlopen(request, timeout=10).close()
        except urllib.error.HTTPError as error:
            if error.code == 403:
                return True
        except OSError:
            pass  # the network's fault, not the visitor's
    return False


class Visitor:
    """A session with YouTube (its cookies, the code of its player), kept while its streams are served whole."""

    def __init__(self, new, tries: int = 4):
        self._new = new
        self._tries = tries
        self._session = None

    def read(self, url: str) -> dict:
        for _ in range(self._tries):
            if self._session is None:
                self._session = self._new()
            info = self._session.extract_info(url, download=False)
            if not refused(info):
                return info
            self._session.close()
            self._session = None
        raise LookupError(f"YouTube refused {self._tries} visitors its streams")


def _serve() -> None:
    # The kernel's first choice when memory runs out, Deno too (it inherits this).
    with suppress(OSError), open("/proc/self/oom_score_adj", "w", encoding="ascii") as score:
        score.write("800")
    # Answers go out on the real stdout; whatever else prints goes to the log.
    answers, sys.stdout = sys.stdout, sys.stderr
    import yt_dlp

    visitors = {LIGHT: Visitor(lambda: yt_dlp.YoutubeDL(WAYS[LIGHT])),
                SINGLE: Visitor(lambda: yt_dlp.YoutubeDL(WAYS[SINGLE]), tries=2)}
    for line in sys.stdin:
        question = json.loads(line)
        url = f"https://www.youtube.com/watch?v={question['id']}"
        try:
            if visitor := visitors.get(question["way"]):
                answer = digest(visitor.read(url))
            else:
                with yt_dlp.YoutubeDL(WAYS[FULL]) as ydl:
                    answer = digest(ydl.extract_info(url, download=False))
        except Exception as error:  # whatever yt-dlp raises, the helper goes on
            answer = {"error": str(error)[:500] or repr(error)}
        print(json.dumps(answer), file=answers, flush=True)


if __name__ == "__main__":
    _serve()
