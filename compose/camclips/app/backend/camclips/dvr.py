"""The Hikvision DVR (docs/cameras.md): its recordings, its clock, what it is.
Everything through ISAPI with digest auth, except the pictures of a moment
and of now, which only RTSP gives.

What the DVR does, measured on it (DS-7204HTHI-K1, V4.25.001):
- /ISAPI/ContentMgmt/search lists the recordings of a track as blocks of
  about 1 GB (1 to 6 hours each), with times in its own wall clock (times.py)
  cut to the window asked. Reusing a searchID mixes two searches' answers.
  A block is indexed on the clock of its start, to its end: when the DVR's
  clock went back an hour (2026-12-18), the block then recording went on
  with the old clock (its end read 02:36 at 01:36), and the footage of the hour
  after is found in it at the old clock's times. So each block is read with
  the offset of its start, and a moment's place is found through its block.
- /ISAPI/ContentMgmt/download sends a whole block, whatever window is asked,
  at about 40 MB/s, as Hikvision's MPEG-PS. Its time 0 is the block's start.
- RTSP playback runs in real time and doesn't stop at its endtime: good for
  one frame, not for a video.
"""

import asyncio
import logging
import re
import time
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

import httpx

from .config import Config
from .times import Offsets, address_time, dvr_offset, hik_zone, parse_dvr_wall, search_time, utc_text

log = logging.getLogger("camclips.dvr")

PAGE = 50
EARLIEST_TTL = 600

# Where "UTC+0" is printed: just after the time (704 x 576, from the bottom left; measured 2026-12-25).
PRINTED = (208, 544)

CROWDED = re.compile(r"\b453|\b5XX")


class DvrError(Exception):
    """Said to the person as it is: a sentence."""

    status = 502


class DvrUnreachable(DvrError):
    status = 504


class DvrRefused(DvrError):
    status = 502


@dataclass(frozen=True)
class Block:
    """One of the DVR's files: name and size say which; start and end in UTC
    and the start on the DVR's clock, as the search gave them (`clipped`: the
    start is the search's own, the block began earlier)."""

    name: str
    size: int
    start: datetime
    end: datetime
    uri: str
    wall_start: datetime
    clipped: bool = False

    def wall_at(self, moment: datetime) -> datetime:
        """Where a moment of this block is on the DVR's clock (its index's)."""
        return self.wall_start + (moment - self.start)

    @property
    def key(self) -> str:
        return f"{self.name}-{self.size}"


def _text(node: ET.Element, path: str) -> str:
    found = node.find(path)
    return (found.text or "").strip() if found is not None and found.text else ""


def _xml(body: bytes) -> ET.Element:
    try:
        return ET.fromstring(body)
    except ET.ParseError as exc:
        raise DvrError("The DVR answered something that isn't XML.") from exc


class Dvr:
    def __init__(self, config: Config, offsets: Offsets):
        self.config = config
        self.offsets = offsets
        self.host = config.dvr_host
        self._client = httpx.AsyncClient(
            base_url=f"http://{config.dvr_host}",
            auth=httpx.DigestAuth(config.dvr_user, config.dvr_password),
            timeout=httpx.Timeout(20.0, connect=5.0),
        )
        self._about: tuple[float, dict] | None = None
        # When it last refused to send more: the photos' download then lets go of it.
        self.refused = 0.0
        self._earliest: dict[int, tuple[float, datetime | None]] = {}
        # The DVR is small: a few questions at once, no more.
        self._gate = asyncio.Semaphore(3)

    async def close(self) -> None:
        await self._client.aclose()

    def crowded(self, said: str) -> bool:
        """Whether ffmpeg's error is the DVR sending all it can already: RTSP's 453, or 5xx for a live stream."""
        if not CROWDED.search(said):
            return False
        self.refused = time.monotonic()
        return True

    # ---- what may be said about it ----------------------------------------------------------

    def scrub(self, text: str) -> str:
        """text without the DVR's user name and password, in any spelling (ffmpeg's errors print the address)."""
        for secret in {self.config.dvr_password, urllib.parse.quote(self.config.dvr_password, safe=""),
                       urllib.parse.quote(self.config.dvr_password)}:
            if secret and len(secret) >= 3:
                text = text.replace(secret, "***")
        return text

    def rtsp(self, track: int, wall: datetime) -> str:
        """The RTSP playback address of a track from a time on the DVR's clock (wall_of)."""
        user = urllib.parse.quote(self.config.dvr_user, safe="")
        password = urllib.parse.quote(self.config.dvr_password, safe="")
        start = address_time(wall)
        return f"rtsp://{user}:{password}@{self.host}:554/Streaming/tracks/{track}/?starttime={start}"

    def live(self, channel: int, sub: bool) -> str:
        """The RTSP address of what a channel sees now: its main stream or its small one."""
        user = urllib.parse.quote(self.config.dvr_user, safe="")
        password = urllib.parse.quote(self.config.dvr_password, safe="")
        return f"rtsp://{user}:{password}@{self.host}:554/Streaming/Channels/{channel}0{2 if sub else 1}"

    # ---- requests ---------------------------------------------------------------------------

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            async with self._gate:
                response = await self._client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise DvrUnreachable(f"The DVR ({self.host}) doesn't answer in time. Is it on and plugged in?") from exc
        except httpx.HTTPError as exc:
            raise DvrUnreachable(f"Can't reach the DVR ({self.host}). Is it on and plugged in?") from exc
        self._check(response)
        return response

    def _check(self, response: httpx.Response) -> None:
        if response.status_code == 401:
            raise DvrRefused("The DVR refused camclips' login: check CAMCLIPS_DVR_USER and CAMCLIPS_DVR_PASSWORD "
                             "in compose/.env.")
        if response.status_code >= 400:
            said = ""
            try:
                root = ET.fromstring(response.content)
                said = _text(root, "{*}subStatusCode") or _text(root, "{*}statusString")
            except ET.ParseError:
                pass
            raise DvrError(f"The DVR refused ({response.status_code}{': ' + said if said else ''}).")

    # ---- what it is -----------------------------------------------------------------------------

    async def about(self) -> dict:
        """The DVR and its cameras' formats, as it tells them (kept an hour)."""
        if self._about and time.monotonic() - self._about[0] < 3600:
            return self._about[1]
        device = _xml((await self._request("GET", "/ISAPI/System/deviceInfo")).content)
        storage = _xml((await self._request("GET", "/ISAPI/ContentMgmt/Storage")).content)
        inputs = _xml((await self._request("GET", "/ISAPI/System/Video/inputs/channels")).content)
        seen = {_text(i, "{*}id"): i for i in inputs.findall("{*}VideoInputChannel")}
        cameras = {}
        for camera in self.config.cameras:
            streams = {}
            for name, number in (("main", 1), ("sub", 2)):
                root = _xml((await self._request("GET", f"/ISAPI/Streaming/channels/{camera.channel}0{number}")).content)
                video = "{*}Video/{*}"
                most = _text(root, f"{video}vbrUpperCap") if _text(root, f"{video}videoQualityControlType") == "VBR" \
                    else _text(root, f"{video}constantBitRate")
                streams[name] = {"codec": _text(root, f"{video}videoCodecType"),
                                 "width": int(_text(root, f"{video}videoResolutionWidth") or 0),
                                 "height": int(_text(root, f"{video}videoResolutionHeight") or 0),
                                 "fps": int(_text(root, f"{video}maxFrameRate") or 0) / 100,
                                 "kbits": int(most or 0)}
            found = seen.get(str(camera.channel))
            cameras[camera.id] = {"input": camera.channel, "name": _text(found, "{*}name") if found is not None else "",
                                  **streams}
        about = {
            "model": _text(device, "{*}model"),
            "firmware": f"{_text(device, '{*}firmwareVersion')}, {_text(device, '{*}firmwareReleasedDate')}",
            "inputs": len(seen), "inputs_used": sum(_text(i, "{*}resDesc") != "NO VIDEO" for i in seen.values()),
            "disks": [{"megabytes": int(_text(d, "{*}capacity") or 0), "status": _text(d, "{*}status")}
                      for d in storage.findall(".//{*}hdd")],
            "cameras": cameras,
        }
        self._about = (time.monotonic(), about)
        return about

    # ---- its health (health.py) ---------------------------------------------------------------

    async def without_video(self) -> set[int]:
        """The inputs that get no picture from a camera."""
        root = _xml((await self._request("GET", "/ISAPI/System/Video/inputs/channels")).content)
        return {int(_text(i, "{*}id")) for i in root.findall("{*}VideoInputChannel") if _text(i, "{*}resDesc") == "NO VIDEO"}

    async def disks(self) -> dict[int, str]:
        """Its disks, and what it says of each: ok, or what is wrong."""
        root = _xml((await self._request("GET", "/ISAPI/ContentMgmt/Storage")).content)
        return {int(_text(d, "{*}id")): _text(d, "{*}status") for d in root.findall(".//{*}hdd")}

    async def smart(self, disk: int) -> dict:
        """What the disk says of itself (S.M.A.R.T.), read, not tested: ok, and its counters by number."""
        root = _xml((await self._request("GET", f"/ISAPI/ContentMgmt/Storage/hdd/{disk}/SMARTTest/status")).content)
        rows = [r for r in root.findall(".//{*}TestResult") if _text(r, "{*}attributeID") not in ("", "0")]
        return {"ok": _text(root, "{*}selfEvaluaingStatus") == "ok" and all(_text(r, "{*}status") == "ok" for r in rows),
                "counts": {int(_text(r, "{*}attributeID")): int(_text(r, "{*}rawValue") or 0) for r in rows}}

    # ---- its clock --------------------------------------------------------------------------

    async def clock(self) -> tuple[timedelta, str, str]:
        """How far the DVR's clock really is from UTC, its time zone setting and its time mode (NTP, manual)."""
        reads, _says, zone, mode = await self._clock()
        return reads, zone, mode

    async def _clock(self) -> tuple[timedelta, timedelta, str, str]:
        """What its clock shows against the time it is (this server's, kept by NTP), to the minute: that is
        what it prints and files its recordings by. And what it says its offset is, which can be wrong
        (2026-12-18), its zone and its mode."""
        root = _xml((await self._request("GET", "/ISAPI/System/time")).content)
        now = datetime.now(timezone.utc)
        try:
            text = _text(root, "{*}localTime")
            says = dvr_offset(text)
            shows = datetime.fromisoformat(text.strip().replace("Z", "+00:00")).replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise DvrError("The DVR's clock says no offset.") from exc
        reads = shows - now
        if abs(reads) > timedelta(hours=15):
            raise DvrError(f"The DVR's clock is wrong: it says {text[:16].replace('T', ' ')}.")
        known = self.offsets.current()
        # Its syncs are a second or so off: only a real change counts.
        near = known is not None and abs(reads - known) < timedelta(seconds=50)
        reads = known if near else timedelta(minutes=round(reads.total_seconds() / 60))
        return reads, says, _text(root, "{*}timeZone"), _text(root, "{*}timeMode")

    async def set_zone(self, offset: timedelta) -> timedelta:
        """Sets the DVR's time zone to offset; the offset its clock then really has. When the clock
        didn't follow, the zone is put back, for the DVR to say what its pictures and recordings do."""
        _reads, before, _zone, mode = await self._clock()
        await self._put_zone(offset, mode)
        try:
            await self._sync()
            reads = (await self._clock())[0]
        except BaseException:
            await asyncio.shield(self._put_zone(before, mode))
            raise
        if reads != offset:
            log.warning("the DVR's clock didn't follow its new time zone (%s): put back", offset)
            await self._put_zone(before, mode)
            await self._sync()
        return reads

    async def print_offset(self, offset: timedelta) -> None:
        """The cameras' pictures say the offset of the time printed on them ("UTC+0"), right after it.
        Written only when it isn't there: one text among the others the DVR may print."""
        want = f"<displayText>{utc_text(offset)}</displayText>"
        for camera in self.config.cameras:
            path = f"/ISAPI/System/Video/inputs/channels/{camera.channel}/overlays"
            said = (await self._request("GET", path)).content.decode()
            if want in said:
                continue
            body, changed = re.subn(r"<displayText>UTC[+-][\d:]+</displayText>", want, said)
            if not changed:
                used = {int(n) for n in re.findall(r"<TextOverlay\b[^>]*>\s*<id>(\d+)<", said)}
                text = (f"<TextOverlay><id>{next(n for n in range(1, 99) if n not in used)}</id><enabled>true</enabled>"
                        f"<positionX>{PRINTED[0]}</positionX><positionY>{PRINTED[1]}</positionY>{want}</TextOverlay>")
                body, changed = re.subn("</TextOverlayList>", text + "</TextOverlayList>", said)
            if not changed:
                raise DvrError("The DVR has no place for a text on the picture.")
            # All of it, not only the texts: those alone make the DVR print everything half as big.
            await self._request("PUT", path, content=body.encode(), headers={"Content-Type": "application/xml"})
            log.info("%s: the pictures now say %s", camera.id, utc_text(offset))

    async def _put_zone(self, offset: timedelta, mode: str) -> None:
        body = ('<?xml version="1.0" encoding="UTF-8"?><Time version="1.0" '
                'xmlns="http://www.hikvision.com/ver20/XMLSchema">'
                f"<timeMode>{escape(mode or 'NTP')}</timeMode><timeZone>{hik_zone(offset)}</timeZone></Time>")
        await self._request("PUT", "/ISAPI/System/time", content=body.encode(),
                            headers={"Content-Type": "application/xml"})
        await asyncio.sleep(2)

    async def _sync(self) -> None:
        """The DVR asks its time server now: without it a new time zone changes what the DVR reports, not its
        clock (2026-12-18). It does so when the interval changes, so it is changed and put back."""
        path = "/ISAPI/System/time/ntpServers"
        said = (await self._request("GET", path)).content.decode()
        found = re.search(r"<synchronizeInterval>(\d+)<", said)
        if not found:
            raise DvrError("The DVR doesn't say how often it sets its clock.")
        other = said.replace(found[0], f"<synchronizeInterval>{int(found[1]) - 1 or 2}<")
        try:
            await self._request("PUT", path, content=other.encode(), headers={"Content-Type": "application/xml"})
            await asyncio.sleep(5)
        finally:
            await self._request("PUT", path, content=said.encode(), headers={"Content-Type": "application/xml"})
        await asyncio.sleep(5)

    async def ensure_offsets(self) -> None:
        """On the first start: the DVR's offset now, taken as true for all it holds."""
        if not self.offsets.seeded():
            offset, zone, _mode = await self.clock()
            self.offsets.add(0.0, offset)
            log.info("the DVR's clock is %s (%s); its recordings are read with that offset", offset, zone)

    # ---- recordings ---------------------------------------------------------------------------

    async def search(self, track: int, start: datetime, end: datetime, pages: int = 200) -> list[Block]:
        """The blocks of track that hold part of a UTC window, oldest first,
        not cut to it (the DVR cuts them to its own, a little wider); at most
        `pages` answers of the DVR's (PAGE blocks each)."""
        await self.ensure_offsets()
        near = (start, end)
        # Wider by how far the DVR's offsets have moved: a block indexed on an
        # older clock may hold the window at other wall times.
        pad = self.offsets.spread() + timedelta(minutes=5)
        first_wall, last_wall = self.offsets.wall_span(start, end)
        query_start = first_wall - pad
        wall_start, wall_end = search_time(query_start), search_time(last_wall + pad)
        search_id = str(uuid.uuid4()).upper()
        found: list[tuple[str, int, str, datetime, datetime]] = []
        position = 0
        for _page in range(pages):
            body = ('<?xml version="1.0" encoding="UTF-8"?><CMSearchDescription>'
                    f"<searchID>{search_id}</searchID><trackList><trackID>{track}</trackID></trackList>"
                    f"<timeSpanList><timeSpan><startTime>{wall_start}</startTime><endTime>{wall_end}</endTime>"
                    f"</timeSpan></timeSpanList><maxResults>{PAGE}</maxResults>"
                    f"<searchResultPostion>{position}</searchResultPostion>"
                    "<metadataList><metadataDescriptor>//recordType.meta.std-cgi.com</metadataDescriptor>"
                    "</metadataList></CMSearchDescription>")
            response = await self._request("POST", "/ISAPI/ContentMgmt/search", content=body.encode(),
                                           headers={"Content-Type": "application/xml"})
            root = _xml(response.content)
            status = _text(root, "{*}responseStatusStrg").upper()
            items = root.findall(".//{*}searchMatchItem")
            for item in items:
                uri = _text(item, ".//{*}playbackURI")
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(uri).query)
                name = (query.get("name") or [""])[0]
                size = int((query.get("size") or ["0"])[0] or 0)
                try:
                    wall_first = parse_dvr_wall(_text(item, ".//{*}startTime"))
                    wall_last = parse_dvr_wall(_text(item, ".//{*}endTime"))
                except ValueError:
                    continue
                if name and wall_last > wall_first:
                    found.append((name, size, uri, wall_first, wall_last))
            if status != "MORE" or not items:
                break
            position += len(items)
        # All together: in an hour the DVR's clock repeated, they tell each other apart.
        blocks = []
        firsts = self.offsets.starts([(f[3], f[4]) for f in found], near)
        for (name, size, uri, wall_first, wall_last), first in zip(found, firsts, strict=True):
            last = first + (wall_last - wall_first)
            if last > start and first < end:
                blocks.append(Block(name, size, first, last, uri, wall_first,
                                    clipped=abs((wall_first - query_start).total_seconds()) < 2))
        blocks.sort(key=lambda b: b.start)
        return blocks

    async def blocks_for(self, track: int, start: datetime, end: datetime) -> list[Block]:
        """The blocks that hold [start, end], each with its true start (a
        search cuts the first one to its window: it is asked again from
        further back until it isn't)."""
        held: list[Block] = []
        for back in (timedelta(hours=8), timedelta(hours=30), timedelta(days=4)):
            held = [b for b in await self.search(track, start - back, end) if b.end > start and b.start < end]
            if not held or not held[0].clipped:
                return held
        return held

    async def wall_of(self, track: int, moment: datetime) -> datetime:
        """Where a moment is on the DVR's clock, through the block that holds it."""
        for block in await self.search(track, moment - timedelta(seconds=1), moment + timedelta(seconds=1)):
            if block.start <= moment < block.end:
                return block.wall_at(moment)
        return self.offsets.to_wall(moment)

    async def earliest(self, track: int) -> datetime | None:
        """The oldest moment the DVR holds for track (cached ten minutes)."""
        cached = self._earliest.get(track)
        if cached and time.monotonic() - cached[0] < EARLIEST_TTL:
            return cached[1]
        now = datetime.now(timezone.utc)
        blocks = await self.search(track, datetime(2015, 1, 1, tzinfo=timezone.utc), now, pages=1)
        found = blocks[0].start if blocks else None
        self._earliest[track] = (time.monotonic(), found)
        return found

    async def stream(self, block: Block) -> AsyncIterator[bytes]:
        """The whole block as it comes, for who doesn't need it on the disk."""
        body = ('<?xml version="1.0" encoding="UTF-8"?><downloadRequest>'
                f"<playbackURI>{escape(block.uri)}</playbackURI></downloadRequest>")
        async with self._client.stream("POST", "/ISAPI/ContentMgmt/download", content=body.encode(),
                                       headers={"Content-Type": "application/xml"},
                                       timeout=httpx.Timeout(60.0, connect=5.0)) as response:
            if response.status_code != 200 or "xml" in response.headers.get("content-type", ""):
                await response.aread()
                self._check(response)
                raise DvrError("The DVR refused the download.")
            async for chunk in response.aiter_bytes(1024 * 1024):
                yield chunk

    async def download(self, block: Block, dest: Path, progress: Callable[[int], None],
                       cancelled: Callable[[], bool]) -> int:
        """The whole block, into dest; its bytes. progress(bytes so far)."""
        body = ('<?xml version="1.0" encoding="UTF-8"?><downloadRequest>'
                f"<playbackURI>{escape(block.uri)}</playbackURI></downloadRequest>")
        done = 0
        try:
            async with self._client.stream("POST", "/ISAPI/ContentMgmt/download", content=body.encode(),
                                           headers={"Content-Type": "application/xml"},
                                           timeout=httpx.Timeout(60.0, connect=5.0)) as response:
                if response.status_code != 200:
                    await response.aread()
                    self._check(response)
                    raise DvrError(f"The DVR refused the download ({response.status_code}).")
                if "xml" in response.headers.get("content-type", ""):
                    await response.aread()
                    root = _xml(response.content)
                    raise DvrError(f"The DVR refused the download: {_text(root, '{*}statusString') or 'no reason'}.")
                with dest.open("wb") as out:
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        if cancelled():
                            raise asyncio.CancelledError
                        out.write(chunk)
                        done += len(chunk)
                        progress(done)
        except httpx.TimeoutException as exc:
            raise DvrUnreachable("The DVR stopped sending the recording. Try again in a minute.") from exc
        except httpx.HTTPError as exc:
            raise DvrUnreachable(f"The connection to the DVR broke while downloading ({type(exc).__name__}). "
                                 "Try again.") from exc
        if done < 1024 * 1024:
            raise DvrError("The DVR sent an empty recording.")
        return done
