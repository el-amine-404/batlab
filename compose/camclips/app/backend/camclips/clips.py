"""The videos made: a row each (db.py, clips) and two files in clips_dir,
<id>.mp4 and <id>.jpg (its picture); an H.265 one may have a third,
<id>.watch.mp4, converted for browsers that can't play it. They go after
keep_days, and the oldest first when they take more than clips_bytes.

A shared one has a long random code: its link (/s/<code>) needs no account
and ends with the video."""

import logging
import secrets
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("camclips.clips")


@dataclass(frozen=True)
class Clip:
    id: str
    camera: str
    file_name: str
    start_at: float
    end_at: float
    duration: float
    size: int
    width: int
    height: int
    skipped: float
    created_at: float
    created_by: str | None
    quality: str = "hd"
    codec: str = "h264"
    downloads: int = 0
    share: str | None = None
    watch_size: int = 0


class Clips:
    def __init__(self, db, folder: Path, keep_days: int, max_bytes: int):
        self._db = db
        self.folder = folder
        self.keep_days = keep_days
        self.max_bytes = max_bytes
        folder.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex[:16]

    def video(self, clip_id: str) -> Path:
        return self.folder / f"{clip_id}.mp4"

    def watch(self, clip_id: str) -> Path:
        return self.folder / f"{clip_id}.watch.mp4"

    def picture(self, clip_id: str) -> Path:
        return self.folder / f"{clip_id}.jpg"

    def add(self, clip: Clip) -> None:
        self._db.run("INSERT INTO clips (id, camera, file_name, start_at, end_at, duration, size, width, height, "
                     "skipped, created_at, created_by, quality, codec) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (clip.id, clip.camera, clip.file_name, clip.start_at, clip.end_at, clip.duration, clip.size,
                      clip.width, clip.height, clip.skipped, clip.created_at, clip.created_by,
                      clip.quality, clip.codec))

    def all(self) -> list[Clip]:
        return [Clip(**dict(r)) for r in self._db.all("SELECT * FROM clips ORDER BY created_at DESC")]

    def get(self, clip_id: str) -> Clip | None:
        row = self._db.one("SELECT * FROM clips WHERE id = ?", (clip_id,))
        return Clip(**dict(row)) if row else None

    def shared(self, code: str) -> Clip | None:
        row = self._db.one("SELECT * FROM clips WHERE share = ?", (code,)) if code else None
        return Clip(**dict(row)) if row else None

    def make_link(self, clip_id: str) -> str:
        """The video's share code, made the first time."""
        self._db.run("UPDATE clips SET share = ? WHERE id = ? AND share IS NULL", (secrets.token_urlsafe(24), clip_id))
        return self.get(clip_id).share

    def end_link(self, clip_id: str) -> None:
        self._db.run("UPDATE clips SET share = NULL WHERE id = ?", (clip_id,))

    def downloaded(self, clip_id: str) -> None:
        self._db.run("UPDATE clips SET downloads = downloads + 1 WHERE id = ?", (clip_id,))

    def watchable(self, clip_id: str, size: int) -> None:
        self._db.run("UPDATE clips SET watch_size = ? WHERE id = ?", (size, clip_id))

    def delete(self, clip_id: str) -> bool:
        self.video(clip_id).unlink(missing_ok=True)
        self.watch(clip_id).unlink(missing_ok=True)
        self.picture(clip_id).unlink(missing_ok=True)
        return self._db.run("DELETE FROM clips WHERE id = ?", (clip_id,)) > 0

    def expires_at(self, clip: Clip) -> float:
        return clip.created_at + self.keep_days * 86400

    def used(self) -> int:
        return sum(c.size + c.watch_size for c in self.all())

    def tidy(self) -> int:
        """Removes what is too old, then the oldest while too much is kept,
        and files with no row (a crash between the two); how many went."""
        gone = 0
        now = time.time()
        clips = self.all()
        for clip in clips:
            if self.expires_at(clip) < now or not self.video(clip.id).exists():
                gone += self.delete(clip.id)
        kept = [c for c in self.all()]
        total = sum(c.size + c.watch_size for c in kept)
        for clip in reversed(kept):  # oldest first
            if total <= self.max_bytes:
                break
            total -= clip.size + clip.watch_size
            gone += self.delete(clip.id)
        known = {c.id for c in self.all()}
        for path in self.folder.iterdir():
            if path.name.split(".")[0] not in known and path.suffix in (".mp4", ".jpg", ".part"):
                path.unlink(missing_ok=True)
        if gone:
            log.info("removed %d old video(s)", gone)
        return gone

    def move_from(self, old: Path) -> None:
        """The videos kept in another folder before (state_dir/clips until 1.1.0)."""
        if old == self.folder or not old.is_dir():
            return
        for path in sorted(old.iterdir()):
            if path.suffix in (".mp4", ".jpg"):
                shutil.move(path, self.folder / path.name)
        shutil.rmtree(old, ignore_errors=True)

    def free(self) -> int:
        return shutil.disk_usage(self.folder).free
