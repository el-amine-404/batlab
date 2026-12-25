"""photoindex: the photo library's index (compose/photoindex/README.md).

    photoindex serve     the scheduler (a run each night at PHOTOINDEX_RUN_AT, and at
                         start until the first build is complete) and /api/status
    photoindex run       one run now
    photoindex status    the numbers, as JSON
"""

import argparse
import datetime
import json
import logging
import signal
import sys
import threading

from . import config, db, runner, server, stats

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


def serve(settings):
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    threading.Thread(target=server.serve, args=(settings, stop), daemon=True).start()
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
        except Exception:
            log.exception("the run failed; the next one is in an hour")
            if stop.wait(3600):
                break
    log.info("stopped")


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    parser = argparse.ArgumentParser(prog="photoindex")
    parser.add_argument("command", choices=["serve", "run", "status"], nargs="?", default="serve")
    args = parser.parse_args(argv)
    settings = config.load()
    if args.command == "serve":
        serve(settings)
    elif args.command == "run":
        print(json.dumps(runner.run(settings), indent=2, default=str))
    else:
        connection = db.connect(settings.database)
        print(json.dumps({"library": stats.library(connection), "runs": stats.last_runs(connection, 3)},
                         indent=2, default=str, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
