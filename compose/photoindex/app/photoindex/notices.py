"""Discord cards, through Apprise, only for real events: the first build
finished, a file went bad on the disk, the scan refused to run (once, until
it runs again) or a run crashed (once per new error)."""

import logging
import os

from batlab_common import notify

from . import db

log = logging.getLogger("photoindex")
SENDER = "photoindex"
TAG = os.environ.get("PHOTOINDEX_NOTIFY_TAG", "alerts")
SHOWN = 10


def send(title, fields, kind="info"):
    if os.environ.get("PHOTOINDEX_NOTIFY", "1") == "0":
        log.info("notice (not sent): %s", title)
        return
    try:
        notify.deliver(SENDER, TAG, title, notify.fields_text(fields), kind,
                       fallback=os.environ.get("BATLAB_NOTIFY_FALLBACK", "").strip() or None)
    except notify.NotSent as error:
        log.warning("notice not sent (%s): %s", error, title)


def _size(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000


def _duration(seconds):
    hours, rest = divmod(int(seconds), 3600)
    return f"{hours} h {rest // 60} min" if hours else f"{rest // 60} min"


def built(connection, seconds, paused, send=send):
    one = lambda sql: connection.execute(sql).fetchone()[0]  # noqa: E731
    files = one("SELECT COUNT(*) FROM files WHERE present = 1")
    size = one("SELECT COALESCE(SUM(size), 0) FROM files WHERE present = 1")
    photos = one("SELECT COUNT(*) FROM files WHERE present = 1 AND kind = 'photo'")
    videos = one("SELECT COUNT(*) FROM files WHERE present = 1 AND kind = 'video'")
    fields = [("Files", f"{files:,} ({_size(size)}): {photos:,} photos, {videos:,} videos"),
              ("Took", _duration(seconds) + (f", of which {_duration(paused)} paused for heat" if paused else "")),
              ("From now on", "each night: moves and deletions, new or changed files, and 15 GB checked for bit rot")]
    send("Photo library index built", fields, "success")


def findings(found, send=send):
    if not found:
        return
    rot = [item for item in found if item[0] == "rot"]
    other = [item for item in found if item[0] != "rot"]
    if rot:
        lines = "\n".join(f"`{row['path']}`" for _, row, _ in rot[:SHOWN])
        more = f"\nand {len(rot) - SHOWN} more" if len(rot) > SHOWN else ""
        send(f"{len(rot)} photo file{'s' if len(rot) > 1 else ''} changed on the disk by themselves",
             [("Files", lines + more),
              ("Evidence", "read twice from the disk, both reads agree with each other and not with the hash taken "
                           "when the file was last written; the file was not written since"),
              ("What to do", "check the drive's health (smartctl -a /dev/sdb) and open the files")], "failure")
    if other:
        lines = "\n".join(f"`{row['path']}`: {why[:120]}" for _, row, why in other[:SHOWN])
        send("The data disk gave unstable or failed reads of photo files",
             [("Files", lines), ("What to do", "check the drive's health (smartctl -a /dev/sdb)")], "warning")


def refused(connection, why, send=send):
    if _get(connection, "refused"):
        return
    _set(connection, "refused", db.now())
    send("Photo index did not scan the library", [("Why", why), ("Nothing recorded", "no file was marked as moved "
         "or deleted; the scan runs again next night")], "warning")


def recovered(connection, send=send):
    if _get(connection, "refused"):
        _set(connection, "refused", None)
        send("Photo index scans the library again", [("Since", "this run")], "success")


def crashed(connection, error, send=send):
    text = f"{type(error).__name__}: {error}"[:500]
    if _get(connection, "crashed") == text:
        return
    _set(connection, "crashed", text)
    send("Photo index run failed", [("Error", text), ("Logs", "docker logs photoindex")], "failure")


def _get(connection, key):
    row = connection.execute("SELECT value FROM settings WHERE key = ?", (f"notice:{key}",)).fetchone()
    return row["value"] if row else None


def _set(connection, key, value):
    if value is None:
        connection.execute("DELETE FROM settings WHERE key = ?", (f"notice:{key}",))
    else:
        connection.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (f"notice:{key}", value))
