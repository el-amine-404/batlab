"""The API (/api/v1). Times are the home's wall clock without an offset
("2026-12-18T14:30:00"), as the page shows them and the files are named."""

import asyncio
import shutil
from collections import OrderedDict
from datetime import date, datetime, timezone
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import __version__
from ..dvr import DvrError
from ..jobs import LAG, STEPS, Job, Refused
from ..keeper import utc_text
from ..media import MediaError, frame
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


class Span(BaseModel):
    start: int = Field(description="Seconds from the day's midnight.")
    end: int


class Day(BaseModel):
    camera: str
    date: str
    length: int = Field(description="Seconds in the day (23 or 25 h on a change of offset).")
    spans: list[Span] = Field(description="What was recorded, oldest first.")


class JobIn(BaseModel):
    camera: str = Field(max_length=40)
    start: str = Field(max_length=25, description="2026-12-18T14:30:00")
    end: str = Field(max_length=25)


class JobOut(BaseModel):
    id: str
    camera: str
    start: str
    end: str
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
    return {"id": job.id, "camera": job.camera.id, "start": ctx.clock.wall(job.start), "end": ctx.clock.wall(job.end),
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
            "created_by": clip.created_by}


# Past frames: a few hundred kB each, asked again as the person moves back and forth.
_frames: OrderedDict[tuple[str, str], bytes] = OrderedDict()
_frame_gate = asyncio.Semaphore(2)


# ---- routes -------------------------------------------------------------------------------------

@public.get("/health", summary="Whether camclips is up")
def health() -> dict:
    return {"status": "ok", "version": __version__}


@router.get("/overview", tags=["Videos"], summary="The cameras, what the DVR holds, and the limits",
            response_model=Overview)
async def overview(ctx: Ctx, _who: Maker):
    now = datetime.now(timezone.utc)
    cameras, problem = [], None
    for camera in ctx.config.cameras:
        earliest = None
        if problem is None:
            try:
                found = await ctx.dvr.earliest(camera.track)
                earliest = ctx.clock.wall(found) if found else None
            except DvrError as exc:
                problem = str(exc)
        cameras.append({"id": camera.id, "name": camera.name, "earliest": earliest})
    keeper = ctx.keeper
    home = keeper.home_offset(now)
    clock = keeper.dvr_offset or ctx.offsets.current()
    return {
        "version": __version__, "now": ctx.clock.wall(now), "today": ctx.clock.today().isoformat(),
        "zone": ctx.config.zone, "newest": ctx.clock.wall(now - LAG), "max_minutes": ctx.config.max_minutes,
        "keep_days": ctx.config.keep_days, "encoder": ctx.jobs.encoder.label if ctx.jobs.encoder else None,
        "cameras": cameras,
        "dvr": {"ok": problem is None, "problem": problem or None,
                "clock": utc_text(clock) if clock is not None else None, "home": utc_text(home),
                "in_step": (clock == home) if clock is not None else None, "syncing": keeper.enabled},
        "disk_free": shutil.disk_usage(ctx.config.state_dir).free, "clips_used": ctx.clips.used(),
        "clips_max": ctx.config.clips_bytes,
    }


@router.get("/cameras/{camera_id}/live.jpg", tags=["Videos"], summary="What the camera sees now",
            response_class=Response)
async def live(camera_id: str, ctx: Ctx, _who: Maker):
    camera = _camera(ctx, camera_id)
    picture = await ctx.dvr.snapshot(camera.channel)
    return Response(picture, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/cameras/{camera_id}/frame.jpg", tags=["Videos"], summary="The picture at a past moment",
            response_class=Response)
async def past_frame(camera_id: str, ctx: Ctx, _who: Maker, at: Annotated[str, Query(max_length=25)]):
    camera = _camera(ctx, camera_id)
    moment = _wall(ctx, at, "picture's")
    if moment > datetime.now(timezone.utc) - LAG:
        raise Refused("That time hasn't been recorded yet.")
    key = (camera.id, ctx.clock.wall(moment))
    picture = _frames.get(key)
    if picture is None:
        async with _frame_gate:
            wall = await ctx.dvr.wall_of(camera.track, moment)
            try:
                picture = await frame(ctx.dvr.rtsp(camera.track, wall))
            except MediaError as exc:
                raise DvrError("The DVR has no picture at that moment (nothing recorded then?).") from exc
        _frames[key] = picture
        while len(_frames) > 80:
            _frames.popitem(last=False)
    return Response(picture, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/cameras/{camera_id}/day", tags=["Videos"], summary="What was recorded on a day", response_model=Day)
async def day(camera_id: str, ctx: Ctx, _who: Maker, date_: Annotated[str, Query(alias="date", max_length=10)]):
    camera = _camera(ctx, camera_id)
    try:
        wanted = date.fromisoformat(date_)
    except ValueError as exc:
        raise Refused(f"{date_!r} isn't a date (YYYY-MM-DD).") from exc
    start, end = ctx.clock.day_bounds(wanted)
    now = datetime.now(timezone.utc)
    spans: list[list[int]] = []
    if start < now:
        for block in await ctx.dvr.search(camera.track, start, min(end, now)):
            first = max(0, int((block.start - start).total_seconds()))
            last = min(int((end - start).total_seconds()), int((block.end - start).total_seconds()))
            if last <= first:
                continue
            if spans and first - spans[-1][1] <= 3:
                spans[-1][1] = max(spans[-1][1], last)
            else:
                spans.append([first, last])
    return {"camera": camera.id, "date": wanted.isoformat(), "length": int((end - start).total_seconds()),
            "spans": [{"start": a, "end": b} for a, b in spans]}


@router.post("/jobs", tags=["Videos"], status_code=202, summary="Make a video", response_model=JobOut)
async def make(body: JobIn, ctx: Ctx, who: Maker):
    camera = _camera(ctx, body.camera)
    job = await ctx.jobs.ask(camera, _wall(ctx, body.start, "start"), _wall(ctx, body.end, "end"), who.name)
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


@router.get("/clips/{clip_id}/video", tags=["Videos"], summary="The video: plays, or downloads with ?download=1",
            response_class=FileResponse)
def video(clip_id: str, ctx: Ctx, _who: Maker, download: bool = False):
    clip = _clip(ctx, clip_id)
    # Both spellings of the name: filename* for the browsers, the plain one
    # for download managers that read only it (the name is ASCII).
    kind = "attachment" if download else "inline"
    disposition = f'{kind}; filename="{clip.file_name}"; filename*=utf-8\'\'{quote(clip.file_name)}'
    return FileResponse(ctx.clips.video(clip.id), media_type="video/mp4",
                        headers={"Cache-Control": "private, max-age=3600", "Content-Disposition": disposition})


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

