"""ffmpeg's part: a DVR block made seekable, a stretch of it copied or made
into a video every phone plays, a picture of it, one past frame.

A video is the DVR's own H.265, copied, or H.264 High in 4:2:0 and TV range
(the cameras send full range, which some players show washed out). The index
is at the front (+faststart) so it plays while it loads. No sound: one camera
sends none and the other only noise (measured 2026-12-25). Nothing about where
it comes from unless asked: no global or stream tags, no encoder name, no
creation time, no SEI (an encoder writes its name and settings there, and the
DVR its own things).

The iGPU encodes when it can (VAAPI, the same Intel chip Frigate decodes
with), else the CPU, on two threads: lab2 runs hot (docs/cameras.md)."""

import asyncio
import logging
import os
import struct
import tempfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

log = logging.getLogger("camclips.media")

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"

# What a video can be made as; the pictures as measured, kbit/s of each in jobs.py's estimates.
QUALITIES = ("original", "full", "hd", "sd")
WIDTHS = {"hd": 1920, "sd": 640}

# Nothing about where the file comes from, in the container or the stream.
CLEAN = ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
         # The MP4's "compressor name" is the stream's encoder tag: a blank one,
         # because ffmpeg takes an empty value as unset and puts its own name back.
         "-metadata:s:v:0", "encoder= "]
# SEI messages: where H.264 and H.265 keep them.
NO_SEI = {"h264": ["-bsf:v", "filter_units=remove_types=6"],
          "hevc": ["-bsf:v", "filter_units=remove_types=39|40"]}


def _tags(tags: dict[str, str] | None) -> list[str]:
    """What the person asked the file to say (jobs.py): nothing by default."""
    return [arg for key, value in (tags or {}).items() for arg in ("-metadata", f"{key}={value}")]


class MediaError(Exception):
    """ffmpeg failed; the text says what, for the person (the log has ffmpeg's own words)."""


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Info:
    width: int
    height: int
    duration: float
    codec: str


@dataclass(frozen=True)
class Encoder:
    name: str  # "vaapi", "vaapi-lp", "cpu"
    label: str  # for the status page


ENCODERS = {
    "vaapi": Encoder("vaapi", "Intel iGPU (VAAPI)"),
    "vaapi-lp": Encoder("vaapi-lp", "Intel iGPU (VAAPI, low power)"),
    "cpu": Encoder("cpu", "CPU (x264, 2 threads)"),
}


async def run(args: list[str], *, cancelled: Callable[[], bool] = lambda: False,
              progress: Callable[[float], None] | None = None, timeout: float = 3600) -> str:
    """Runs ffmpeg or ffprobe; its stdout. progress(seconds of output written)
    when given (ffmpeg's -progress on stdout). MediaError with the end of
    its stderr when it fails; Cancelled when cancelled() becomes true."""
    proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out: list[str] = []

    async def read_stdout():
        assert proc.stdout
        async for raw in proc.stdout:
            line = raw.decode(errors="replace").strip()
            if progress and line.startswith("out_time_us="):
                value = line.split("=", 1)[1]
                if value.lstrip("-").isdigit() and int(value) > 0:
                    progress(int(value) / 1e6)
            elif not progress:
                out.append(line)

    async def read_stderr() -> bytes:
        assert proc.stderr
        return await proc.stderr.read()

    async def watch():
        while proc.returncode is None:
            if cancelled():
                proc.kill()
                return
            await asyncio.sleep(0.4)

    watcher = asyncio.create_task(watch())
    try:
        _, err = await asyncio.wait_for(asyncio.gather(read_stdout(), read_stderr()), timeout)
        await proc.wait()
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise MediaError("ffmpeg took too long and was stopped.") from exc
    finally:
        watcher.cancel()
    if cancelled():
        raise Cancelled
    if proc.returncode != 0:
        tail = err.decode(errors="replace").strip().splitlines()[-6:]
        raise MediaError(" / ".join(tail) or f"ffmpeg ended with {proc.returncode}")
    return "\n".join(out)


async def probe(path: Path) -> Info:
    text = await run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_name,width,height:format=duration",
                      "-select_streams", "v:0",
                      "-of", "default=noprint_wrappers=1", str(path)], timeout=120)
    width = height = 0
    duration = 0.0
    codec = ""
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key == "width" and value.isdigit() and not width:
            width = int(value)
        elif key == "height" and value.isdigit() and not height:
            height = int(value)
        elif key == "codec_name":
            codec = value
        elif key == "duration":
            try:
                duration = float(value)
            except ValueError:
                pass
    if not width or not height:
        raise MediaError("The recording has no picture.")
    return Info(width, height, duration, codec)


async def frames_in(path: Path) -> int:
    """How many pictures an MP4 says it holds (its index: nothing is decoded)."""
    text = await run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames",
                      "-of", "default=noprint_wrappers=1:nokey=1", str(path)], timeout=60)
    return int(text) if text.strip().isdigit() else 0


async def make_seekable(raw: Path, out: Path, cancelled: Callable[[], bool]) -> None:
    """The DVR's MPEG-PS block → Matroska, streams copied (a few seconds for
    a gigabyte). ffmpeg seeks a PS by guessing from its byte rate and lands
    on grey frames; in Matroska it lands on the second."""
    await run([FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-fflags", "+genpts",
               "-i", str(raw), "-map", "0:v:0", "-c", "copy", "-f", "matroska", str(out)],
              cancelled=cancelled, timeout=900)


def _size(info: Info, quality: str) -> tuple[int, int]:
    """The camera's own size for "full", else at most as wide as the quality,
    the same shape, even sides; a picture within 1% of 16:9 (the rooftop's
    2960x1664) becomes exactly 1920x1080 or 640x360, sizes every phone expects."""
    most = WIDTHS.get(quality, info.width)
    if info.width > most and abs(info.width / info.height - 16 / 9) < 0.016:
        return most, most * 9 // 16
    if info.width <= most:
        width, height = info.width, info.height
    else:
        width, height = most, round(info.height * most / info.width)
    return width - width % 2, height - height % 2


def _encode_args(encoder: str, device: str, src: Path, start: float, length: float, info: Info,
                 dest: Path, quality: str = "hd") -> list[str]:
    width, height = _size(info, quality)
    head = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-nostats", "-progress", "pipe:1"]
    tail = ["-map", "0:v:0", "-an", "-g", "40", *CLEAN, *NO_SEI["h264"], "-movflags", "+faststart",
            "-f", "mp4", str(dest)]
    # Said on the CPU's output only: on the iGPU these make ffmpeg ask its
    # scaler for a colour conversion lab2's chip doesn't do (ENOSYS), and
    # scale_vaapi's out_range=tv already marks it TV range.
    colour = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    seek = ["-ss", f"{start:.3f}", "-t", f"{length:.3f}"]
    # Level 4.1 is what old phones take; the cameras' full sizes are beyond it.
    level = [] if width > 1920 else ["-level", "4.1"]
    if encoder.startswith("vaapi"):
        rates = {"full": ["-rc_mode", "CQP", "-qp", "26"],
                 "hd": ["-rc_mode", "VBR", "-b:v", "3M", "-maxrate", "6M", "-bufsize", "10M"],
                 "sd": ["-rc_mode", "VBR", "-b:v", "400k", "-maxrate", "800k", "-bufsize", "1600k"]}[quality]
        return [*head, "-init_hw_device", f"vaapi=gpu:{device}", "-hwaccel", "vaapi", "-hwaccel_device", "gpu",
                "-hwaccel_output_format", "vaapi", *seek, "-i", str(src),
                "-vf", f"scale_vaapi=w={width}:h={height}:format=nv12:out_range=tv",
                "-c:v", "h264_vaapi", "-profile:v", "high", *level, "-sei", "0",
                *(["-low_power", "1"] if encoder == "vaapi-lp" else []), *rates, *tail]
    most = {"full": ["-maxrate", "12M", "-bufsize", "24M"], "hd": ["-maxrate", "6M", "-bufsize", "10M"],
            "sd": ["-maxrate", "800k", "-bufsize", "1600k"]}[quality]
    return [*head, "-threads", "2", *seek, "-i", str(src),
            "-vf", f"scale={width}:{height}:in_range=pc:out_range=tv:flags=bicubic,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", *most,
            "-profile:v", "high", *level, "-x264-params", "threads=2", *colour, *tail]


async def pick_encoder(device: str) -> Encoder:
    """The first that makes a real H.264 file out of a test picture: the
    iGPU, its low-power mode, else the CPU."""
    with tempfile.TemporaryDirectory(prefix="camclips-") as folder:
        src = Path(folder) / "test.mkv"
        await run([FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                   "testsrc2=size=1280x720:rate=20:duration=1", "-c:v", "libx264", "-pix_fmt", "yuvj420p", str(src)], timeout=60)
        info = Info(1280, 720, 1.0, "h264")
        candidates = ["vaapi", "vaapi-lp"] if device and os.path.exists(device) else []
        for name in candidates:
            dest = Path(folder) / f"{name}.mp4"
            try:
                await run(_encode_args(name, device, src, 0, 1, info, dest), timeout=60)
                if dest.stat().st_size > 1000 and (await probe(dest)).width == 1280:
                    return ENCODERS[name]
            except (MediaError, OSError) as exc:
                log.info("encoder %s doesn't work here: %s", name, exc)
    return ENCODERS["cpu"]


async def encode(encoder: Encoder, device: str, src: Path, start: float, length: float, dest: Path,
                 progress: Callable[[float], None], cancelled: Callable[[], bool], quality: str = "hd") -> None:
    info = await probe(src)
    await run(_encode_args(encoder.name, device, src, start, length, info, dest, quality), cancelled=cancelled,
              progress=progress, timeout=max(600, length * 6))


def _copied(codec: str) -> list[str]:
    # hvc1: the name Apple's players want for H.265 (ffmpeg's own is hev1).
    return ["-c", "copy", *(["-tag:v", "hvc1"] if codec == "hevc" else []), *CLEAN, *NO_SEI.get(codec, [])]


async def cut(src: Path, start: float, length: float, dest: Path, progress: Callable[[float], None],
              cancelled: Callable[[], bool]) -> None:
    """The stretch as the DVR recorded it, nothing encoded again: it starts on
    the key frame before `start` (they are a second apart)."""
    info = await probe(src)
    # `start` is between two key frames: what is before it is counted in, so the end is right.
    await run([FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-nostats", "-progress", "pipe:1",
               "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src), "-map", "0:v:0", "-an",
               *_copied(info.codec), "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", "-f", "mp4",
               str(dest)], cancelled=cancelled, progress=progress, timeout=1800)


async def join(parts: list[Path], dest: Path, cancelled: Callable[[], bool],
               tags: dict[str, str] | None = None) -> None:
    """Parts made by encode() or cut() (same size and codec, each starting on
    a key frame), one after another, without encoding again."""
    codec = (await probe(parts[0])).codec
    listing = dest.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
    try:
        await run([FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                   "-i", str(listing), "-map", "0:v:0", "-an", *_copied(codec), *_tags(tags),
                   "-movflags", "+faststart", "-f", "mp4", str(dest)], cancelled=cancelled, timeout=1800)
    finally:
        listing.unlink(missing_ok=True)


async def poster(video: Path, dest: Path) -> None:
    """A small picture of the video, from its first second, for the list."""
    await run([FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-ss", "0.5", "-i", str(video),
               "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "5", str(dest)], timeout=60)


def reach(source: str) -> list[str]:
    """The options for reading the DVR's RTSP, which a file (the tests') doesn't take. Only the pictures, and
    a short look at them before starting: half a second sooner than ffmpeg's own way (measured 2026-12-25)."""
    if not source.startswith("rtsp://"):
        return []
    return ["-rtsp_transport", "tcp", "-timeout", "8000000", "-allowed_media_types", "video",
            "-analyzeduration", "300000", "-probesize", "2000000"]


async def frame(url: str, width: int | None = 640, png: bool = False) -> bytes:
    """One frame from an RTSP playback address, as JPEG or PNG; width None: the camera's own size."""
    # The rooftop's 2960x1664 is 0.4% off 16:9: at a smaller size it is made exact, as in the videos.
    scale = ["-vf", f"scale={width}:{width * 9 // 16}:flags=bicubic"] if width else []
    kind = ["-c:v", "png"] if png else ["-c:v", "mjpeg", "-q:v", "2" if width is None or width > 640 else "4"]
    proc = await asyncio.create_subprocess_exec(
        FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", *reach(url), "-i", url, "-frames:v", "1", *scale,
        "-map_metadata", "-1", "-flags:v", "+bitexact", *kind, "-f", "image2pipe", "pipe:1",
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 20)
    except TimeoutError as exc:
        raise MediaError("The DVR didn't send a frame in time.") from exc
    finally:
        # Too late, or the page asked for another moment since.
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode != 0 or not out.startswith(b"\x89PNG" if png else b"\xff\xd8"):
        raise MediaError(" / ".join(err.decode(errors="replace").strip().splitlines()[-3:]) or "no frame")
    return out


def with_exif(picture: bytes, taken: datetime, camera: str, note: str = "") -> bytes:
    """A JPEG or PNG that says when (its local time, and its time zone) and by which camera it was taken."""
    when = taken.strftime("%Y:%m:%d %H:%M:%S").encode() + b"\0"
    name = camera.encode("ascii", "replace") + b"\0"
    about = f"{camera}. {note}".encode("ascii", "replace") + b"\0" if note else name
    zone = (taken.strftime("%:z") if taken.tzinfo else "").encode() + b"\0"
    dates = 3 if taken.tzinfo else 1
    # A little-endian TIFF: IFD0 (description, model, date, → Exif IFD), the Exif IFD (date taken), the texts.
    texts, at = b"", 8 + 2 + 4 * 12 + 4 + 2 + dates * 12 + 4

    def text(tag: int, value: bytes) -> bytes:
        nonlocal texts
        if len(value) <= 4:
            return struct.pack("<HHI4s", tag, 2, len(value), value)
        entry = struct.pack("<HHII", tag, 2, len(value), at + len(texts))
        texts += value + b"\0" * (len(value) % 2)
        return entry

    main = [text(0x010E, about), text(0x0110, name), text(0x0132, when),
            struct.pack("<HHII", 0x8769, 4, 1, 8 + 2 + 4 * 12 + 4)]
    tiff = (b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", 4) + b"".join(main) + struct.pack("<I", 0)
            + struct.pack("<H", dates) + text(0x9003, when)
            + (text(0x9010, zone) + text(0x9011, zone) if dates == 3 else b"") + struct.pack("<I", 0))
    tiff += texts
    if picture.startswith(b"\x89PNG"):
        chunk = b"eXIf" + tiff
        end = 8 + 25  # the signature and IHDR
        return picture[:end] + struct.pack(">I", len(tiff)) + chunk + struct.pack(">I", zlib.crc32(chunk)) + picture[end:]
    body = b"Exif\0\0" + tiff
    return picture[:2] + b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body + picture[2:]
