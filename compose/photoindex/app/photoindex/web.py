"""The dashboard (photos.homelab.lan): the page and its API (/api/v1), on
FastAPI, and the nightly runs in a thread beside it.

Everyone who uses it is known (accounts.py): a person signed in on the page,
or an app with its API key. /api/v1/health is the only open route. The API
only reads the index; face crops read the photo they come from, read-only.
Errors answer {"detail": "<sentence>"}."""

import asyncio
import collections
import json
import concurrent.futures
import csv
import datetime
import io
import logging
import os
import re
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from batlab_common.web import BodyLimit, Gate, RequestLog, api_not_found, set_threads
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from . import gazetteer, placefinder, folderplaces, sexguess, words, todo, writeplan, ages, events, address, addfaces, gaps, byimage, found, lookalike, models, guard, search, placetypes, trash, borders, satellite, scene, browse, circles, details, devices, exif, fixes, myplaces, links, filtered, lookup, nearby, orghints, play, shown, taken, changes, dashboard, db, dupes, faces, notyet, people, runner, schools, surnames, thermal, tiles, tree, treecheck, treefile, treefix, videopeople
from .accounts import KEY_DEFAULT, PERMISSIONS, open_accounts

log = logging.getLogger("photoindex")

gate = Gate("photoindex", PERMISSIONS, user_default=[], key_default=KEY_DEFAULT, key_for="Homepage, a script")

# The page loads only its own files; the face crops are its own too. Its forms post to itself, and to the web's image
# search engines' upload forms only (byimage.py: a photo one sends there oneself, a click each).
PAGE_POLICY = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
               "script-src 'self'; worker-src 'self' blob:; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
               f"form-action 'self' {' '.join(byimage.sites())}; object-src 'none'")

FIX_NAMES = {"gps": "photos-without-an-exact-place", "date": "photos-without-a-date"}
# The map's Pick circles: how many spots, and how many files to set at once.
MOST_SPOTS = 2000
MOST_PICKED = 5000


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

    def warm(snapshot):
        c = db.connect(settings.database)
        try:
            browse.warm(c, snapshot)
        finally:
            c.close()
        for item in snapshot.items:  # the search box's first key as fast as the next ones (search.py)
            item.search_text()

    cache.after = warm
    sensor = settings.temperature_file or thermal.find_sensor()
    stop = threading.Event()
    heat = dashboard.Heat(settings.database, sensor)

    @asynccontextmanager
    async def lifespan(_app):
        set_threads("photoindex")
        accounts.announce(log)
        threading.Thread(target=heat.loop, args=(stop,), name="heat", daemon=True).start()

        def analyze():
            c = db.connect(settings.database)
            try:
                db.analyze(c)
            finally:
                c.close()
        guard.later("analyze", analyze)  # what SQLite knows of the tables, before the first questions
        worker = None
        if schedule:
            worker = threading.Thread(target=scheduler, args=(settings, stop), name="runs", daemon=True)
            worker.start()

            def fresh():
                cache.stale()  # a sidecar changed: made again aside

            changes.start(settings, stop, fresh)
            if family:
                threading.Thread(target=tree.loop, args=(settings, stop, family, log), name="tree", daemon=True).start()
            # Morocco's official school lists: fetched an hour after a start if a month old.
            threading.Thread(target=schools.keep_fresh, args=(settings.database, stop), name="schools", daemon=True).start()
            # Every country's towns (GeoNames), for the place search: fetched ten minutes after a start if a month old.
            threading.Thread(target=gazetteer.keep_fresh, args=(gaz, stop), name="towns", daemon=True).start()
            # Names every place once by its commune (about 10 s on lab2), so the first page doesn't wait for it.
            threading.Thread(target=lambda: (warm(cache.get()), cache.get().places()), name="names", daemon=True).start()
        yield
        stop.set()
        if worker:
            # A run stops between two files (compose gives 2 minutes).
            await run_in_threadpool(worker.join, 110)
        accounts_db.close()
        with exif_lock:
            if exif_tool:
                exif_tool[0].close()

    # One exiftool for the page (a photo's every GPS tag, read when asked), started at the first question.
    exif_tool, exif_lock = [], threading.Lock()

    def read_tags(paths, args):
        with exif_lock:
            if not exif_tool:
                exif_tool.append(exif.ExifTool())
            try:
                return exif_tool[0].run([*args, *paths])
            except RuntimeError:  # it stopped: once more, with a new one
                exif_tool.clear()
                exif_tool.append(exif.ExifTool())
                return exif_tool[0].run([*args, *paths])

    # Gramps Web, as photoindex's own user there (tree.py); None without its password in compose/.env.
    family = tree.client_from_env()
    tree_url = os.environ.get("PHOTOINDEX_TREE_URL", "http://family.homelab.lan").rstrip("/")

    app = FastAPI(title="photoindex", docs_url="/docs", redoc_url=None, openapi_url="/api/v1/openapi.json",
                  lifespan=lifespan)
    gate.install(app, accounts)
    # Code, styles, data and fonts go out compressed (2.7 MB → about 0.8 MB on a first visit). Pictures and
    # videos are compressed already: squeezing them again costs lab2 work for nothing. Tiles arrive compressed.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6,
                       exclude_content_types=("text/event-stream", "image/jpeg", "image/png", "image/webp", "video/mp4",
                                              "application/vnd.mapbox-vector-tile"))
    app.add_middleware(guard.Once)
    app.add_middleware(BodyLimit)
    app.add_middleware(guard.Admit)  # a line at the door: busy said at once, never minutes of queued work
    app.add_middleware(RequestLog, name="photoindex")

    def snap():
        return cache.get()

    def connection(job=False):
        """The web's connections: each statement on a time budget (guard.budget), never one that runs for minutes.
        job: a known long job, one at a time, that waits for the heat and can be stopped (grouping the faces)."""
        c = db.connect(settings.database)
        return c if job else guard.budget(c)

    def repair():
        """Duplicates' filtered pairs made again, aside and once however often asked (a filter said, a change undone)."""
        def work():
            c = db.connect(settings.database)
            try:
                filtered.pair(c)
            finally:
                c.close()
        guard.later("filtered.pair", work)

    open_api = APIRouter(prefix="/api/v1")

    @open_api.get("/health", tags=["System"])
    async def health():
        """No database and no worker thread: it answers while every thread is busy (guard.py bounds those).
        503 only when a lane is hung (every place taken, none finished for minutes): busy is not ill."""
        if any(lane["stuck"] for lane in guard.lanes().values()):
            return JSONResponse({"ok": False}, status_code=503)
        return {"ok": True}

    open_api.include_router(gate.public)
    app.include_router(open_api)

    api = APIRouter(prefix="/api/v1", dependencies=[Depends(gate.principal)])
    api.include_router(gate.router)

    @api.get("/overview", tags=["Library"])
    def overview():
        return snap().overview()

    def shown_folder(folder):
        """A cache folder as lab2 names it (/mnt/…/photoindex/cache/play), not as the container does."""
        config = os.path.dirname(os.path.dirname(settings.thumb_cache))
        return settings.host_config + folder[len(config):] if settings.host_config and folder.startswith(config) else folder

    def gb(n):
        return f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{n / 1e6:.0f} MB"

    @api.get("/coverage", tags=["Library"])
    def coverage():
        """The rings of How complete the index is (each page asks for them): made at most once a minute."""
        return kept_coverage()

    def make_coverage():
        """The rings of How complete the index is: the index's own, then the small pictures (WebP) and the videos'
        copies for the browser, each with where they are kept and how much room they take."""
        rings = list(snap().coverage())
        try:
            webp, video = people_call(lambda c: (faces.webp_status(c, settings.thumb_cache), play.status(c, copies)))
        except Exception:  # noqa: BLE001 - the index's rings still show when a cache can't be read
            log.exception("cache rings")
            return rings
        total = webp["total"]
        rings.append({
            "key": "webp", "label": "Small pictures", "hint": "WebP, for the grid", "count": webp["made"], "total": total,
            "title": "Every small picture made" if not webp["waiting"] else f"{webp['waiting']:,} small pictures to make",
            "note": "The grid's pictures as WebP, a third smaller than JPEG: made ahead each night, so a page never waits for one.",
            "where": {"folder": shown_folder(webp["folder"]), "bytes": webp["bytes"], "size": gb(webp["bytes"])},
            "parts": [{"key": "made", "label": "Made", "count": webp["made"], "hint": "Ready to show",
                       "pct": round(100 * webp["made"] / total, 1) if total else 0},
                      {"key": "waiting", "label": "Waiting", "count": webp["waiting"], "hint": "Made in the next run, or when first seen",
                       "pct": round(100 * webp["waiting"] / total, 1) if total else 0}]})
        videos = video["videos"]
        ready = video["plays_as_stored"] + video["made"]
        rings.append({
            "key": "play", "label": "Videos", "hint": "play in every browser", "count": ready, "total": videos,
            "title": (f"{video['waiting']:,} videos to copy for the browser" if video["waiting"] else
                      f"{video['not_checked']:,} videos not checked yet" if video["not_checked"] else "Every video plays in every browser"),
            "note": "iPhone videos (HEVC), MOV and AVI files don't play in Firefox or Chrome on a laptop: a copy in H.264 MP4 is "
                    "made once on lab2, outside the library, at most "
                    f"{gb(video['most_bytes'])} (the least watched go first). Made each night, paused when lab2 is hot.",
            "where": {"folder": shown_folder(video["folder"]), "bytes": video["bytes"], "size": gb(video["bytes"]),
                      "most": gb(video["most_bytes"])},
            "parts": [{"key": key, "label": label, "count": video[field], "hint": hint,
                       "pct": round(100 * video[field] / videos, 1) if videos else 0}
                      for key, label, field, hint in (("stored", "Play as they are", "plays_as_stored", "H.264 MP4 already"),
                                                      ("made", "Copy made", "made", "An MP4 copy on lab2"),
                                                      ("waiting", "Copy to make", "waiting", "In the next nights"),
                                                      ("never", "Not checked yet", "not_checked", "In the next run"))]})
        return rings

    kept_coverage = guard.Kept(make_coverage, 60, key=lambda: id(snap()))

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

    reported = collections.deque(maxlen=30)

    @api.post("/client-errors", status_code=204, tags=["System"])
    async def client_errors(body: dict, who=Depends(gate.principal)):
        """A page that broke says so (components/Crash.tsx): into the log, never kept; at most 30 a minute."""
        now = time.monotonic()
        if len(reported) == reported.maxlen and now - reported[0] < 60:
            return Response(status_code=204)
        reported.append(now)
        clean = {k: " ".join(str(body.get(k, ""))[:limit].split()) for k, limit in (("message", 500), ("where", 300), ("stack", 1500))}
        log.warning("a page broke for %s at %s: %s | %s", who.name, clean["where"], clean["message"], clean["stack"])
        return Response(status_code=204)

    @api.get("/lanes", tags=["System"])
    async def lanes():
        """The line at the door (guard.Admit): per lane, running, waiting, done, refused (busy said) and dropped
        (the page left before its turn) since the start."""
        return guard.lanes()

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
        return Response(kept_spots(), media_type="application/json")

    kept_spots = guard.Kept(lambda: dashboard.dumps(snap().spots()).encode(), 3600, key=lambda: id(snap()))

    @api.get("/places/spot", tags=["Charts"])
    def spot_files(lon: float, lat: float, precision: str = "exact", kind: str = "all", offset: int = 0, limit: int = 48):
        if kind not in ("all", "photos", "videos"):
            raise HTTPException(422, "kind is all, photos or videos.")
        return snap().spot_files(lon, lat, precision, kind, max(offset, 0), min(max(limit, 1), 200))

    @api.post("/places/spots/files", tags=["Charts"])
    def spots_files(body: dict):
        """{spots: [[lon, lat, level]...] (at most MOST_SPOTS), offset, limit, ids}: the files of the spots picked on the map."""
        keys = []
        for x in (body.get("spots") or [])[:MOST_SPOTS + 1]:
            if not (isinstance(x, list) and len(x) == 3 and all(isinstance(v, (int, float)) for v in x[:2]) and x[2] in ("exact", "1km", "5km", "50km")):
                raise HTTPException(422, "Each spot is [lon, lat, level].")
            keys.append((float(x[0]), float(x[1]), x[2]))
        if not keys:
            raise HTTPException(422, "No spot is picked.")
        if len(keys) > MOST_SPOTS:
            raise HTTPException(422, f"At most {MOST_SPOTS} spots at once: pick fewer, or zoom in.")
        offset, limit = body.get("offset", 0), body.get("limit", 48)
        if not isinstance(offset, int) or not isinstance(limit, int):
            raise HTTPException(422, "offset and limit are numbers.")
        out = snap().spots_files(keys, max(offset, 0), min(max(limit, 1), 200), ids=bool(body.get("ids")))
        if "ids" in out and len(out["ids"]) > MOST_PICKED:
            raise HTTPException(422, f"{out['total']} files: at most {MOST_PICKED} at once. Pick fewer spots.")
        return out

    word_search = words.Search(lambda: models.Words(settings.models, 2), lambda: connection())

    def by_words(text, loose=False):
        """words.Found for the words, or a 503 saying why there is none (the text model not there)."""
        try:
            return word_search.find(text, words.LOOSE if loose else words.LIKELY)
        except models.Missing as error:
            raise HTTPException(503, f"Search by what photos show is not set up: {error}.") from error

    @api.get("/search/shows", tags=["Library"])
    def search_shows(q: str = "", folder: str = "", warm: bool = False):
        """How many photos and videos show what the words say (SigLIP 2, words.py), everywhere and in this folder,
        and how many are described yet, for the search box. warm: only load the model (aside), for what is typed next."""
        if warm:
            word_search.warm()
            return {"words": "", "everywhere": 0, "here": None, "described": word_search.described()}
        found = by_words(q)
        if found is None:
            return {"words": "", "everywhere": 0, "here": None, "described": word_search.described()}
        folder = folder.strip("/")
        here = None
        if folder:
            inside = folder + "/"
            here = sum(1 for i in snap().items if i.id in found.score and (i.folder == folder or i.folder.startswith(inside)))
        return {"words": found.text, "everywhere": len(found.score), "here": here, "described": word_search.described()}

    @api.get("/library/files", tags=["Library"])
    def library_files(request: Request, folder: str = "", deep: bool = True, q: str = "", people_keys: str = Query("", alias="people"),
                      year: int | None = None, sort: str = "date", offset: int = 0, limit: int = 120, camera: str = "",
                      ids: str = "", people_any: bool = Query(False, alias="any"), shows: int | None = None, at: str = "",
                      look: str = "", loose: bool = False, age: int | None = None, day: str = ""):
        """Every photo and video with what is known of it, filtered: facets as params, values comma separated
        (place=none,5km&faces=to_name; see browse.FACETS), a folder (and the ones in it, unless deep=false),
        words of the folder and name (search.py), people who are all in it (p1,p7), a year, a place it shows
        (shows: its id), a place found where they were taken (at: p12, a saved place; g35.12345,-5.12345, a group not
        saved), what they show (look: words, words.py; the closest first unless sorted otherwise; loose: the less
        alike too), the age one person has in them (age, with one person: from their birth date in the tree, the
        higher of a range), a day (day: YYYY-MM-DD). Each facet value
        comes with its count. limit=0: only {total, ids} of them all, to pick them all."""
        if sort not in browse.SORTS:
            raise HTTPException(422, f"sort is one of {', '.join(browse.SORTS)}.")
        found = by_words(look, loose) if look.strip() else None
        if found and "sort" not in request.query_params:
            sort = "match"
        if sort == "match" and not found:
            sort = "date"
        s = snap()
        c = connection()
        try:
            x = browse.extras(c, s)
            only = {int(i) for i in ids.split(",") if i.isdigit()} if ids else None
            if shows is not None:
                shown.ensure(c)
                showing = {r[0] for r in c.execute("SELECT file_id FROM photo_places WHERE place_id = ?", (int(shows),))}
                only = showing if only is None else only & showing
        finally:
            c.close()
        if at:
            there = kept_found().ids_at(at[:40])
            only = there if only is None else only & there
        keys = [k for k in people_keys.split(",") if k][:10]
        if age is not None and len(keys) == 1 and keys[0][1:].isdigit():
            aged = ages.with_age(kept_births(), int(keys[0][1:]), s.items, x.people, int(age))
            only = aged if only is None else only & aged
        on = dashboard.parse_date(day) if day else None
        if on:
            that = {i.id for i in s.items if i.date == on}
            only = that if only is None else only & that
        out = browse.find(s, x, browse.parse(request.query_params), folder, deep, q[:200],
                          keys, year, sort, max(offset, 0), 0 if limit == 0 else min(max(limit, 1), 500),
                          camera[:120], only, people_any, found)
        return Response(dashboard.dumps(out).encode(), media_type="application/json")

    kept_search = guard.Kept(lambda: search.Index(snap()), 3600, key=lambda: id(snap()))
    kept_spots_used = guard.Kept(lambda: search.Spots(snap()), 3600, key=lambda: id(snap()))

    def shown_places():
        def work(c):
            shown.ensure(c)
            return [dict(r) for r in c.execute("SELECT p.id, p.name, p.city, COUNT(pp.file_id) AS photos FROM places p "
                                               "JOIN photo_places pp ON pp.place_id = p.id GROUP BY p.id")]
        return people_call(work)

    kept_places = guard.Kept(shown_places, 300, key=lambda: written())

    @api.get("/search/suggest", tags=["Library"])
    def search_suggest(q: str = "", folder: str = ""):
        """What the search box offers while it is typed: how many files have the words in their folder or name (in
        this folder, everywhere), and the folders, people and places shown they match, each with its count."""
        names = [{**p, "rank": i} for i, p in enumerate(people_names()["people"])]  # most faces first
        return search.suggest(kept_search(), q[:200], folder[:500], names, kept_places())

    @api.get("/devices/{camera:path}", tags=["Library"])
    def device_page(camera: str):
        """A camera or phone as the files name it (samsung SM-A505F): its name as sold, picture and specs (Google's
        list of Android devices, then Wikipedia: only its name is sent; kept once found), and what it took here."""
        camera = " ".join(camera.split())[:120]
        def same(text):  # Canon Canon EOS 5DS R, as the files say it, is Canon EOS 5DS R
            words = str(text or "").lower().split()
            return " ".join(w for k, w in enumerate(words) if not k or w != words[k - 1])
        mine = [i for i in snap().items if i.camera and same(i.camera) == same(camera)]
        if not mine:
            raise HTTPException(404, "No photo or video here was taken with that.")
        years = sorted(i.date[0] for i in mine if i.date)
        took = {"photos": sum(i.kind == "photo" for i in mine), "videos": sum(i.kind == "video" for i in mine),
                "first": years[0] if years else None, "last": years[-1] if years else None, "camera": mine[0].camera}
        try:
            about = people_call(lambda c: devices.device(c, mine[0].camera, os.path.join(os.path.dirname(settings.thumb_cache), "devices")))
            problem = ""
        except lookup.Unreachable as error:
            about, problem = {"name": mine[0].camera, "specs": [], "found": False}, str(error)
        return {**about, **took, "problem": problem}

    @api.get("/library/folders", tags=["Library"])
    def library_folders(under: str = ""):
        """The folders in one (the top when none): [{name, path, files, folders}], to browse them."""
        return browse.folders(snap(), under[:500])

    def picked(body):
        files = body.get("files")
        if not isinstance(files, list) or not files or not all(isinstance(f, int) for f in files):
            raise HTTPException(422, "files: the ids of the photos, [12, 40].")
        return files

    @api.post("/files/place", tags=["Where taken"])
    def files_place(body: dict, who=Depends(gate.principal)):
        """{files, lat, lon, error_m, how: map | place, label}: where these were taken (each kept here until
        written into the file; the places they had are kept in the history)."""
        files = picked(body)
        how = str(body.get("how") or "map")
        return done(people_call(lambda c: taken.set_place(c, files, body.get("lat"), body.get("lon"),
                                                          body.get("error_m", taken.EXACT_M), how if how in taken.HOW else "map",
                                                          str(body.get("label") or ""), who.name, body.get("saved"))))

    @api.post("/files/date", tags=["Library"])
    def files_date(body: dict, who=Depends(gate.principal)):
        """{files, taken: 2013-11-02 21:45, zone: +01:00} the same date for all; or {files, shift_s: 3600} each
        moved from its own (a camera clock that was wrong). Kept here until written into the files (step 7)."""
        files = picked(body)
        shift = body.get("shift_s")
        return done(people_call(lambda c: fixes.set_date(c, files, body.get("taken"), body.get("zone", ""), who.name,
                                                         int(shift) if isinstance(shift, (int, float)) else None)))

    @api.post("/files/turn", tags=["Library"])
    def files_turn(body: dict, who=Depends(gate.principal)):
        """{files, quarters: 1 (right) | 2 | 3 (left), relative: true}: turns them to stand upright; shown so at
        once, the orientation tag written in step 7. relative false: from how the file has it (0: as it is)."""
        files = picked(body)
        try:
            return done(people_call(lambda c: fixes.set_turn(c, files, body.get("quarters"), who.name, body.get("relative", True) is not False)))
        finally:
            kept_turns.forget()

    @api.post("/files/move/check", tags=["Library"])
    def files_move_check(body: dict):
        """{files, folder}: what moving them there would do ({folder, new, files, already, from}), or 409 with why not."""
        files = picked(body)
        return people_call(lambda c: fixes.plan_move(c, files, body.get("folder")))

    @api.post("/files/move", tags=["Library"])
    def files_move(body: dict, who=Depends(gate.principal)):
        """{files, folder}: moves them to that folder (made when new): shown there at once, the files moved in
        step 7, with their sidecars, never over another file. The History undoes it."""
        files = picked(body)
        return done(people_call(lambda c: fixes.move(c, files, body.get("folder"), who.name)))

    @api.post("/files/trash", tags=["Library"])
    def files_trash(body: dict, who=Depends(gate.principal)):
        """{files}: into the trash: shown nowhere, on disk as they are; Undo (the History) or Restore puts them back."""
        files = picked(body)
        return done(people_call(lambda c: trash.put(c, files, who.name)))

    @api.get("/trash", tags=["Library"])
    def trash_list():
        """What is in the trash, the last put in first, and how many are to be deleted in step 7."""
        return people_call(trash.listing)

    @api.post("/trash/restore", tags=["Library"])
    def trash_restore(body: dict, who=Depends(gate.principal)):
        """{files}: out of the trash, shown again where they were."""
        files = picked(body)
        return done(people_call(lambda c: trash.restore(c, files, who.name)))

    @api.post("/trash/empty", tags=["Library"])
    def trash_empty(who=Depends(gate.principal)):
        """Every file in the trash marked to be deleted in step 7: nothing is deleted now, and each can still be
        restored until step 7 deletes it."""
        return done(people_call(lambda c: trash.empty(c, who.name)))

    @api.get("/library/all-folders", tags=["Library"])
    def library_all_folders():
        """Every folder as it will be once the moves are done: [{path, files}], to choose where to move to."""
        return people_call(fixes.folders_all)

    @api.post("/files/people", tags=["People"])
    def files_people(body: dict, who=Depends(gate.principal)):
        """{files, people: [p12], remove: false}: who is in them, said without a box round their face."""
        files = picked(body)
        keys = body.get("people")
        if not isinstance(keys, list):
            raise HTTPException(422, "people: [p12, p40].")
        return done(people_call(lambda c: fixes.add_people(c, files, [str(k) for k in keys], who.name, bool(body.get("remove")))))

    @api.get("/fixes-to-write", tags=["Library"])
    def fixes_to_write():
        """The dates, turns and places set here not yet in their files: for the photo tools (step 7). A place's
        name only when it is public (taken.to_write)."""
        return people_call(lambda c: {**fixes.pending(c), "places": taken.to_write(c)})

    def make_write_plan():
        started = time.monotonic()
        out = people_call(lambda c: writeplan.plan(c, snap().items))
        out["seconds"] = round(time.monotonic() - started, 2)
        return out

    kept_write_plan = guard.Kept(make_write_plan, 300, key=lambda: (written(), id(snap())))

    @api.get("/write-plan", tags=["Library"])
    def write_plan():
        """Step 7 before it is run (writeplan.py): how many files it changes and how, folder by folder, and what to
        look at first (moves onto a file, places far from the file's own GPS, names not sure yet). Writes nothing."""
        return kept_write_plan()

    @api.get("/write-plan/folder", tags=["Library"])
    def write_plan_folder(path: str):
        """Each file of one folder step 7 changes, with what it writes (at most 500)."""
        return {"folder": path[:1000], "files": people_call(lambda c: writeplan.folder_files(c, snap().items, path[:1000]))}

    @api.get("/settings", tags=["Library"])
    def page_settings():
        """What the page needs to know: where the library is as the laptop sees it, to copy a file's path."""
        return {"copy_root": settings.copy_root}

    # ---- pictures: from their files, no database and no page thread ----
    # Every page shows tens of pictures; each is a file made once (faces.thumbnail, faces.crop). One already made
    # is read by a few threads of its own and sent with an ETag (a second look costs a 304); only one not made yet
    # (or turned here) goes the long way. Turns are kept a moment, and forgotten when one is set.
    pictures = concurrent.futures.ThreadPoolExecutor(6, thread_name_prefix="pictures")
    kept_turns = guard.Kept(lambda: people_call(lambda c: fixes.turns(c)), 10)

    def read_made(path, newer_than=None):
        try:
            with open(path, "rb") as file:
                st = os.fstat(file.fileno())
                if newer_than is not None and st.st_mtime < os.path.getmtime(newer_than):
                    return None
                return file.read(), f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        except OSError:
            return None

    def picture(request, made, media, cache_control="private, max-age=86400"):
        data, etag = made
        headers = {"Cache-Control": cache_control, "ETag": etag, "Vary": "Accept"}
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        return Response(data, media_type=media, headers=headers)

    async def off_loop(fn, *args):
        return await asyncio.get_running_loop().run_in_executor(pictures, fn, *args)

    @api.get("/files/{file_id}/thumb.jpg", tags=["Library"])
    async def thumb(request: Request, file_id: int, big: bool = False, huge: bool = False, turn: int | None = None):
        """The photo's small picture; big: 1280 px; huge: 2560 px, to zoom in. turn: quarters to the right, as the
        page knows it (else as set here)."""
        quarters = turn % 4 if turn is not None else (await off_loop(kept_turns)).get(int(file_id), 0)
        cache = settings.thumb_cache
        jpeg = os.path.join(cache, "huge" if huge else "big" if big else "", f"{int(file_id)}.jpg")
        made = None
        if not big and not huge and "image/webp" in request.headers.get("accept", ""):
            made = await off_loop(read_made, os.path.join(cache, "webp", f"{int(file_id)}-{quarters}.webp"), jpeg)
            if made:
                return picture(request, made, "image/webp")
        elif not quarters:
            made = await off_loop(read_made, jpeg)
            if made:
                return picture(request, made, "image/jpeg")
        return await run_in_threadpool(thumb_made, request, file_id, big, huge, turn)

    def thumb_made(request: Request, file_id: int, big: bool = False, huge: bool = False, turn: int | None = None):
        """The photo's small picture; big: 1280 px; huge: 2560 px, to zoom in. turn: quarters to the right, as the
        page knows it (else as set here): the address says how it is turned, so a copy kept by the browser is
        never one turned otherwise (a turn asked for just before it was saved)."""
        c = connection()
        try:
            try:
                data = faces.thumbnail(c, settings.library, settings.thumb_cache, file_id, "huge" if huge else big)
            except FileNotFoundError:  # gone from the disk since the last look: the next one marks it so
                data = None
            quarters = (turn % 4 if turn is not None else fixes.turns(c, [file_id]).get(int(file_id), 0)) if data is not None else 0
        finally:
            c.close()
        if data is None:
            raise HTTPException(404, "No such photo or video.")
        small = not big and not huge
        if small and "image/webp" in request.headers.get("accept", ""):
            # The grid's pictures as WebP, a third smaller: made once from the JPEG (and its turn), kept beside it.
            return Response(faces.small_webp(settings.thumb_cache, file_id, data, quarters), media_type="image/webp",
                            headers={"Cache-Control": "private, max-age=86400", "Vary": "Accept"})
        if quarters:
            # Turned here (step 7 writes the orientation tag): the picture shown turned.
            data = faces.turned(data, quarters, "JPEG", quality=88)
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400", "Vary": "Accept"})



    def _file(c, file_id):
        fixes.ensure(c)
        row = c.execute("SELECT f.id, f.path, f.kind, f.size, f.mtime_ns, m.date_taken, m.date_offset, m.date_tag, m.live_id, "
                        "d.taken AS set_taken, d.zone AS set_zone, t.quarters AS set_turn "
                        "FROM files f LEFT JOIN meta m ON m.file_id = f.id LEFT JOIN date_set d ON d.file_id = f.id "
                        "LEFT JOIN turn_set t ON t.file_id = f.id WHERE f.id = ? AND f.present = 1 "
                        "AND f.kind IN ('photo', 'video')", (int(file_id),)).fetchone()
        if not row:
            raise HTTPException(404, "No such photo or video.")
        return row

    seen_details, seen_probe = {}, {}
    details_lock = threading.Lock()

    def _probe(path, stamp):
        with details_lock:
            if (path, stamp) in seen_probe:
                return seen_probe[(path, stamp)]
        info = play.probe(path)
        with details_lock:
            if len(seen_probe) > 256:
                seen_probe.pop(next(iter(seen_probe)))
            seen_probe[(path, stamp)] = info
        return info

    copies = play.Copies(os.path.join(os.path.dirname(settings.thumb_cache), "play"),
                         temperature=lambda: thermal.read(sensor) if sensor else None,
                         pause_at=settings.pause_at, resume_at=settings.resume_at)

    @api.get("/files/{file_id}/details", tags=["Library"])
    def file_details(file_id: int):
        """Everything technical of a photo or video, in plain words with what each means: the file, the picture,
        the camera and its settings, the video and its sound, how the camera was held (with the angles to draw
        it); for a video, the type a browser is asked about to play it (play.codecs)."""
        c = connection()
        try:
            row = _file(c, file_id)
        finally:
            c.close()
        path = os.path.join(settings.library, row["path"])
        stamp = f"{row['size']}-{row['mtime_ns']}"
        with details_lock:
            if (file_id, stamp) in seen_details:
                return seen_details[(file_id, stamp)]
        try:
            tags = (read_tags([path], details.TAGS) or [{}])[0]
        except (RuntimeError, OSError):
            tags = {}
        info = _probe(path, stamp) if row["kind"] == "video" else None
        out = details.describe(row["kind"], row["path"], row["size"], row["mtime_ns"] / 1e9, tags, info, dict(row))
        out["kind"] = row["kind"]
        if info is not None:
            out["play"] = {"type": play.codecs(info), "mime": play.mime(path),
                           "copy": copies.ready(file_id, stamp) is not None}
        with details_lock:
            if len(seen_details) > 256:
                seen_details.pop(next(iter(seen_details)))
            seen_details[(file_id, stamp)] = out
        return out

    @api.get("/files/{file_id}/scene", tags=["Library"])
    def file_scene(file_id: int):
        """What was in front of the camera, in metres: each face placed (its distance from its size, ahead, left
        and up from the camera), and for photos that keep one (recent iPhones), the depth image, small, in
        centimetres along the camera's axis, scaled to the faces."""
        geometry = file_details(file_id).get("geometry")
        c = connection()
        try:
            row = _file(c, file_id)
            return scene.of_file(c, settings.library, row, geometry)
        finally:
            c.close()

    @api.get("/files/{file_id}/video", tags=["Library"])
    def file_video(file_id: int):
        """The video file itself, sent in the ranges the player asks for (to start at once and skip)."""
        c = connection()
        try:
            row = _file(c, file_id)
        finally:
            c.close()
        if row["kind"] != "video":
            raise HTTPException(404, "Not a video.")
        path = os.path.join(settings.library, row["path"])
        return FileResponse(path, media_type=play.mime(path), headers={"Cache-Control": "private, max-age=86400"})

    @api.post("/files/{file_id}/play", tags=["Library"])
    def file_play_ask(file_id: int):
        """Asks for the copy a browser can play (H.264, made once on lab2): its state, and how far it is."""
        c = connection()
        try:
            row = _file(c, file_id)
        finally:
            c.close()
        if row["kind"] != "video":
            raise HTTPException(404, "Not a video.")
        path = os.path.join(settings.library, row["path"])
        stamp = f"{row['size']}-{row['mtime_ns']}"
        return copies.ask(file_id, stamp, path, _probe(path, stamp))

    @api.get("/files/{file_id}/play.mp4", tags=["Library"])
    def file_play(file_id: int):
        """The copy a browser can play, once made (POST /files/{id}/play)."""
        c = connection()
        try:
            row = _file(c, file_id)
        finally:
            c.close()
        made = copies.ready(file_id, f"{row['size']}-{row['mtime_ns']}")
        if not made:
            raise HTTPException(404, "The copy isn't made yet.")
        return FileResponse(made, media_type="video/mp4", headers={"Cache-Control": "private, max-age=86400"})

    maps = tiles.Maps(settings.maps)
    gaz = gazetteer.Gazetteer(os.path.join(os.path.dirname(settings.database), "gazetteer.db"))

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

    sky = satellite.Satellite(os.path.join(os.path.dirname(settings.thumb_cache), "satellite"))

    @api.get("/satellite/{z}/{x}/{y}.jpg", tags=["Charts"], include_in_schema=False)
    def satellite_tile(z: int, x: int, y: int):
        """A square of satellite picture (Esri World Imagery), asked by lab2 and kept there a week (satellite.py):
        the page never talks to Esri itself."""
        if not sky.valid(z, x, y):
            raise HTTPException(404, "No such square.")
        try:
            data = sky.tile(z, x, y)
        except satellite.Unreachable as error:
            raise HTTPException(502, str(error)) from None
        if not data:
            return Response(status_code=204, headers={"Cache-Control": "private, max-age=86400"})
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})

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

    def people_call(work, job=False):
        c = connection(job)
        try:
            people.ensure(c)
            return work(c)
        except people.Sure as error:
            raise HTTPException(428, str(error)) from error
        except people.Refused as error:
            raise HTTPException(409, str(error)) from error
        finally:
            c.close()

    def done(key):
        """A change's answer: the key, and its id in the history (to undo it)."""
        return {"key": str(key), "change": getattr(key, "change", None), "what": getattr(key, "what", "")}

    def with_tree(c, cards):
        """Each card's name state (* or a digit), and for a linked person what the tree says of them."""
        known = tree.Tree(c)
        for card in cards:
            card["state"] = tree.name_state(card.get("name", ""))
            person = known.get(card.get("gramps_id") or "")
            if person:
                card["tree"] = known.card(person)
            elif card.get("gramps_id"):
                card["tree"] = None  # linked to someone the tree no longer has
        return cards

    names_kept = {"key": None, "value": None}

    @api.get("/people/names", tags=["People"])
    def people_names():
        """Only the named people, each with one face picture: what the Photos page needs (to filter by someone,
        to say who is in the picked ones), kept until a name or a face changes."""
        def work(c):
            stamp = c.execute("SELECT (SELECT COALESCE(MAX(id), 0) FROM people_changes), (SELECT COUNT(*) FROM people), "
                              "(SELECT COALESCE(MAX(id), 0) FROM faces)").fetchone()
            if names_kept["key"] != tuple(stamp):
                rows = c.execute("""SELECT p.id, p.name, (SELECT f.id FROM faces f WHERE f.person_id = p.id
                                        ORDER BY f.score * MIN(f.size_px, 256) DESC LIMIT 1) AS face,
                                    (SELECT COUNT(*) FROM faces f WHERE f.person_id = p.id) AS n
                                    FROM people p WHERE p.name != '' ORDER BY n DESC, p.name""").fetchall()
                names_kept.update(key=tuple(stamp), value={"people": [{"key": f"p{r['id']}", "name": r["name"], "faces": [r["face"]] if r["face"] else []} for r in rows]})
            return names_kept["value"]
        return people_call(work)

    def written():
        """Changes when anything is written to the index (any process): its files' sizes and times. A kept answer
        under this key is never one from before a change."""
        out = []
        for end in ("", "-wal"):
            try:
                st = os.stat(settings.database + end)
                out.append((st.st_mtime_ns, st.st_size))
            except OSError:
                out.append(None)
        return tuple(out)

    @api.get("/people", tags=["People"])
    def people_overview():
        """Every person (named faces, suggestions) and every unnamed group of faces: made again when the index
        changed (every face sorted: 40 ms alone, seconds with a hundred people asking at once)."""
        return Response(kept_people(), media_type="application/json")

    def make_people():
        def work(c):
            tree.ensure(c)
            out = people.overview(c)
            with_tree(c, out["people"] + out["groups"] + out["aside"])
            return out
        return dashboard.dumps(people_call(work)).encode()

    kept_people = guard.Kept(make_people, 300, key=written)

    items_by_id = {}

    @api.get("/people/{key}/org-hints", tags=["People"])
    def person_org_hints(key: str):
        """Where they may have studied or worked, from their photos, to suggest when an organization is added:
        the places named in their photos, the map's schools and workplaces near where they were on many days,
        and the towns they were in. Worked out on lab2 (orghints.py)."""
        key = person_key(key)
        if not key.startswith("p"):
            return {"named": [], "map": [], "towns": [], "photos": 0, "with_place": 0}
        s = snap()
        if items_by_id.get("snap") is not s:
            items_by_id.update(snap=s, items={i.id: i for i in s.items})

        def town_of(lat, lon):
            city = outlines.at(lat, lon).get("city")
            return borders.town(city["properties"]["name"]) if city else ""

        def work(c):
            shown.ensure(c)
            return orghints.hints(c, items_by_id["items"], int(key[1:]), maps.get("detail"), town_of)
        return people_call(work)

    @api.get("/people/{key}", tags=["People"])
    def person_faces(key: str, offset: int = 0, limit: int = 96):
        key = person_key(key)
        def work(c):
            tree.ensure(c)
            out = people.faces_of(c, key, max(offset, 0), min(max(limit, 1), 3000))
            with_tree(c, [out])
            known = tree.Tree(c)
            person = known.get(out["gramps_id"])
            out["tree"] = known.detail(person) if person else None
            out["ties"], out["tied"] = people.ties_of(c, int(key[1:]), known) if key.startswith("p") else ([], [])
            out["circles"] = circles.of_person(c, int(key[1:])) if key.startswith("p") else []
            out["together"] = circles.together(c, int(key[1:])) if key.startswith("p") else []
            out["links"] = links.of_person(c, int(key[1:])) if key.startswith("p") else []
            out["sex"] = sexguess.of_person(c, int(key[1:]), person["sex"] if person else "") if key.startswith("p") else None
            return out
        return people_call(work)

    sex_lock = threading.Lock()

    @api.post("/people/{key}/sex-guess", tags=["People"])
    def person_sex_guess(key: str, who=Depends(gate.principal)):
        """Guesses now, from at most 24 of their faces (a few seconds; one at a time)."""
        key = person_key(key)
        if not key.startswith("p"):
            raise HTTPException(422, "Name them first.")
        if not sex_lock.acquire(blocking=False):
            raise HTTPException(409, "Another guess is being made: try again in a few seconds.")
        try:
            def work(c):
                sexguess.guess(c, settings.library, settings.face_cache, sex_judge(), only={int(key[1:])})
                return sexguess.of_person(c, int(key[1:]))
            return people_call(work)
        finally:
            sex_lock.release()

    judge = []

    def sex_judge():
        if not judge:
            try:
                judge.append(sexguess.Judge(models.Looks(settings.models, 2), models.Words(settings.models, 2)))
            except models.Missing as error:
                raise HTTPException(503, f"The SigLIP 2 model is missing: {error}") from error
        return judge[0]

    @api.get("/people-kinds", tags=["People"])
    def people_kinds():
        """Who someone can be (family, friend, known figure) and the ties between people, as the page shows them."""
        return {"kinds": [{"id": k, "label": v} for k, v in people.KINDS.items()], "not_tree": list(people.NOT_TREE),
                "ties": [{"id": k, "label": v} for k, v in people.TIES.items()],
                "circle_kinds": [{"id": k, "label": v, "roles": circles.ROLES_FOR[k]} for k, v in circles.KINDS.items()],
                "roles": [{"id": k, "label": v} for k, v in circles.ROLES.items()],
                "sites": [{"id": k, "label": v} for k, v in links.KINDS.items()]}

    @api.get("/circles", tags=["People"])
    def circle_list(q: str = "", limit: int = 30, kind: str = ""):
        """The circles people are known from (schools, workplaces, clubs, neighbourhoods), by name, place or what
        they are part of, the biggest first."""
        return people_call(lambda c: circles.search(c, q[:120], min(max(limit, 1), 500), kind[:20]))

    @api.get("/circles/alike", tags=["People"])
    def circle_alike(name: str, kind: str, place: str = ""):
        """The circles maybe the same as one about to be made: names alike, the same kind and town."""
        return people_call(lambda c: circles.similar(c, name[:120], kind[:20], place[:80]))

    @api.get("/circles/period", tags=["People"])
    def circle_period(ids: str, since: str = "", until: str = "", unknown: bool = False):
        """Who was in these circles (ids: 1,2; their parts too) at some point from since to until (2015,
        2015-09; empty: no bound). With unknown, those whose dates aren't said too."""
        try:
            wanted = [int(x) for x in ids.split(",") if x.strip()][:50]
        except ValueError:
            raise HTTPException(422, "ids: circle ids, such as 1,2.") from None
        return people_call(lambda c: circles.period(c, wanted, since, until, unknown))

    @api.get("/circles/duplicates", tags=["People"])
    def circle_duplicates():
        """Circles that are maybe one (names alike or one Wikidata id, the same kind and town)."""
        return people_call(circles.duplicates)

    @api.get("/circles/official", tags=["People"])
    def circle_official(q: str = "", place: str = ""):
        """Schools of Morocco's official lists (the Ministry of Education's, kept on lab2) named so: every word
        typed, French or Arabic, those in the town given first. Nothing is asked of another server."""
        return people_call(lambda c: schools.search(c, q[:120], place[:80]))

    @api.get("/circles/split", tags=["People"])
    def circle_split(q: str = ""):
        """What was typed as a name and a town when it ends with a town of Morocco's lists: EMSI casablanca →
        {name: EMSI, place: Casablanca}."""
        c = connection()
        try:
            name, place = schools.split(c, q[:200])
        finally:
            c.close()
        return {"name": name, "place": place}

    @api.get("/circles/official/state", tags=["People"])
    def circle_official_state():
        """When the official lists were fetched, and how many schools of each are kept."""
        return people_call(schools.state)

    @api.get("/circles/known", tags=["People"])
    def circle_known(q: str):
        """Known organizations for what was typed, from Wikidata, which knows their abbreviations and other names
        (only these words are sent)."""
        try:
            return lookup.organizations(q[:120])
        except lookup.Unreachable as error:
            raise HTTPException(502, str(error)) from error

    @api.get("/circles/known/{qid}", tags=["People"])
    def circle_known_one(qid: str):
        """One known organization from Wikidata: its names to choose from, short names, what it is, logo, site,
        headquarters town and country."""
        try:
            return lookup.organization(qid)
        except ValueError as error:
            raise HTTPException(404, str(error)) from error
        except lookup.Unreachable as error:
            raise HTTPException(502, str(error)) from error

    @api.get("/circles/{circle_id}", tags=["People"])
    def circle_one(circle_id: int):
        found = people_call(lambda c: circles.members(c, circle_id))
        if not found:
            raise HTTPException(404, "That circle is gone.")
        return found

    @api.put("/circles/{circle_id}", tags=["People"], dependencies=[gate.need("admin")])
    def circle_edit(circle_id: int, body: dict, who=Depends(gate.principal)):
        """Admins: {name, kind, place, wikidata, parent}; what is left out stays."""
        fields = {k: body[k] for k in ("name", "kind", "place", "wikidata", "parent", *circles.DESCRIBED) if k in body}
        return done(people_call(lambda c: circles.edit(c, circle_id, fields, who.name)))

    @api.post("/circles/{circle_id}/merge", tags=["People"], dependencies=[gate.need("admin")])
    def circle_merge(circle_id: int, body: dict, who=Depends(gate.principal)):
        """Admins: {into: id}: this circle's people and parts go to that one, and it goes."""
        if not isinstance(body.get("into"), int):
            raise HTTPException(422, "into: a circle id.")
        return done(people_call(lambda c: circles.merge(c, circle_id, body["into"], who.name)))

    @api.post("/circles/{circle_id}/delete", tags=["People"], dependencies=[gate.need("admin")])
    def circle_delete(circle_id: int, who=Depends(gate.principal)):
        """Admins: the circle goes, and no one is in it; its parts stay, part of what it was part of."""
        return done(people_call(lambda c: circles.remove(c, circle_id, who.name)))

    @api.post("/circles/{circle_id}/different", tags=["People"], dependencies=[gate.need("admin")])
    def circle_different(circle_id: int, body: dict, who=Depends(gate.principal)):
        """Admins: {from: id}: these two circles of names alike are not one."""
        if not isinstance(body.get("from"), int):
            raise HTTPException(422, "from: a circle id.")
        people_call(lambda c: circles.different(c, circle_id, body["from"], who.name))
        return {"ok": True}

    @api.get("/links/check", tags=["People"])
    def link_check(url: str = ""):
        """What a pasted address is (the site, the name in it), worked out here: the site is not asked."""
        return links.check(url)

    @api.put("/people/{key}/links", tags=["People"])
    def person_links(key: str, body: dict, who=Depends(gate.principal)):
        """{links: [{url, label}]}: exactly someone's links (Instagram, LinkedIn, a site), in this order. What
        each one is, and the name in it, is worked out from the address."""
        key = person_key(key)
        wanted = body.get("links")
        if not (isinstance(wanted, list) and all(isinstance(w, dict) for w in wanted)):
            raise HTTPException(422, "links: [{url, label}].")
        return done(people_call(lambda c: links.set_for(c, key, wanted, who.name)))

    @api.put("/people/{key}/circles", tags=["People"])
    def person_circles(key: str, body: dict, who=Depends(gate.principal)):
        """{circles: [{circle: id | new: {name, kind, place}, role, since, until}]}: exactly the circles someone
        is in (a new one of a name there is that one)."""
        key = person_key(key)
        wanted = body.get("circles")
        if not (isinstance(wanted, list) and all(isinstance(w, dict) for w in wanted)):
            raise HTTPException(422, "circles: [{circle | new, role, since, until}].")
        return done(people_call(lambda c: circles.set_for(c, key, wanted, who.name)))

    @api.put("/people/{key}/about", tags=["People"])
    def person_about(key: str, body: dict, who=Depends(gate.principal)):
        """{kind, note, met, sex: F|M|'', ties: [{rel, to: I0012 | p12}], expect}: who someone is; what is left out stays."""
        key = person_key(key)
        ties = body.get("ties")
        if ties is not None and not (isinstance(ties, list) and all(isinstance(t, dict) for t in ties)):
            raise HTTPException(422, "ties: [{rel, to}].")
        return done(people_call(lambda c: people.set_about(
            c, key, who.name, kind=body.get("kind"), note=body.get("note"), met=body.get("met"), ties=ties, sex=body.get("sex"),
            expect=str(body["expect"]) if body.get("expect") is not None else None)))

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
        gramps_id = str(body.get("gramps_id") or "").strip()

        def work(c):
            tree.ensure(c)
            known = tree.Tree(c)
            person = known.get(gramps_id)
            if gramps_id and known.by_id and not person:
                raise people.Refused(f"There is no {gramps_id} in the family tree.")
            return people.name(c, key, str(body.get("name") or ""), gramps_id, who.name,
                               known.name(person) if person else None,
                               expect=str(body["expect"]) if body.get("expect") is not None else None)
        return done(people_call(work))

    @api.get("/family-names", tags=["People"])
    def family_names():
        """Every family name of the tree and of the names here, the ones that look alike, and the names of
        the tree not written the usual way (EL AMRANI)."""
        return tree_call(surnames.overview)

    @api.post("/family-names/different", tags=["People"])
    def family_names_different(body: dict):
        """{names}: they look alike but are different family names (Hamrani, El Amrani): kept apart."""
        return tree_call(lambda c: surnames.different(c, [str(n) for n in body.get("names") or []]))

    def _with_tree(c, fn):
        client = need_family()
        if not adding.acquire(timeout=30):
            raise tree.Refused("Someone else is changing the family tree right now: try again in a moment.")
        try:
            tree.sync(c, client, log)
            return fn(client)
        finally:
            adding.release()

    def _tree_change(body, plan, do, what):
        """A change of the tree planned first: without confirm the plan; with it, done if the plan made again now
        (on a fresh copy) is what was seen."""
        def work(c):
            planned = plan(c)
            if not body.get("confirm"):
                return {"steps": planned["steps"], "warnings": planned["warnings"], "done": False}

            def save(client):
                again = plan(c)
                if again["steps"] != body.get("seen"):
                    return {"steps": again["steps"], "warnings": again["warnings"], "done": False, "changed": True}
                do(client, c)
                log.info("family tree: %s", what)
                return {"steps": again["steps"], "warnings": [], "done": True}
            return _with_tree(c, save)
        return tree_call(work)

    @api.get("/tree-checks", tags=["Family tree"])
    def family_tree_checks():
        """What the family tree may have wrong or missing (a family name, dates, a name not known), each with why,
        and a sure fix when there is one (treecheck)."""
        return tree_call(lambda c: {"checks": treecheck.checks(tree.Tree(c))})

    @api.post("/tree-checks/fix", tags=["Family tree"])
    def family_tree_checks_fix(body: dict, who=Depends(gate.principal)):
        """{ids: [Gramps ids], confirm, seen}: their sure fixes (a family name from the father by birth) written
        into the tree. Without confirm, says what it would do."""
        ids = [str(i) for i in body.get("ids") or []][:200]
        return _tree_change(body, lambda c: treecheck.plan_fix(c, ids), lambda client, c: treecheck.fix(client, c, ids),
                            f"{who.name} gave family names to {', '.join(ids)}")

    @api.post("/tree-merge", tags=["Family tree"])
    def family_tree_merge(body: dict, who=Depends(gate.principal)):
        """{keep, drop: Gramps ids, name: keep|drop, confirm, seen}: two people of the tree made one (Gramps'
        merge); their photos here follow."""
        keep, drop, name = str(body.get("keep") or ""), str(body.get("drop") or ""), "drop" if body.get("name") == "drop" else "keep"
        return _tree_change(body, lambda c: treefix.plan_merge(c, keep, drop, name),
                            lambda client, c: treefix.merge(client, c, keep, drop, name, who.name, log),
                            f"{who.name} merged {drop} into {keep}")

    @api.post("/tree-delete", tags=["Family tree"])
    def family_tree_delete(body: dict, who=Depends(gate.principal)):
        """{person: a Gramps id, confirm, seen}: someone deleted from the tree; their faces here stay, unlinked."""
        person = str(body.get("person") or "")
        return _tree_change(body, lambda c: treefix.plan_delete(c, person),
                            lambda client, c: treefix.delete(client, c, person, who.name, log),
                            f"{who.name} deleted {person}")

    @api.get("/tree-missing", tags=["Family tree"])
    def family_tree_missing():
        """Who is named here but linked to no one in the tree, each with who of the tree they may be."""
        return tree_call(notyet.overview)

    @api.post("/tree-missing/link", tags=["Family tree"])
    def family_tree_missing_link(body: dict, who=Depends(gate.principal)):
        """{key, gramps_id, family, confirm, seen}: links a person named here to someone of the tree; with family,
        the family name here is written in the tree for someone who has none there. Without confirm, says what
        it would do; with it, does it if that is still what was seen."""
        key, gramps_id, family = str(body.get("key") or ""), str(body.get("gramps_id") or ""), bool(body.get("family"))

        def work(c):
            planned = notyet.plan_link(c, key, gramps_id, family)
            if not body.get("confirm"):
                return {"steps": planned["steps"], "done": False, "family_name": planned["family_name"],
                        "family_sure": planned["family_sure"]}

            def save(client):
                again = notyet.plan_link(c, key, gramps_id, family)
                if again["steps"] != body.get("seen"):
                    return {"steps": again["steps"], "done": False, "changed": True}
                if again["rename"]:
                    tree.rename(client, tree.Tree(c), [again["rename"]])
                    tree.sync(c, client, log)
                known = tree.Tree(c)
                person = known.get(gramps_id)
                if not person:
                    raise tree.Refused(f"{gramps_id} is not in the family tree (any more): reload the page.")
                done_key = people.name(c, key, again["name"], gramps_id, who.name, known.name(person))
                log.info("family tree: %s linked %s to %s", who.name, key, gramps_id)
                return {"steps": again["steps"], "done": True, **done(done_key)}
            return _with_tree(c, save) if planned["rename"] else save(None)
        return tree_call(work)

    @api.post("/family-names/spelling", tags=["People"])
    def family_names_spelling(body: dict, who=Depends(gate.principal)):
        """{names, to, confirm, seen}: one spelling for these family names, here and in the tree. Without
        confirm, says what would change; with it, does it if that is still what was seen."""
        names, to = [str(n) for n in body.get("names") or []], str(body.get("to") or "")

        def work(c):
            try:
                planned = surnames.plan_spelling(c, names, to)
            except ValueError as e:
                raise tree.Refused(str(e))
            if not body.get("confirm"):
                return {"steps": planned["steps"], "done": False}

            def save(client):
                again = surnames.plan_spelling(c, names, to)
                if again["steps"] != body.get("seen"):
                    return {"steps": again["steps"], "done": False, "changed": True}
                if again["tree"]:
                    tree.rename(client, tree.Tree(c), again["tree"])
                    tree.sync(c, client, log)
                change = None
                if again["photos"]:
                    change = people.rename_many(c, again["photos"], who.name,
                                                f"Wrote {', '.join(n for n in names if n.lower() != again['to'].lower())}"
                                                f" as {again['to']} ({len(again['photos'])} names)")["change"]
                log.info("family names: %s wrote %s as %s", who.name, names, again["to"])
                return {"steps": again["steps"], "done": True, "change": change}
            return _with_tree(c, save) if planned["tree"] else save(None)
        return tree_call(work)

    @api.post("/family-names/cases", tags=["People"])
    def family_names_cases(body: dict, who=Depends(gate.principal)):
        """{confirm, seen}: the names of the tree written the usual way (EL AMRANI: El Amrani)."""
        def work(c):
            cases = surnames.overview(c)["cases"]
            steps = [f"{x['name']} → {x['proper']} ({x['gramps_id']})" for x in cases] or ["Nothing to change."]
            if not body.get("confirm"):
                return {"steps": steps, "done": False}

            def save(client):
                now = surnames.overview(c)["cases"]
                again = [f"{x['name']} → {x['proper']} ({x['gramps_id']})" for x in now] or ["Nothing to change."]
                if again != body.get("seen"):
                    return {"steps": again, "done": False, "changed": True}
                known = tree.Tree(c)
                rows = [(x["gramps_id"], tree.proper(known.get(x["gramps_id"])["given"]),
                         tree.proper(known.get(x["gramps_id"])["surname"])) for x in now]
                tree.rename(client, known, rows)
                tree.sync(c, client, log)
                log.info("family names: %s wrote %d names of the tree the usual way", who.name, len(rows))
                return {"steps": again, "done": True}
            return _with_tree(c, save)
        return tree_call(work)

    @api.get("/people-tidy", tags=["People"])
    def people_tidy_preview():
        """The names not written the usual way (lina el amrani), and how they would be (Lina El Amrani)."""
        return {"names": people_call(people.tidy_names)}

    @api.post("/people-tidy", tags=["People"])
    def people_tidy(who=Depends(gate.principal)):
        """Writes them all the usual way, in one change of the history."""
        return people_call(lambda c: people.tidy(c, who.name))

    @api.post("/people/{key}/aside", tags=["People"])
    def person_aside(key: str, body: dict, who=Depends(gate.principal)):
        """{back: bool}: not sure who this group is: to the Not sure list (or back from it)."""
        key = person_key(key)
        return done(people_call(lambda c: people.set_aside(c, key, who.name, bool(body.get("back")))))

    kept_births = guard.Kept(lambda: people_call(ages.births), 300, key=lambda: written())

    def ages_in(file_id, person_ids):
        """How old each person of a file was on its date (ages.py): {p12: {age: "12", born: "2014"} or {before: True,
        born}}, only those with a birth date in the tree."""
        s = snap()
        if items_by_id.get("snap") is not s:
            items_by_id.update(snap=s, items={i.id: i for i in s.items})
        item = items_by_id["items"].get(int(file_id))
        born = kept_births()
        if item is None or not item.date:
            return {}
        out = {}
        for pid in dict.fromkeys(person_ids):
            found = ages.age(born.get(pid), item.date)
            if found:
                birth = born[pid]
                out[f"p{pid}"] = {"before": True, "born": birth[0]} if found.get("before") else {"age": ages.say(found), "born": birth[0]}
        return out

    def make_event_cards():
        """Every event's card (events.py), worked out once for an index and its names."""
        started = time.monotonic()
        s = snap()
        found = events.build(s.items)
        c = connection()
        try:
            x = browse.extras(c, s)
            myplaces.ensure(c)
            saved = [dict(r) for r in c.execute("SELECT name, lat, lon, radius_m FROM saved_places")]
            names = dict(c.execute("SELECT id, name FROM people WHERE name != ''").fetchall())
        finally:
            c.close()
        born = kept_births()
        context = (x.people, born, saved, dashboard.town_name, names)
        cards = [events.summary(e, *context) for e in found]
        log.info("events: %d in %.1f s", len(cards), time.monotonic() - started)
        return {"cards": cards, "by_id": {e.id: e for e in found}, "context": context}

    kept_events = guard.Kept(make_event_cards, 3600, key=lambda: (id(snap()), written()))

    def saved_rows(c):
        myplaces.ensure(c)
        cols = ("id", "name", "lat", "lon", "error_m", "radius_m", "private", "kind", "details")
        rows = [dict(zip(cols, r)) for r in c.execute(f"SELECT {', '.join(cols)} FROM saved_places")]
        for r in rows:
            r["details"] = json.loads(r["details"] or "{}")
        return rows

    def make_folder_cards():
        """Every folder with no place and what is known of where it was (folderplaces.py), once for an index."""
        started = time.monotonic()
        s = snap()
        c = connection()
        try:
            saved = saved_rows(c)
            skips = folderplaces.skipped(c)
        finally:
            c.close()
        out = {"cards": folderplaces.cards(s.items, saved, skips), "homes": folderplaces.homes_without_years(saved)}
        log.info("folder places: %d folders in %.1f s", len(out["cards"]), time.monotonic() - started)
        return out

    kept_folder_cards = guard.Kept(make_folder_cards, 3600, key=lambda: (id(snap()), written()))

    @api.get("/places/homes", tags=["Where taken"])
    def places_homes():
        """Your homes, their years and how many folders each is the guess of, and the years two of yours overlap
        (folderplaces.homes)."""
        made = kept_folder_cards()
        c = connection()
        try:
            saved = saved_rows(c)
        finally:
            c.close()
        return folderplaces.homes(snap().items, saved, made["cards"], datetime.date.today().year)

    @api.get("/places/folders", tags=["Where taken"])
    def folder_places(level: str = "", offset: int = 0, limit: int = 20):
        """The folders where no photo has a place, each with what is known of where it was, best first:
        {counts: {likely, check, none, skipped: {folders, files}}, homes: [your homes with no years], total, folders}.
        level: likely | check | none | skipped."""
        made = kept_folder_cards()
        every = made["cards"]
        counts = {}
        for k in ("likely", "check", "none", "skipped"):
            part = [x for x in every if (x["skipped"] if k == "skipped" else not x["skipped"] and x["level"] == k)]
            counts[k] = {"folders": len(part), "files": sum(x["files"] for x in part)}
        chosen = [x for x in every if (x["skipped"] if level == "skipped" else not x["skipped"] and (not level or x["level"] == level))]
        offset, limit = max(0, offset), max(1, min(limit, 60))
        return {"counts": counts, "homes": made["homes"], "total": len(chosen), "offset": offset, "folders": chosen[offset:offset + limit]}

    @api.get("/places/folders/events", tags=["Where taken"])
    def folder_places_events(folder: str):
        """A folder's photos and videos with no place, as its events in time order (folderplaces.events_of)."""
        return {"folder": folder, "events": folderplaces.events_of(snap().items, folder)}

    @api.post("/places/folders/set", tags=["Where taken"])
    def folder_places_set(body: dict, who=Depends(gate.principal)):
        """{folder, lat, lon, error_m, label, saved, how}: where the folder's photos and videos with no place were taken
        (only those: one that got a place since keeps it). One change in the History (5,000 files at most)."""
        folder = str(body.get("folder") or "")
        ids = [i.id for i in snap().items if i.folder == folder and i.kind in ("photo", "video") and i.lat is None]
        if not ids:
            raise HTTPException(409, "No photo of this folder is left with no place: reload the page.")
        if len(ids) > 5000:
            raise HTTPException(422, "More than 5,000 files in one folder: set them from the Photos page, a part at a time.")
        saved = body.get("saved")
        how = "place" if saved else "map"
        key = people_call(lambda c: taken.set_place(c, ids, body.get("lat"), body.get("lon"), body.get("error_m", taken.EXACT_M),
                                                    how, str(body.get("label") or ""), who.name, saved))
        return {**done(key), "files": len(ids)}

    @api.post("/places/folders/skip", tags=["Where taken"])
    def folder_places_skip(body: dict, who=Depends(gate.principal)):
        """{folder, back?}: shown last, under Skipped (back: shown again with the others)."""
        folder = str(body.get("folder") or "")[:1000]
        if not folder:
            raise HTTPException(422, "Which folder?")
        people_call(lambda c: folderplaces.skip(c, folder, bool(body.get("back"))))
        kept_folder_cards.forget()
        return {"ok": True}

    @api.get("/events", tags=["Library"])
    def events_list(year: int | None = None, q: str = "", offset: int = 0, limit: int = 40):
        """The outings (events.py): the files of one folder taken with no more than 6 hours between them, 3 or
        more, the latest first; each with its name, dates, counts, cover, who is in it (with their age) and how
        far it went. year: only that year's; q: words of the name, the folder or who is in it. years: how many
        each year has."""
        cards = kept_events()["cards"]
        years = collections.Counter(int(cd["start"][:4]) for cd in cards)
        words = search.words_of(q[:200])
        chosen = [cd for cd in cards if (year is None or cd["start"].startswith(f"{year:04d}"))
                  and (not words or search.matches(words, search.norm(" ".join([cd["name"], cd["folder"]] + [p["name"] for p in cd["people"]]))))]
        limit = min(max(limit, 1), 100)
        return {"total": len(chosen), "offset": max(offset, 0), "events": chosen[max(offset, 0):max(offset, 0) + limit],
                "years": [{"year": y, "count": n} for y, n in sorted(years.items(), reverse=True)], "all": len(cards)}

    @api.get("/events/{event_id}", tags=["Library"])
    def event_page(event_id: str):
        """One event: its card, every file in time order, everyone in it, and its stops on the map in time order
        (the places it stayed at, with their saved place or town)."""
        kept = kept_events()
        found = kept["by_id"].get(event_id[:40])
        if found is None:
            raise HTTPException(404, "No such event: the photos may have moved. Open Events again.")
        out = events.detail(found, *kept["context"])
        # Those with no place, for "Set the place of this event".
        placeless = {i.id for i in snap().items if i.lat is None}
        out["no_place"] = [f for f in out["files"] if f in placeless]
        return out

    @api.get("/people/{key}/ages", tags=["People"])
    def person_ages(key: str):
        """The ages one person has in their photos and videos (from their birth date in the tree): [{age, count}],
        with how many have no date and how many are before their birth. null when the tree has no birth date."""
        key = person_key(key)
        if not key.startswith("p"):
            return {"ages": None}
        pid = int(key[1:])
        s = snap()
        c = connection()
        try:
            x = browse.extras(c, s)
        finally:
            c.close()
        return {"ages": ages.of_person(kept_births(), pid, s.items, x.people)}

    @api.get("/this-day", tags=["Library"])
    def this_day(day: str = ""):
        """The photos and videos taken on this day (day: MM-DD, the page's today) in the years before, the latest
        first, each year with its count, a few files (the most faces first) and who is in them, with their age."""
        m = re.fullmatch(r"(\d{2})-(\d{2})", day or "")
        today = datetime.date.today()
        month, dom = (int(m[1]), int(m[2])) if m else (today.month, today.day)
        if not (1 <= month <= 12 and 1 <= dom <= 31):
            raise HTTPException(422, "day: MM-DD.")
        s = snap()
        c = connection()
        try:
            x = browse.extras(c, s)
            years = ages.this_day(kept_births(), s.items, x.people, month, dom, today.year)
            ids = {p["id"] for y in years for p in y["people"]}
            names = dict(c.execute(f"SELECT id, name FROM people WHERE id IN ({','.join('?' * len(ids))})", sorted(ids)).fetchall()) if ids else {}
        finally:
            c.close()
        for y in years:
            y["people"] = [{"key": f"p{p['id']}", "name": names.get(p["id"], ""), "age": p["age"]} for p in y["people"] if names.get(p["id"])]
        return {"month": month, "day": dom, "years": years}

    @api.get("/photos/{file_id}/faces", tags=["People"])
    def photo_faces(file_id: int):
        """One photo and its faces (boxes, who), for the page's whole-photo view."""
        def work(c):
            shown.ensure(c)
            out = people.in_photo(c, file_id)
            if out:
                out["shown"] = shown.of_photo(c, file_id)
                if out["kind"] == "video":
                    out["likely"] = videopeople.of_video(c, file_id)
                    named = [r[0] for r in c.execute("SELECT DISTINCT person_id FROM faces WHERE file_id = ? AND t >= 0 "
                                                     "AND person_id IS NOT NULL", (file_id,))]
                else:
                    named = []
                out["ages"] = ages_in(file_id, named + [int(f["key"][1:]) for f in out["faces"] + out["said"] if f["key"].startswith("p")])
                for key, value in out["ages"].items():
                    found = c.execute("SELECT name FROM people WHERE id = ?", (int(key[1:]),)).fetchone()
                    value["name"] = found[0] if found else ""
            return out
        found = people_call(work)
        if not found:
            raise HTTPException(404, "No such photo.")
        return found

    @api.get("/photos/{file_id}/near", tags=["People"])
    def photo_near(file_id: int):
        """The photo before and after this one in its folder, to step through it."""
        found = people_call(lambda c: people.near(c, file_id))
        if not found:
            raise HTTPException(404, "No such photo.")
        return found

    def place_call(work):
        return people_call(lambda c: (shown.ensure(c), work(c))[1])

    @api.get("/shown", tags=["Places shown"])
    def place_list(q: str = "", limit: int = 50):
        """The places shown in photos, as named (search by name, town or country), the most shown first."""
        return place_call(lambda c: shown.search(c, q[:120], min(max(limit, 1), 500)))

    @api.get("/shown/lookup", tags=["Places shown"])
    def place_lookup(q: str, city: str = "", country: str = ""):
        """Known places for what was typed, from Wikipedia and OpenStreetMap (only these words are sent, with the
        town and country), each with the place here that is it, if there is one."""
        try:
            found = lookup.search(q[:120], city[:80], country[:80])
        except lookup.Unreachable as error:
            raise HTTPException(502, str(error)) from error

        def mark(c):
            here = shown.by_wikidata(c, [f["qid"] for f in found["found"] if f["qid"]])
            named = shown.by_name(c, [(f["name"], f["city"]) for f in found["found"] if not f["qid"]])
            for f in found["found"]:
                f["place"] = here.get(f["qid"]) if f["qid"] else named.get((f["name"].lower(), f["city"].lower()))
            return found
        return place_call(mark)

    @api.get("/where/search", tags=["Where taken"])
    def where_search(q: str, lat: float | None = None, lon: float | None = None, online: str = "no", folder: str = "",
                     town: int | None = None, country: str = "", radius: int = 0):
        """What was typed or pasted to find a place: coordinates or a map site's link (a short link is opened once at
        the site); one's saved places; the spots photos are already at whose folders the words name (used); Morocco's
        official schools named so (schools); places of lab2's own map named so, streets and neighbourhoods too
        (placefinder), round where to look: the town chosen (town: its id in the gazetteer), else a town typed at the
        end (… testville), else the map's view (lat, lon, radius: its middle and how far it reaches), else the town
        in the photos' folder; Wikipedia and OpenStreetMap only when asked (online=yes: only the words typed, and the
        town or country, are sent). Nothing leaves lab2 while typing.
        {point, saved, used, schools, map, online, town, around: {kind: town|view|typed|folder|none, name, country},
        problem, asked}. map[].metres: from the town's middle, or from the view's."""
        text = " ".join(q.split())[:300]
        country = " ".join(country.split())[:80]
        out = {"point": None, "saved": [], "used": [], "schools": [], "map": [], "online": [], "town": "", "problem": "",
               "asked": False, "around": {"kind": "none", "name": "", "country": country}}
        if not text:
            return out
        point = myplaces.from_text(text)
        if point is None and myplaces.SHORT.match(text):
            try:
                lat_, lon_, led = myplaces.resolve(text)
            except myplaces.Problem as error:
                raise HTTPException(422, str(error)) from None
            point = (lat_, lon_)
        if point is not None:
            out["point"] = {"lat": point[0], "lon": point[1]}
            return out
        if "://" in text:
            raise HTTPException(422, "No point found in that link: paste a map site's link of a place (Share, then Copy link), or its coordinates.")

        def mine(c):
            rows = myplaces.search(c, text)
            f = kept_found()
            for r in rows:
                files = f.files_of(r["id"])
                r["photo"] = files[0].id if files else None
            return rows
        out["saved"] = people_call(mine)
        out["used"] = search.used_spots(kept_spots_used(), text)
        for spot in out["used"]:
            near = dashboard.towns().near(spot["lat"], spot["lon"])
            spot["town"] = f"{near[0]}, {near[1]}" if near else ""
        # Where to look: the town chosen, a town typed, the view, the folder's town.
        words = text.split()
        towns = dashboard.towns()
        rest, centre, reach, kind = text, None, placefinder.MOST_M, "none"
        chosen = gaz.town(town) if town else None
        place_name, place_country = "", country
        if chosen:
            centre, kind = (chosen["lat"], chosen["lon"]), "town"
            place_name, place_country = chosen["name"], chosen["country"]
            reach = 5000 if chosen["people"] < 100_000 else 8000 if chosen["people"] < 1_000_000 else placefinder.MOST_M
        else:
            for take in (3, 2, 1):  # the town at the end of what was typed: … testville, … ain test
                if len(words) > take:
                    found_town = towns.named(" ".join(words[-take:]))
                    if found_town and (not country or found_town[3] == country):
                        centre, rest, kind = (found_town[0], found_town[1]), " ".join(words[:-take]), "typed"
                        place_name, place_country = found_town[2], found_town[3]
                        break
            if centre is None and lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
                centre, kind = (lat, lon), "view"
                reach = max(500, min(int(radius or placefinder.MOST_M), placefinder.MOST_M))
                near = towns.near(lat, lon)
                place_name, place_country = (near[0], near[1]) if near else ("", country)
            if centre is None and folder:  # the photos' folder says the town: 06_TRIPS/…/TESTVILLE/2014-08-04_FAMILY
                for part in reversed(folder.split("/")[:8]):
                    found_town = towns.named(part.replace("_", " "))
                    if found_town:
                        centre, kind = (found_town[0], found_town[1]), "folder"
                        place_name, place_country = found_town[2], found_town[3]
                        break
        out["around"] = {"kind": kind, "name": place_name, "country": place_country}
        if place_name and kind != "view":
            out["town"] = f"{place_name}, {place_country}"
        # Morocco's official schools: when the search is in Morocco, or nowhere said.
        if place_country in ("", "Morocco"):
            out["schools"] = people_call(lambda c: schools.search(c, rest[:120], place_name if place_country == "Morocco" else "", limit=5))
        archive = maps.get("detail")
        if archive is not None and centre:
            out["map"] = placefinder.search(archive, rest, centre[0], centre[1], reach)
        if online == "yes":
            out["asked"] = True
            try:
                out["online"] = lookup.search(rest if place_name and kind != "view" else text, place_name if kind != "view" else "",
                                              place_country)["found"]
            except lookup.Unreachable as error:
                out["problem"] = f"Wikipedia and OpenStreetMap couldn't be asked (is the internet down on lab2?): {error}"
        return out

    @api.get("/where/countries", tags=["Where taken"])
    def where_countries(q: str = ""):
        """Every country (GeoNames), the most towns first; with q, those named so, else the closest names."""
        return [{k: c[k] for k in ("name", "code", "towns", "lat", "lon")} for c in gaz.countries(q[:80])]

    @api.get("/where/towns", tags=["Where taken"])
    def where_towns(q: str, country: str = ""):
        """The towns named so, in the country given, the biggest first: from the start of a name or of another name
        (Latin or Arabic letters), then by sound, then the closest names (what was typed spelled right)."""
        return {"towns": gaz.towns(q[:80], " ".join(country.split())[:80]), "source": gazetteer.SOURCE}

    @api.get("/where/near", tags=["Where taken"])
    def where_near(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180), group: str = "", radius: int = 500):
        """What is near a point on lab2's map, the nearest first: of a group (schools, worship, food, shops, health,
        parks, stay, public, streets, areas) or everything but streets; named or not. At most 1.5 km round it."""
        archive = maps.get("detail")
        if archive is None:
            raise HTTPException(503, "lab2's map isn't there: see the README, The map.")
        if group and group not in placefinder.GROUPS:
            raise HTTPException(422, f"group is one of {', '.join(placefinder.GROUPS)}.")
        return placefinder.near(archive, lat, lon, group, radius)

    @api.get("/where/school/{school_id}", tags=["Where taken"])
    def where_school(school_id: int):
        """An official school found on lab2's map: the schools named so round its town, the schools near the
        streets and areas of its address (named or not), those streets and areas. {school, town, address, candidates}."""
        school = people_call(lambda c: schools.by_id(c, school_id))
        if not school:
            raise HTTPException(404, "No such school in the lists.")
        archive = maps.get("detail")
        if archive is None:
            raise HTTPException(503, "lab2's map isn't there: see the README, The map.")
        # Its commune's town, else its province's: by their names only (a town spelled close is another town).
        town = next((t for name in (school["commune"], school["province"]) if name
                     for t in gaz.towns(name, "Morocco", 3) if t["as"] in ("", "name")), None)
        if not town:
            return {"school": school, "town": None, "address": [], "candidates": []}
        found = placefinder.locate_school(archive, school, town["lat"], town["lon"])
        return {"school": school, "town": {k: town[k] for k in ("name", "region", "country", "lat", "lon")}, **found}

    @api.get("/place-types", tags=["Where taken"])
    def place_types():
        """The kinds of places of one's own (a home, a stay, nature, …): their fields, address parts, icons and groups,
        to draw the form from."""
        return placetypes.catalogue()

    @api.post("/place-types/name", tags=["Where taken"])
    def place_type_name(body: dict):
        """{kind, details}: the name its kind's rule gives, whether it is private by default, and its icon."""
        kind = str(body.get("kind") or "")
        spec = placetypes.KINDS.get(kind)
        if spec is None:
            raise HTTPException(422, "No such kind of place.")
        details = placetypes.clean(kind, body.get("details"))
        return {"name": placetypes.name(kind, details), "private": placetypes.private(kind, details), "icon": spec.icon_for(details),
                "details": details}

    @api.get("/where/address", tags=["Where taken"])
    def where_address(lat: float, lon: float, kind: str = ""):
        """The address of a point from lab2's map and border files (nothing asked elsewhere): street, number,
        district, village, town, region, country, the named things near it; with kind, also that kind's details
        filled from it."""
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise HTTPException(422, "That isn't a place on Earth.")
        found = address.at(lat, lon, maps.get("detail"), dashboard.borders())
        return {**found, "details": placetypes.fill(kind, found) if kind in placetypes.KINDS else {}}

    @api.get("/saved-places/tidy", tags=["Where taken"])
    def saved_places_tidy():
        """For each place of one's own: its kind (or a guess from its name), its details (filled from the map
        where empty) and the name its kind's rule gives, to be checked and applied one by one. Nothing changes."""
        places = people_call(lambda c: myplaces.search(c, "", 100000))
        out = []
        for place in places:
            kind, details = place["kind"], dict(place["details"])
            guessed = not kind
            if guessed:
                kind, details = placetypes.guess(place["name"], place["private"])
            if not kind:
                out.append({"id": place["id"], "name": place["name"], "kind": "", "details": {}, "suggested": "", "guessed": True})
                continue
            found = address.at(place["lat"], place["lon"], maps.get("detail"), dashboard.borders())
            filled = {**placetypes.fill(kind, found), **{k: v for k, v in details.items() if v}}
            out.append({"id": place["id"], "name": place["name"], "kind": kind, "details": placetypes.clean(kind, filled),
                        "suggested": placetypes.name(kind, filled), "guessed": guessed})
        return out

    @api.get("/saved-places", tags=["Where taken"])
    def saved_places(q: str = ""):
        """One's own places (home, a family house), the most used first."""
        return people_call(lambda c: myplaces.search(c, q[:80], 2000 if not q else 50))

    @api.post("/saved-places", tags=["Where taken"])
    def saved_place_add(body: dict, who=Depends(gate.principal)):
        """{name, lat, lon, error_m, private, note, only_new, or_use, radius_m}: a place of one's own, to find by its name
        next time. only_new (the Places page's New place): refused when one has that name already; or_use (named while
        setting a photo's place): that one is used as it is."""
        private = body.get("private")

        def add(c):
            if body.get("or_use"):  # named while setting a photo's place: one of that name is used as it is, never moved
                myplaces.ensure(c)
                same = c.execute("SELECT id, name FROM saved_places WHERE lower(name) = lower(?)",
                                 (" ".join(str(body.get("name") or "").split()),)).fetchone()
                if same:
                    return {"id": same[0], "name": same[1], "updated": False, "existing": True}
            made = myplaces.save(c, body.get("name"), body.get("lat"), body.get("lon"), body.get("error_m", 10), who.name,
                                 None if private is None else bool(private), only_new=bool(body.get("only_new")),
                                 kind=str(body.get("kind") or ""), details=body.get("details"), auto_name=bool(body.get("auto_name")),
                                 radius_m=body.get("radius_m"))
            if str(body.get("note") or "").strip():
                myplaces.update(c, made["id"], note=str(body["note"]), by=who.name)
            return made
        return people_call(add)

    @api.post("/saved-places/{place_id}/edit", tags=["Where taken"])
    def saved_place_edit(place_id: int, body: dict, who=Depends(gate.principal)):
        """{name?, note?, lat?, lon?, error_m?, radius_m?, private?, kind?, details?, auto_name?}: changes a place of one's own
        (private: only its town goes into the photos; auto_name: its name made by its kind's rule)."""
        private, auto = body.get("private"), body.get("auto_name")

        def work(c):
            out = myplaces.update(c, place_id, body.get("name"), body.get("note"), body.get("lat"), body.get("lon"),
                                  body.get("error_m"), who.name, None if private is None else bool(private),
                                  kind=body.get("kind"), details=body.get("details"), auto_name=None if auto is None else bool(auto),
                                  radius_m=body.get("radius_m"))
            # A place moved takes its photos with it: each is at the place's point (gps_set.saved_id).
            if body.get("lat") is not None or body.get("lon") is not None:
                taken.ensure(c)
                row = c.execute("SELECT name, lat, lon, error_m FROM saved_places WHERE id = ?", (place_id,)).fetchone()
                ids = [r[0] for r in c.execute("SELECT g.file_id FROM gps_set g JOIN files f ON f.id = g.file_id "
                                               "WHERE g.saved_id = ? AND f.present = 1 AND (g.lat != ? OR g.lon != ?)",
                                               (place_id, row[1], row[2]))]
                for start in range(0, len(ids), 5000):
                    taken.set_place(c, ids[start:start + 5000], row[1], row[2], row[3] or taken.EXACT_M, "place", row[0], who.name, place_id)
                out = {**out, "moved": len(ids)}
            return out
        return people_call(work)

    @api.get("/saved-places/{place_id}/names", tags=["Where taken"])
    def saved_place_names(place_id: int, online: bool = False):
        """Better names for a place of one's own, from lab2's own map (nothing asked elsewhere): what the map
        names within 150 m that shares a word with its name (else the nearest named things), and the town.
        online: also asks OpenStreetMap and Wikidata, sending only the point (lookup.around)."""
        mine = [p for p in people_call(lambda c: myplaces.search(c, "", 100000)) if p["id"] == place_id]
        if not mine:
            raise HTTPException(404, "No such place.")
        place = mine[0]
        town = dashboard.towns().near(place["lat"], place["lon"], within_km=15)
        archive = maps.get("detail")
        found = []
        if archive is not None:
            words = [w for w in myplaces._plain(place["name"]).replace("-", " ").replace("(", " ").replace(")", " ").split()
                     if len(w) > 2 and (not town or w not in myplaces._plain(town[0]))]
            for word in words:
                found += nearby.search_map(archive, word, place["lat"], place["lon"], radius=150, limit=4)
        seen, out = set(), []
        for hit in sorted(found, key=lambda h: h["metres"]):
            if hit["name"] not in seen:
                seen.add(hit["name"])
                out.append({"name": hit["name"], "about": hit.get("about", ""), "metres": round(hit["metres"])})
        result = {"town": f"{town[0]}, {town[1]}" if town else None, "map": out[:6]}
        if online:
            result["online"] = lookup.around(place["lat"], place["lon"])
        return result

    @api.get("/saved-places/export", tags=["Where taken"])
    def saved_place_export(kind: str = "tsv"):
        """Every place of one's own as a file: tsv (photo-tools' places.tsv, with notes) or json."""
        kind = "json" if kind == "json" else "tsv"
        text = people_call(lambda c: myplaces.export(c, kind))
        return Response(text, media_type="application/json" if kind == "json" else "text/tab-separated-values; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="my-places.{kind}"', "Cache-Control": "no-store"})

    @api.post("/saved-places/import", tags=["Where taken"])
    def saved_place_import(body: dict, who=Depends(gate.principal)):
        """{text, dry}: places from a file (photo-tools' places.tsv or the JSON exported here); a place of the
        same name gets the file's point. dry: only what it would do."""
        text = str(body.get("text") or "")
        if len(text) > 2_000_000:
            raise HTTPException(413, "That file is too big for a list of places.")
        return people_call(lambda c: myplaces.import_(c, text, who.name, dry=bool(body.get("dry"))))

    @api.post("/saved-places/{place_id}/used", tags=["Where taken"])
    def saved_place_used(place_id: int):
        people_call(lambda c: myplaces.used(c, place_id))
        return {"ok": True}

    @api.post("/saved-places/{place_id}/delete", tags=["Where taken"])
    def saved_place_delete(place_id: int):
        people_call(lambda c: myplaces.delete(c, place_id))
        return {"ok": True}

    # ---- places found in the photos (found.py) ----

    def found_now():
        def work(c):
            taken.ensure(c)
            saved = myplaces.search(c, "", 100000)
            set_to = {r[0]: r[1] for r in c.execute("SELECT file_id, saved_id FROM gps_set WHERE saved_id IS NOT NULL")}
            dismissed = [tuple(r) for r in c.execute("SELECT lat, lon FROM found_dismissed")]
            return found.Found(snap(), saved, set_to, dismissed)
        return people_call(work)

    kept_found = guard.Kept(found_now, 3600, key=lambda: (written(), id(snap())))

    def group_of(key):
        hit = next((g for g in kept_found().groups if g["key"] == key), None)
        if not hit:
            raise HTTPException(409, "Those photos' places changed: reload the page.")
        return hit

    def to_place(c, ids, place, by):
        """These photos set to a place of one's own: its point, how sure it is, its name (one change in the History;
        each photo's history of places keeps what it had). Ids of no photo (gone since the page was read) are left out."""
        ids = sorted(ids)[:5000]
        ids = [r[0] for r in c.execute(f"SELECT id FROM files WHERE present = 1 AND kind IN ('photo', 'video') AND id IN ({','.join('?' * len(ids))})", ids)] if ids else []
        if not ids:
            raise people.Refused("None of these photos is in the library any more.")
        out = taken.set_place(c, ids, place["lat"], place["lon"], place.get("error_m") or taken.EXACT_M, "place",
                              place["name"], by, place["id"])
        myplaces.used(c, place["id"])
        return out, len(ids)

    @api.get("/places/found", tags=["Where taken"])
    def places_found(offset: int = 0, limit: int = 5):
        """Every place a photo was taken at: one's saved places with the photos set to each and those near it set
        to none (found.NEAR_M), a few of each, then the spots no saved place is near, grouped (found.py), the most
        photos first, each with the points of its photos and names to give it from its folders and lab2's own map
        (nothing asked elsewhere)."""
        f = kept_found()
        saved = []
        for p in f.places.values():
            items, near = f.files_of(p["id"]), f.near.get(p["id"], [])
            saved.append({"id": p["id"], "name": p["name"], "photos": len(items), "previews": found._spread(items) if items else [],
                          "near": len(near), "near_previews": found._spread(near) if near else []})
        saved.sort(key=lambda p: -p["photos"])
        groups = f.groups[max(offset, 0):max(offset, 0) + min(max(limit, 1), 20)]  # names: about 0.25 s a spot on lab2
        archive, outlines = maps.get("detail"), dashboard.borders()
        out = []
        for g in groups:
            if "names" not in g:  # once per group and snapshot: lab2's map is read for its middle
                where = address.at(g["lat"], g["lon"], archive, outlines)
                g["names"] = found.suggest(g, f.places.values(), where)
                g["town"] = ", ".join(x for x in (where.get("town") or where.get("village"), where.get("country")) if x)
            out.append({k: v for k, v in g.items() if k != "ids"})
        return {"saved": saved, "groups": out, "groups_total": len(f.groups), "in_groups": sum(g["photos"] for g in f.groups),
                "near_total": sum(len(v) for v in f.near.values()), "lone": f.lone, "spot_m": found.RADIUS_M, "near_m": found.NEAR_M}

    @api.get("/places/found/online", tags=["Where taken"])
    def places_found_online(lat: float, lon: float):
        """Names for a point from OpenStreetMap and Wikidata, asked only when this is called (lookup.around sends
        the point, nothing else)."""
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise HTTPException(422, "That isn't a place on Earth.")
        try:
            return {"online": lookup.around(lat, lon)}
        except lookup.Unreachable as error:
            raise HTTPException(502, str(error)) from error

    def wanted_ids(body, there):
        """The photos picked (as the page showed them: the list there may have changed since, another place set
        meanwhile), else all of those there now."""
        ids = body.get("ids")
        if isinstance(ids, list):
            picked = {int(x) for x in ids if isinstance(x, int) and not isinstance(x, bool)}
            if not picked:
                raise HTTPException(422, "No photo is ticked: tick the ones taken there, then set them.")
            return picked
        if not there:
            raise HTTPException(409, "These photos have been set to a place meanwhile: the list is read again.")
        return there

    @api.post("/places/found/save", tags=["Where taken"])
    def places_found_save(body: dict, who=Depends(gate.principal)):
        """{key, name, lat?, lon?, private?, kind?, ids?}: a spot found saved as a place of one's own, at its middle or
        the point given (put on the map), exact; its photos (or the ones picked) are set to it."""
        g = group_of(str(body.get("key") or ""))
        ids = wanted_ids(body, set(g["ids"]))
        lat, lon = body.get("lat", g["lat"]), body.get("lon", g["lon"])
        private = body.get("private")

        def work(c):
            made = myplaces.save(c, body.get("name"), lat, lon, taken.EXACT_M, who.name, None if private is None else bool(private),
                                 only_new=True, kind=str(body.get("kind") or ""))
            place = {"id": made["id"], "name": made["name"], "lat": float(lat), "lon": float(lon), "error_m": taken.EXACT_M}
            change, count = to_place(c, ids, place, who.name)
            return {**made, "photos": count, "change": getattr(change, "change", None)}
        return people_call(work)

    @api.post("/places/{place_id}/assign", tags=["Where taken"])
    def places_assign(place_id: int, body: dict, who=Depends(gate.principal)):
        """{ids, from?}: these photos set to a place of one's own (its point, exactly). from: where they were picked
        (g<key> a spot found, n<id> those near a place): only those can be set so."""
        place = kept_found().places.get(place_id)
        if not place:
            raise HTTPException(404, "No such place.")
        source = str(body.get("from") or "")
        if source:
            ids = wanted_ids(body, kept_found().ids_at(source[:40]))
        else:
            ids = {int(x) for x in body.get("ids") or [] if isinstance(x, int)}
            if not ids:
                raise HTTPException(422, "No photo is ticked: tick the ones taken there, then set them.")
        change, count = people_call(lambda c: to_place(c, ids, place, who.name))
        return {"id": place_id, "name": place["name"], "photos": count, "change": getattr(change, "change", None)}

    @api.get("/saved-places/{place_id}/around", tags=["Where taken"])
    def saved_place_around(place_id: int):
        """A place of one's own and what is round it, for its map (found.around): the photos near it set to no
        place by their point, its own photos by the point their files say, the other places within 600 m."""
        f = kept_found()
        own = [i.id for i in f.files_of(place_id)][:20000]

        def gps(c):
            out = {}
            for start in range(0, len(own), 900):
                part = own[start:start + 900]
                for r in c.execute(
                        "SELECT f.id, COALESCE(s.gps_lat, m.gps_lat), COALESCE(s.gps_lon, m.gps_lon) FROM files f "
                        "LEFT JOIN meta m ON m.file_id = f.id "
                        "LEFT JOIN files x ON x.sidecar_of = f.id AND x.present = 1 AND lower(x.ext) = 'xmp' "
                        f"LEFT JOIN meta s ON s.file_id = x.id WHERE f.id IN ({','.join('?' * len(part))})", part):
                    if r[1] is not None and r[2] is not None:
                        out[r[0]] = (r[1], r[2])
            return out
        out = found.around(f, place_id, people_call(gps) if own else {})
        if out is None:
            raise HTTPException(404, "No such place.")
        return out

    @api.post("/places/found/dismiss", tags=["Where taken"])
    def places_found_dismiss(body: dict, who=Depends(gate.principal)):
        """{key}: not a place to name (a road, a passing car): not offered again."""
        g = group_of(str(body.get("key") or ""))

        def work(c):
            myplaces.ensure(c)
            with db.transaction(c):
                c.execute("INSERT OR REPLACE INTO found_dismissed (lat, lon, at, by_whom) VALUES (?, ?, ?, ?)",
                          (g["lat"], g["lon"], db.now(), who.name))
        people_call(work)
        return {"ok": True}

    @api.get("/photos/{file_id}/place-history", tags=["Where taken"])
    def photo_place_history(file_id: int):
        """Every place the photo was at, oldest first: what its file said, then each place set, taken back or put
        back (kept for good, beyond the History's last 2,000 changes)."""
        return {"history": people_call(lambda c: taken.history(c, file_id))}

    # ---- where it was taken, by its look (lookalike.py) and by the web's image search (byimage.py) ----------------

    looks_kept, looks_lock = {"model": None, "used": 0.0}, threading.Lock()
    LOOKS_IDLE_S = 600

    def looks_model():
        """SigLIP 2, loaded when first asked (a second) and let go after 10 minutes unused (its 800 MB back)."""
        with looks_lock:
            if looks_kept["model"] is None:
                looks_kept["model"] = models.Looks(settings.models, 4)
            looks_kept["used"] = time.time()
            return looks_kept["model"]

    def looks_release():
        with looks_lock:
            if looks_kept["model"] is not None and time.time() - looks_kept["used"] >= LOOKS_IDLE_S:
                looks_kept["model"] = None

    def photo_jpeg(c, file_id):
        """The photo as one sees it (turned as set here), 1280 px."""
        try:
            data = faces.thumbnail(c, settings.library, settings.thumb_cache, file_id, True)
        except FileNotFoundError:
            data = None
        if data is None:
            raise HTTPException(404, "No such photo.")
        quarters = fixes.turns(c, [file_id]).get(int(file_id), 0)
        return faces.turned(data, quarters, "JPEG", quality=88) if quarters else data

    def look_centre(c, file_id):
        """Where to look round: the photo's own point (a rough one), else the town its folder names: (lat, lon, said)."""
        row = c.execute("SELECT path FROM files WHERE id = ? AND present = 1", (file_id,)).fetchone()
        if not row:
            raise HTTPException(404, "No such photo.")
        at = taken.position(c, file_id)
        if at:
            return at["lat"], at["lon"], "its own point"
        towns = dashboard.towns()
        for part in reversed(os.path.dirname(row["path"]).split("/")[:8]):
            town = towns.named(part.replace("_", " "))
            if town:
                return town[0], town[1], f"{town[2]}, the town its folder names"
        return None

    def look_where(file_id, progress, lat=None, lon=None):
        c = connection(True)
        try:
            data = photo_jpeg(c, file_id)
            centre = (lat, lon, "where the pin is") if lat is not None and lon is not None else look_centre(c, file_id)
            if centre is None:
                raise ValueError("Which town? Its folder names none: put the pin near where it was taken, then look again.")
            looks = looks_model()
            cool = thermal.Gate(sensor, settings.pause_at, settings.resume_at, check_every=10)
            if not lookalike.fresh(c, centre[0], centre[1]):
                lookalike.fetch(c, centre[0], centre[1], looks, progress=progress, cool=cool.wait)
            progress(0, 0, "Comparing it with them")
            from PIL import Image
            visit = lookalike.visit(c, file_id)
            pictures = [data] + [photo_jpeg(c, mate) for mate in visit]
            vectors = []
            for one in pictures:
                with Image.open(io.BytesIO(one)) as image:
                    vectors.extend(looks.describe(lookalike.views(image.convert("RGB"))))
            places = lookalike.match(c, vectors, centre[0], centre[1])
            public = c.execute("SELECT files, reach_m FROM commons_areas WHERE key = ?", (lookalike.area_key(centre[0], centre[1]),)).fetchone()
            archive = maps.get("detail")
            problems = []
            for i, place in enumerate(places):
                place["map"] = lookalike.name_on_map(archive, place["lat"], place["lon"])
                place["wikipedia"] = []
                if i < 3:
                    progress(0, 0, "Asking Wikipedia what is there (only the point)")
                    try:
                        place["wikipedia"] = lookalike.name_online(place["lat"], place["lon"])
                    except lookup.Unreachable as error:
                        problems.append(str(error))
            places = lookalike.merged(places)
            for place in places:
                place["choices"] = lookalike.choices_of(place)
                for pic in place["pictures"]:
                    pic["picture"] = lookup._picture(pic["thumb"])
            return {"centre": {"lat": centre[0], "lon": centre[1], "said": centre[2]}, "public": public[0] if public else 0, "reach_m": public[1] if public else 0, "visit": visit,
                    "places": places, "problems": list(dict.fromkeys(problems))}
        finally:
            c.close()
            later = threading.Timer(LOOKS_IDLE_S + 5, looks_release)
            later.daemon = True
            later.start()

    look_jobs = lookalike.Jobs(look_where)

    @api.post("/photos/{file_id}/look-where", tags=["Where taken"])
    def photo_look_where(file_id: int, body: dict | None = None):
        """{lat?, lon?}: starts looking for where the photo was taken by its look: the public photos of its town
        (its folder's, or round the point given) fetched from Wikimedia Commons once (only the point is sent),
        then compared with it, on lab2. One photo at a time; GET says how far it is and the answer."""
        body = body or {}
        try:
            lat = float(body["lat"]) if body.get("lat") is not None else None
            lon = float(body["lon"]) if body.get("lon") is not None else None
        except (TypeError, ValueError) as error:
            raise HTTPException(422, "lat and lon: numbers.") from error
        state = look_jobs.start(int(file_id), lat=lat, lon=lon)
        if state is None:
            raise HTTPException(409, "Another photo is being looked at: try again in a minute.")
        return state

    @api.get("/photos/{file_id}/look-where", tags=["Where taken"])
    def photo_look_where_state(file_id: int):
        """{state: none | working | done | failed, step, done, of, result: {centre, public, places, problems}}."""
        return look_jobs.get(int(file_id))

    @api.get("/photos/{file_id}/for-search.jpg", tags=["Where taken"])
    def photo_for_search(file_id: int):
        """The photo for the web's image search, which one's browser sends (byimage.py): 1600 px, no tag at all."""
        data = people_call(lambda c: byimage.prepared(photo_jpeg(c, file_id)))
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @api.get("/by-image/engines", tags=["Where taken"])
    def by_image_engines():
        """The web's image search engines, each its upload form: [{name, action, field, fields, base64}]."""
        return list(byimage.ENGINES)

    @api.get("/shown/lookup/{qid}", tags=["Places shown"])
    def place_known(qid: str):
        """One known place: its name as known, town, country and point (Wikidata)."""
        try:
            return lookup.details(qid)
        except ValueError as error:
            raise HTTPException(404, str(error)) from error
        except lookup.Unreachable as error:
            raise HTTPException(502, str(error)) from error

    @api.get("/shown/picture", tags=["Places shown"], include_in_schema=False)
    def place_picture(u: str):
        try:
            data = lookup.picture(u, settings.thumb_cache)
        except lookup.Unreachable as error:
            raise HTTPException(502, str(error)) from error
        if data is None:
            raise HTTPException(404, "Only Wikimedia's pictures.")
        kind = "image/png" if data[:4] == b"\x89PNG" else "image/webp" if data[8:12] == b"WEBP" else "image/jpeg"
        return Response(data, media_type=kind, headers={"Cache-Control": "private, max-age=604800"})

    @api.get("/photos/{file_id}/where", tags=["Places shown"])
    def photo_where(file_id: int):
        """The town and country the photo's GPS is in (worked out here, from the border files): to fill a new
        place's. Nothing when it has no GPS, or no border file covers it."""
        def work(c):
            at = taken.position(c, file_id)
            if not at:
                return {"city": "", "country": ""}
            found = outlines.at(round(at["lat"], 4), round(at["lon"], 4))
            city, region = found.get("city"), found.get("region")
            props = (city or region or {}).get("properties", {})
            return {"city": borders.town(city["properties"]["name"]) if city else "",
                    "country": borders.country_name(props.get("country", ""))}
        return place_call(work)

    # ---- where a photo was taken (taken.py) and what is near (nearby.py) ------------------------------------

    GPS_TAGS = ["-G1", "-a", "-GPS:all", "-XMP-exif:GPS*", "-Keys:GPSCoordinates", "-UserData:GPSCoordinates",
                "-Keys:LocationAccuracyHorizontal", "-XMP-iptcExt:LocationCreated", "-XMP-iptcExt:LocationShown",
                "-XMP-iptcCore:Location", "-XMP-photoshop:City", "-XMP-photoshop:State", "-XMP-photoshop:Country",
                "-XMP-iptcCore:CountryCode"]

    def _gps_tags(c, file_id):
        """Every GPS and location tag of the photo and its sidecar, as stored: [{file, tag, value}]."""
        rows = c.execute("SELECT path FROM files WHERE (id = ? OR (sidecar_of = ? AND lower(ext) = 'xmp')) AND present = 1 "
                         "ORDER BY sidecar_of IS NOT NULL", (file_id, file_id)).fetchall()
        paths = {os.path.join(settings.library, r["path"]): r["path"] for r in rows}
        if not paths:
            return []
        out = []
        for item in read_tags(list(paths), GPS_TAGS):
            name = paths.get(item.get("SourceFile"), "")
            for key, value in item.items():
                if key == "SourceFile" or key.startswith("ExifTool:"):
                    continue
                out.append({"file": "sidecar" if name.lower().endswith(".xmp") else "photo", "tag": key, "value": value})
        return out

    @api.get("/photos/{file_id}/gps", tags=["Where taken"])
    def photo_gps(file_id: int):
        """Where the photo was taken, as known (a place set here first, then its sidecar, then the file), how
        sure, its town and country (worked out here), every GPS tag as stored, and how many photos of its
        folder have no place."""
        def work(c):
            row = c.execute("SELECT path FROM files WHERE id = ? AND present = 1", (file_id,)).fetchone()
            if not row:
                raise HTTPException(404, "No such photo.")
            at = taken.position(c, file_id)
            town = {"city": "", "country": ""}
            if at:
                found = outlines.at(round(at["lat"], 4), round(at["lon"], 4))
                city, region = found.get("city"), found.get("region")
                props = (city or region or {}).get("properties", {})
                town = {"city": borders.town(city["properties"]["name"]) if city else "",
                        "country": borders.country_name(props.get("country", ""))}
            tags = _gps_tags(c, file_id)
            direction = next((t["value"] for t in tags if t["tag"].endswith(":GPSImgDirection")
                              and isinstance(t["value"], (int, float))), None)
            return {"at": at, "sure": taken.describe(at["error_m"]) if at else "", **town, "direction": direction,
                    "level": (dashboard.precision(at["error_m"]) if at else "none"), "writes": taken.writes(at, **town),
                    "tags": tags, "folder_missing": len(taken.folder_missing(c, file_id)), "how": taken.HOW,
                    "folder": os.path.dirname(row["path"])}
        return people_call(work)

    @api.put("/photos/{file_id}/gps", tags=["Where taken"])
    def photo_gps_set(file_id: int, body: dict, who=Depends(gate.principal)):
        """{lat, lon, error_m, how: map | place, label, folder: also the photos of its folder with no place, or
        also: [ids] of those to take along}: where it was taken, kept here (in the history) until written into
        the file. Only photos with no place go along: a place known is never changed so."""
        def work(c):
            missing = taken.folder_missing(c, file_id)
            also = body.get("also")
            if isinstance(also, list):
                wanted = {int(x) for x in also if isinstance(x, int)}
                missing = [f for f in missing if f in wanted]
                body["folder"] = bool(missing)
            files = [file_id] + (missing if body.get("folder") else [])
            how = str(body.get("how") or "map")
            return taken.set_place(c, files, body.get("lat"), body.get("lon"), body.get("error_m", taken.EXACT_M),
                                   "folder" if body.get("folder") and len(files) > 1 and how != "place" else how,
                                   str(body.get("label") or ""), who.name, body.get("saved"))
        return done(people_call(work))

    @api.post("/photos/{file_id}/gps/clear", tags=["Where taken"])
    def photo_gps_clear(file_id: int, who=Depends(gate.principal)):
        """Back to what the file says."""
        return done(people_call(lambda c: taken.clear(c, file_id, who.name)))

    @api.get("/gps-to-write", tags=["Where taken"])
    def gps_to_write():
        """The places set here not yet in their files: for the photo tools (step 7)."""
        return people_call(taken.pending)

    @api.get("/places/near", tags=["Where taken"])
    def places_near(lat: float, lon: float, radius: int = 600, online: str = "no"):
        """The known places near a point of a map (the shared map's layer): lab2's own map; Wikipedia's too only
        when asked (online=yes) and allowed (asked with the point rounded to about 1 km): a map moved about asks
        nothing of the internet. At most 20, within radius metres (at most 2 km)."""
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise HTTPException(422, "lat and lon: a point on the Earth.")
        out = nearby.near(lat, lon, None, maps.get("detail"), settings.nearby_online and online == "yes",
                          radius=max(50, min(int(radius), 2000)))
        return {"found": [{k: f.get(k) for k in ("key", "source", "name", "about", "lat", "lon", "metres", "url", "picture")} for f in out["found"]],
                "problem": out["problem"], "online": settings.nearby_online}

    @api.get("/photos/{file_id}/nearby", tags=["Where taken"])
    def photo_nearby(file_id: int):
        """The known places near where the photo was taken, from the map on lab2 (and, when allowed, Wikipedia's,
        asked with the point rounded to about 1 km), in front of the camera first; each with the place here
        that is it, if there is one."""
        def work(c):
            at = taken.position(c, file_id)
            if not at:
                return {"found": [], "problem": "", "has_gps": False}
            direction = None
            if at["from"] != "set":
                direction = next((t["value"] for t in _gps_tags(c, file_id) if t["tag"].endswith(":GPSImgDirection")
                                  and isinstance(t["value"], (int, float))), None)
            out = nearby.near(at["lat"], at["lon"], direction, maps.get("detail"), settings.nearby_online)
            shown.ensure(c)
            here = shown.by_wikidata(c, [f["qid"] for f in out["found"] if f["qid"]])
            named = shown.by_name(c, [(f["name"], "") for f in out["found"]])
            for f in out["found"]:
                f["place"] = here.get(f["qid"]) if f["qid"] else None
                f["place"] = f["place"] or named.get((f["name"].lower(), ""))
                f["city"], f["country"] = "", ""
            return {**out, "has_gps": True, "direction": direction, "online": settings.nearby_online}
        return people_call(work)

    # ---- filters, crowds -------------------------------------------------------------------------------------

    @api.post("/photos/{file_id}/filter", tags=["People"])
    def photo_filter(file_id: int, body: dict, who=Depends(gate.principal)):
        """{filtered: true | false}: said by hand, wins over what was found."""
        out = done(people_call(lambda c: filtered.say(c, file_id, bool(body.get("filtered")), who.name)))
        repair()
        return out

    @api.post("/photos/{file_id}/not-family", tags=["People"])
    def photo_strangers(file_id: int, body: dict, who=Depends(gate.principal)):
        """{faces: [ids]}: these faces of the photo are strangers in the background, at once (one change)."""
        def work(c):
            ids = [int(f) for f in body.get("faces") or []][:500]
            mine = {r[0] for r in c.execute("SELECT id FROM faces WHERE file_id = ? AND person_id IS NULL", (file_id,))}
            if not ids or not set(ids) <= mine:
                raise people.Refused("Those faces aren't unnamed faces of this photo: reload it.")
            return people.not_family(c, "", ids, who.name)
        return done(people_call(work))

    @api.get("/shown/{place_id}", tags=["Places shown"])
    def place_one(place_id: int):
        found = place_call(lambda c: shown.get(c, place_id))
        if not found:
            raise HTTPException(404, "No such place.")
        return found

    @api.get("/shown/{place_id}/photos", tags=["Places shown"])
    def place_photos(place_id: int, offset: int = 0, limit: int = 96):
        return place_call(lambda c: shown.photos(c, place_id, max(offset, 0), min(max(limit, 1), 1000)))

    @api.post("/shown/label", tags=["Places shown"])
    def place_label(body: dict, who=Depends(gate.principal)):
        """{files: [ids], place: id} or {files, name, city, country} (a new place): shown in these photos."""
        ids = body.get("files") or []
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise HTTPException(422, "files: a list of photo ids.")
        place = body.get("place")
        if place is not None and not isinstance(place, int):
            raise HTTPException(422, "place: a place id.")

        def work(c):
            lat, lon = body.get("lat"), body.get("lon")
            if not all(v is None or isinstance(v, (int, float)) for v in (lat, lon)):
                raise HTTPException(422, "lat, lon: numbers.")
            pid, key = shown.label(c, ids, who.name, place, str(body.get("name") or ""), str(body.get("city") or ""),
                                   str(body.get("country") or ""), str(body.get("wikidata") or "")[:16], lat, lon)
            return {**done(key), "place": pid}
        return place_call(work)

    @api.post("/photos/{file_id}/shown/{place_id}/remove", tags=["Places shown"])
    def place_unlabel(file_id: int, place_id: int, who=Depends(gate.principal)):
        return done(place_call(lambda c: shown.unlabel(c, file_id, place_id, who.name)))

    @api.put("/shown/{place_id}", tags=["Places shown"])
    def place_edit(place_id: int, body: dict, who=Depends(gate.principal)):
        """{name, city, country, note}: what is left out stays."""
        return done(place_call(lambda c: shown.edit(c, place_id, who.name, body.get("name"), body.get("city"),
                                                     body.get("country"), body.get("note"))))

    @api.post("/shown/{place_id}/join", tags=["Places shown"])
    def place_join(place_id: int, body: dict, who=Depends(gate.principal)):
        """{into: id}: one place spelt two ways becomes one."""
        if not isinstance(body.get("into"), int):
            raise HTTPException(422, "into: a place id.")
        return done(place_call(lambda c: shown.join(c, place_id, body["into"], who.name)))

    @api.post("/shown/{place_id}/delete", tags=["Places shown"])
    def place_delete(place_id: int, who=Depends(gate.principal)):
        return done(place_call(lambda c: shown.delete(c, place_id, who.name)))

    finder = addfaces.Finder(settings.models, 2)

    def drawn(body):
        box = body.get("box")
        if not isinstance(box, list) or len(box) != 4:
            raise HTTPException(422, "box: [x1, y1, x2, y2], 0-1 of the photo.")
        kind = body.get("kind") or "face"
        if kind not in ("face", "unseen", "box"):
            raise HTTPException(422, "kind: face, unseen or box.")
        return box, kind

    @api.post("/photos/{file_id}/faces/look", tags=["People"])
    def photo_face_look(file_id: int, body: dict):
        """{box}: the face the finder sees in a box drawn on the photo (looked at closely), whether it is one
        already there, and the named people it looks like. Changes nothing."""
        box, _ = drawn(body)

        def work(c):
            found = addfaces.look(c, settings.library, finder, file_id, box)
            out = addfaces.shown(found)
            out["like"] = people.look_alike(c, found["face"]["vector"]) if found["face"] and not found["same"] else []
            return out
        return people_call(work)

    @api.post("/photos/{file_id}/faces/more", tags=["People"])
    def photo_faces_more(file_id: int):
        """Faces the finder may have missed in the whole photo (less sure ones, small ones at the back), to add
        one by one or all: [{box, score, picture}]. Changes nothing."""
        return people_call(lambda c: addfaces.more(c, settings.library, finder, file_id))

    @api.get("/people/{key}/likely-videos", tags=["People"])
    def person_likely_videos(key: str):
        """The videos this person is likely in (videopeople.py: their faces named in the photos matched in two frames
        or more), not answered yet."""
        if not (key[:1] == "p" and key[1:].isdigit()):
            return {"total": 0, "videos": []}
        return people_call(lambda c: videopeople.of_person(c, int(key[1:])))

    @api.post("/videos/likely", tags=["People"])
    def videos_likely_answer(body: dict, who=Depends(gate.principal)):
        """{files, person: p12, yes}: yes, they are in these videos (as said by hand, in the History); no, they are
        not suggested for them again."""
        files = [int(x) for x in body.get("files") or [] if isinstance(x, int) and not isinstance(x, bool)]
        change = people_call(lambda c: videopeople.answer(c, files, str(body.get("person") or ""), bool(body.get("yes")), who.name))
        return {"files": len(files), "change": getattr(change, "change", None)}

    def gap_rows():
        """The dates and places suggested now (gaps.py), from the page's snapshot of every file."""
        items = snap().items

        def read(c):
            gaps.ensure(c)
            taken.ensure(c)
            myplaces.ensure(c)
            saved_of = dict(c.execute("SELECT file_id, saved_id FROM gps_set WHERE saved_id IS NOT NULL").fetchall())
            names = dict(c.execute("SELECT id, name FROM saved_places").fetchall())
            return saved_of, names, gaps.dismissed(c), saved_rows(c)
        saved_of, names, gone, saved = people_call(read)
        return (gaps.dates(items, gone.get("date", set())),
                gaps.places(items, saved_of, names, dashboard.town_name, gone.get("place", set()), saved))

    @api.get("/gaps", tags=["Library"])
    def gaps_list():
        """Fill the gaps: the dates and places missing that what is round them says (gaps.py), by how sure
        (sure, likely, check), each with why; and how many files have none at all."""
        dates, places = gap_rows()
        items = snap().items
        return {"dates": gaps.grouped(dates), "places": gaps.grouped(places),
                "missing": {"date": sum(1 for i in items if not i.date), "place": sum(1 for i in items if i.lat is None)}}

    def todo_counts():
        """The counts the To do page ranks (todo.py), each from what its own page keeps; a source that fails is
        left out (and logged), the others still shown."""
        counts, items = {}, snap().items
        def part(name, work):
            try:
                counts[name] = work()
            except Exception:  # noqa: BLE001 - one source failing leaves the rest of the list
                log.exception("todo: %s", name)
        def coverage():
            rings = {r["key"]: r for r in snap().coverage()}
            return {k: (rings[k]["count"], sum(p["count"] for p in rings[k]["parts"])) for k in ("date", "gps") if k in rings}
        part("coverage", coverage)
        def gap_counts():
            dates, places = gap_rows()
            return {what: {level: g["files"] for level, g in gaps.grouped(rows).items()} for what, rows in (("dates", dates), ("places", places))}
        part("gaps", gap_counts)
        def face_counts():
            o = json.loads(kept_people())
            groups = sorted(({"key": g["key"], "faces": (g["named"] or 0) + (g["suggested"] or 0), "face": g["faces"][0] if g["faces"] else None}
                             for g in o["groups"]), key=lambda g: -g["faces"])
            suggested = sum(p["suggested"] or 0 for p in o["people"])
            # Named, of every face a person may be named on: the named ones, and those waiting (in a group of no
            # one, suggested for someone, alone); strangers and faces put aside are not waiting.
            waiting = sum(g["faces"] for g in groups) + suggested + o["alone"]
            return {"groups": groups, "named": o["named"], "faces": o["named"] + waiting, "suggested": suggested,
                    "people": {p["key"]: p for p in o["people"]}}
        part("faces", face_counts)
        def from_index(c):
            out = {"dupes": dupes.tabs(c), "maybes": len(addfaces.maybes(c, "", 1000)), "names_tidy": len(people.tidy_names(c))}
            t = trash.listing(c)
            out["trash"] = {"files": t["count"], "size": gb(t["bytes"])}
            per = videopeople.counts(c)
            names = dict(c.execute("SELECT id, name FROM people WHERE name != ''").fetchall())
            out["videos"] = [{"key": f"p{p}", "name": names.get(p, ""), "videos": n} for p, n in sorted(per.items(), key=lambda x: -x[1]) if names.get(p)]
            tree.ensure(c)
            out["tree"] = {"missing": len(notyet.overview(c)["people"]), "checks": len(treecheck.checks(tree.Tree(c))),
                           "people": c.execute("SELECT COUNT(*) FROM people WHERE name != '' AND kind NOT IN ('friend', 'figure')").fetchone()[0]}
            return out
        try:
            counts.update(people_call(from_index))
        except Exception:  # noqa: BLE001
            log.exception("todo: index")
        people_by_key = counts.get("faces", {}).pop("people", {})
        for v in counts.get("videos", []):
            faces_of = people_by_key.get(v["key"], {}).get("faces") or []
            v["face"] = faces_of[0] if faces_of else None
        part("found", lambda: len(kept_found().groups))
        def to_write():
            w = kept_write_plan()
            return {"files": w["totals"]["files"], "stop": sum(1 for c in w["clashes"] if c["level"] == "stop")}
        part("write", to_write)

        def early():
            s = snap()
            c = connection()
            try:
                x = browse.extras(c, s)
            finally:
                c.close()
            files = sorted({f for ids in ages.before_birth(kept_births(), s.items, x.people).values() for f in ids})
            return {"files": len(files), "ids": files[:300]}
        part("before_birth", early)
        def placeless():
            by_folder = collections.defaultdict(lambda: [0, 0])
            for i in items:
                if i.kind in ("photo", "video"):
                    by_folder[i.folder][0] += 1
                    by_folder[i.folder][1] += i.lat is not None
            none = [n for n, placed in by_folder.values() if not placed]
            return {"folders": len(none), "files": sum(none)} if none else None
        part("placeless_folders", placeless)
        return counts

    def make_todo():
        started = time.monotonic()
        counts = todo_counts()
        return {"tasks": todo.tasks(counts), "summary": todo.summary(counts), "seconds": round(time.monotonic() - started, 2)}

    kept_todo = guard.Kept(make_todo, 120, key=lambda: (written(), id(snap())))

    @api.get("/todo", tags=["Library"])
    def todo_list():
        """What to do next: every task left, ranked (todo.py), each with how many, where, and how far the library
        is; made again when the index changes (at most every 2 minutes otherwise)."""
        return kept_todo()

    @api.post("/gaps/fill", tags=["Library"])
    def gaps_fill(body: dict, who=Depends(gate.principal)):
        """{dates: [file ids], places: [file ids]}: sets what is suggested for them now, one change in the History.
        Those no longer suggested (filled meanwhile, or no longer alike) are left, and counted."""
        want_d = {int(x) for x in body.get("dates") or [] if isinstance(x, int) and not isinstance(x, bool)}
        want_p = {int(x) for x in body.get("places") or [] if isinstance(x, int) and not isinstance(x, bool)}
        if len(want_d) + len(want_p) > 20000:
            raise HTTPException(422, "At most 20,000 at once.")
        dates, places = gap_rows()
        d = [r for r in dates if r["id"] in want_d]
        p = [r for r in places if r["id"] in want_p]
        change = people_call(lambda c: gaps.fill(c, d, p, who.name))
        return {"dates": len(d), "places": len(p), "left": len(want_d) + len(want_p) - len(d) - len(p),
                "change": getattr(change, "change", None), "what": getattr(change, "what", "")}

    @api.post("/gaps/dismiss", tags=["Library"])
    def gaps_dismiss(body: dict, who=Depends(gate.principal)):
        """{files: [ids], what: date | place}: not these: not suggested again."""
        files = [int(x) for x in body.get("files") or [] if isinstance(x, int) and not isinstance(x, bool)]
        n = people_call(lambda c: gaps.dismiss(c, files, str(body.get("what") or ""), who.name))
        return {"files": n}

    @api.get("/videos/{file_id}/faces", tags=["People"])
    def video_faces(file_id: int):
        """A video's faces, one row per person (videopeople.faces_in): each with its faces, the seconds it is seen
        at, who it is if named, and the people named in the photos it looks most like, to pick from."""
        found = people_call(lambda c: videopeople.faces_in(c, file_id))
        if found is None:
            raise HTTPException(404, "No such video.")
        return {"people": found, "learnt": people_call(videopeople.learnt_from)}

    @api.post("/videos/{file_id}/faces", tags=["People"])
    def video_faces_say(file_id: int, body: dict, who=Depends(gate.principal)):
        """{faces: [ids of this video], person: p12 | name: someone new | not_family | not_a_face}: these faces
        (one person's, in several frames) are them, or a stranger, or no face; one change in the History."""
        ids = sorted({int(x) for x in body.get("faces") or [] if isinstance(x, int) and not isinstance(x, bool)})[:600]
        person = str(body.get("person") or "")
        if person and not (person[0] == "p" and person[1:].isdigit()):
            raise HTTPException(422, "person: a person's key (p12).")
        if not ids:
            raise HTTPException(422, "faces: the faces of this video to name.")

        def work(c):
            mine = {r[0] for r in c.execute("SELECT id FROM faces WHERE file_id = ? AND t >= 0", (file_id,))}
            if not set(ids) <= mine:
                raise people.Refused("Those faces aren't this video's: reload it.")
            if body.get("not_family"):
                return people.not_family(c, f"f{ids[0]}", ids, who.name)
            if body.get("not_a_face"):
                return people.remove(c, f"f{ids[0]}", ids, who.name, not_a_face=True)
            return people.set_faces(c, ids, person, who.name, str(body.get("name") or ""))
        out = done(people_call(work))
        # The other videos are then guessed from these faces too: video_likely made again shortly (5 s).
        videopeople.soon(lambda: connection(job=True), log=log)
        return out

    @api.post("/photos/{file_id}/faces", tags=["People"])
    def photo_face_add(file_id: int, body: dict, who=Depends(gate.principal)):
        """{box, kind: face | unseen, person: p12 (who it is) or name (someone new)}: adds the face drawn (a
        face is looked for in the box again, as /look showed it), in the history."""
        box, kind = drawn(body)
        person = str(body.get("person") or "")
        if person and not (person[0] == "p" and person[1:].isdigit()):
            raise HTTPException(422, "person: a person's key (p12).")
        new_name = str(body.get("name") or "").strip()
        if kind == "unseen" and not person and not new_name:
            raise HTTPException(422, "Say who it is: a box with no face and no name tells nothing.")

        def work(c):
            if kind == "face":
                found = addfaces.look(c, settings.library, finder, file_id, box)
                if not found["face"]:
                    raise people.Refused("No face found in that box: draw it again around the face.")
                if found["same"]:
                    raise people.Refused(f"That face is there already ({found['same']['name'] or 'not named yet'}).")
                face, source = found["face"], "hand"
            elif kind == "box":
                face, source = addfaces.boxed(c, settings.library, file_id, box), "box"
            else:
                face, source = addfaces.unseen(c, settings.library, file_id, box), "unseen"
            key = people.add_face(c, file_id, face, source, who.name, person or None)
            try:
                os.remove(os.path.join(settings.face_cache, f"{key.face}.jpg"))  # an old picture of a reused id
            except FileNotFoundError:
                pass
            out = done(key)
            out["face"] = key.face
            if new_name:
                named = people.name(c, f"f{key.face}", new_name, "", who.name)
                out.update(key=str(named), named_change=getattr(named, "change", None))
            return out
        return people_call(work)

    @api.post("/faces/{face_id}/remove", tags=["People"])
    def face_take_away(face_id: int, body: dict | None = None, who=Depends(gate.principal)):
        """Takes a face off its photo: marked not a face (in the history, so it can be undone). {group: true}:
        the others of its group still to name too."""
        def work(c):
            key, ids = people.group_of(c, face_id) if (body or {}).get("group") else ("", [face_id])
            return people.remove(c, key or f"f{face_id}", ids, who.name, not_a_face=True)
        return done(people_call(work))

    @api.post("/faces/{face_id}/not-family", tags=["People"])
    def face_not_family(face_id: int, body: dict | None = None, who=Depends(gate.principal)):
        """Someone not of the family (in the background, a stranger): out of the faces to name, kept as a face.
        {group: true}: the others of its group still to name too."""
        def work(c):
            key, ids = people.group_of(c, face_id) if (body or {}).get("group") else ("", [face_id])
            return people.not_family(c, key or f"f{face_id}", ids, who.name)
        return done(people_call(work))

    @api.post("/faces/{face_id}/who", tags=["People"])
    def face_who(face_id: int, body: dict, who=Depends(gate.principal)):
        """{person: p12 | name: someone new}: this one face is them (taken from whoever it was given to)."""
        person = str(body.get("person") or "")
        if person and not (person[0] == "p" and person[1:].isdigit()):
            raise HTTPException(422, "person: a person's key (p12).")
        return done(people_call(lambda c: people.set_face(c, face_id, person, who.name, str(body.get("name") or ""))))

    @api.get("/faces/{face_id}/like", tags=["People"])
    def face_like(face_id: int):
        """The named people this face looks most like (not the one it is given to)."""
        def work(c):
            row = c.execute("SELECT vector, person_id FROM faces WHERE id = ?", (face_id,)).fetchone()
            if not row or not row["vector"] or len(row["vector"]) != 1024:
                return []
            vector = np.frombuffer(row["vector"], np.float16).astype(np.float32)
            return [p for p in people.look_alike(c, vector, 4) if p["key"] != f"p{row['person_id']}"][:3]
        return people_call(work)

    @api.get("/maybes", tags=["People"])
    def maybe_list(answer: str = "", limit: int = 200):
        """The faces the finder wasn't sure of, kept aside to be asked: not asked yet ('' ), face, or no."""
        return people_call(lambda c: addfaces.maybes(c, answer if answer in ("face", "no") else "", min(max(limit, 1), 1000)))

    @api.get("/maybes/{maybe_id}.jpg", tags=["People"])
    def maybe_picture(maybe_id: int):
        data = people_call(lambda c: addfaces.picture(c, maybe_id))
        if data is None:
            raise HTTPException(404, "No such maybe face.")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @api.post("/maybes/{maybe_id}", tags=["People"])
    def maybe_answer(maybe_id: int, body: dict, who=Depends(gate.principal)):
        """{answer: face | no | ''}: a face (it is added to the photo), not one, or ask again."""
        return people_call(lambda c: addfaces.answer(c, maybe_id, str(body.get("answer") or ""), who.name))

    def tree_call(work):
        c = connection()
        try:
            tree.ensure(c)
            people.ensure(c)
            return work(c)
        except (tree.Refused, people.Refused) as error:
            raise HTTPException(409, str(error)) from error
        except (tree.Unreachable, tree.Changed) as error:
            raise HTTPException(502, str(error)) from error
        finally:
            c.close()

    adding = threading.Lock()  # one person added to the family tree at a time, from this app

    def faces_by_tree_id(c):
        """Gramps id: the linked person's key and clearest face."""
        out = {}
        for r in c.execute("SELECT p.id, p.gramps_id, (SELECT fa.id FROM faces fa WHERE fa.person_id = p.id "
                           "ORDER BY fa.score * MIN(fa.size_px, 256) DESC LIMIT 1) AS face FROM people p "
                           "WHERE p.gramps_id != ''"):
            out[r["gramps_id"]] = {"key": f"p{r['id']}", "face": r["face"]}
        return out

    @api.get("/tree", tags=["Family tree"])
    def family_tree():
        """The copy of the family tree: everyone with their relations, and who of them has photos here."""
        def work(c):
            linked = faces_by_tree_id(c)
            known = tree.Tree(c)
            return {**tree.status(c), "ready": family is not None, "url": tree_url, "every": tree.EVERY,
                    "places": sorted({name for _, name in tree.places(c).values()}, key=str.lower),
                    "people": [{**p, **linked.get(p["id"], {})} for p in known.chart()], "families": known.family_list()}
        return tree_call(work)

    @api.get("/tree/{gramps_id}", tags=["Family tree"])
    def family_tree_person(gramps_id: str):
        """Everything the tree says of one person, and their photos' key here if linked."""
        def work(c):
            known = tree.Tree(c)
            person = known.get(gramps_id)
            if not person:
                raise HTTPException(404, f"No {gramps_id} in the family tree.")
            return {**known.detail(person), **faces_by_tree_id(c).get(gramps_id, {})}
        return tree_call(work)

    def need_family():
        if family is None:
            raise HTTPException(503, "photoindex has no account in the family tree (PHOTOINDEX_GRAMPS_PASSWORD).")
        return family

    @api.post("/tree-sync", tags=["Family tree"])
    def family_tree_sync():
        """Copies the family tree again now."""
        client = need_family()
        return tree_call(lambda c: tree.sync(c, client, log))

    @api.post("/tree-add", tags=["Family tree"])
    def family_tree_add(body: dict, who=Depends(gate.principal)):
        """{given, surname, nickname, sex: M|F|U, birth: {year, month, day, mod: ''|about|before|after}, birth_place,
        alive, death, death_place, occupation, note, links: [{relation: child, of: [one or two Gramps ids], kind},
        {relation: parent|spouse|sibling, of, type (spouse)}], answers: {link: family picked when asked},
        confirm, seen: the steps the page showed, link: a person or group key}.

        Without confirm, says what would be done (steps, warnings) or asks which family (question). With
        confirm, copies the tree again and plans again: a different plan (someone changed the tree meanwhile)
        is shown again rather than added. Then adds the person, copies the tree, and links the faces (link)."""
        client = need_family()
        link = person_key(str(body["link"])) if body.get("link") else None

        def answer(planned, **more):
            return {"steps": planned["steps"], "warnings": planned["warnings"], "question": planned["question"],
                    "done": False, **more}

        def work(c):
            if not body.get("confirm"):
                try:
                    planned = tree.plan(tree.Tree(c), body)
                except tree.Taken as taken:
                    return {"steps": [], "warnings": [], "question": None, "done": False, "taken": taken.who,
                            "problem": str(taken)}
                return answer(planned)
            if not adding.acquire(timeout=30):
                raise tree.Refused("Someone else is adding to the family tree right now: try again in a moment.")
            try:
                tree.sync(c, client, log)  # as it is now, not as it was when the page checked
                known = tree.Tree(c)
                planned = tree.plan(known, body)
                if planned["question"] or planned["steps"] != body.get("seen"):
                    return answer(planned, changed=not planned["question"])
                gramps_id = tree.add(client, known, body, tree.places(c))
                log.info("family tree: %s added %s (%s)", who.name, gramps_id,
                         ", ".join(f"{x['relation']} of {x['of']}" for x in planned["work"]["spec"]["links"]) or "no link")
                tree.sync(c, client, log)
            finally:
                adding.release()
            key = None
            if link:
                fresh, spec = tree.Tree(c), planned["work"]["spec"]
                made = fresh.get(gramps_id)  # not in the copy yet: named from the form until the next one
                key = people.name(c, link, "", gramps_id, who.name,
                                  fresh.name(made) if made else tree.display(spec["given"], spec["surname"]))
            return {**answer(planned), "done": True, "gramps_id": gramps_id, "key": key and str(key),
                    "change": getattr(key, "change", None)}
        return tree_call(work)

    @api.post("/tree-unlink", tags=["Family tree"])
    def family_tree_unlink(body: dict, who=Depends(gate.principal)):
        """{person: a Gramps id, family: a Gramps family id, confirm, seen}: takes them out of that family (a
        line of the drawing). Without confirm, says what it would do; with it, does it if the plan made again
        now is the same."""
        client = need_family()
        person, family = str(body.get("person") or ""), str(body.get("family") or "")

        def answer(planned, **more):
            return {"steps": planned["steps"], "warnings": [], "question": None, "done": False, **more}

        def work(c):
            if not body.get("confirm"):
                return answer(tree.plan_unlink(tree.Tree(c), person, family))
            if not adding.acquire(timeout=30):
                raise tree.Refused("Someone else is changing the family tree right now: try again in a moment.")
            try:
                tree.sync(c, client, log)
                known = tree.Tree(c)
                planned = tree.plan_unlink(known, person, family)
                if planned["steps"] != body.get("seen"):
                    return answer(planned, changed=True)
                tree.unlink(client, known, person, family)
                log.info("family tree: %s took %s out of %s", who.name, person, family)
                tree.sync(c, client, log)
            finally:
                adding.release()
            return {**answer(planned), "done": True}
        return tree_call(work)

    @api.post("/tree-link", tags=["Family tree"])
    def family_tree_link(body: dict, who=Depends(gate.principal)):
        """{from: a Gramps id, relation: child|parent|spouse|sibling, to: a Gramps id (or two, for child), kind,
        type, answers, confirm, seen}: from is the <relation> of to, as a line drawn between them. Without
        confirm, says what it would do; with it, does it if the plan made again now is the same."""
        client = need_family()
        source = str(body.get("from") or "")
        to = body.get("to")
        links = [{"relation": body.get("relation"), "of": to if isinstance(to, list) else str(to or ""),
                  "kind": body.get("kind"), "type": body.get("type")}]

        def answer(planned, **more):
            return {"steps": planned["steps"], "warnings": planned["warnings"], "question": planned["question"],
                    "done": False, **more}

        def work(c):
            if not body.get("confirm"):
                return answer(tree.plan_link(tree.Tree(c), source, links, body.get("answers")))
            if not adding.acquire(timeout=30):
                raise tree.Refused("Someone else is changing the family tree right now: try again in a moment.")
            try:
                tree.sync(c, client, log)
                known = tree.Tree(c)
                planned = tree.plan_link(known, source, links, body.get("answers"))
                if planned["question"] or planned["steps"] != body.get("seen"):
                    return answer(planned, changed=not planned["question"])
                tree.link(client, known, source, links, body.get("answers"))
                log.info("family tree: %s linked %s as %s of %s", who.name, source, body.get("relation"), to)
                tree.sync(c, client, log)
            finally:
                adding.release()
            return {**answer(planned), "done": True}
        return tree_call(work)

    @api.get("/tree-file", tags=["Family tree"])
    def family_tree_file():
        """The whole family tree as a text file to change in any editor and import back (treefile.HEADER)."""
        client = need_family()
        text = tree_call(lambda c: treefile.export(treefile.read(client)))
        return Response(text.encode(), media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="family-tree.txt"',
                                 "Cache-Control": "no-store"})

    @api.post("/tree-file/check", tags=["Family tree"])
    def family_tree_file_check(body: dict):
        """{text}: what importing it would do (steps, warnings, problems with their lines, fingerprint). Nothing
        is changed."""
        client = need_family()
        text = str(body.get("text") or "")
        planned = tree_call(lambda c: treefile.plan(treefile.read(client), text))
        return {k: planned[k] for k in ("steps", "warnings", "problems", "fingerprint", "people", "families")}

    @api.post("/tree-file/apply", tags=["Family tree"])
    def family_tree_file_apply(body: dict, who=Depends(gate.principal)):
        """{text, fingerprint: from check}: imports it, if Gramps read again gives the same plan; then copies the
        tree again."""
        client = need_family()

        def work(c):
            if not adding.acquire(timeout=30):
                raise tree.Refused("Someone else is changing the family tree right now: try again in a moment.")
            try:
                done = treefile.apply(client, str(body.get("text") or ""), str(body.get("fingerprint") or ""))
                log.info("family tree: %s imported a file (%d changes)", who.name, len(done["done"]))
                tree.sync(c, client, log)
            finally:
                adding.release()
            return done
        return tree_call(work)

    @api.get("/tree-edit/{gramps_id}", tags=["Family tree"])
    def family_tree_read(gramps_id: str):
        """Someone as Gramps has them now, for the form."""
        client = need_family()
        return tree_call(lambda c: {"form": tree.read_person(client, gramps_id)["form"]})

    @api.post("/tree-edit/{gramps_id}", tags=["Family tree"])
    def family_tree_edit(gramps_id: str, body: dict, who=Depends(gate.principal)):
        """The form of tree-add for someone already in the tree: their facts changed, relations added. Without
        confirm, says what would change; with confirm (and seen: the steps the page showed), saves it, if the
        plan made again from Gramps as it is now is still the same."""
        client = need_family()

        def answer(planned, **more):
            return {"steps": planned["steps"], "warnings": planned["warnings"], "question": planned["question"],
                    "done": False, **more}

        def work(c):
            if not body.get("confirm"):
                return answer(tree.plan_edit(client, tree.Tree(c), gramps_id, body))
            if not adding.acquire(timeout=30):
                raise tree.Refused("Someone else is changing the family tree right now: try again in a moment.")
            try:
                tree.sync(c, client, log)
                known = tree.Tree(c)
                planned = tree.plan_edit(client, known, gramps_id, body)
                if planned["question"] or planned["steps"] != body.get("seen"):
                    return answer(planned, changed=not planned["question"])
                tree.edit(client, known, gramps_id, body, tree.places(c))
                log.info("family tree: %s changed %s (%d changes)", who.name, gramps_id, len(planned["steps"]))
                tree.sync(c, client, log)
            finally:
                adding.release()
            return {**answer(planned), "done": True, "gramps_id": gramps_id}
        return tree_call(work)

    @api.post("/people/{key}/confirm", tags=["People"])
    def person_confirm(key: str, who=Depends(gate.principal)):
        """Makes every suggested face of the person theirs."""
        key = person_key(key)
        return done(people_call(lambda c: people.confirm(c, key, who.name)))

    @api.post("/people/{key}/remove", tags=["People"])
    def person_remove(key: str, body: dict, who=Depends(gate.principal)):
        """{faces: [ids], not_a_face: bool}: the faces aren't this person (or aren't faces). {all: true, not_family:
        true} on a group: all its faces are someone not of the family (strangers in the background), never asked."""
        key = person_key(key)
        if body.get("all") is True and body.get("not_family"):
            return done(people_call(lambda c: people.not_family(c, key, people.group_faces(c, key), who.name)))
        ids = body.get("faces") or []
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise HTTPException(422, "faces: a list of face ids.")
        if body.get("not_family"):
            return done(people_call(lambda c: people.not_family(c, key, ids, who.name)))
        return done(people_call(lambda c: people.remove(c, key, ids, who.name, bool(body.get("not_a_face")))))

    @api.post("/people/from-tree", tags=["People"])
    def person_from_tree(body: dict, who=Depends(gate.principal)):
        """{gramps_id}: the person here for someone of the family tree (linked; made with the tree's name when
        there is none yet), to name a face as them."""
        return done(people_call(lambda c: people.from_tree(c, body.get("gramps_id"), who.name)))

    @api.get("/tree-kin", tags=["Family tree"])
    def family_tree_kin(ids: str = ""):
        """ids: Gramps ids (at most 12, the people of a photo): what the tree says each pair are to each other,
        [{a, b, word, text}] (Fatima is Salma's mother)."""
        wanted = [i for i in ids.split(",") if i][:12]
        def work(c):
            t = tree.Tree(c)
            kin = t.kinship(wanted)
            return {"kin": kin, "groups": t.kin_groups(kin)}
        return people_call(work)

    @api.get("/tree-names", tags=["Family tree"])
    def family_tree_names():
        """Everyone of the family tree, with their years and the person here linked to them (key), if any: to name
        a face as someone the photos don't have yet."""
        def work(c):
            linked = faces_by_tree_id(c)
            known = tree.Tree(c)
            return {"people": [{"id": p["gramps_id"], "name": known.name(p), "about": known.about(p),
                                "key": linked.get(p["gramps_id"], {}).get("key")}
                               for p in known.people.values() if known.name(p)]}
        return people_call(work)

    @api.post("/people-merge", tags=["People"])
    def person_merge(body: dict, who=Depends(gate.principal)):
        """{keys: [...], into: one of them}: one person with all their faces."""
        keys = [person_key(str(k)) for k in body.get("keys") or []]
        into = person_key(str(body.get("into") or ""))
        sure = body.get("sure") is True
        return done(people_call(lambda c: people.merge(c, keys, into, who.name, sure)))

    @api.get("/people-changes", tags=["People"])
    def people_changes(limit: int = 50):
        """The last changes to people, newest first: what, who, when, undone or not."""
        return {"changes": people_call(lambda c: people.history(c, min(max(limit, 1), 500)))}

    @api.post("/people-changes/{change_id}/undo", tags=["People"])
    def people_undo(change_id: int, who=Depends(gate.principal)):
        """Puts back what the change found, if nothing changed those people since."""
        out = people_call(lambda c: people.undo(c, change_id, who.name))
        log.info("people: %s undid change %s", who.name, change_id)
        repair()  # it may have been a photo said to be filtered
        return out

    @api.post("/people-regroup", tags=["People"])
    def people_regroup():
        """Groups the faces again now (about a minute; waits while lab2 is too hot). Names are kept."""
        if not grouping.acquire(blocking=False):
            raise HTTPException(409, "The faces are being grouped already.")
        try:
            heat_gate = thermal.Gate(settings.temperature_file or None, settings.pause_at, settings.resume_at)
            def work(c):
                out = people.cluster(c, gate=heat_gate, should_stop=stop.is_set)
                if out is not None:
                    out["videos"] = videopeople.refresh(c, heat_gate, stop.is_set)
                return out
            return people_call(work, job=True)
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
    async def face(request: Request, face_id: int):
        made = await off_loop(read_made, os.path.join(settings.face_cache, f"{int(face_id)}.jpg"))
        if made:
            return picture(request, made, "image/jpeg")
        return await run_in_threadpool(face_made, face_id)

    def face_made(face_id: int):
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

    @app.exception_handler(sqlite3.OperationalError)
    async def database_error(request: Request, exc: sqlite3.OperationalError):
        if guard.stopped(exc):  # its budget ran out (guard.budget): rolled back, said plainly
            log.warning("stopped after its budget: %s %s", request.method, request.url.path)
            return JSONResponse({"detail": guard.TOO_LONG}, status_code=503)
        log.error("database error on %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse({"detail": "The index could not be read just now: try again in a moment."}, status_code=503)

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
