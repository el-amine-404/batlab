"""Everything technical about a photo or video, in plain words: the file, the picture (size, colour, HDR), the
camera and its settings, the video and sound streams, and where the camera was and how it was held.

Read from the file when asked (exiftool, and ffprobe for videos: a fraction of a second, the file only read),
kept for the last files asked. Each row has a hint saying what it means, for someone who doesn't know.

How the camera was held comes from the iPhone's own record of gravity at that moment (Apple's
AccelerationVector, in its maker notes): (x, y, z) in g, x to the right of the screen, y to its top, z out of
the screen, as Core Motion has them; upright in portrait it is about (0, -1, 0), lying face up (0, 0, -1).
The back camera looks along -z, the front one along +z, so the camera points asin(z) above the horizon (back)
or asin(-z) (front). The angle of view comes from the focal length as on a 35 mm camera (whose diagonal is
43.27 mm), split along the picture's sides. Nothing records the height above the ground: the altitude is
above the sea, and the page lets the height held at be set by hand to see where the view meets the ground."""

import math
import os
import re
import time

DIAGONAL_35 = 43.27  # mm, a 35 mm frame's diagonal: what "35 mm equivalent" focal lengths are measured on

ORIENTATION = {1: "as stored", 2: "mirrored", 3: "upside down", 4: "upside down, mirrored", 5: "turned, mirrored",
               6: "sideways, shown turned a quarter right", 7: "turned, mirrored", 8: "sideways, shown turned a quarter left"}
FLASH_FIRED = 0x1
EXPOSURE_PROGRAM = {0: "not said", 1: "manual", 2: "automatic", 3: "aperture priority", 4: "shutter priority",
                    5: "creative", 6: "action", 7: "portrait", 8: "landscape"}
TRANSFER = {"arib-std-b67": "HDR (HLG)", "smpte2084": "HDR (PQ, HDR10)", "bt709": "SDR", "smpte170m": "SDR",
            "bt470bg": "SDR", "iec61966-2-1": "SDR"}
CODEC = {"hevc": "HEVC (H.265)", "h264": "H.264 (AVC)", "av1": "AV1", "vp9": "VP9", "mpeg4": "MPEG-4 Part 2",
         "mjpeg": "Motion JPEG", "prores": "Apple ProRes", "aac": "AAC", "alac": "Apple Lossless", "pcm_s16le": "PCM",
         "mp3": "MP3", "opus": "Opus", "ac3": "Dolby Digital", "eac3": "Dolby Digital Plus", "apac": "Apple spatial audio"}
SIZE = (("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("kB", 1e3))


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def nice_date(text):
    """2013:11:02 21:45:49 (as cameras write it) → 2 Nov 2013, 21:45:49; as it is when it isn't a date."""
    match = re.match(r"(\d{4})\D(\d\d)\D(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d))?)?", str(text or ""))
    if not match or not 1 <= int(match[2]) <= 12:
        return str(text or "")
    day = f"{int(match[3])} {MONTHS[int(match[2]) - 1]} {match[1]}"
    return f"{day}, {match[4]}:{match[5]}" + (f":{match[6]}" if match[6] else "") if match[4] else day


def size_text(n):
    for unit, step in SIZE:
        if n >= step:
            return f"{n / step:.1f} {unit}".replace(".0 ", " ")
    return f"{n} bytes"


def _num(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _first(tags, *names):
    """The first tag there, with or without its group (exiftool -G1: 'ExifIFD:FNumber')."""
    for name in names:
        for key, value in tags.items():
            if (key == name or key.endswith(":" + name)) and value not in (None, ""):
                return value
    return None


def _row(label, value, hint=""):
    return {"label": label, "value": value, "hint": hint}


def _shutter(seconds):
    if seconds is None or seconds <= 0:
        return None
    return f"1/{round(1 / seconds)} s" if seconds < 0.5 else f"{seconds:g} s"


def angles(focal35, width, height):
    """The angles of view (horizontal, vertical, diagonal) in degrees, from the 35 mm equivalent focal length and
    the picture's sides as seen."""
    if not focal35 or not width or not height:
        return None
    half = DIAGONAL_35 / (2 * focal35)  # tan of half the diagonal angle
    diagonal = math.hypot(width, height)
    return {"horizontal": round(2 * math.degrees(math.atan(half * width / diagonal)), 1),
            "vertical": round(2 * math.degrees(math.atan(half * height / diagonal)), 1),
            "diagonal": round(2 * math.degrees(math.atan(half)), 1)}


def held(vector, front=False):
    """From Apple's AccelerationVector: how far above (+) or below (-) the horizon the camera pointed, and how much
    the picture's horizon is tilted (degrees, + clockwise as seen), or None."""
    try:
        x, y, z = (float(v) for v in str(vector).split()[:3])
    except (TypeError, ValueError):
        return None
    length = math.sqrt(x * x + y * y + z * z)
    if length < 0.5 or length > 1.6:  # moving, not held still: gravity isn't all of it
        return None
    x, y, z = x / length, y / length, z / length
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, -z if front else z))))
    # The picture is turned to the nearest quarter (its orientation): what is left is the horizon's tilt.
    roll = math.degrees(math.atan2(x, -y))
    tilt = (roll + 45) % 90 - 45
    flat = abs(pitch) > 60  # pointing at the floor or the sky: the tilt means nothing
    return {"pitch": round(pitch, 1), "tilt": None if flat else round(tilt if not front else -tilt, 1)}


def describe(kind, path, size, mtime, tags, probe=None, meta=None):
    """{sections: [{title, rows}], geometry} for the page. tags: exiftool's (-G1 -n) for the file; probe: ffprobe's
    JSON for a video; meta: the index's row (date_taken, live_id...)."""
    meta = meta or {}
    probe = probe or {}
    sections = []
    ext = os.path.splitext(path)[1].lstrip(".").upper()
    mime = _first(tags, "MIMEType") or ""
    width, height = _num(_first(tags, "ImageWidth", "ExifImageWidth")), _num(_first(tags, "ImageHeight", "ExifImageHeight"))
    streams = probe.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    rotation = 0
    if video:
        width, height = _num(video.get("width")), _num(video.get("height"))
        for side in video.get("side_data_list") or []:
            if side.get("rotation") is not None:
                rotation = int(_num(side["rotation"]) or 0)
        rotation = rotation or int(_num((video.get("tags") or {}).get("rotate")) or 0)
    orientation = int(_num(_first(tags, "Orientation")) or 1)
    turned = orientation in (5, 6, 7, 8) or abs(rotation) % 180 == 90
    seen_w, seen_h = (height, width) if turned else (width, height)

    # The file
    rows = [_row("Name", os.path.basename(path)), _row("Folder", os.path.dirname(path) or "the library's top"),
            _row("Kind", f"{ext} {'video' if kind == 'video' else 'photo'}" + (f" ({mime})" if mime else ""),
                 "The file's format: HEIC and MOV are what iPhones make; JPEG and MP4 open everywhere"),
            _row("Size on disk", size_text(size), f"{size:,} bytes".replace(",", " "))]
    if meta.get("set_taken"):
        rows.append(_row("Taken", nice_date(meta["set_taken"]) + (f" (UTC{meta['set_zone']})" if meta.get("set_zone") else "") + ", set here",
                         "Set in photoindex; written into the file in step 7" + (f". The file says {nice_date(meta['date_taken'])}"
                                                                                  if meta.get("date_taken") else ". The file has no date")))
    elif meta.get("date_taken"):
        rows.append(_row("Taken", nice_date(meta["date_taken"]) + (f" (UTC{meta['date_offset']})" if meta.get("date_offset") else ""),
                         f"When it was taken, from the {meta.get('date_tag') or 'file'} tag" + ("" if meta.get("date_offset") else
                         "; no time zone is written, so it is the camera's clock")))
    rows.append(_row("File changed", time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)),
                     "When the file was last written on the disk (copied, edited): not when it was taken"))
    if meta.get("live_id"):
        rows.append(_row("Live Photo", "yes: a photo and a short video, joined",
                         "An iPhone Live Photo: the photo and its 3-second video share an id, so they show as one"))
    if meta.get("set_turn"):
        rows.append(_row("Turned here", {1: "a quarter right", 2: "upside down", 3: "a quarter left"}[int(meta["set_turn"]) % 4],
                         "Shown so here; the orientation tag is written into the file in step 7 (the pixels are never changed)"))
    sections.append({"title": "File", "rows": rows})

    # The picture
    rows = []
    if seen_w and seen_h:
        mp = seen_w * seen_h / 1e6
        rows.append(_row("Resolution", f"{int(seen_w)} × {int(seen_h)} pixels" + (f" ({mp:.1f} megapixels)" if kind == "photo" else ""),
                         "Width × height as it is seen (turned upright); a megapixel is a million pixels"))
        ratio = seen_w / seen_h
        known = {4 / 3: "4:3", 3 / 4: "3:4", 16 / 9: "16:9", 9 / 16: "9:16", 1.0: "1:1", 3 / 2: "3:2", 2 / 3: "2:3"}
        shape = next((v for k, v in known.items() if abs(k - ratio) < 0.02), f"{ratio:.2f}:1")
        rows.append(_row("Shape", f"{shape}, {'portrait (taller than wide)' if seen_h > seen_w else 'landscape (wider than tall)' if seen_w > seen_h else 'square'}"))
    if kind == "photo":
        rows.append(_row("Orientation tag", f"{orientation}: {ORIENTATION.get(orientation, str(orientation))}",
                         "Cameras store the picture as the sensor saw it and say how to turn it (EXIF Orientation, 1 to 8): every "
                         "page here, and photo apps, show it turned so. Turn changes this tag in step 7, never the pixels"))
    if kind == "video":
        rows.append(_row("Rotation tag", f"{abs(rotation)}° {'clockwise' if rotation < 0 else 'anticlockwise'}" if rotation else "none (shown as stored)",
                         "Phones store a video as the sensor saw it and say how to turn it (the display matrix): browsers and "
                         "players turn it so, and the copies made to play keep it"))
    depth = _first(tags, "BitsPerSample")
    profile = _first(tags, "ProfileDescription", "ColorSpaceData")
    if profile or depth:
        rows.append(_row("Colour", " · ".join(str(x) for x in (profile, f"{depth} bits per colour" if depth and str(depth).isdigit() else None) if x),
                         "Display P3 holds more vivid colours than the usual sRGB; more bits, finer steps between shades"))
    gain = _first(tags, "HDRGainMapVersion", "HDRHeadroom", "AuxiliaryImageType")
    if kind == "photo" and gain is not None:
        rows.append(_row("HDR", "yes: brighter highlights on HDR screens",
                         "The photo has a gain map: an HDR screen shows the sky and lights brighter, other screens the normal picture"))
    compression = _first(tags, "CompressorName", "Compression")
    if kind == "photo" and ext in ("HEIC", "HEIF"):
        rows.append(_row("Compression", "HEVC in HEIF", "HEIC keeps the same quality as JPEG in about half the size"))
    elif kind == "photo" and compression and not str(compression).isdigit():
        rows.append(_row("Compression", str(compression)))
    if rows:
        sections.append({"title": "Frame" if kind == "video" else "Picture", "rows": rows})

    # The camera and its settings
    rows = []
    make, model = _first(tags, "Make"), _first(tags, "Model")
    if make or model:
        rows.append(_row("Camera", " ".join(str(x) for x in (make, model) if x and not (make and model and str(model).startswith(str(make)))) or str(model)))
    lens = _first(tags, "LensModel")
    if lens:
        rows.append(_row("Lens", str(lens), "Phones have several: wide (the usual), ultra wide (0.5×), telephoto (2× to 5×), and the front (selfie) one"))
    focal, focal35 = _num(_first(tags, "FocalLength")), _num(_first(tags, "FocalLengthIn35mmFormat"))
    if focal:
        rows.append(_row("Focal length", f"{focal:g} mm" + (f", like {focal35:g} mm on a 35 mm camera" if focal35 else ""),
                         "Shorter shows wider; 24–28 mm (35 mm equivalent) is a phone's usual view, 50 mm about what the eye sees, 70 mm and more zooms in"))
    view = angles(focal35, seen_w, seen_h)
    if view:
        rows.append(_row("Angle of view", f"{view['horizontal']:g}° across × {view['vertical']:g}° up and down",
                         "How wide the camera saw, from side to side and from top to bottom (worked out from the focal length)"))
    fnumber = _num(_first(tags, "FNumber"))
    if fnumber:
        rows.append(_row("Aperture", f"f/{fnumber:g}", "How wide the lens opened: a smaller number lets in more light and blurs the background more"))
    shutter = _shutter(_num(_first(tags, "ExposureTime")))
    if shutter:
        rows.append(_row("Shutter", shutter, "How long the picture took: short freezes movement, long blurs it (and needs a still hand)"))
    iso = _first(tags, "ISO")
    if iso:
        rows.append(_row("ISO", str(iso), "How much the sensor's signal was raised: high in the dark, with more grain"))
    flash = _num(_first(tags, "Flash"))
    if flash is not None:
        rows.append(_row("Flash", "fired" if int(flash) & FLASH_FIRED else "not fired"))
    program = _num(_first(tags, "ExposureProgram"))
    if program is not None and int(program) in EXPOSURE_PROGRAM:
        rows.append(_row("Exposure", EXPOSURE_PROGRAM[int(program)], "How the camera chose the aperture and shutter"))
    software = _first(tags, "Software")
    if software:
        rows.append(_row("Software", str(software), "The camera's or phone's system version, or the app that saved the file last"))
    if rows:
        sections.append({"title": "Camera", "rows": rows})

    # The video and its sound
    if video:
        rows = []
        duration = _num((probe.get("format") or {}).get("duration")) or _num(video.get("duration"))
        if duration:
            rows.append(_row("Length", f"{int(duration // 3600)}:{int(duration % 3600 // 60):02d}:{round(duration % 60):02d}" if duration >= 3600
                             else f"{int(duration // 60)}:{round(duration % 60):02d}"))
        rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or ""
        try:
            top, bottom = (float(x) for x in rate.split("/"))
            fps = top / bottom if bottom else None
        except ValueError:
            fps = None
        if fps:
            rows.append(_row("Frame rate", f"{fps:.3g} frames a second", "30 is smooth, 60 smoother; 120 or 240 is slow motion"))
        codec = CODEC.get(video.get("codec_name", ""), video.get("codec_name", ""))
        profile = video.get("profile") or ""
        rows.append(_row("Video codec", f"{codec}{f' {profile}' if profile else ''}",
                         "How the pictures are compressed: HEVC (iPhones) is small but not every browser plays it; H.264 plays everywhere"))
        transfer = video.get("color_transfer") or ""
        dolby = any(s.get("side_data_type", "").startswith("DOVI") for s in video.get("side_data_list") or [])
        if transfer or dolby:
            rows.append(_row("Dynamic range", "HDR (Dolby Vision)" if dolby else TRANSFER.get(transfer, transfer),
                             "HDR keeps bright and dark parts both visible on an HDR screen; elsewhere it is shown mapped down"))
        if video.get("pix_fmt"):
            bits = "10 bits" if "10" in video["pix_fmt"] else "8 bits" if video["pix_fmt"].startswith(("yuv4", "nv12", "yuvj")) else video["pix_fmt"]
            rows.append(_row("Colour depth", bits, "10 bits: finer steps between shades (HDR needs it)"))
        bitrate = _num(video.get("bit_rate")) or _num((probe.get("format") or {}).get("bit_rate"))
        if bitrate:
            rows.append(_row("Video bit rate", f"{bitrate / 1e6:.1f} Mbit/s", "How much data a second of picture takes: more is finer"))
        if audio:
            channels = audio.get("channels")
            layout = audio.get("channel_layout") or ({1: "mono", 2: "stereo"}.get(channels) if channels else "")
            rows.append(_row("Sound", " · ".join(x for x in (CODEC.get(audio.get("codec_name", ""), audio.get("codec_name", "")), layout,
                                                            f"{int(_num(audio.get('sample_rate')) or 0) / 1000:g} kHz" if audio.get("sample_rate") else "",
                                                            f"{(_num(audio.get('bit_rate')) or 0) / 1000:.0f} kbit/s" if audio.get("bit_rate") else "") if x)))
        else:
            rows.append(_row("Sound", "none"))
        sections.append({"title": "Video", "rows": rows})

    # How it was held
    front = "front" in str(lens or "").lower()
    pose = held(_first(tags, "AccelerationVector"), front)
    direction = _num(_first(tags, "GPSImgDirection"))
    altitude = _num(_first(tags, "GPSAltitude"))
    if altitude is not None and str(_first(tags, "GPSAltitudeRef") or "0") in ("1", "Below Sea Level"):
        altitude = -altitude
    rows = []
    if direction is not None:
        rows.append(_row("Facing", f"{compass(direction)} ({direction:.0f}°)", "Where the camera pointed: 0° north, 90° east, 180° south, 270° west"))
    if pose:
        rows.append(_row("Tilt", f"{abs(pose['pitch']):.0f}° {'up' if pose['pitch'] > 0 else 'down'}" if abs(pose["pitch"]) >= 1 else "level",
                         "How far above or below the horizon the camera pointed, from the phone's motion sensor"))
        if pose["tilt"] is not None and abs(pose["tilt"]) >= 1:
            rows.append(_row("Horizon", f"tilted {abs(pose['tilt']):.0f}°", "How crooked the horizon is in the picture"))
    if altitude is not None:
        rows.append(_row("Altitude", f"{altitude:.0f} m above the sea", "From the GPS: often 10 to 30 m off. It isn't the height above the ground, which nothing records"))
    if rows:
        rows.append(_row("Which camera", "the front (selfie) one" if front else "the back one" if lens else "not said"))
        sections.append({"title": "How it was held", "rows": rows})
    geometry = None
    if view or pose or direction is not None:
        geometry = {"angles": view, "pitch": pose["pitch"] if pose else None, "tilt": pose["tilt"] if pose else None,
                    "direction": direction, "altitude": altitude, "front": front, "focal35": focal35,
                    "width": int(seen_w) if seen_w else None, "height": int(seen_h) if seen_h else None}
    return {"sections": sections, "geometry": geometry}


def compass(degrees):
    return ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"][round(degrees / 45) % 8]


TAGS = ["-G1", "-n", "-MIMEType", "-ImageWidth", "-ImageHeight", "-ExifImageWidth", "-ExifImageHeight", "-Orientation",
        "-BitsPerSample", "-ProfileDescription", "-ColorSpaceData", "-HDRGainMapVersion", "-HDRHeadroom", "-AuxiliaryImageType",
        "-CompressorName", "-Compression", "-Make", "-Model", "-LensModel", "-FocalLength", "-FocalLengthIn35mmFormat",
        "-FNumber", "-ExposureTime", "-ISO", "-Flash", "-ExposureProgram", "-Software", "-AccelerationVector",
        "-GPSImgDirection", "-GPSAltitude", "-GPSAltitudeRef"]
