"""The API (/api/v1). Times are the home's wall clock without an offset
("2026-12-18T14:30:00"), as the page shows them and the files are named."""

import asyncio
import shutil
import time
from collections import OrderedDict
from datetime import date, datetime, timezone
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from .. import __version__
from ..dvr import DvrError
from ..jobs import LAG, STEPS, Job, Refused
from ..keeper import utc_text
from ..media import WIDTHS, MediaError, frame, with_exif
from ..pictures import merge, within
from ..services import Services
from .auth import Who, need


class NotFound(Exception):
    pass


def services(request: Request) -> Services:
    return request.app.state.services


Ctx = Annotated[Services, Depends(services)]
Maker = Annotated[Who, need("clips")]

public = APIRouter(tags=["System"])
router = APIRouter()


# ---- schemas ----------------------------------------------------------------------------------

class CameraOut(BaseModel):
    id: str
    name: str
    earliest: str | None = Field(description="The oldest moment the DVR holds; null when it didn't say.")


class DvrState(BaseModel):
    ok: bool
    problem: str | None
    clock: str | None = Field(description="The DVR's offset, as UTC+1.")
    home: str = Field(description="Morocco's offset now.")
    in_step: bool | None = Field(description="Whether the DVR's clock is on Morocco's.")
    syncing: bool = Field(description="Whether camclips sets the DVR's clock (CAMCLIPS_SYNC_DVR_CLOCK).")
    off: list[tuple[int, int | None, int]] = Field(description="When the time printed on the pictures wasn't "
                                                   "Morocco's: from, to (null: still), seconds ahead.")


class Overview(BaseModel):
    version: str
    now: str
    today: str
    zone: str
    newest: str = Field(description="The newest moment a video may reach (the DVR writes a little late).")
    max_minutes: int
    keep_days: int
    encoder: str | None
    cameras: list[CameraOut]
    dvr: DvrState
    disk_free: int
    clips_used: int
    clips_max: int


class DayOut(BaseModel):
    date: str
    recorded: int = Field(description="Seconds of it the DVR has.")
    ready: int = Field(description="Seconds of it whose photos are made.")


class CameraTimeline(BaseModel):
    id: str
    first: int | None = Field(description="The oldest second the DVR has.")
    recorded: list[tuple[int, int]] = Field(description="What was recorded: [from, to), oldest first.")
    ready: list[tuple[int, int]] = Field(description="What of it has its photos: [from, to).")
    days: list[DayOut]


class Preparing(BaseModel):
    camera: str | None = Field(description="Whose photos are being made.")
    since: str | None = Field(description="From when they are.")
    waiting: Literal["watching", "hot", "done"] | None = Field(description="Why none are being made.")


class Timeline(BaseModel):
    cameras: list[CameraTimeline]
    preparing: Preparing


class PartOut(BaseModel):
    name: str
    start: int
    length: int = Field(description="Photos in it, one a second.")


VIEWER = r"^[A-Za-z0-9-]{8,64}$"


class PlayIn(BaseModel):
    viewer: str = Field(pattern=VIEWER, description="The page's own id: one playback each.")
    camera: str = Field(max_length=40)
    at: str | None = Field(None, max_length=25, description="2026-12-18T14:30:00; without it, live.")
    quality: Literal["sd", "hd", "full"] = "sd"


class PlayOut(BaseModel):
    id: str
    url: str
    start: str
    until: str | None = Field(description="Where it ends: a gap in the recording, the newest moment, or an hour on. "
                                          "Null: live.")


class Stretch(BaseModel):
    start: str = Field(max_length=25, description="2026-12-18T14:30:00")
    end: str = Field(max_length=25)


class JobIn(BaseModel):
    camera: str = Field(max_length=40)
    parts: list[Stretch] = Field(min_length=1, max_length=50, description="One after another in the same video.")
    quality: Literal["original", "full", "hd", "sd"] = Field(
        "original", description="original: the DVR's own H.265, not converted, starting up to a second early; "
                                "the others: H.264 at the camera's size, 1920 or 640 wide.")
    named: bool = Field(False, description="The file says when and which camera, in its name and inside.")


class JobOut(BaseModel):
    id: str
    camera: str
    camera_name: str
    start: str
    end: str
    length: float
    quality: str
    for_watching: str | None = Field(description="The video this makes a copy of, for browsers without H.265.")
    state: Literal["queued", "running", "done", "failed", "cancelled"]
    step: str
    steps: list[str]
    progress: float | None
    detail: str
    error: str | None
    clip_id: str | None
    ahead: int = Field(description="Videos before this one.")
    bytes_done: int
    bytes_total: int
    created_at: float
    finished_at: float | None


class LinkOut(BaseModel):
    path: str = Field(description="Its page, without an account: /s/<code>.")


class ModelIn(BaseModel):
    model: str = Field(max_length=60, description="What is written on the camera. Empty: forget it.")


class ClipOut(BaseModel):
    id: str
    camera: str
    camera_name: str
    file_name: str
    start: str
    end: str
    duration: float
    size: int
    width: int
    height: int
    skipped: float
    created_at: float
    expires_at: float
    created_by: str | None
    quality: str
    codec: str = Field(description="h264, or hevc (H.265), which not every browser plays.")
    downloads: int
    shared: bool
    watchable: bool = Field(description="Whether there is an H.264 to watch: its own, or a converted copy.")


# ---- helpers ------------------------------------------------------------------------------------

def _camera(ctx: Services, camera_id: str):
    camera = ctx.camera(camera_id)
    if not camera:
        raise NotFound(f"There is no camera {camera_id!r}.")
    return camera


def _wall(ctx: Services, text: str, what: str) -> datetime:
    try:
        return ctx.clock.parse_wall(text)
    except ValueError as exc:
        raise Refused(f"The {what} time isn't a time: {text!r}.") from exc


def _job_out(ctx: Services, job: Job) -> dict:
    return {"id": job.id, "camera": job.camera.id, "camera_name": job.camera.name, "length": job.length,
            "quality": job.quality, "for_watching": job.convert.id if job.convert else None, "start": ctx.clock.wall(job.start), "end": ctx.clock.wall(job.end),
            "state": job.state, "step": job.step, "steps": list(STEPS[1:]), "progress": job.progress,
            "detail": job.detail, "error": job.error, "clip_id": job.clip_id, "ahead": ctx.jobs.position(job),
            "bytes_done": job.bytes_done, "bytes_total": job.bytes_total, "created_at": job.created_at,
            "finished_at": job.finished_at}


def _clip_out(ctx: Services, clip) -> dict:
    camera = ctx.camera(clip.camera)
    start = datetime.fromtimestamp(clip.start_at, timezone.utc)
    end = datetime.fromtimestamp(clip.end_at, timezone.utc)
    return {"id": clip.id, "camera": clip.camera, "camera_name": camera.name if camera else clip.camera,
            "file_name": clip.file_name, "start": ctx.clock.wall(start), "end": ctx.clock.wall(end),
            "duration": clip.duration, "size": clip.size, "width": clip.width, "height": clip.height,
            "skipped": clip.skipped, "created_at": clip.created_at, "expires_at": ctx.clips.expires_at(clip),
            "created_by": clip.created_by, "quality": clip.quality, "codec": clip.codec, "downloads": clip.downloads,
            "shared": clip.share is not None, "watchable": clip.codec == "h264" or clip.watch_size > 0}


# Past frames: about 60 kB each, asked again as the person moves back and forth.
_frames: OrderedDict[tuple[str, str, str], bytes] = OrderedDict()
_frame_gate = asyncio.Semaphore(2)


# ---- routes -------------------------------------------------------------------------------------

@public.head("/health", include_in_schema=False)  # Homepage asks this way.
@public.get("/health", summary="Whether camclips is up")
def health() -> dict:
    return {"status": "ok", "version": __version__}


@router.get("/overview", tags=["Videos"], summary="The cameras, what the DVR holds, and the limits",
            response_model=Overview)
async def overview(ctx: Ctx, _who: Maker):
    now = datetime.now(timezone.utc)
    cameras, problem = [], None
    oldest = now.timestamp() - 120 * 86400  # more than the DVR holds, for when it doesn't say
    for camera in ctx.config.cameras:
        earliest = None
        if problem is None:
            try:
                found = await ctx.dvr.earliest(camera.track)
                earliest = ctx.clock.wall(found) if found else None
                oldest = min(oldest, found.timestamp()) if found else oldest
            except DvrError as exc:
                problem = str(exc)
        cameras.append({"id": camera.id, "name": camera.name, "earliest": earliest})
    keeper = ctx.keeper
    home = keeper.home_offset(now)
    clock = keeper.dvr_offset or ctx.offsets.current()
    # The page counts from this: read last, for the DVR may have taken seconds to answer.
    now = datetime.now(timezone.utc)
    return {
        "version": __version__, "now": ctx.clock.wall(now), "today": ctx.clock.today().isoformat(),
        "zone": ctx.config.zone, "newest": ctx.clock.wall(now - LAG), "max_minutes": ctx.config.max_minutes,
        "keep_days": ctx.config.keep_days, "encoder": ctx.jobs.encoder.label if ctx.jobs.encoder else None,
        "cameras": cameras,
        "dvr": {"ok": problem is None, "problem": problem or None,
                "clock": utc_text(clock) if clock is not None else None, "home": utc_text(home),
                "in_step": (clock == home) if clock is not None else None, "syncing": keeper.enabled,
                "off": [(ctx.clock.wall_seconds(a), None if b is None else ctx.clock.wall_seconds(b), int(by.total_seconds()))
                        for a, b, by in ctx.offsets.ahead(ctx.clock.zone, oldest, now.timestamp())]},
        "disk_free": shutil.disk_usage(ctx.config.state_dir).free, "clips_used": ctx.clips.used(),
        "clips_max": ctx.config.clips_bytes,
    }


async def _frame(ctx: Services, camera, moment: datetime, quality: str) -> bytes:
    """The DVR's own picture of a moment: quality small (the page's), or one to save."""
    if moment > datetime.now(timezone.utc) - LAG:
        raise Refused("That time hasn't been recorded yet.")
    key = (camera.id, ctx.clock.wall(moment), quality)
    picture = _frames.get(key)
    if picture is None:
        ctx.pictures.asked = time.monotonic()
        async with _frame_gate:
            wall = await ctx.archive.wall_of(camera, moment)
            if wall is None:
                raise NotFound("Nothing was recorded then (the camera or the DVR was off).")
            for tries in range(3):
                try:
                    picture = await frame(ctx.dvr.rtsp(camera.track, wall),
                                          640 if quality == "small" else WIDTHS.get(quality), png=quality == "png")
                    break
                except MediaError as exc:
                    if tries == 2 or not ctx.dvr.crowded(str(exc)):
                        raise DvrError("The DVR didn't send the picture of that moment. Try again.") from exc
                    await asyncio.sleep(1)
        if quality == "small":  # the big ones are asked for once
            _frames[key] = picture
            while len(_frames) > 80:
                _frames.popitem(last=False)
    return picture


@router.get("/cameras/{camera_id}/frame.jpg", tags=["Watching"], summary="The picture at a past moment, from the DVR",
            response_class=Response)
async def past_frame(camera_id: str, ctx: Ctx, _who: Maker, at: Annotated[str, Query(max_length=25)]):
    """640x360. For a moment whose photos aren't made yet; about two seconds."""
    moment = _wall(ctx, at, "picture's")
    ctx.pictures.wanted = moment.astimezone(ctx.clock.zone).date()
    return Response(await _frame(ctx, _camera(ctx, camera_id), moment, "small"), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=86400"})


@router.get("/cameras/{camera_id}/photo", tags=["Videos"], summary="A moment's picture, to save",
            response_class=Response)
async def photo(camera_id: str, ctx: Ctx, _who: Maker, at: Annotated[str, Query(max_length=25)],
                quality: Literal["full", "png", "hd", "sd"] = "full", named: bool = False):
    """From the DVR's recording: the camera's own size as JPEG (full) or PNG, 1920 (hd) or 640 wide (sd).
    named: the file says when and which camera, in its name and inside."""
    camera, moment = _camera(ctx, camera_id), _wall(ctx, at, "picture's")
    picture = await _frame(ctx, camera, moment, quality)
    kind = "png" if quality == "png" else "jpg"
    name = f"photo.{kind}"
    if named:
        picture = with_exif(picture, moment.astimezone(ctx.clock.zone), camera.name, ctx.clock.said(moment, ctx.offsets))
        name = f"{camera.id}-{ctx.clock.file_stamp(moment)}.{kind}"
    return Response(picture, media_type="image/png" if kind == "png" else "image/jpeg",
                    headers={"Cache-Control": "private, max-age=3600",
                             "Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/timeline", tags=["Watching"], summary="What the DVR has, and which photos are ready",
            response_model=Timeline)
async def timeline(ctx: Ctx, _who: Maker):
    """Times are seconds of the home's wall clock counted as if it were UTC."""
    wall = ctx.clock.wall_seconds
    cameras = []
    for camera in ctx.config.cameras:
        blocks = await ctx.archive.blocks(camera)
        recorded = merge([(wall(b.start.timestamp()), wall(b.end.timestamp())) for b in blocks])
        ready = merge([(wall(a), wall(b)) for a, b in ctx.pictures.store.spans(camera.id)])
        days = []
        for number in range(recorded[0][0] // 86400, (recorded[-1][1] - 1) // 86400 + 1) if recorded else ():
            first, last = number * 86400, (number + 1) * 86400
            held = within(recorded, first, last)
            days.append({"date": date.fromordinal(date(1970, 1, 1).toordinal() + number).isoformat(),
                         "recorded": held, "ready": min(held, within(ready, first, last))})
        cameras.append({"id": camera.id, "first": recorded[0][0] if recorded else None, "recorded": recorded,
                        "ready": ready, "days": days})
    making = ctx.pictures.making
    return {"cameras": cameras,
            "preparing": {"camera": making[0] if making else None,
                          "since": ctx.clock.wall(making[1]) if making else None,
                          "waiting": ctx.pictures.waiting}}


@router.get("/cameras/{camera_id}/parts", tags=["Watching"], summary="A day's photos, in parts of ten minutes",
            response_model=list[PartOut])
def parts(camera_id: str, ctx: Ctx, _who: Maker, date_: Annotated[str, Query(alias="date", max_length=10)],
          open: Annotated[bool, Query(description="Somebody is looking at this day: its photos are made first.")]
          = False):
    """Photo n of a part shows the second start + n and is at (n + 0.5) / 8 s of its video
    (`/cameras/{id}/parts/{name}.mp4`). Times as in `/timeline`."""
    camera = _camera(ctx, camera_id)
    try:
        wanted = date.fromisoformat(date_)
    except ValueError as exc:
        raise Refused(f"{date_!r} isn't a date (YYYY-MM-DD).") from exc
    if open:
        ctx.pictures.wanted = wanted
    start, end = ctx.clock.day_bounds(wanted)
    return [{"name": p.name, "start": ctx.clock.wall_seconds(p.start), "length": p.length}
            for p in ctx.pictures.store.between(camera.id, int(start.timestamp()), int(end.timestamp()))]


@router.get("/cameras/{camera_id}/parts/{name}.{kind}", tags=["Watching"],
            summary="A part's photos (mp4), or ten small ones of it, a minute apart (jpg)", response_class=FileResponse)
def part_file(camera_id: str, name: str, kind: Literal["mp4", "jpg"], ctx: Ctx, _who: Maker):
    camera = _camera(ctx, camera_id)
    found = ctx.pictures.store.find(camera.id, name)
    path = ctx.pictures.store.path(camera.id, found, f".{kind}") if found else None
    if path is None or not path.is_file():
        raise NotFound("Those photos are gone (replaced by better ones, or older than what the DVR keeps).")
    # A name never holds other photos later.
    return FileResponse(path, media_type="video/mp4" if kind == "mp4" else "image/jpeg",
                        headers={"Cache-Control": "private, max-age=2592000, immutable"})


@router.get("/device", tags=["Videos"], summary="The DVR and the cameras, as the DVR tells them")
async def device(ctx: Ctx, _who: Maker) -> dict:
    models = {r["id"]: r["model"] for r in ctx.db.all("SELECT id, model FROM cameras")}
    about = await ctx.dvr.about()
    return {**about, "cameras": {name: {**c, "model": models.get(name, "")} for name, c in about["cameras"].items()},
            "photos_bytes": await asyncio.to_thread(ctx.pictures.store.used)}


@router.put("/cameras/{camera_id}/model", tags=["Videos"], status_code=204, summary="Write down a camera's model")
def set_model(camera_id: str, body: ModelIn, ctx: Ctx, _who: Maker):
    camera = _camera(ctx, camera_id)
    ctx.db.run("INSERT OR REPLACE INTO cameras (id, model) VALUES (?, ?)", (camera.id, body.model.strip()))
    return Response(status_code=204)


@router.post("/play", tags=["Watching"], summary="Play a camera, now or from a past moment", response_model=PlayOut)
async def play(body: PlayIn, ctx: Ctx, _who: Maker):
    """Answers once the first pictures are there (about four seconds). `url`
    is an HLS playlist whose dates are the home's wall clock (the Z is not
    UTC's). Asking again with the same `viewer` replaces what it played."""
    camera = _camera(ctx, body.camera)
    moment = _wall(ctx, body.at, "playing") if body.at else None
    session = await ctx.player.play(body.viewer, camera, moment, body.quality)
    return {"id": session.id, "url": f"/api/v1/play/{session.id}/index.m3u8",
            "start": ctx.clock.wall(session.start), "until": ctx.clock.wall(session.until) if session.until else None}


@router.get("/cameras/{camera_id}/live.mp4", tags=["Watching"], summary="The camera now", response_class=StreamingResponse)
async def live(camera_id: str, ctx: Ctx, _who: Maker, viewer: Annotated[str, Query(pattern=VIEWER)],
               quality: Literal["sd", "hd", "full"] = "sd"):
    """One MP4 that goes on until the reader leaves, each picture as it comes. Asking again with the same
    `viewer` ends the one before."""
    pictures = await ctx.player.live(viewer, _camera(ctx, camera_id), quality)
    return StreamingResponse(pictures, media_type="video/mp4", headers={"Cache-Control": "no-store"})


@router.delete("/play/{viewer}", tags=["Watching"], status_code=204, summary="Stop playing")
async def leave(viewer: str, ctx: Ctx, _who: Maker):
    await ctx.player.leave(viewer)
    return Response(status_code=204)


@router.get("/play/{session_id}/index.m3u8", tags=["Watching"], summary="The playlist", response_class=Response)
async def playlist(session_id: str, ctx: Ctx, _who: Maker):
    text = ctx.player.playlist(session_id)
    if text is None:
        raise NotFound("That playback has ended.")
    return Response(text, media_type="application/vnd.apple.mpegurl")


@router.get("/play/{session_id}/{name}", tags=["Watching"], summary="A piece of it", response_class=FileResponse)
async def piece(session_id: str, name: str, ctx: Ctx, _who: Maker):
    path = ctx.player.segment(session_id, name)
    if path is None:
        raise NotFound("That piece is gone.")
    return FileResponse(path, media_type="video/mp4")


@router.post("/jobs", tags=["Videos"], status_code=202, summary="Make a video", response_model=JobOut)
async def make(body: JobIn, ctx: Ctx, who: Maker):
    camera = _camera(ctx, body.camera)
    stretches = [(_wall(ctx, p.start, "start"), _wall(ctx, p.end, "end")) for p in body.parts]
    job = await ctx.jobs.ask(camera, stretches, body.quality, body.named, who.name)
    return _job_out(ctx, job)


@router.get("/jobs", tags=["Videos"], summary="The videos being made, and the last ones",
            response_model=list[JobOut])
def jobs(ctx: Ctx, _who: Maker):
    return [_job_out(ctx, j) for j in sorted(ctx.jobs.jobs.values(), key=lambda j: j.created_at, reverse=True)]


@router.get("/jobs/{job_id}", tags=["Videos"], summary="How a video is going", response_model=JobOut)
def job(job_id: str, ctx: Ctx, _who: Maker):
    found = ctx.jobs.jobs.get(job_id)
    if not found:
        raise NotFound("That video isn't being made (the server may have restarted).")
    return _job_out(ctx, found)


@router.delete("/jobs/{job_id}", tags=["Videos"], summary="Stop making a video", response_model=JobOut)
def cancel(job_id: str, ctx: Ctx, _who: Maker):
    found = ctx.jobs.cancel(job_id)
    if not found:
        raise NotFound("That video isn't being made.")
    return _job_out(ctx, found)


@router.get("/clips", tags=["Videos"], summary="The videos made, newest first", response_model=list[ClipOut])
def clips(ctx: Ctx, _who: Maker):
    return [_clip_out(ctx, c) for c in ctx.clips.all()]


def _clip(ctx: Services, clip_id: str):
    clip = ctx.clips.get(clip_id)
    if not clip or not ctx.clips.video(clip_id).exists():
        raise NotFound("That video is gone (removed, or older than the days videos are kept).")
    return clip


def _send(ctx: Services, request: Request, clip, download: bool, converted: bool = False) -> FileResponse:
    """The video's file. A download from its beginning counts as one."""
    path = ctx.clips.watch(clip.id) if converted and clip.watch_size else ctx.clips.video(clip.id)
    if download and request.headers.get("range", "bytes=0-").startswith("bytes=0-"):
        ctx.clips.downloaded(clip.id)
    # Both spellings of the name: filename* for the browsers, the plain one
    # for download managers that read only it (the name is ASCII).
    kind = "attachment" if download else "inline"
    disposition = f'{kind}; filename="{clip.file_name}"; filename*=utf-8\'\'{quote(clip.file_name)}'
    return FileResponse(path, media_type="video/mp4",
                        headers={"Cache-Control": "private, max-age=3600", "Content-Disposition": disposition})


@router.get("/clips/{clip_id}/video", tags=["Videos"], summary="The video: plays, or downloads with ?download=1",
            response_class=FileResponse)
def video(clip_id: str, request: Request, ctx: Ctx, _who: Maker, download: bool = False, converted: bool = False):
    """converted=1: its H.264 copy, when there is one."""
    return _send(ctx, request, _clip(ctx, clip_id), download, converted)


@router.post("/clips/{clip_id}/watchable", tags=["Videos"], status_code=202, response_model=JobOut,
             summary="Convert an H.265 video for browsers that can't play it")
def watchable(clip_id: str, ctx: Ctx, who: Maker):
    clip = _clip(ctx, clip_id)
    camera = ctx.camera(clip.camera) or ctx.config.cameras[0]
    if clip.codec == "h264" or clip.watch_size:
        raise Refused("Every browser plays this video already.")
    return _job_out(ctx, ctx.jobs.ask_watchable(camera, clip, who.name))


@router.post("/clips/{clip_id}/link", tags=["Videos"], summary="Its share link, made the first time",
             response_model=LinkOut)
def link(clip_id: str, ctx: Ctx, who: Maker):
    """Whoever has it opens the video without an account, until the video goes."""
    clip = _clip(ctx, clip_id)
    code = ctx.clips.make_link(clip.id)
    if clip.codec != "h264" and not clip.watch_size:
        # For whoever opens the link in a browser without H.265.
        ctx.jobs.ask_watchable(ctx.camera(clip.camera) or ctx.config.cameras[0], clip, who.name)
    return {"path": f"/s/{code}"}


@router.delete("/clips/{clip_id}/link", tags=["Videos"], status_code=204, summary="End its share link")
def unlink(clip_id: str, ctx: Ctx, _who: Maker):
    ctx.clips.end_link(_clip(ctx, clip_id).id)
    return Response(status_code=204)


@router.get("/clips/{clip_id}/picture.jpg", tags=["Videos"], summary="Its picture", response_class=FileResponse)
def picture(clip_id: str, ctx: Ctx, _who: Maker):
    clip = _clip(ctx, clip_id)
    path = ctx.clips.picture(clip.id)
    if not path.exists():
        raise NotFound("This video has no picture.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.delete("/clips/{clip_id}", tags=["Videos"], status_code=204, summary="Remove a video")
def remove(clip_id: str, ctx: Ctx, _who: Maker):
    if not ctx.clips.delete(clip_id):
        raise NotFound("That video is gone already.")
    return Response(status_code=204)

