"""Videos in the page.

The file itself is sent when the browser says it can play it (it is asked with the video's exact codec:
iPhone videos are HEVC, which Safari plays and most other browsers don't), in ranges, so it starts at once and
can be skipped through without being downloaded whole.

Else a copy it can play is made on lab2 once, then kept: H.264 and AAC in MP4, 1080 lines at most, its index at
the start (it starts at once too), HDR mapped to normal colours. It is made on the graphics chip when there is
one (VAAPI: lab2's Intel UHD 620 decodes HEVC and encodes H.264, at a few watts), else on two CPU threads at
the lowest priority. One copy is made at a time; above pause_at °C it is paused (SIGSTOP) until resume_at.
The copies are kept in cache/play, at most MOST_BYTES, the least recently watched going first."""

import json
import logging
import os
import signal
import subprocess
import threading
import time

log = logging.getLogger(__name__)

MOST_BYTES = int(float(os.environ.get("PHOTOINDEX_PLAY_CACHE_GB", "20")) * 1e9)
DEVICE = "/dev/dri/renderD128"
SHORT_SIDE = 1080
H264_PROFILE = {"Baseline": 0x42, "Constrained Baseline": 0x42, "Main": 0x4D, "Extended": 0x58, "High": 0x64,
                "High 10": 0x6E, "High 4:2:2": 0x7A, "High 4:4:4 Predictive": 0xF4}
HDR = ("arib-std-b67", "smpte2084")


def probe(path, timeout=30):
    """ffprobe's JSON for the file: its streams (with side data: rotation, Dolby Vision) and its format."""
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path],
                         capture_output=True, text=True, timeout=timeout)
    try:
        return json.loads(out.stdout or "{}")
    except json.JSONDecodeError:
        return {}


def _streams(info):
    streams = info.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return video, audio


def codecs(info):
    """The type a browser is asked about (video/mp4; codecs="hvc1.2.4.L150.B0, mp4a.40.2"), or ""."""
    video, audio = _streams(info)
    if not video:
        return ""
    name, tag = video.get("codec_name"), (video.get("codec_tag_string") or "").lower()
    level = int(video.get("level") or 0)
    if name == "hevc":
        main10 = "10" in str(video.get("profile") or "")
        box = tag if tag in ("hvc1", "hev1", "dvh1") else "hvc1"
        if box == "dvh1":
            box = "hvc1"  # Dolby Vision 8.4 on an HEVC base: a player of HEVC plays the base
        part = f"{box}.{2 if main10 else 1}.{4 if main10 else 6}.L{level or 120}.B0"
    elif name == "h264":
        part = f"avc1.{H264_PROFILE.get(str(video.get('profile')), 0x64):02X}00{level or 40:02X}"
    elif name == "av1":
        part = "av01.0.08M.08"
    elif name == "vp9":
        part = "vp09.00.10.08"
    else:
        return ""
    if audio:
        sound = {"aac": "mp4a.40.2", "mp3": "mp4a.69", "opus": "opus", "ac3": "ac-3", "eac3": "ec-3", "alac": "alac",
                 "flac": "flac"}.get(audio.get("codec_name"))
        if sound is None:
            return ""
        part += f", {sound}"
    container = "video/webm" if name == "vp9" and info.get("format", {}).get("format_name", "").startswith("matroska") else "video/mp4"
    return f'{container}; codecs="{part}"'


def mime(path):
    return {".mov": "video/quicktime", ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska",
            ".avi": "video/x-msvideo", ".3gp": "video/3gpp", ".mts": "video/mp2t", ".m2ts": "video/mp2t"}.get(
                os.path.splitext(path)[1].lower(), "application/octet-stream")


def _rate(video):
    """Frames a second, from 30000/1001 or 120/1; 0 when not said."""
    for key in ("avg_frame_rate", "r_frame_rate"):
        top, _, bottom = str(video.get(key) or "").partition("/")
        try:
            rate = float(top) / float(bottom or 1)
        except (ValueError, ZeroDivisionError):
            continue
        if rate > 0:
            return rate
    return 0.0


def commands(path, out, info, device=None):
    """The ways to make the copy, the coolest first: decoded on the graphics chip (and fewer frames kept there),
    shrunk and its colours mapped on the CPU, encoded on the chip; else all on the CPU. Lab2's UHD 620 with the
    free Intel driver decodes and encodes but can't scale (no video processing), so the shrinking is the CPU's.
    The copy keeps the file's turn as a tag (no turning here), at most 30 frames a second (slow motion is kept
    as 120 frames a second of 4K: four times the work for nothing a browser shows), the short side 1080 at
    most. HLG is made for ordinary screens: its colours are only converted; PQ (HDR10, Dolby Vision 8.1) is
    tone mapped. device: the chip (DEVICE by default)."""
    device = DEVICE if device is None else device
    video, audio = _streams(info)
    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    if width >= height:
        size = f"-2:{min(SHORT_SIDE, height or SHORT_SIDE)}"
    else:
        size = f"{min(SHORT_SIDE, width or SHORT_SIDE)}:-2"
    transfer = video.get("color_transfer")
    deep = "10" in str(video.get("pix_fmt") or "") or "10" in str(video.get("profile") or "")
    fps = "fps=30," if _rate(video) > 31 else ""
    if transfer == "smpte2084":
        colours = "zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"
    elif transfer in HDR or video.get("color_primaries") == "bt2020":
        colours = "zscale=t=bt709:p=bt709:m=bt709:r=tv,"
    else:
        colours = ""
    shrink = f"scale={size}:flags=bicubic"
    sound = ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "160k", "-ac", "2"] if audio else ["-an"]
    end = ["-map_metadata", "-1", "-movflags", "+faststart", "-f", "mp4", "-progress", "pipe:1", "-nostats", "-y", out]
    ways = []
    if device and os.access(device, os.R_OK | os.W_OK):
        ways.append(["ffmpeg", "-v", "error", "-noautorotate", "-vaapi_device", device, "-hwaccel", "vaapi", "-hwaccel_device", device,
                     "-hwaccel_output_format", "vaapi", "-i", path, "-map", "0:v:0",
                     "-vf", f"{fps}hwdownload,format={'p010le' if deep else 'nv12'},{shrink},{colours}format=nv12,hwupload",
                     "-c:v", "h264_vaapi", "-qp", "28", *sound, *end])  # the free driver: constant quality only (~11 Mbit/s at 1080p)
    ways.append(["ffmpeg", "-v", "error", "-noautorotate", "-threads", "2", "-i", path, "-map", "0:v:0",
                 "-vf", f"{fps}{shrink},{colours}format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                 "-crf", "23", "-threads", "2", *sound, *end])
    return ways


class Copies:
    """The copies a browser can play: made one at a time in the background, kept within MOST_BYTES."""

    def __init__(self, folder, temperature=None, pause_at=90.0, resume_at=86.0, most_bytes=MOST_BYTES, run=subprocess.Popen):
        self.folder, self.temperature, self.pause_at, self.resume_at = folder, temperature, pause_at, resume_at
        self.most_bytes, self._run = most_bytes, run
        self.lock = threading.Lock()
        self.state = {}  # file_id: {state: waiting | making | paused | ready | failed, progress, problem}
        self.queue = []
        self.worker = None

    def name(self, file_id, stamp):
        return os.path.join(self.folder, f"{int(file_id)}-{stamp}.mp4")

    def ready(self, file_id, stamp):
        """The copy's path when made (and marked as just watched), else None."""
        path = self.name(file_id, stamp)
        if os.path.exists(path):
            try:
                os.utime(path)
            except OSError:
                pass
            return path
        return None

    def ask(self, file_id, stamp, path, info):
        """Asks for the copy (once): its state."""
        with self.lock:
            if self.ready(file_id, stamp):
                return {"state": "ready", "progress": 1}
            now = self.state.get(file_id)
            if now and now["state"] in ("waiting", "making", "paused"):
                return {**now, "ahead": max(0, next((i for i, q in enumerate(self.queue) if q[0] == file_id), 0))}
            if now and now["state"] == "failed" and time.time() - now.get("at", 0) < 600:
                return now
            self.state[file_id] = {"state": "waiting", "progress": 0}
            self.queue.append((file_id, stamp, path, info))
            if not self.worker or not self.worker.is_alive():
                self.worker = threading.Thread(target=self._work, name="play-copies", daemon=True)
                self.worker.start()
            return {**self.state[file_id], "ahead": len(self.queue) - 1}

    def _work(self):
        while True:
            with self.lock:
                if not self.queue:
                    return
                file_id, stamp, path, info = self.queue.pop(0)
                self.state[file_id] = {"state": "making", "progress": 0}
            try:
                self._make(file_id, stamp, path, info)
                with self.lock:
                    self.state[file_id] = {"state": "ready", "progress": 1}
                self._trim()
            except Exception as error:  # noqa: BLE001 - said to the page, tried again in 10 minutes
                log.warning("play copy of %s: %s", file_id, error)
                with self.lock:
                    self.state[file_id] = {"state": "failed", "progress": 0, "problem": str(error)[:300], "at": time.time()}

    def _hot(self):
        return self.temperature() if self.temperature else None

    def _make(self, file_id, stamp, path, info):
        os.makedirs(self.folder, exist_ok=True)
        out = self.name(file_id, stamp)
        part = out + ".part"
        length = float((info.get("format") or {}).get("duration") or 0)
        problems = []
        for way in commands(path, part, info):
            way = [*way[:-1], part]
            process = self._run(["nice", "-n", "19", *way], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            watch = threading.Thread(target=self._cool, args=(process, file_id), daemon=True)
            watch.start()
            for line in process.stdout:
                key, _, value = line.strip().partition("=")
                if key == "out_time_us" and length and value.isdigit():
                    with self.lock:
                        now = self.state.get(file_id, {})
                        now["progress"] = min(0.99, int(value) / 1e6 / length)
            error = process.stderr.read()
            if process.wait() == 0 and os.path.exists(part) and os.path.getsize(part) > 0:
                os.replace(part, out)
                return
            problems.append((error.strip().splitlines() or ["ffmpeg failed"])[-1])
            try:
                os.remove(part)
            except OSError:
                pass
        raise RuntimeError("; ".join(problems))

    def _cool(self, process, file_id):
        """Pauses ffmpeg while lab2 is too hot, and lets it go on once cool again."""
        stopped = False
        while process.poll() is None:
            degrees = self._hot()
            if degrees is not None and not stopped and degrees > self.pause_at:
                process.send_signal(signal.SIGSTOP)
                stopped = True
                with self.lock:
                    self.state.setdefault(file_id, {})["state"] = "paused"
            elif stopped and (degrees is None or degrees <= self.resume_at):
                process.send_signal(signal.SIGCONT)
                stopped = False
                with self.lock:
                    self.state.setdefault(file_id, {})["state"] = "making"
            time.sleep(2)

    def _trim(self):
        """The least recently watched copies out, down to most_bytes."""
        try:
            files = [os.path.join(self.folder, n) for n in os.listdir(self.folder) if n.endswith(".mp4")]
        except OSError:
            return
        files = sorted(((os.stat(f).st_mtime, os.path.getsize(f), f) for f in files))
        total = sum(size for _, size, _ in files)
        for _, size, f in files:
            if total <= self.most_bytes:
                break
            try:
                os.remove(f)
                total -= size
            except OSError:
                pass


# ---- made ahead, in the nightly run ----------------------------------------------------------------------------

PREP_SECONDS = float(os.environ.get("PHOTOINDEX_PLAY_PREP_MINUTES", "90")) * 60
FULL = 0.85  # made ahead only while the copies take less than this share of most_bytes


def plays_as_stored(info, path):
    """True when every browser plays the file itself: H.264 (8-bit 4:2:0) in MP4 with AAC or MP3 sound (or
    none). HEVC (iPhones), 10-bit, MOV and AVI files get a copy: Firefox and Chrome on a laptop don't play them."""
    video, audio = _streams(info)
    if not video:
        return True  # nothing to play
    if os.path.splitext(path)[1].lower() not in (".mp4", ".m4v"):
        return False
    if video.get("codec_name") != "h264" or (video.get("pix_fmt") or "yuv420p") not in ("yuv420p", "yuvj420p"):
        return False
    return audio is None or audio.get("codec_name") in ("aac", "mp3")


def _used(folder):
    try:
        return sum(os.path.getsize(os.path.join(folder, n)) for n in os.listdir(folder) if n.endswith(".mp4"))
    except OSError:
        return 0


def status(connection, copies):
    """The videos and their copies for the browser: {videos, plays_as_stored, made, waiting, not_checked, bytes,
    most_bytes, folder}. What each needs is what the nightly run noted (needs.json); one not noted yet is counted
    as not checked."""
    rows = connection.execute("SELECT id, size, mtime_ns FROM files WHERE present = 1 AND kind = 'video'").fetchall()
    try:
        with open(os.path.join(copies.folder, "needs.json")) as f:
            notes = json.load(f)
    except (OSError, ValueError):
        notes = {}
    try:
        have = set(os.listdir(copies.folder))
    except OSError:
        have = set()
    out = {"videos": len(rows), "plays_as_stored": 0, "made": 0, "waiting": 0, "not_checked": 0, "bytes": _used(copies.folder),
           "most_bytes": copies.most_bytes, "folder": copies.folder}
    for file_id, size, mtime_ns in rows:
        stamp = f"{size}-{mtime_ns}"
        need = notes.get(f"{file_id}:{stamp}")
        if need is None:
            out["not_checked"] += 1
        elif not need:
            out["plays_as_stored"] += 1
        elif f"{int(file_id)}-{stamp}.mp4" in have:
            out["made"] += 1
        else:
            out["waiting"] += 1
    return out


def prepare(connection, library, copies, gate, progress, should_stop, log=log, seconds=PREP_SECONDS, probe_=probe):
    """Makes the copies of the videos that need one, newest first, for at most `seconds` of work a night (the
    rest in the next nights), while the copies take less than FULL of the space they may take; each paused
    while lab2 is too hot. What each video needs is noted once (needs.json, by its size and time)."""
    rows = connection.execute("SELECT f.id, f.path, f.size, f.mtime_ns FROM files f LEFT JOIN meta m ON m.file_id = f.id "
                              "WHERE f.present = 1 AND f.kind = 'video' ORDER BY COALESCE(m.date_taken, '') DESC, f.id DESC").fetchall()
    if not rows:
        return {"made": 0, "failed": 0, "left": 0, "checked": 0, "full": False}
    os.makedirs(copies.folder, exist_ok=True)
    notes_path = os.path.join(copies.folder, "needs.json")
    try:
        with open(notes_path) as f:
            notes = json.load(f)
    except (OSError, ValueError):
        notes = {}
    progress.phase("play", len(rows))
    started, made, failed, checked, full = time.monotonic(), 0, 0, 0, False
    waiting = []
    for i, row in enumerate(rows):
        if should_stop and should_stop():
            break
        stamp = f"{row['size']}-{row['mtime_ns']}"
        key = f"{row['id']}:{stamp}"
        if key not in notes:
            path = os.path.join(library, row["path"])
            try:
                notes[key] = not plays_as_stored(probe_(path), path)
            except (OSError, subprocess.SubprocessError):
                continue
            checked += 1
        if notes[key] and not os.path.exists(copies.name(row["id"], stamp)):
            waiting.append((row, stamp))
        progress(i + 1, len(rows))
    with open(notes_path + ".new", "w") as f:
        json.dump(notes, f)
    os.replace(notes_path + ".new", notes_path)
    progress.phase("play", len(waiting))
    for n, (row, stamp) in enumerate(waiting):
        if should_stop and should_stop() or time.monotonic() - started > seconds:
            break
        if _used(copies.folder) > FULL * copies.most_bytes:
            full = True
            break
        gate.wait(should_stop)
        path = os.path.join(library, row["path"])
        try:
            copies._make(row["id"], stamp, path, probe_(path))
            made += 1
        except Exception as error:  # noqa: BLE001 - one video that can't be copied doesn't stop the others
            failed += 1
            log.warning("play copy of %s ahead: %s", row["id"], str(error)[:200])
        progress(n + 1, len(waiting), force=True)
    left = len(waiting) - made - failed
    if full:
        log.info("play copies: the space for them is nearly full (%.0f GB): %d left", copies.most_bytes / 1e9, left)
    return {"made": made, "failed": failed, "left": max(0, left), "checked": checked, "full": full}
