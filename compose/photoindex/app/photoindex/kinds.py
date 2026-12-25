"""What a file is, from its extension, and which sidecar belongs to which photo."""

import os

PHOTO = {"jpg", "jpeg", "heic", "heif", "png", "tif", "tiff", "dng", "webp", "gif", "bmp"}
VIDEO = {"mp4", "mov", "m4v", "avi", "mkv", "3gp", "mts", "m2ts"}
SIDECAR = {"xmp", "aae"}


def extension(path):
    return os.path.splitext(path)[1][1:].lower()


def kind_of(path):
    ext = extension(path)
    if ext in PHOTO:
        return "photo"
    if ext in VIDEO:
        return "video"
    if ext in SIDECAR:
        return "sidecar"
    return "other"


def sidecar_owner(sidecar, media_by_folder):
    """The media file a sidecar belongs to, or None. "a.jpg.xmp" belongs to
    "a.jpg"; "a.xmp" and "a.aae" to the one media file named "a.*" in the
    same folder, and to none when there are several. Case is ignored, because
    the share is reached from systems that ignore it."""
    folder, name = os.path.split(sidecar)
    media = media_by_folder.get(folder, {})
    base = os.path.splitext(name)[0].lower()
    if base in media and kind_of(base) in ("photo", "video"):
        return media[base]
    candidates = [path for lowered, path in media.items() if os.path.splitext(lowered)[0] == base]
    return candidates[0] if len(candidates) == 1 else None
