"""The tags the index keeps for each photo, video and sidecar, read for files
whose stamp changed since they were last read. The tags are stored as read
(meta.tags) and the main ones in their own columns for fast questions."""

import json
import os
import re

from . import db

TAGS = [
    "-MIMEType", "-Composite:ImageSize", "-Orientation", "-Rotation", "-Duration",
    "-DateTimeOriginal", "-CreateDate", "-CreationDate", "-DateCreated", "-OffsetTimeOriginal", "-OffsetTime",
    "-Composite:GPSLatitude", "-Composite:GPSLongitude", "-Composite:GPSAltitude",
    "-GPSLatitude", "-GPSLongitude", "-GPSAltitude", "-GPSCoordinates",
    "-GPSHPositioningError", "-LocationAccuracyHorizontal",
    "-Make", "-Model", "-ContentIdentifier", "-MediaGroupUUID",
    "-XMP-iptcExt:PersonInImage", "-XMP-mwg-rs:RegionInfo", "-XMP-dc:Subject", "-XMP-xmp:Rating",
]
ARGS = ["-G1", "-a", "-fast", "-struct", *TAGS]
BATCH = 100

DATE_ORDER = {
    "photo": ["ExifIFD:DateTimeOriginal", "XMP-exif:DateTimeOriginal", "XMP-photoshop:DateCreated",
              "ExifIFD:CreateDate", "XMP-xmp:CreateDate", "Keys:CreationDate", "QuickTime:CreateDate"],
    "video": ["Keys:CreationDate", "UserData:DateTimeOriginal", "XMP-exif:DateTimeOriginal", "QuickTime:CreateDate",
              "XMP-xmp:CreateDate"],
    "sidecar": ["XMP-exif:DateTimeOriginal", "XMP-photoshop:DateCreated", "XMP-xmp:CreateDate"],
}


def _first(tags, *names):
    """The first value among tags named like names ("Group:Tag" exactly, or
    "Tag" in any group)."""
    for name in names:
        if ":" in name:
            if tags.get(name) not in (None, ""):
                return tags[name], name
            continue
        for key, value in tags.items():
            if key.split(":", 1)[-1] == name and value not in (None, ""):
                return value, key
    return None, None


def real_date(value):
    """A date a camera actually set: not empty, not all zeros ("0000:00:00 00:00:00"), not blanks."""
    text = str(value).strip() if value is not None else ""
    match = re.match(r"(\d{4})\D?(\d{2})?", text)
    return bool(match) and int(match.group(1)) > 0 and match.group(2) != "00"


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value):
    number = _number(value)
    return None if number is None else int(number)


def normalise(kind, tags):
    """The meta row's columns from exiftool's tags."""
    row = {"mime": _first(tags, "MIMEType")[0]}
    size = _first(tags, "Composite:ImageSize")[0]
    if isinstance(size, str) and " " in size.strip():
        width, height = size.split()[:2]
        row["width"], row["height"] = _int(width), _int(height)
    elif isinstance(size, str) and "x" in size:
        width, height = size.split("x")[:2]
        row["width"], row["height"] = _int(width), _int(height)
    row["duration_s"] = _number(_first(tags, "Duration")[0])
    row["orientation"] = _int(_first(tags, "IFD0:Orientation", "Orientation")[0])
    row["rotation"] = _int(_first(tags, "Composite:Rotation", "Rotation")[0])

    date, tag = None, None
    for name in DATE_ORDER.get(kind, DATE_ORDER["photo"]):
        date, tag = _first(tags, name)
        if date and real_date(date):
            break
        date, tag = None, None
    row["date_taken"], row["date_tag"] = (str(date), tag) if date else (None, None)
    offset = _first(tags, "ExifIFD:OffsetTimeOriginal", "OffsetTimeOriginal", "OffsetTime")[0]
    row["date_offset"] = str(offset) if offset else None

    lat = _number(_first(tags, "Composite:GPSLatitude", "XMP-exif:GPSLatitude")[0])
    lon = _number(_first(tags, "Composite:GPSLongitude", "XMP-exif:GPSLongitude")[0])
    alt = _number(_first(tags, "Composite:GPSAltitude", "XMP-exif:GPSAltitude")[0])
    coordinates = _first(tags, "GPSCoordinates")[0]
    if (lat is None or lon is None) and isinstance(coordinates, str):
        parts = coordinates.replace(",", " ").split()
        if len(parts) >= 2:
            lat, lon = _number(parts[0]), _number(parts[1])
            alt = _number(parts[2]) if len(parts) > 2 else alt
    if lat is not None and lon is not None and not (lat == 0 and lon == 0):
        row["gps_lat"], row["gps_lon"], row["gps_alt"] = lat, lon, alt
    row["gps_error_m"] = _number(_first(tags, "GPSHPositioningError", "LocationAccuracyHorizontal")[0])
    row["make"] = _first(tags, "Make")[0]
    row["model"] = _first(tags, "Model")[0]
    live = _first(tags, "ContentIdentifier", "MediaGroupUUID")[0]
    row["live_id"] = str(live) if live else None
    people = _first(tags, "PersonInImage")[0]
    if people:
        row["people"] = json.dumps(people if isinstance(people, list) else [people], ensure_ascii=False)
    for key in ("mime", "make", "model"):
        if row.get(key) is not None:
            row[key] = str(row[key]).strip()
    return row


COLUMNS = ["mime", "width", "height", "duration_s", "orientation", "rotation", "date_taken", "date_offset", "date_tag",
           "gps_lat", "gps_lon", "gps_alt", "gps_error_m", "make", "model", "live_id", "people"]


def pending(connection):
    rows = connection.execute("SELECT * FROM files WHERE present = 1 AND kind IN ('photo', 'video', 'sidecar') "
                              "ORDER BY path").fetchall()
    return [row for row in rows if row["meta_stamp"] != db.row_stamp(row)]


def read(connection, exiftool, root, progress=None, should_stop=None, gate=None):
    """Read the tags of every file that changed. Returns how many were read."""
    rows = pending(connection)
    done = 0
    for start in range(0, len(rows), BATCH):
        if should_stop and should_stop():
            break
        if gate:
            gate.wait(should_stop)
        part = rows[start:start + BATCH]
        results = exif_results(exiftool, root, [row["path"] for row in part])
        at = db.now()
        with db.transaction(connection):
            for row in part:
                tags = results.get(row["path"])
                if tags is None or "Error" in tags:
                    error = (tags or {}).get("Error", "exiftool returned nothing")
                    connection.execute("UPDATE files SET meta_error = ?, meta_stamp = ?, meta_at = ? WHERE id = ?",
                                       (str(error)[:500], db.row_stamp(row), at, row["id"]))
                    continue
                values = normalise(row["kind"], tags)
                if row["kind"] in ("photo", "video"):
                    _turned(connection, row, values)
                stored = {key: value for key, value in tags.items() if key != "SourceFile"}
                connection.execute(
                    f"INSERT OR REPLACE INTO meta (file_id, {', '.join(COLUMNS)}, tags) "
                    f"VALUES (?, {', '.join('?' * len(COLUMNS))}, ?)",
                    (row["id"], *[values.get(column) for column in COLUMNS], json.dumps(stored, ensure_ascii=False)))
                connection.execute("UPDATE files SET meta_stamp = ?, meta_at = ?, meta_error = NULL WHERE id = ?",
                                   (db.row_stamp(row), at, row["id"]))
        done += len(part)
        if progress:
            progress(done, len(rows))
    return done


def _turned(connection, row, values):
    """A file shown turned another way since its tags were last read: its faces are turned with it (changes.py)."""
    from . import changes
    old = connection.execute("SELECT orientation, rotation FROM meta WHERE file_id = ?", (row["id"],)).fetchone()
    if old is None:
        return
    before = changes.turn_of(row["kind"], old["orientation"], old["rotation"])
    after = changes.turn_of(row["kind"], values.get("orientation"), values.get("rotation"))
    if before != after:
        changes.reorient(connection, row["id"], before, after)


def exif_results(exiftool, root, paths):
    results = exiftool.run([*ARGS, *[os.path.join(root, path) for path in paths]])
    return {os.path.relpath(item["SourceFile"], root): item for item in results if "SourceFile" in item}
