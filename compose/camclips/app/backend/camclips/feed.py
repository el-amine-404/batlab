"""A camera's small stream, read once from the DVR and shared: the photos of
now (pictures.py) read it all day anyway, so whoever watches live joins that
one reader. The picture is there at once, and the DVR, which refuses when
asked for too much, sees nothing more.

It travels as MPEG-TS. What came since the last key picture is kept: a viewer
who joins starts from there, since nothing can be decoded without one."""

import asyncio
import time
from collections.abc import AsyncIterator

PACKET = 188
PAT, PMT = 0, 0x1000
# Nothing for this long: the reader is starting again, ask the DVR instead (seconds).
STALE = 2.0
# A viewer this many pieces late (about 5 s) takes less than what comes: it is let go, and joins again at now.
LATE = 100


class Feed:
    def __init__(self) -> None:
        self._rest = b""
        self._tables: dict[int, bytes] = {}
        self._recent = bytearray()
        self._viewers: set[asyncio.Queue[bytes | None]] = set()
        self._at = -STALE

    @property
    def fresh(self) -> bool:
        return bool(self._recent) and time.monotonic() - self._at < STALE

    def push(self, data: bytes) -> None:
        data = self._rest + data
        whole = len(data) // PACKET * PACKET
        data, self._rest = data[:whole], data[whole:]
        for n in range(0, whole, PACKET):
            packet = data[n:n + PACKET]
            pid = (packet[1] & 0x1F) << 8 | packet[2]
            if pid in (PAT, PMT):
                self._tables[pid] = packet
            # The start of a picture, marked as one that can be decoded alone.
            elif packet[1] & 0x40 and packet[3] & 0x20 and packet[4] and packet[5] & 0x40:
                self._recent = bytearray(b"".join(self._tables[p] for p in sorted(self._tables)))
            if self._recent:
                self._recent += packet
        if whole:
            self._at = time.monotonic()
        for viewer in list(self._viewers):
            if viewer.qsize() >= LATE:
                self._viewers.discard(viewer)
                viewer.put_nowait(None)
            elif whole:
                viewer.put_nowait(data)

    def end(self) -> None:
        """The reader stopped: so do the viewers, who ask again."""
        self._rest, self._recent = b"", bytearray()
        for viewer in self._viewers:
            viewer.put_nowait(None)
        self._viewers.clear()

    async def follow(self) -> AsyncIterator[bytes]:
        queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        queue.put_nowait(bytes(self._recent))
        self._viewers.add(queue)
        try:
            while (data := await queue.get()) is not None:
                yield data
        finally:
            self._viewers.discard(queue)
