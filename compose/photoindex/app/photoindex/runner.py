"""One run: scan, read tags, hash, scrub, back up the index. One at a time
(a lock file), each step resumable: a run that stops halfway leaves every
finished file recorded, and the next run goes on from there."""

import fcntl
import json
import logging
import os
import time

from . import changes, db, exif, faces, hashing, metadata, models, notices, people, play, scan, scrub, similar, thermal, vision, filtered, taken, videopeople, sexguess, turns, words

log = logging.getLogger("photoindex")


class Busy(RuntimeError):
    pass


STEP_LABELS = {"scan": "Finding new and changed files", "tags": "Reading tags", "hash": "Hashing",
               "vision": "Fingerprints and faces", "similar": "Listing duplicates", "people": "Grouping faces", "faces": "Face pictures", "scrub": "Damage check",
               "thumbs": "Thumbnails", "looks": "Describing what photos show", "play": "Video copies to play", "backup": "Saving a copy of the index"}


class Progress:
    """Writes a run's phase and counts to the runs table, at most every 2 s."""

    def __init__(self, connection, run_id):
        self.connection, self.run_id, self._last = connection, run_id, 0.0

    def phase(self, name, total=0, bytes_total=0):
        self.connection.execute("UPDATE runs SET phase = ?, done = 0, total = ?, bytes_done = 0, bytes_total = ? "
                                "WHERE id = ?", (name, total, bytes_total, self.run_id))
        log.info("phase %s: %s files", name, total)

    def __call__(self, done, total, bytes_done=0, bytes_total=0, force=False):
        moment = time.monotonic()
        if force or moment - self._last >= 2 or done == total:
            self._last = moment
            self.connection.execute("UPDATE runs SET done = ?, total = ?, bytes_done = ?, bytes_total = ? "
                                    "WHERE id = ?", (done, total, bytes_done, bytes_total, self.run_id))

    def paused(self, degrees):
        self.connection.execute("UPDATE runs SET paused = ? WHERE id = ?",
                                (f"{degrees:.0f} °C" if degrees is not None else None, self.run_id))
        if degrees is not None:
            log.info("paused at %.0f °C", degrees)


def _vision(connection, settings, gate, progress, should_stop):
    waiting = vision.pending(connection)
    if not waiting:
        return {"pictures": 0}
    try:
        copies = models.Copies(settings.models, settings.threads)
        faces = models.Faces(settings.models, settings.threads)
    except models.Missing as error:
        log.warning("fingerprints and faces skipped: %s", error)
        return {"skipped": str(error)}
    progress.phase("vision", len(waiting))
    return vision.process(connection, copies, faces, settings.library, gate, progress, should_stop)


def run(settings, should_stop=None, notify=notices.send):
    os.makedirs(os.path.dirname(settings.lock), exist_ok=True)
    lock = open(settings.lock, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        lock.close()
        raise Busy("another run is going on") from error
    connection = db.connect(settings.database)
    started = time.monotonic()
    started_at = time.time()
    # This run holds the lock, so any other run still marked running was killed (a restart) and is stopped.
    connection.execute("UPDATE runs SET status = 'stopped', phase = NULL, finished = COALESCE(finished, ?) "
                       "WHERE status = 'running'", (db.now(),))
    run_id = connection.execute("INSERT INTO runs (started, status) VALUES (?, 'running')", (db.now(),)).lastrowid
    progress = Progress(connection, run_id)
    def step():
        row = connection.execute("SELECT phase, done, total FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not row or not row["phase"]:
            return None
        label = STEP_LABELS.get(row["phase"], row["phase"])
        return f"{label}: {row['done']:,} of the {row['total']:,} files left when this run started"

    watch = notices.HeatWatch(settings.pause_at, settings.resume_at, step, notify)

    def paused(degrees):
        progress.paused(degrees)
        watch(degrees)

    gate = thermal.Gate(settings.temperature_file or None, settings.pause_at, settings.resume_at, on_pause=paused)
    detail = {}
    status = "failed"
    try:
        first_build = connection.execute("SELECT value FROM settings WHERE key = 'built'").fetchone() is None
        progress.phase("scan")
        try:
            detail["scan"] = dict(scan.reconcile(connection, settings.library, settings.gone_ratio_limit))
        except scan.Refused as error:
            detail["refused"] = str(error)
            notices.refused(connection, str(error), notify)
            status = "refused"
            return detail
        notices.recovered(connection, notify)
        with exif.ExifTool() as tool:
            progress.phase("tags", len(metadata.pending(connection)))
            detail["tags"] = metadata.read(connection, tool, settings.library, progress, should_stop, gate)
            waiting = hashing.pending(connection)
            progress.phase("hash", len(waiting), sum(row["size"] for row in waiting))
            detail["hash"] = hashing.hash_files(connection, tool, settings.library, gate, progress, should_stop)
        detail["pictures"] = changes.clear_stale(connection, settings.thumb_cache, settings.face_cache)
        if not (should_stop and should_stop()):
            detail["vision"] = _vision(connection, settings, gate, progress, should_stop)
            changes.clear_stale(connection, settings.thumb_cache, settings.face_cache)
        if not (should_stop and should_stop()):
            progress.phase("similar")
            detail["similar"] = dict(similar.rebuild(connection))
        if not (should_stop and should_stop()):
            progress.phase("people")
            detail["people"] = people.cluster(connection, gate, should_stop, log, force=False)
            if not (should_stop and should_stop()):
                detail["video_people"] = videopeople.refresh(connection, gate, should_stop, log, force=False)
        if not (should_stop and should_stop()):
            detail["faces"] = faces.prepare_crops(connection, settings.library, settings.face_cache, gate, progress,
                                                  should_stop, log)
        if not (should_stop and should_stop()):
            detail["thumbs"] = faces.prepare_thumbnails(connection, settings.library, settings.thumb_cache, gate, progress,
                                                        should_stop, log)
        if not (should_stop and should_stop()):
            progress.phase("filters")
            detail["filters"] = filtered.detect(connection, settings.thumb_cache, gate, should_stop)
            detail["places_written"] = taken.check_written(connection)
        if not (should_stop and should_stop()):
            try:
                looks = models.Looks(settings.models, words.THREADS)
            except models.Missing as error:
                detail["looks"] = {"skipped": str(error)}
            else:
                detail["looks"] = words.describe(connection, settings.thumb_cache, looks, gate, should_stop, progress, log)
                # Which way up the new photos are (turns.py): a guess to look at, never turned by itself here.
                try:
                    turn_model = turns.Model(settings.models)
                except models.Missing as error:
                    detail["turns"] = {"skipped": str(error)}
                else:
                    detail["turns"] = turns.guess_new(connection, settings.thumb_cache, looks, turn_model, gate, should_stop, progress, log)
                # Woman or man, for the people named here and not in the tree (sexguess.py): from their faces.
                try:
                    judge = sexguess.Judge(looks, models.Words(settings.models, words.THREADS))
                except models.Missing as error:
                    detail["sex"] = {"skipped": str(error)}
                else:
                    detail["sex"] = sexguess.guess(connection, settings.library, settings.face_cache, judge, gate, should_stop, log)
        if not (should_stop and should_stop()):
            copies = play.Copies(os.path.join(os.path.dirname(settings.thumb_cache), "play"), temperature=gate.temperature,
                                 pause_at=settings.pause_at, resume_at=settings.resume_at)
            detail["play"] = play.prepare(connection, settings.library, copies, gate, progress, should_stop, log)
        vision_done = "skipped" in detail.get("vision", {}) or not vision.pending(connection)
        complete = not hashing.pending(connection) and not metadata.pending(connection) and vision_done
        if complete and not (should_stop and should_stop()):
            progress.phase("scrub")
            counts, findings = scrub.scrub(connection, settings.library, settings.scrub_bytes,
                                           settings.scrub_min_age_days, gate, progress, should_stop)
            detail["scrub"] = counts
            notices.findings(findings, notify)
        # Stopped (a restart, a shutdown) is never done, even with every file indexed: the steps after the
        # files (thumbnails, the damage check) didn't run, and "built" must mean all of it ran.
        stopped = bool(should_stop and should_stop())
        if complete and first_build and not stopped:
            connection.execute("INSERT OR REPLACE INTO settings VALUES ('built', ?)", (db.now(),))
            notices.built(connection, time.monotonic() - started, gate.paused_seconds, notify)
        if not stopped:
            changes.seen_by_run(connection, started_at)
        progress.phase("backup")
        detail["backup"] = db.backup(connection, settings.backups)
        status = "done" if complete and not stopped else "stopped"
        notices._set(connection, "crashed", None)
        return detail
    except Exception as error:
        log.exception("run failed")
        detail["error"] = f"{type(error).__name__}: {error}"
        notices.crashed(connection, error, notify)
        raise
    finally:
        detail["paused_seconds"] = gate.paused_seconds
        connection.execute("UPDATE runs SET finished = ?, status = ?, phase = NULL, paused = NULL, detail = ? "
                           "WHERE id = ?", (db.now(), status, json.dumps(detail), run_id))
        try:
            db.analyze(connection)  # the tables' sizes as they are now, for the web's queries (db.analyze)
        except Exception:  # noqa: BLE001 - never fails a run
            log.exception("analyze")
        connection.close()
        lock.close()
