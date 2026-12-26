"""Pictures out of photos and videos, turned as people see them.

Photos are decoded once at up to 1280 px on the long side (JPEG decodes
straight at that size); HEIC through pillow-heif. Videos give their
keyframes only (no full decode), one every max(5 s, length / 60), at 480 px
on the short side, already turned by ffmpeg."""

import io
import json
import re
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


def keyframes(path, timeout=1800):
    """[(seconds, Image)] of the video's keyframes, spread over its length."""
    length = duration(path) or 0
    every = max(5.0, length / MAX_FRAMES) if length else 5.0
    scale = "scale='if(gt(iw,ih),-2,480)':'if(gt(iw,ih),480,-2)'"
    select = f"select='isnan(prev_selected_t)+gte(t-prev_selected_t\\,{every:.3f})'"
    process = subprocess.run(
        ["ffmpeg", "-v", "info", "-nostats", "-threads", "2", "-skip_frame", "nokey", "-i", path,
         "-vf", f"{select},{scale},showinfo", "-fps_mode", "vfr", "-frames:v", str(MAX_FRAMES),
         "-f", "image2pipe", "-c:v", "png", "-"],
        capture_output=True, timeout=timeout)
    times = [float(t) for t in re.findall(rb"pts_time:([\d.]+)", process.stderr)]
    images = _split_png(process.stdout)
    if not images and process.returncode != 0:
        tail = process.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["ffmpeg failed"]
        raise RuntimeError(tail[0][:300])
    return [(times[i] if i < len(times) else None, image) for i, image in enumerate(images)]


def _split_png(data):
    marker = b"\x89PNG\r\n\x1a\n"
    images, start = [], data.find(marker)
    while start >= 0:
        end = data.find(marker, start + 1)
        chunk = data[start:end] if end > 0 else data[start:]
        images.append(Image.open(io.BytesIO(chunk)).convert("RGB"))
        start = end
    return images
