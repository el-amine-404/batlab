"""photoindex: the photo library's index (compose/photoindex/README.md).

    photoindex serve     the dashboard (web.py) and the scheduler beside it: a run each
                         night at PHOTOINDEX_RUN_AT, and at start until the first build
                         is complete
    photoindex run       one run now
    photoindex status    the numbers, as JSON
    photoindex dupes     the duplicate choices saved on the page and not carried out yet,
                         as JSON for the photo tools (core.py): what to keep, what to
                         delete, which tags to copy first. Changes nothing.
    photoindex people    groups the faces by person again (people.py); names given on the
                         page are kept
    photoindex maybe F   looks again, less strictly, at the photos whose path starts with F
                         for faces the finder wasn't sure of, and keeps them for the
                         Maybe a face? list (addfaces.py); changes no face
    photoindex borders   puts the town and region border files of <maps>/borders in
                         <maps>/borders.sqlite, for the map (borders.py)
"""

import argparse
import datetime
import json
import logging
import sys

from . import config, db, runner, stats

log = logging.getLogger("photoindex")


def next_run(run_at, now=None):
    now = now or datetime.datetime.now()
    hour, minute = (int(part) for part in run_at.split(":"))
    moment = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return moment if moment > now else moment + datetime.timedelta(days=1)


def built(settings):
    connection = db.connect(settings.database)
    try:
        return connection.execute("SELECT value FROM settings WHERE key = 'built'").fetchone() is not None
    finally:
        connection.close()


def loop(settings, stop):
    """Runs until stop is set: now while the first build isn't complete, then each night."""
    while not stop.is_set():
        if built(settings):
            moment = next_run(settings.run_at)
            log.info("next run at %s", moment.isoformat(timespec="minutes"))
            if stop.wait(max(1.0, (moment - datetime.datetime.now()).total_seconds())):
                break
        try:
            runner.run(settings, should_stop=stop.is_set)
        except runner.Busy:
            log.info("a run is already going on")
            if stop.wait(60):
                break
        except Exception:
            log.exception("the run failed; the next one is in an hour")
            if stop.wait(3600):
                break
    log.info("runs stopped")


def serve(settings):
    import uvicorn

    from .web import create_app
    uvicorn.run(create_app(settings), host="0.0.0.0", port=settings.port, log_level="warning",
                proxy_headers=True, forwarded_allow_ips="*", timeout_graceful_shutdown=115)


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    parser = argparse.ArgumentParser(prog="photoindex")
    parser.add_argument("command", choices=["serve", "run", "status", "dupes", "borders", "people", "maybe", "measure-videos", "import-turns"], nargs="?", default="serve")
    parser.add_argument("folder", nargs="?", default="")
    args = parser.parse_args(argv)
    settings = config.load()
    if args.command == "serve":
        serve(settings)
    elif args.command == "dupes":
        from . import dupes
        print(json.dumps(dupes.plan(db.connect(settings.database)), indent=2, ensure_ascii=False))
    elif args.command == "people":
        from . import people
        from . import videopeople
        connection = db.connect(settings.database)
        print(json.dumps({"groups": people.cluster(connection, log=log), "videos": videopeople.refresh(connection, log=log)}, indent=2))
    elif args.command == "import-turns":
        # One guess a line on stdin, numbers only (made on the laptop, turns.py):
        # [file_id, data_md5, [p0, p1, p2, p3], lying, qwen3-vl quarters or -1 or null]; then the sure ones are turned.
        from . import turns
        connection = db.connect(settings.database)
        known = dict(connection.execute("SELECT id, data_md5 FROM files WHERE present = 1").fetchall())
        rows, stale = [], 0
        for line in sys.stdin:
            if not line.strip():
                continue
            f, md5, p, lying, llm = json.loads(line)
            if known.get(f) != md5:
                stale += 1
                continue
            rows.append((f, md5, p, lying, llm))
        turns.store(connection, rows)
        print(json.dumps({"stored": len(rows), "stale": stale, **turns.turn_sure(connection)}))
    elif args.command == "measure-videos":
        from . import videopeople
        print(json.dumps(videopeople.measure(db.connect(settings.database)), indent=2))
    elif args.command == "maybe":
        from . import addfaces, thermal
        if not args.folder:
            parser.error("maybe: which folder (the start of the photos' paths in the library)")
        gate = thermal.Gate(settings.temperature_file or None, settings.pause_at, settings.resume_at)
        finder = addfaces.Finder(settings.models, min(settings.threads, 2))
        print(json.dumps(addfaces.scan(db.connect(settings.database), settings.library, finder, args.folder, gate=gate,
                                       log=log), indent=2))
    elif args.command == "borders":
        import os

        from . import borders
        print(json.dumps(borders.build(os.path.join(settings.maps, "borders"), os.path.join(settings.maps, "borders.sqlite")),
                         indent=2))
    elif args.command == "run":
        print(json.dumps(runner.run(settings), indent=2, default=str))
    else:
        connection = db.connect(settings.database)
        print(json.dumps({"library": stats.library(connection), "runs": stats.last_runs(connection, 3)},
                         indent=2, default=str, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
