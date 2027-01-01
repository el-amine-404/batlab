"""Pictures out of photos and videos, turned as people see them.

Photos are decoded once at up to 1280 px on the long side (JPEG decodes
straight at that size); HEIC through pillow-heif. Videos give one frame
every max(5 s, length / 60), reached by seeking, at 480 px on the short side,
already turned by ffmpeg."""

import io
import json
import subprocess

from PIL import Image, ImageOps
import pillow_heif

pillow_heif.register_heif_opener()
Image.MAX_IMAGE_PIXELS = 300_000_000
LONG_SIDE = 1280
MAX_FRAMES = 60


def photo(path, long_side=LONG_SIDE):
    with Image.open(path) as image:
        if image.format == "JPEG":
            image.draft("RGB", (long_side, long_side))
        image = ImageOps.exif_transpose(image)
        image = image.convert("RGB")
    if max(image.size) > long_side:
        image.thumbnail((long_side, long_side), Image.LANCZOS)
    return image


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
                         capture_output=True, text=True, timeout=120)
    try:
        return float(json.loads(out.stdout)["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError):
        return None


def keyframes(path, timeout=120):
    """[(seconds, Image)] spread over the video: one every max(5 s, length / 60).

    Each frame is reached by seeking to the keyframe before that second, so
    only a little of the file is read: the library disk is slow (USB 2)."""
    length = duration(path) or 0
    every = max(5.0, length / MAX_FRAMES) if length else 5.0
    scale = "scale='if(gt(iw,ih),-2,480)':'if(gt(iw,ih),480,-2)'"
    frames, errors = [], []
    t = 0.0
    while t < max(length, 0.001) and len(frames) < MAX_FRAMES:
        process = subprocess.run(
            ["ffmpeg", "-v", "error", "-threads", "2", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
             "-vf", scale, "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, timeout=timeout)
        images = _split_png(process.stdout)
        if images:
            frames.append((round(t, 3), images[0]))
        elif process.returncode != 0:
            errors.append(process.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["ffmpeg failed"])
        t += every
    if not frames and errors:
        raise RuntimeError(errors[0][0][:300])
    return frames


def frame(path, t=1.0, short_side=480, timeout=60, first=True):
    """One frame near second t (the first one when the video is shorter, unless first=False: then an error)."""
    scale = f"scale='if(gt(iw,ih),-2,{short_side})':'if(gt(iw,ih),{short_side},-2)'"
    for at in ((t, 0.0) if first else (t,)):
        process = subprocess.run(
            ["ffmpeg", "-v", "error", "-threads", "2", "-ss", f"{at:.3f}", "-i", path, "-frames:v", "1",
             "-vf", scale, "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, timeout=timeout)
        images = _split_png(process.stdout)
        if images:
            return images[0]
    raise RuntimeError("no frame could be read")


def _split_png(data):
    marker = b"\x89PNG\r\n\x1a\n"
    images, start = [], data.find(marker)
    while start >= 0:
        end = data.find(marker, start + 1)
        chunk = data[start:end] if end > 0 else data[start:]
        images.append(Image.open(io.BytesIO(chunk)).convert("RGB"))
        start = end
    return images
