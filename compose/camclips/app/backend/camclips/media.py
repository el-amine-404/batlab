"""ffmpeg's part: a DVR block made seekable, a stretch of it made into a
video every phone plays, a picture of it, one past frame.

The video: H.264 High at most 1920 wide, 4:2:0 in TV range (the cameras send
full range, which some players show washed out), AAC at 48 kHz (the cameras'
G.711 at 8 kHz isn't allowed in MP4), the index at the front (+faststart) so
it plays while it loads. Nothing about where it comes from: no global or
stream tags, no encoder name, no creation time, no SEI (an encoder writes
its name and settings there).

The iGPU encodes when it can (VAAPI, the same Intel chip Frigate decodes
with), else the CPU, on two threads: lab2 runs hot (docs/cameras.md)."""

import asyncio
import logging
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("camclips.media")

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
MAX_WIDTH = 1920

# Nothing about where the file comes from, in the container or the stream.
CLEAN = ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
         "-flags:a", "+bitexact",
         # The MP4's "compressor name" is the stream's encoder tag: a blank one,
         # because ffmpeg takes an empty value as unset and puts its own name back.
         "-metadata:s:v:0", "encoder= ", "-metadata:s:a:0", "encoder= ",
         "-bsf:v", "filter_units=remove_types=6"]


class MediaError(Exception):
    """ffmpeg failed; the text says what, for the person (the log has ffmpeg's own words)."""


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Info:
    width: int
    height: int
    duration: float
    audio: bool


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
    text = await run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                      "-of", "default=noprint_wrappers=1", str(path)], timeout=120)
    width = height = 0
    duration = 0.0
    audio = False
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key == "width" and value.isdigit() and not width:
            width = int(value)
        elif key == "height" and value.isdigit() and not height:
            height = int(value)
        elif key == "codec_type" and value == "audio":
            audio = True
        elif key == "duration":
            try:
                duration = float(value)
            except ValueError:
                pass
    if not width or not height:
        raise MediaError("The recording has no picture.")
    return Info(width, height, duration, audio)


async def make_seekable(raw: Path, out: Path, cancelled: Callable[[], bool]) -> None:
    """The DVR's MPEG-PS block → Matroska, streams copied (a few seconds for
    a gigabyte). ffmpeg seeks a PS by guessing from its byte rate and lands
    on grey frames; in Matroska it lands on the second."""
    await run([FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-fflags", "+genpts",
               "-i", str(raw), "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-f", "matroska", str(out)],
              cancelled=cancelled, timeout=900)


def _size(info: Info) -> tuple[int, int]:
    """At most MAX_WIDTH wide, the same shape, even sides; a picture within
    1% of 16:9 (the rooftop's 2960x1664) becomes exactly 1920x1080, the size
    every phone expects."""
    if info.width > MAX_WIDTH and abs(info.width / info.height - 16 / 9) < 0.016:
        return MAX_WIDTH, 1080
    if info.width <= MAX_WIDTH:
        width, height = info.width, info.height
    else:
        width, height = MAX_WIDTH, round(info.height * MAX_WIDTH / info.width)
    return width - width % 2, height - height % 2


def _encode_args(encoder: str, device: str, src: Path, start: float, length: float, info: Info,
                 dest: Path) -> list[str]:
    width, height = _size(info)
    head = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-nostats", "-progress", "pipe:1"]
    tail = ["-map", "0:v:0", "-map", "0:a:0?", "-c:a", "aac", "-ar", "48000", "-ac", "1", "-b:a", "64k",
            "-g", "40", *CLEAN, "-movflags", "+faststart", "-f", "mp4", str(dest)]
    # Said on the CPU's output only: on the iGPU these make ffmpeg ask its
    # scaler for a colour conversion lab2's chip doesn't do (ENOSYS), and
    # scale_vaapi's out_range=tv already marks it TV range.
    colour = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    seek = ["-ss", f"{start:.3f}", "-t", f"{length:.3f}"]
    if encoder.startswith("vaapi"):
        return [*head, "-init_hw_device", f"vaapi=gpu:{device}", "-hwaccel", "vaapi", "-hwaccel_device", "gpu",
                "-hwaccel_output_format", "vaapi", *seek, "-i", str(src),
                "-vf", f"scale_vaapi=w={width}:h={height}:format=nv12:out_range=tv",
                "-c:v", "h264_vaapi", "-profile:v", "high", "-level", "4.1", "-sei", "0",
                *(["-low_power", "1"] if encoder == "vaapi-lp" else []),
                "-rc_mode", "VBR", "-b:v", "5M", "-maxrate", "7M", "-bufsize", "10M", *tail]
    return [*head, "-threads", "2", *seek, "-i", str(src),
            "-vf", f"scale={width}:{height}:in_range=pc:out_range=tv:flags=bicubic,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-maxrate", "7M", "-bufsize", "10M",
            "-profile:v", "high", "-level", "4.1", "-x264-params", "threads=2", *colour, *tail]


async def pick_encoder(device: str) -> Encoder:
    """The first that makes a real H.264 file out of a test picture: the
    iGPU, its low-power mode, else the CPU."""
    with tempfile.TemporaryDirectory(prefix="camclips-") as folder:
        src = Path(folder) / "test.mkv"
        await run([FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                   "testsrc2=size=1280x720:rate=20:duration=1", "-f", "lavfi", "-i",
                   "sine=frequency=440:sample_rate=8000:duration=1", "-c:v", "libx264", "-pix_fmt", "yuvj420p",
                   "-c:a", "pcm_mulaw", str(src)], timeout=60)
        info = Info(1280, 720, 1.0, True)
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
                 progress: Callable[[float], None], cancelled: Callable[[], bool]) -> None:
    info = await probe(src)
    await run(_encode_args(encoder.name, device, src, start, length, info, dest), cancelled=cancelled,
              progress=progress, timeout=max(600, length * 6))


async def join(parts: list[Path], dest: Path, cancelled: Callable[[], bool]) -> None:
    """Parts made by encode() (same size and codec, each starting on a key
    frame), one after another, without encoding again."""
    listing = dest.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
    try:
        await run([FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                   "-i", str(listing), "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", *CLEAN,
                   "-movflags", "+faststart", "-f", "mp4", str(dest)], cancelled=cancelled, timeout=900)
    finally:
        listing.unlink(missing_ok=True)


async def poster(video: Path, dest: Path) -> None:
    """A small picture of the video, from its first second, for the list."""
    await run([FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-ss", "0.5", "-i", str(video),
               "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "5", str(dest)], timeout=60)


async def frame(url: str, width: int = 640) -> bytes:
    """One frame from an RTSP playback address, as JPEG."""
    proc = await asyncio.create_subprocess_exec(
        FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-rtsp_transport", "tcp", "-timeout", "8000000",
        "-i", url, "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", "-f", "image2pipe", "-c:v", "mjpeg",
        "pipe:1", stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 20)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise MediaError("The DVR didn't send a frame in time.") from exc
    if proc.returncode != 0 or not out.startswith(b"\xff\xd8"):
        raise MediaError(" / ".join(err.decode(errors="replace").strip().splitlines()[-3:]) or "no frame")
    return out

