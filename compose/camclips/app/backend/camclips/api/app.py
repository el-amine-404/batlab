"""camclips' web server: the API (/api/v1), its reference (/docs) and the
page (everything else). LAN-only behind Caddy; everyone who uses it is
signed in (api/auth.py). Errors answer {"detail": "<sentence>"}."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from batlab_common.web import BodyLimit, api_not_found, set_threads
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import load
from ..dvr import DvrError
from ..jobs import Refused
from ..services import Services, build
from .auth import RequestLog, gate, principal
from .routes import NotFound, public, router
from .share import shared

log = logging.getLogger("camclips")

DESCRIPTION = """\
The home cameras, now and as far back as the DVR's disk goes.

Watch (`POST /api/v1/play`), in HLS, as small as asked. Every second recorded
also has a photo (`GET /api/v1/cameras/{id}/parts?date=2026-12-18`).

Save a stretch as a video: ask for it (`POST /api/v1/jobs {"camera": "rooftop",
"parts": [{"start": "2026-12-18T14:30:00", "end": "2026-12-18T14:32:00"}],
"quality": "hd"}`), follow it (`GET /api/v1/jobs/{id}`), then fetch it
(`GET /api/v1/clips/{clip_id}/video?download=1`). Nothing in the file says where
it comes from, unless asked (`"named": true`).

Times are Morocco's wall clock, without an offset. Errors answer
`{"detail": "<sentence>"}`.
"""

TAGS = [
    {"name": "Videos", "description": "The cameras, what was recorded, and the videos made from it."},
    {"name": "Watching", "description": "The cameras now, the recordings from any moment, and a photo of every second."},
    {"name": "System", "description": "Health."},
    {"name": "Account", "description": "Signing in, and one's own account."},
    {"name": "People and keys", "description": "Who may use camclips: the admins'."},
]

PAGE_POLICY = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' "
               "'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
               "form-action 'self'; object-src 'none'")


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


def _file_in(folder: Path, rel: str) -> Path | None:
    folder = folder.resolve()
    candidate = (folder / rel.strip("/")).resolve()
    return candidate if folder in candidate.parents and candidate.is_file() else None


def _explain(errors: list) -> str:
    first = errors[0] if errors else {}
    where = ".".join(str(p) for p in first.get("loc", ())[1:]) or "the request"
    return f"{where}: {first.get('msg', 'not valid')}."


def create_app(services: Services) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        set_threads("camclips")
        await services.start()
        yield
        await services.stop()

    app = FastAPI(title="camclips", version=__version__, description=DESCRIPTION, docs_url="/docs", redoc_url=None,
                  openapi_url="/api/v1/openapi.json", openapi_tags=TAGS, lifespan=lifespan)
    app.state.services = services
    gate.install(app, services.accounts)
    app.add_middleware(BodyLimit)
    app.add_middleware(RequestLog, name="camclips")

    api = APIRouter(prefix="/api/v1")
    api.include_router(public)
    api.include_router(gate.public)
    api.include_router(router, dependencies=[Depends(principal)])
    api.include_router(gate.router, dependencies=[Depends(principal)])
    app.include_router(api)
    # Without an account: the link's code is the key.
    app.include_router(shared)

    @app.exception_handler(NotFound)
    async def not_found(_request: Request, exc: NotFound):
        return _error(404, str(exc))

    @app.exception_handler(Refused)
    async def refused(_request: Request, exc: Refused):
        return _error(422, str(exc))

    @app.exception_handler(DvrError)
    async def dvr_error(_request: Request, exc: DvrError):
        return _error(exc.status, services.dvr.scrub(str(exc)))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, exc: RequestValidationError):
        return _error(422, _explain(exc.errors()))

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        reference = request.scope.get("state", {}).get("request_id", "?")
        log.error("unhandled error in %s %s [%s]", request.method, request.url.path, reference, exc_info=exc)
        return _error(500, f"Something went wrong on the server (reference {reference}: camclips' log says what).")

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/assets/") and response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        else:
            response.headers.setdefault("Cache-Control", "no-cache")
        if path != "/docs":
            response.headers["Content-Security-Policy"] = PAGE_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    static = services.config.static_dir

    @app.get("/api", include_in_schema=False)
    def api_home():
        return RedirectResponse("/docs")

    api_not_found(app, docs="/docs")

    if (static / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

    @app.get("/{rest:path}", include_in_schema=False)
    def page(rest: str):
        found = _file_in(static, rest) if rest else None
        if found and found.name != "index.html":
            return FileResponse(found)
        index = static / "index.html"
        if not index.is_file():
            return _error(503, "The page isn't built.")
        return FileResponse(index, media_type="text/html")

    return app


def create_default() -> FastAPI:
    return create_app(build(load()))
