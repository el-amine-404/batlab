import asyncio
import re
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .. import schemas
from ..catalog.models import (AlbumPage, ArtistPage, ArtistSummary, CategoryGroup, Credits, Lyrics, SearchResults, Shelf, Video,
                              VideoDetail, Versions)
from ..cache import tracking
from ..catalog.reader import Busy
from ..context import catalog, clips, frames, hd, http, known, library, reader, requests, settings
from ..problems import Problem


async def _browsing() -> None:
    """Someone browses: previews may be asked for soon."""
    reader.wake()


router = APIRouter(tags=["Catalog"], dependencies=[Depends(_browsing)])
_YOUTUBE_ID = re.compile(r"[\w-]{11}")
_404 = {404: {"model": schemas.Problem}, 502: {"model": schemas.Problem}}


def _clean(items: list) -> list:
    """Without explicit videos when the settings say so."""
    return [v for v in items if not v.explicit] if settings()["hide_explicit"] else items


Sort = Literal["default", "newest", "views", "title"]
_SORT = Query("default", description="The list's own order (a chart's rank, YouTube's relevance), newest out, "
                                     "most viewed, or A to Z.")


def _views(views: str | None) -> float:
    """ "1.2M" → 1200000; an unknown count last."""
    found = re.fullmatch(r"([\d.]+)([KMB]?)", (views or "").replace(",", ""))
    return float(found[1]) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[found[2]] if found else -1


async def _sorted(items: list, sort: Sort) -> list:
    """The whole list in the order asked, before it is cut into pages."""
    if sort == "newest":
        await catalog.fill_released(items)
        return sorted(items, key=lambda v: v.released or "", reverse=True)
    if sort == "views":
        catalog.known_views(items)
        return sorted(items, key=lambda v: _views(v.views), reverse=True)
    if sort == "title":
        return sorted(items, key=lambda v: v.title.casefold())
    return items


async def _page(shelf: Shelf, limit: int, offset: int, source: str | None = None, sort: Sort = "default") -> Shelf:
    """One page of a shelf; total counts all of it (after _clean, and of one
    source when asked), sorted first when asked."""
    known.saw(shelf.items, list_id=shelf.id)
    items = await _sorted([v for v in _clean(shelf.items) if not source or v.source == source], sort)
    shelf.total = len(items)
    shelf.items = items[offset:offset + limit]
    library.mark(shelf.items)
    catalog.known_views(shelf.items)
    return shelf


_LIMIT = Query(48, ge=1, le=500, description="Videos a page.")
_OFFSET = Query(0, ge=0, description="Videos to skip: the next page starts at offset + limit, until total.")
_SOURCE = Query(None, description="Only the videos from YouTube, or from Apple Music.")


@router.get("/home", summary="The front page: the newest videos and the charts, each with its first items",
            response_model=schemas.Home, responses=_404)
async def home():
    shelves = await catalog.home()
    for shelf in shelves:
        known.saw(shelf.items, list_id=f"home:{shelf.id}")
        shelf.items = _clean(shelf.items)
        library.mark(shelf.items)
        catalog.known_views(shelf.items)
    return {"shelves": shelves}


@router.get("/shelves/{shelf_id}", summary="One shelf, a page at a time; \"releases\": what came out lately "
            "and what is coming, newest first", response_model=Shelf, responses=_404)
async def shelf(shelf_id: str, limit: int = _LIMIT, offset: int = _OFFSET,
                source: Literal["youtube", "apple"] | None = _SOURCE, sort: Sort = _SORT):
    with tracking() as reads:
        found = await catalog.shelf(shelf_id)
    found.updated_at = min(reads, default=None)
    return await _page(found, limit, offset, source, sort)


@router.get("/categories", summary="Genres to browse, by source", response_model=list[CategoryGroup],
            responses=_404)
async def categories():
    return await catalog.categories()


@router.get("/categories/{category_id}", summary="The videos of a genre, a page at a time", response_model=Shelf,
            responses=_404)
async def category(category_id: str, limit: int = _LIMIT, offset: int = _OFFSET,
                   source: Literal["youtube", "apple"] | None = _SOURCE, sort: Sort = _SORT):
    with tracking() as reads:
        found = await catalog.category(category_id)
    found.updated_at = min(reads, default=None)
    return await _page(found, limit, offset, source, sort)


@router.get("/search", summary="Videos and artists by name", response_model=SearchResults, responses=_404)
async def search(q: str = Query("", max_length=200, description="Words of the title or the artist."),
                 limit: int = _LIMIT, offset: int = _OFFSET, sort: Sort = _SORT,
                 official: bool = Query(False, description="Only the artists' own videos, no fan uploads.")):
    found = await catalog.search(q)
    known.saw(found.videos, found.artists, list_id=f"search:{q.casefold()}")
    found.artists = [a for a in found.artists if not catalog.artist_empty(a.id)]
    found.videos = await _sorted([v for v in _clean(found.videos) if v.official or not official], sort)
    found.total, found.offset = len(found.videos), offset
    found.videos = found.videos[offset:offset + limit]
    library.mark(found.videos)
    catalog.known_views(found.videos)
    return found


@router.get("/search/quick", summary="Videos and artists by name, among those clipseerr has shown: answers at once "
            "(the full search asks YouTube Music)", response_model=SearchResults)
def quick_search(q: str = Query("", max_length=200, description="Words of the title or the artist; each may be cut short.")):
    artists, videos = known.search(q)
    artists = [a for a in artists if not catalog.artist_empty(a.id)]
    videos = _clean(videos)
    library.mark(videos)
    catalog.known_views(videos)
    return {"query": q.strip(), "artists": artists, "videos": videos}


@router.get("/artists/{artist_id}", summary="An artist (YouTube Music channel) and their videos",
            response_model=ArtistPage, responses=_404)
async def artist(artist_id: str):
    found = await catalog.artist(artist_id)
    known.saw(found.videos, [ArtistSummary(id=found.id, name=found.name, thumbnail=found.thumbnail,
                                           subscribers=found.subscribers), *found.related], list_id=f"artist:{found.id}")
    found.videos = _clean(found.videos)
    library.mark(found.videos)
    catalog.known_views(found.videos)
    return found


@router.get("/albums/{album_id}", summary="An album, single or EP on YouTube Music, with its tracks",
            response_model=AlbumPage, responses=_404)
async def album(album_id: str):
    return await catalog.album(album_id)


@router.get("/videos/{video_id}", summary="One video: what it is, where it plays, its official audio",
            response_model=VideoDetail, responses=_404)
async def video(video_id: str):
    found = await catalog.video(video_id)
    # What its page found out (its artists, whether it is the artist's own) is
    # what its tags go by.
    known.saw([Video.model_validate(found.model_dump())])
    library.mark([found])
    return found


@router.get("/videos/{video_id}/versions", summary="Other takes of a video's song: clean or explicit, "
            "remixes, live, its official video", response_model=Versions, responses=_404)
async def versions(video_id: str):
    found = await catalog.versions(video_id)
    found.videos = _clean(found.videos)
    found.songs = _clean(found.songs)
    library.mark([*found.videos, *found.songs])
    catalog.known_views([*found.videos, *found.songs])
    return found


@router.get("/views", summary="How many watched each video, and when it came out: for the lists that don't say",
            response_model=schemas.Views, responses=_404)
async def views(ids: str = Query(..., max_length=48 * 12, description="YouTube video ids, comma-separated (48 at most).")):
    wanted = list(dict.fromkeys(i for i in ids.split(",") if _YOUTUBE_ID.fullmatch(i)))[:48]
    return await catalog.views(wanted)


@router.get("/videos/{video_id}/files", summary="The video's files in the libraries (Settings, Libraries), "
            "to download: its music video file, its song", response_model=schemas.LibraryFiles, responses=_404)
async def video_files(video_id: str):
    found = await catalog.video(video_id)
    files = library.files(found.youtube_id, found.title, found.artist)
    if found.audio:
        files += [f for f in library.files(None, found.audio.title, found.audio.artist) if f not in files]
    return {"files": [{"kind": f.kind, "name": f.name, "size": f.size, "url": f"/api/v1/files/{library.token(f)}"}
                      for f in files]}


class Frame(BaseModel):
    t: float = Field(description="Seconds into the video.")
    sheet: int = Field(description="The storyboard sheet it is on: /frames/{sheet}.jpg.")
    col: int
    row: int


class Tile(BaseModel):
    width: int
    height: int
    columns: int
    rows: int


class Moments(BaseModel):
    frames: list[Frame]
    tile: Tile | None = Field(description="A frame's size on its sheet, and how many a sheet has across and down.")


@router.get("/videos/{video_id}/frames", summary="A few frames along the video (YouTube's storyboard), to cut from "
            "their sheets", response_model=Moments, responses=_404)
async def video_frames(video_id: str):
    found = await catalog.video(video_id)
    if not found.youtube_id or not _YOUTUBE_ID.fullmatch(found.youtube_id):
        return {"frames": [], "tile": None}
    try:
        return await frames.get(found.youtube_id)
    except Exception as exc:
        raise Problem(502, "YouTube didn't give this video's frames. Try again in a moment.") from exc


@router.get("/videos/{video_id}/frames/{sheet}.jpg", summary="One storyboard sheet", response_class=FileResponse,
            responses=_404)
async def video_frame_sheet(video_id: str, sheet: int):
    youtube_id = video_id.removeprefix("yt:")
    path = frames.sheet(youtube_id, sheet) if _YOUTUBE_ID.fullmatch(youtube_id) and 0 <= sheet < 1000 else None
    if not path or not path.exists():
        raise Problem(404, "No such frames.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=2592000, immutable"})


async def _clip(youtube_id: str):
    if not _YOUTUBE_ID.fullmatch(youtube_id):
        raise Problem(404, "No such video.")
    try:
        return await clips.get(youtube_id)
    except Busy as busy:
        raise Problem(429, f"Previews are resting for {max(1, busy.seconds // 60)} min, "
                      "to stay in YouTube's good books.") from None
    except LookupError:
        raise Problem(404, "No preview for this video.") from None


# Apple's previews, relayed: the page plays media from clipseerr only, and Apple
# names its files video/x-m4v, which Firefox won't play (the same MP4 inside).
APPLE_MEDIA = re.compile(r"https://[\w.-]+\.(?:apple|mzstatic)\.com/")
RELAYED = ("content-length", "content-range", "accept-ranges", "last-modified", "etag")


@router.get("/videos/{video_id}/preview", summary="Apple's 30 s preview of a video YouTube lacks, relayed (ranges "
            "pass through)", response_class=StreamingResponse, responses=_404)
async def apple_preview(video_id: str, request: Request):
    found = await catalog.video(video_id)
    if not found.preview_url or not APPLE_MEDIA.match(found.preview_url):
        raise Problem(404, "This video has no preview.")
    headers = {"Range": request.headers["range"]} if "range" in request.headers else {}
    upstream = await http.send(http.build_request("GET", found.preview_url, headers=headers), stream=True)
    if upstream.status_code >= 400:
        await upstream.aclose()
        raise Problem(502, "Apple didn't give the preview. Try again in a moment.")
    kind = "audio/mp4" if found.preview_url.endswith((".m4a", ".aac")) else "video/mp4"
    return StreamingResponse(upstream.aiter_bytes(), status_code=upstream.status_code, media_type=kind,
                             headers={k: v for k, v in upstream.headers.items() if k.lower() in RELAYED}
                             | {"Cache-Control": "private, max-age=3600"},
                             background=BackgroundTask(upstream.aclose))


@router.get("/previews/{youtube_id}", summary="A video's preview for its card: a 15 s clip with its sound, "
            "from a third in; cut on first ask, then kept", response_class=FileResponse,
            responses={404: {"model": schemas.Problem}, 429: {"model": schemas.Problem},
                       200: {"content": {"video/mp4": {}}}})
async def preview_file(youtube_id: str):
    clip = await _clip(youtube_id)
    # A clip never changes: the browser keeps it.
    return FileResponse(clip, media_type="video/mp4", headers={"Cache-Control": "private, max-age=86400"})


@router.post("/previews/{youtube_id}/prepare", status_code=204, summary="Cut a preview's clip, answering once "
             "it's ready: 404 when the video has none, 429 when previews are resting",
             responses={404: {"model": schemas.Problem}, 429: {"model": schemas.Problem}})
async def prepare_preview(youtube_id: str, request: Request):
    if await _while_wanted(request, _clip(youtube_id)) is None:
        return Response(status_code=499)
    return Response(status_code=204)


async def _while_wanted(request: Request, asked):
    """asked's answer, or None once the page has hung up (the pointer left the
    card, another page opened): it is dropped then, and nobody reads the answer."""
    work, left = asyncio.ensure_future(asked), asyncio.ensure_future(_left(request))
    try:
        await asyncio.wait((work, left), return_when=asyncio.FIRST_COMPLETED)
        return work.result() if work.done() else None
    finally:
        # Never waited for: the server's receive may swallow a cancel and wait on for the page to
        # hang up, which kept a clip that was ready from being answered. Both end by themselves.
        work.cancel()
        left.cancel()


async def _left(request: Request) -> None:
    """Answers once the page has hung up."""
    while (await request.receive())["type"] != "http.disconnect":
        pass


class Stream(BaseModel):
    url: str = Field(description="An MP4 on YouTube's servers, picture and sound: a browser plays it by itself.")
    height: int | None
    expires_at: int | None


@router.get("/streams/{youtube_id}", summary="Where a video plays from directly, without YouTube's player: 404 when "
            "YouTube has no such file, 429 when it is left alone", response_model=Stream,
            responses={404: {"model": schemas.Problem}, 429: {"model": schemas.Problem}})
async def stream(youtube_id: str, request: Request,
                 fresh: bool = Query(False, description="A new address: the last one didn't play.")):
    if not _YOUTUBE_ID.fullmatch(youtube_id):
        raise Problem(404, "No such video.")
    try:
        found = await _while_wanted(request, _stream(youtube_id, fresh))
    except Busy as busy:
        raise Problem(429, f"YouTube is left alone for {max(1, busy.seconds // 60)} min.") from None
    except LookupError as error:
        raise Problem(404, "YouTube didn't give this video.") from error
    if found is None:
        return Response(status_code=499)
    return found


async def _hd(request: Request, asked):
    """What hd.py answers, its refusals worded; None when the page has left."""
    try:
        return await _while_wanted(request, asked)
    except Busy as busy:
        raise Problem(429, f"YouTube is left alone for {max(1, busy.seconds // 60)} min.") from None
    except LookupError as error:
        raise Problem(404, "YouTube didn't give this video in HD.") from error


_HLS = {200: {"content": {"application/vnd.apple.mpegurl": {}}, "description": "An HLS playlist"},
        404: {"model": schemas.Problem}, 429: {"model": schemas.Problem}}


def _playlist(text: str | None) -> Response:
    # Its addresses are ours, and don't change: only what is behind them does.
    return (Response(status_code=499) if text is None else
            Response(text, media_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "private, max-age=600"}))


@router.get("/streams/{youtube_id}/hd.m3u8", summary="The video at every quality up to 1080p, through clipseerr (HLS)",
            response_class=Response, responses=_HLS)
async def hd_master(youtube_id: str, request: Request):
    if not _YOUTUBE_ID.fullmatch(youtube_id):
        raise Problem(404, "No such video.")
    return _playlist(await _hd(request, hd.master(youtube_id)))


@router.get("/streams/{youtube_id}/{track}.m3u8", summary="One quality of it, or its sound (HLS)",
            response_class=Response, responses=_HLS)
async def hd_playlist(youtube_id: str, track: str, request: Request):
    if not _YOUTUBE_ID.fullmatch(youtube_id):
        raise Problem(404, "No such video.")
    return _playlist(await _hd(request, hd.playlist(youtube_id, track)))


@router.get("/streams/{youtube_id}/{track}.mp4", summary="The bytes of one of its files, as YouTube has them (Range)",
            response_class=StreamingResponse, responses={404: {"model": schemas.Problem}, 416: {"model": schemas.Problem}})
async def hd_file(youtube_id: str, track: str, request: Request):
    if not _YOUTUBE_ID.fullmatch(youtube_id):
        raise Problem(404, "No such video.")
    asked = request.headers.get("range")
    wanted = re.fullmatch(r"bytes=(\d{1,12})-(\d{0,12})", asked or "bytes=0-")
    if not wanted or (wanted[2] and int(wanted[2]) < int(wanted[1])):
        raise Problem(416, "Not a range of this file.")
    start = int(wanted[1])
    found = await _hd(request, hd.read(youtube_id, track, start, int(wanted[2]) if wanted[2] else None))
    if found is None:
        return Response(status_code=499)
    last, size, pieces = found
    headers = {"Accept-Ranges": "bytes", "Content-Length": str(last - start + 1),
               # Already as small as it gets: not to be compressed on its way.
               "Content-Encoding": "identity", "Cache-Control": "private, max-age=3600"}
    if asked:
        headers["Content-Range"] = f"bytes {start}-{last}/{size}"
    return StreamingResponse(pieces, status_code=206 if asked else 200, media_type="video/mp4", headers=headers)


async def _stream(youtube_id: str, fresh: bool) -> dict:
    found = await reader.single(youtube_id, fresh)
    if not found:
        raise Problem(404, "YouTube has no direct file of this video.")
    return found


@router.get("/files/{token}", summary="Download a file of a library, by the url /videos/{id}/files gave",
            responses={404: {"model": schemas.Problem}, 200: {"content": {"application/octet-stream": {}}}})
async def library_file(token: str):
    file = library.by_token(token)
    if not file:
        raise Problem(404, "The library doesn't hold that file (any more).")
    try:
        chunks, size = await library.open(file)
    except OSError as exc:
        raise Problem(404, str(exc)) from exc
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(file.name)}"}
    if size:
        headers["Content-Length"] = str(size)
    return StreamingResponse(chunks, media_type="application/octet-stream", headers=headers)


@router.get("/videos/{video_id}/credits", summary="Who made the song: performed, written, produced by…",
            response_model=Credits, responses=_404)
async def credits(video_id: str, fresh: bool = Query(False, description="Ask again now, not the kept answer.")):
    return await catalog.credits(video_id, fresh)


@router.get("/videos/{video_id}/lyrics", summary="The song's words: timed lines (stanzarr, else LRCLIB, else YouTube Music) "
            "or plain text", response_model=Lyrics, responses=_404)
async def lyrics(video_id: str, fresh: bool = Query(False, description="Ask the sources again now, not the kept answer.")):
    return await catalog.lyrics(video_id, fresh)


def _file_name(detail: VideoDetail, ext: str) -> str:
    name = f"{detail.artist} - {detail.title}"
    name = "".join(c for c in name if c not in '\\/:*?"<>|').strip() or "lyrics"
    return f"{name}.{ext}"


def _lrc(seconds: float) -> str:
    return f"{int(seconds // 60):02d}:{seconds % 60:05.2f}"


@router.get("/videos/{video_id}/lyrics.{fmt}", summary="The lyrics as a file: .lrc (timed) or .txt",
            response_class=Response, responses={200: {"content": {"text/plain": {}}}, **_404})
async def lyrics_file(video_id: str, fmt: Literal["lrc", "txt"]):
    found, detail = await catalog.lyrics(video_id), await catalog.video(video_id)
    if fmt == "lrc":
        if not found.synced:
            raise Problem(404, "There are no timed lyrics for this song.")
        head = f"[ar:{detail.artist}]\n[ti:{detail.title}]\n" + (f"[al:{detail.audio.album}]\n" if detail.audio and
                                                                   detail.audio.album else "")
        body = head + "\n".join(f"[{_lrc(line.start)}]{line.text}" for line in found.synced) + "\n"
    else:
        if not found.plain:
            raise Problem(404, "There are no lyrics for this song.")
        body = found.plain + "\n"
    name = _file_name(detail, fmt)
    return Response(body, media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@router.get("/videos/{video_id}/requests", summary="The newest request of each kind for one video",
            response_model=schemas.VideoRequests)
def video_requests(video_id: str):
    found = {"audio": None, "video": None}
    for request in requests.for_videos([video_id]):
        if found[request["kind"]] is None:
            found[request["kind"]] = request
    return found
