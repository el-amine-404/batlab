"""The dashboard (photos.homelab.lan): the page and its API (/api/v1), on
FastAPI, and the nightly runs in a thread beside it.

Everyone who uses it is known (accounts.py): a person signed in on the page,
or an app with its API key. /api/v1/health is the only open route. The API
only reads the index; face crops read the photo they come from, read-only.
Errors answer {"detail": "<sentence>"}."""

import csv
import io
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from batlab_common.web import BodyLimit, Gate, RequestLog, api_not_found, set_threads
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from . import borders, changes, dashboard, db, dupes, faces, people, runner, thermal, tiles
from .accounts import KEY_DEFAULT, PERMISSIONS, open_accounts

log = logging.getLogger("photoindex")

gate = Gate("photoindex", PERMISSIONS, user_default=[], key_default=KEY_DEFAULT, key_for="Homepage, a script")

# The page loads only its own files; the face crops are its own too.
PAGE_POLICY = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
               "script-src 'self'; worker-src 'self' blob:; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
               "form-action 'self'; object-src 'none'")

FIX_NAMES = {"gps": "photos-without-an-exact-place", "date": "photos-without-a-date"}


def _file_in(folder: Path, rel: str) -> Path | None:
    folder = folder.resolve()
    candidate = (folder / rel.strip("/")).resolve()
    return candidate if folder in candidate.parents and candidate.is_file() else None


def scheduler(settings, stop):
    """A run each night, and at start until the first build is complete (__main__.built)."""
    from .__main__ import loop
    loop(settings, stop)


def create_app(settings, schedule=True) -> FastAPI:
    accounts, accounts_db = open_accounts(settings.accounts)
    outlines = borders.Borders(os.path.join(settings.maps, "borders.sqlite"))
    dashboard.use_borders(outlines)
    cache = dashboard.Cache(settings.database)
    sensor = settings.temperature_file or thermal.find_sensor()
    stop = threading.Event()
    heat = dashboard.Heat(settings.database, sensor)

    @asynccontextmanager
    async def lifespan(_app):
        set_threads("photoindex")
        accounts.announce(log)
        threading.Thread(target=heat.loop, args=(stop,), name="heat", daemon=True).start()
        worker = None
        if schedule:
            worker = threading.Thread(target=scheduler, args=(settings, stop), name="runs", daemon=True)
            worker.start()

            def fresh():
                cache.made = 0.0  # the next page shows the edits

            changes.start(settings, stop, fresh)
            # Names every place once by its commune (about 10 s on lab2), so the first page doesn't wait for it.
            threading.Thread(target=lambda: cache.get().places(), name="names", daemon=True).start()
        yield
        stop.set()
        if worker:
            # A run stops between two files (compose gives 2 minutes).
            await run_in_threadpool(worker.join, 110)
        accounts_db.close()

    app = FastAPI(title="photoindex", docs_url="/docs", redoc_url=None, openapi_url="/api/v1/openapi.json",
                  lifespan=lifespan)
    gate.install(app, accounts)
    # Code, styles, data and fonts go out compressed (2.7 MB → about 0.8 MB on a first visit). Pictures and
    # videos are compressed already: squeezing them again costs lab2 work for nothing. Tiles arrive compressed.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6,
                       exclude_content_types=("text/event-stream", "image/jpeg", "image/png", "image/webp", "video/mp4",
                                              "application/vnd.mapbox-vector-tile"))
    app.add_middleware(BodyLimit)
    app.add_middleware(RequestLog, name="photoindex")

    def snap():
        return cache.get()

    def connection():
        return db.connect(settings.database)

    open_api = APIRouter(prefix="/api/v1")

    @open_api.get("/health", tags=["System"])
    def health():
        return {"ok": True}

    open_api.include_router(gate.public)
    app.include_router(open_api)

    api = APIRouter(prefix="/api/v1", dependencies=[Depends(gate.principal)])
    api.include_router(gate.router)

    @api.get("/overview", tags=["Library"])
    def overview():
        return snap().overview()

    @api.get("/coverage", tags=["Library"])
    def coverage():
        return snap().coverage()

    @api.get("/fix/{what}", tags=["Library"])
    def fix_folders(what: str):
        if what not in FIX_NAMES:
            raise HTTPException(404, "Only gps and date have lists to fix.")
        return snap().fix_folders(what)

    @api.get("/fix/{what}/export.json", tags=["Library"])
    def fix_json(what: str):
        if what not in FIX_NAMES:
            raise HTTPException(404, "Only gps and date have lists to fix.")
        body = dashboard.dumps(snap().fix_export(what)).encode()
        return Response(body, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{FIX_NAMES[what]}.json"'})

    @api.get("/fix/{what}/export.csv", tags=["Library"])
    def fix_csv(what: str):
        if what not in FIX_NAMES:
            raise HTTPException(404, "Only gps and date have lists to fix.")
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["folder", "file", "kind", "date", "place", "latitude", "longitude", "error_m"])
        for group in snap().fix_export(what)["folders"]:
            for f in group["files"]:
                writer.writerow([group["folder"], f["path"].rsplit("/", 1)[-1], f["kind"], f.get("date", ""),
                                 f.get("precision", ""), f.get("lat", ""), f.get("lon", ""), f.get("error_m") or ""])
        return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{FIX_NAMES[what]}.csv"'})

    @api.get("/places", tags=["Charts"])
    def places():
        return snap().places()

    @api.get("/timeline", tags=["Charts"])
    def timeline():
        return snap().timeline()

    @api.get("/calendar", tags=["Charts"])
    def calendar(year: int | None = None):
        return snap().calendar(year)

    @api.get("/formats", tags=["Charts"])
    def formats():
        return snap().formats()

    @api.get("/folders", tags=["Charts"])
    def folders(path: str = ""):
        return snap().folders(path)

    @api.get("/cameras", tags=["Charts"])
    def cameras():
        return snap().cameras()

    @api.get("/health-report", tags=["Library"])
    def health_report():
        return snap().health()

    @api.get("/job", tags=["System"])
    def job():
        c = connection()
        try:
            return dashboard.job(c, sensor, heat)
        finally:
            c.close()

    @api.get("/heat", tags=["System"])
    def heat_history():
        samples = heat.history()
        return {"now": samples[-1][1] if samples else None, "pause_at": settings.pause_at, "resume_at": settings.resume_at,
                "samples": [[at, degrees, paused] for at, degrees, paused, _phase in samples],
                "paused_since": heat.paused_since()}

    @api.get("/places/spots", tags=["Charts"])
    def spots():
        body = dashboard.dumps(snap().spots()).encode()
        return Response(body, media_type="application/json")

    @api.get("/places/spot", tags=["Charts"])
    def spot_files(lon: float, lat: float, precision: str = "exact", kind: str = "all", offset: int = 0, limit: int = 48):
        if kind not in ("all", "photos", "videos"):
            raise HTTPException(422, "kind is all, photos or videos.")
        return snap().spot_files(lon, lat, precision, kind, max(offset, 0), min(max(limit, 1), 200))

    @api.get("/settings", tags=["Library"])
    def page_settings():
        """What the page needs to know: where the library is as the laptop sees it, to copy a file's path."""
        return {"copy_root": settings.copy_root}

    @api.get("/files/{file_id}/thumb.jpg", tags=["Library"])
    def thumb(file_id: int, big: bool = False):
        c = connection()
        try:
            data = faces.thumbnail(c, settings.library, settings.thumb_cache, file_id, big)
        finally:
            c.close()
        if data is None:
            raise HTTPException(404, "No such photo or video.")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    maps = tiles.Maps(settings.maps)

    @api.get("/borders", tags=["Charts"])
    def border_at(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)):
        """The town and the region around a point, as GeoJSON features (none where no border file covers it)."""
        return outlines.at(round(lat, 4), round(lon, 4))

    @api.get("/tiles/{name}.json", tags=["Charts"], include_in_schema=False)
    def tile_json(name: str, request: Request):
        found = maps.tilejson(name, str(request.base_url).rstrip("/") + "/api/v1/tiles")
        if not found:
            raise HTTPException(404, "The map isn't there: see the README, The map.")
        world = maps.get("world")
        if name == "detail" and world:
            # The world map has every tile up to its own top zoom: the detail map is asked only past it.
            found["minzoom"] = max(found["minzoom"], world.max_zoom + 1)
        return JSONResponse(found, headers={"Cache-Control": "private, max-age=3600"})

    @api.get("/tiles/{name}/{z}/{x}/{y}.mvt", tags=["Charts"], include_in_schema=False)
    def tile(name: str, z: int, x: int, y: int):
        archive = maps.get(name)
        if archive is None:
            raise HTTPException(404, "No such map.")
        try:
            data = archive.tile(z, x, y)
        except tiles.Bad:
            raise HTTPException(404, "No such tile.") from None
        week = {"Cache-Control": "private, max-age=604800, immutable"}
        if not data:
            return Response(status_code=204, headers=week)
        if archive.tile_compression:
            week["Content-Encoding"] = archive.tile_compression
        return Response(data, media_type="application/x-protobuf", headers=week)

    @api.get("/map/{rest:path}", tags=["Charts"], include_in_schema=False)
    def map_file(rest: str):
        """The street map's own files (/config/maps): tiles (read in ranges), fonts and icons."""
        found = _file_in(Path(settings.maps), rest)
        if not found:
            raise HTTPException(404, "The map isn't there: see the README, The map.")
        kind = {".pmtiles": "application/octet-stream", ".pbf": "application/x-protobuf", ".json": "application/json",
                ".png": "image/png"}.get(found.suffix)
        return FileResponse(found, media_type=kind, headers={"Cache-Control": "private, max-age=86400"})

    @api.get("/dupes", tags=["Duplicates"])
    def dupe_tabs():
        c = connection()
        try:
            return {"tabs": dupes.tabs(c)}
        finally:
            c.close()

    @api.get("/dupes/{tab}", tags=["Duplicates"])
    def dupe_page(tab: str, state: str = "open", offset: int = 0, limit: int = 12):
        if tab not in dupes.TABS or state not in ("open", "decided"):
            raise HTTPException(404, "No such list of duplicates.")
        items = {i.id: i for i in snap().items}
        c = connection()
        try:
            return dupes.page(c, items, tab, state, max(offset, 0), min(max(limit, 1), 240))
        finally:
            c.close()

    @api.put("/dupes/{tab}/{key}", tags=["Duplicates"])
    def dupe_decide(tab: str, key: str, body: dict, who=Depends(gate.principal)):
        if tab not in dupes.TABS:
            raise HTTPException(404, "No such list of duplicates.")
        c = connection()
        try:
            return dupes.decide(c, tab, key, body.get("keep") or [], who.name)
        except dupes.Refused as error:
            raise HTTPException(409, str(error)) from error
        finally:
            c.close()

    @api.delete("/dupes/{tab}/{key}", tags=["Duplicates"])
    def dupe_undo(tab: str, key: str):
        c = connection()
        try:
            if not dupes.undo(c, key):
                raise HTTPException(404, "There is no choice to undo for that group.")
            return {"undone": key}
        finally:
            c.close()

    grouping = threading.Lock()

    def person_key(key):
        if not (len(key) > 1 and key[0] in "pg" and key[1:].isdigit()):
            raise HTTPException(404, "No such person or group.")
        return key

    def people_call(work):
        c = connection()
        try:
            people.ensure(c)
            return work(c)
        except people.Refused as error:
            raise HTTPException(409, str(error)) from error
        finally:
            c.close()

    @api.get("/people", tags=["People"])
    def people_overview():
        """Every person (named faces, suggestions) and every unnamed group of faces."""
        return people_call(people.overview)

    @api.get("/people/{key}", tags=["People"])
    def person_faces(key: str, offset: int = 0, limit: int = 96):
        key = person_key(key)
        return people_call(lambda c: people.faces_of(c, key, max(offset, 0), min(max(limit, 1), 3000)))

    @api.post("/changes", summary="Files just edited, to read again (the photo tools)")
    def edited(body: dict, who=gate.need("changes")):
        """The photo tools: these files (paths in the library) were just edited."""
        connection = db.connect(settings.database)
        try:
            return changes.ask(connection, body.get("paths"), who.name)
        except changes.Refused as error:
            raise HTTPException(422, str(error)) from error
        finally:
            connection.close()

    @api.get("/changes", summary="Edited files waiting to be read again, and the last time some were")
    def edited_waiting():
        connection = db.connect(settings.database)
        try:
            return changes.waiting(connection)
        finally:
            connection.close()

    @api.put("/people/{key}", tags=["People"])
    def person_name(key: str, body: dict, who=Depends(gate.principal)):
        """Names a person or a group: {name, gramps_id}. A group becomes a person with all its faces."""
        key = person_key(key)
        return {"key": people_call(lambda c: people.name(c, key, str(body.get("name") or ""),
                                                         str(body.get("gramps_id") or ""), who.name))}

    @api.post("/people/{key}/confirm", tags=["People"])
    def person_confirm(key: str, who=Depends(gate.principal)):
        """Makes every suggested face of the person theirs."""
        key = person_key(key)
        return {"key": people_call(lambda c: people.confirm(c, key, who.name))}

    @api.post("/people/{key}/remove", tags=["People"])
    def person_remove(key: str, body: dict, who=Depends(gate.principal)):
        """{faces: [ids], not_a_face: bool}: the faces aren't this person (or aren't faces)."""
        key = person_key(key)
        ids = body.get("faces") or []
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise HTTPException(422, "faces: a list of face ids.")
        return {"key": people_call(lambda c: people.remove(c, key, ids, who.name, bool(body.get("not_a_face"))))}

    @api.post("/people-merge", tags=["People"])
    def person_merge(body: dict, who=Depends(gate.principal)):
        """{keys: [...], into: one of them}: one person with all their faces."""
        keys = [person_key(str(k)) for k in body.get("keys") or []]
        into = person_key(str(body.get("into") or ""))
        return {"key": people_call(lambda c: people.merge(c, keys, into, who.name))}

    @api.post("/people-regroup", tags=["People"])
    def people_regroup():
        """Groups the faces again now (about a minute; waits while lab2 is too hot). Names are kept."""
        if not grouping.acquire(blocking=False):
            raise HTTPException(409, "The faces are being grouped already.")
        try:
            heat_gate = thermal.Gate(settings.temperature_file or None, settings.pause_at, settings.resume_at)
            return people_call(lambda c: people.cluster(c, gate=heat_gate, should_stop=stop.is_set))
        finally:
            grouping.release()

    @api.get("/faces", tags=["People"])
    def best_faces(limit: int = 36):
        c = connection()
        try:
            return {"faces": faces.best(c, min(max(limit, 1), 120)), "total": snap().faces_total}
        finally:
            c.close()

    @api.get("/faces/{face_id}.jpg", tags=["People"])
    def face(face_id: int):
        c = connection()
        try:
            data = faces.crop(c, settings.library, settings.face_cache, face_id)
        finally:
            c.close()
        if data is None:
            raise HTTPException(404, "No such face in a photo.")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    app.include_router(api)

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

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

    api_not_found(app, docs="/docs")
    static = Path(settings.static)
    if (static / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

    @app.get("/robots.txt", include_in_schema=False)
    def robots():
        # A private page: no search engine should list it.
        return PlainTextResponse("User-agent: *\nDisallow: /\n")

    @app.get("/{rest:path}", include_in_schema=False)
    def page(rest: str):
        found = _file_in(static, rest) if rest else None
        if found and found.name != "index.html":
            return FileResponse(found)
        index = static / "index.html"
        if not index.is_file():
            return JSONResponse({"detail": "The page isn't built."}, status_code=503)
        return FileResponse(index, media_type="text/html")

    app.state.stop = stop
    return app


__all__ = ["create_app", "runner"]
