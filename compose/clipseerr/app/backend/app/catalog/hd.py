"""A video at every quality up to 1080p, passed on from YouTube as it is.

YouTube keeps each quality as a picture-only file, and the sound as another,
which a browser can't join by itself; and it lets no other page read them. So
clipseerr hands them on as an HLS stream (RFC 8216): lists of byte ranges,
written from the index YouTube puts at the start of each file (its sidx box),
and the ranges themselves, asked of YouTube as the player asks for them.
Nothing is converted nor kept: 1080p costs lab2 its 400 kB/s and little else.

Addresses come from reader.py's LIGHT way (about 2 s), and are good for hours;
one YouTube refuses along the way is replaced here, and nobody notices."""

import asyncio
import logging
import re
import struct
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx

from .reader import LIGHT, Reader

log = logging.getLogger("clipseerr.hd")

# YouTube serves a read of 1 MB at full speed; a larger one slowly, or not at all.
PIECE = 1024 * 1024
# What a file's start is asked for, to find its index in it; an index further in asks once more.
HEAD = 64 * 1024


@dataclass
class Index:
    """Where a file's parts are: its header (init bytes), then (length, seconds) each, from begin."""

    init: int
    begin: int
    parts: list[tuple[int, float]]


@dataclass
class Video:
    tracks: dict[str, dict]
    until: float
    read_at: float
    indexes: dict[str, Index] = field(default_factory=dict)


def _boxes(data: bytes):
    """The MP4 boxes at the top of data: (type, start, size)."""
    at = 0
    while at + 8 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, at)
        if size == 1 and at + 16 <= len(data):
            size = struct.unpack_from(">Q", data, at + 8)[0]
        if size < 8:
            return
        yield kind, at, size
        at += size


def index(data: bytes) -> Index | int:
    """The index in a file's start; or how many bytes of it are needed, when data stops short of it."""
    end = 0
    for kind, at, size in _boxes(data):
        end = at + size
        if kind != b"sidx":
            continue
        if end > len(data):
            return end
        version = data[at + 8]
        scale = struct.unpack_from(">I", data, at + 16)[0]
        # The first part's time and distance: 32 bits each, or 64 from version 1 on.
        first = struct.unpack_from(">Q" if version else ">I", data, at + (28 if version else 24))[0]
        count_at = at + (38 if version else 30)
        count = struct.unpack_from(">H", data, count_at)[0]
        parts = []
        for n in range(count):
            length, duration = struct.unpack_from(">II", data, count_at + 2 + 12 * n)
            parts.append((length & 0x7FFFFFFF, duration / scale))
        return Index(at, end + first, parts)
    # No index in what came: just after it, or none at all.
    if end > len(data):
        return end + HEAD
    raise LookupError("a file without an index")


def master(tracks: dict[str, dict]) -> str:
    """The list of qualities, the lowest first; the player picks by the line's speed and its own size."""
    sound = next(t for t in tracks.values() if not t["height"])
    lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS",
             f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="sound",NAME="Sound",DEFAULT=YES,AUTOSELECT=YES,URI="{sound["id"]}.m3u8"']
    for track in sorted((t for t in tracks.values() if t["height"]), key=lambda t: t["height"]):
        rate = int((track["rate"] + sound["rate"]) * 1000)
        fps = f",FRAME-RATE={track['fps']:.3f}" if track.get("fps") else ""
        lines += [f'#EXT-X-STREAM-INF:BANDWIDTH={rate},RESOLUTION={track["width"]}x{track["height"]}{fps},'
                  f'CODECS="{track["codec"]},{sound["codec"]}",AUDIO="sound"', f"{track['id']}.m3u8"]
    return "\n".join(lines) + "\n"


def playlist(name: str, found: Index) -> str:
    """One file's parts, as byte ranges of it."""
    longest = max((seconds for _, seconds in found.parts), default=1)
    lines = ["#EXTM3U", "#EXT-X-VERSION:7", f"#EXT-X-TARGETDURATION:{int(longest) + 1}", "#EXT-X-PLAYLIST-TYPE:VOD",
             "#EXT-X-INDEPENDENT-SEGMENTS", f'#EXT-X-MAP:URI="{name}.mp4",BYTERANGE="{found.init}@0"']
    at = found.begin
    for length, seconds in found.parts:
        lines += [f"#EXTINF:{seconds:.5f},", f"#EXT-X-BYTERANGE:{length}@{at}", f"{name}.mp4"]
        at += length
    return "\n".join([*lines, "#EXT-X-ENDLIST"]) + "\n"


class Hd:
    KEEP = 32
    # Addresses are asked again this long before YouTube's end of them; without one, after LASTS.
    MARGIN, LASTS = 10 * 60, 60 * 60
    # Refused ones are replaced once in this long at most, for one video.
    RENEW = 20

    def __init__(self, reader: Reader, http: httpx.AsyncClient):
        self._reader, self._http = reader, http
        self._videos: OrderedDict[str, Video] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}

    async def _video(self, youtube_id: str, refused: str | None = None) -> Video:
        """The video's files; asked anew when they ran out, or when one's address (refused) no longer works."""
        lock = self._locks.setdefault(youtube_id, asyncio.Lock())
        try:
            async with lock:
                now = time.time()
                known = self._videos.get(youtube_id)
                if known and now < known.until - self.MARGIN:
                    stale = refused and any(t["url"] == refused for t in known.tracks.values())
                    if not stale:
                        self._videos.move_to_end(youtube_id)
                        return known
                    if now - known.read_at < self.RENEW:
                        raise LookupError("YouTube refused this video's new address too")
                    log.info("%s: YouTube refused an address, asking for new ones", youtube_id)
                found = await self._reader.read(youtube_id, LIGHT, fresh=bool(refused))
                tracks = {t["id"]: t for t in found.get("tracks") or ()}
                if len({bool(t["height"]) for t in tracks.values()}) < 2:
                    raise LookupError("no separate picture and sound")
                ends = [int(m[1]) for t in tracks.values() if (m := re.search(r"[?&]expire=(\d+)", t["url"]))]
                video = Video(tracks, min(ends, default=now + self.LASTS + self.MARGIN), now)
                if known:
                    # The same file keeps its index; one YouTube made again doesn't.
                    video.indexes = {name: i for name, i in known.indexes.items()
                                     if name in tracks and tracks[name]["size"] == known.tracks[name]["size"]}
                self._videos[youtube_id] = video
                self._videos.move_to_end(youtube_id)
                while len(self._videos) > self.KEEP:
                    self._videos.popitem(last=False)
                return video
        finally:
            if not lock.locked():
                self._locks.pop(youtube_id, None)

    async def _open(self, youtube_id: str, name: str, start: int, end: int) -> tuple[httpx.Response, int]:
        """YouTube's answer to those bytes of a file, to read and close, and the
        file's whole size. Asked twice, and once more at a new address when refused."""
        refused, last = None, "no answer"
        for attempt in range(3):
            track = (await self._video(youtube_id, refused)).tracks.get(name)
            if track is None:
                raise LookupError("no such quality")
            request = self._http.build_request("GET", track["url"],
                                               headers={**track["headers"], "Range": f"bytes={start}-{end}"})
            try:
                answer = await self._http.send(request, stream=True, follow_redirects=True)
            except httpx.HTTPError as error:
                last = type(error).__name__
                await asyncio.sleep(0.3 * (attempt + 1))
                continue
            if answer.status_code == 206:
                return answer, int(answer.headers["Content-Range"].rsplit("/", 1)[1])
            await answer.aclose()
            last = f"YouTube answered {answer.status_code}"
            if answer.status_code == 416:
                break
            refused = track["url"] if answer.status_code in (403, 404, 410) else None
        raise LookupError(last)

    async def master(self, youtube_id: str) -> str:
        return master((await self._video(youtube_id)).tracks)

    async def playlist(self, youtube_id: str, name: str) -> str:
        found = (await self._video(youtube_id)).indexes.get(name)
        if found is None:
            need = HEAD
            for _ in range(3):
                answer, _size = await self._open(youtube_id, name, 0, min(need, PIECE) - 1)
                try:
                    data = await answer.aread()
                finally:
                    await answer.aclose()
                found = index(data)
                if isinstance(found, Index):
                    break
                need = found
            else:
                raise LookupError("a file whose index is too far in")
            (await self._video(youtube_id)).indexes[name] = found
        return playlist(name, found)

    async def read(self, youtube_id: str, name: str, start: int, end: int | None) -> tuple[int, int, AsyncIterator[bytes]]:
        """A file from start to end: the last byte that comes, the file's size,
        and the bytes, asked PIECE by PIECE and passed on as they arrive: none
        of it stays in memory, however many watch."""
        first, size = await self._open(youtube_id, name, start, start + PIECE - 1 if end is None else min(start + PIECE - 1, end))
        last = size - 1 if end is None else min(end, size - 1)

        async def pieces():
            at, answer, cuts = start, first, 0
            try:
                while True:
                    try:
                        async for chunk in answer.aiter_raw():
                            at += len(chunk)
                            yield chunk
                    except httpx.HTTPError:
                        # Cut off half way: the rest is asked again, from there.
                        cuts += 1
                        if cuts > 3:
                            raise
                    await answer.aclose()
                    if at > last:
                        return
                    answer, _ = await self._open(youtube_id, name, at, min(at + PIECE - 1, last))
            finally:
                await answer.aclose()

        return last, size, pieces()
