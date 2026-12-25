"""The page of a shared video, /s/<code>: for whoever has the link, without an
account. The code is long and random (clips.py) and ends with the video; a
wrong one says nothing about what exists."""

from datetime import datetime, timezone
from html import escape

from fastapi import APIRouter, Request, Response
from fastapi.responses import FileResponse, HTMLResponse

from .routes import Ctx, _send

shared = APIRouter(include_in_schema=False)

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{title}</title><style>
:root{{color-scheme:dark}}*{{box-sizing:border-box;margin:0}}
body{{background:#121212;color:#f3f2ef;font:16px/1.45 Inter,system-ui,sans-serif;min-height:100dvh;display:grid;
place-items:center;padding:16px}}main{{width:min(100%,1100px)}}
video{{width:100%;max-height:78dvh;background:#000;border-radius:10px;display:block}}
h1{{font-size:18px;margin-top:14px}}p{{color:#a9a7a1;font-size:14px;margin:2px 0 14px}}
a{{display:inline-flex;align-items:center;min-height:44px;padding:0 18px;border-radius:10px;background:#f3f2ef;
color:#161615;font-weight:600;text-decoration:none}}</style></head><body><main>{body}</main></body></html>"""


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(title=escape(title), body=body), status_code=status,
                        headers={"Cache-Control": "no-store"})


def _gone() -> HTMLResponse:
    return _page("Video not found", "<h1>This video is gone</h1><p>It was deleted, or the link is wrong. "
                                    "Ask for a new link.</p>", 404)


def _found(ctx, code: str):
    clip = ctx.clips.shared(code)
    return clip if clip and ctx.clips.video(clip.id).exists() else None


@shared.get("/s/{code}")
def page(code: str, ctx: Ctx):
    clip = _found(ctx, code)
    if not clip:
        return _gone()
    size = f"{clip.size / 1e9:.1f} GB" if clip.size >= 1e9 else f"{max(1, round(clip.size / 1e6))} MB"
    minutes, seconds = divmod(round(clip.duration), 60)
    hours, minutes = divmod(minutes, 60)
    length = f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"
    until = datetime.fromtimestamp(ctx.clips.expires_at(clip), timezone.utc).astimezone(ctx.clock.zone)
    # The browser takes the first it can play: H.265 when it knows it, else the converted copy.
    first = "video/mp4; codecs=hvc1.1.6.L153.B0" if clip.codec == "hevc" else "video/mp4"
    sources = f'<source src="/s/{code}/video" type="{first}">'
    note = ""
    if clip.watch_size:
        sources += f'<source src="/s/{code}/video?converted=1" type="video/mp4">'
    elif clip.codec != "h264":
        note = " If it does not play yet, wait a minute and reload, or download it."
    return _page("Shared video", (
        f'<video controls playsinline preload="metadata" poster="/s/{code}/picture.jpg">{sources}</video>'
        f"<h1>Shared video</h1><p>{length}, {size}. Available until {until.day} {until:%B %Y}.{note}</p>"
        f'<a href="/s/{code}/video?download=1" download>Download</a>'))


@shared.get("/s/{code}/video", response_class=FileResponse)
def video(code: str, request: Request, ctx: Ctx, download: bool = False, converted: bool = False):
    clip = _found(ctx, code)
    return _send(ctx, request, clip, download, converted) if clip else _gone()


@shared.get("/s/{code}/picture.jpg")
def picture(code: str, ctx: Ctx):
    clip = _found(ctx, code)
    path = ctx.clips.picture(clip.id) if clip else None
    return FileResponse(path, media_type="image/jpeg") if path and path.exists() else Response(status_code=404)
