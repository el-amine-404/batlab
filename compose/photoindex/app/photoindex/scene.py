"""Where things were in front of the camera, in metres: each face, and for the iPhone photos that keep one,
the whole depth image.

A face's distance comes from its size in the picture. The eyes of an adult are about 6.3 cm apart (centre to
centre), and the face finder's box is 2.15 times that wide on faces seen from the front (measured on the
library's faces): 13.6 cm. With the focal length in pixels (the 35 mm equivalent focal length, on the
picture's diagonal), a thing W metres wide that is w pixels wide is f * W / w metres away, along the camera's
axis. The eyes are used when the face looks at the camera, the box when it is turned (its eyes look closer
together than they are). Children's faces are smaller: they look farther than they are.

The direction to the face (how far right of and above the middle of the picture) with the camera's tilt (from
the phone's motion sensor) places it in the room: ahead, to the left, and above or below the camera.

Recent iPhones keep a depth image beside the photo (HEIF's depth, as disparity: 1 / distance), a small grey
picture of how near each part is. Apple marks it "relative": its shape is right but its scale may be off, so
it is scaled to the faces' distances when there are faces, and taken as it is otherwise. The sky, which it
can't measure, is left out (Apple keeps where the sky is, too)."""

import json
import math
import os

import numpy as np

EYES_M = 0.063
BOX_M = 0.136
DIAGONAL_35 = math.hypot(36, 24)
GRID = 128  # the depth image's long side, at most, as sent
FAR = 40.0  # metres: farther is left out


def focal_px(focal35, width, height):
    """The focal length in pixels of the picture as shown."""
    if not focal35 or not width or not height:
        return None
    return focal35 * math.hypot(width, height) / DIAGONAL_35


def _unroll(x, y, tilt):
    """Turns a point of the picture (from its middle, right and down) back by the horizon's tilt."""
    if not tilt:
        return x, y
    t = math.radians(tilt)
    return x * math.cos(t) + y * math.sin(t), -x * math.sin(t) + y * math.cos(t)


def place(x, y, z, pitch, tilt):
    """A point the camera saw (x right, y down, z along its axis, in metres) in the room: ahead (the way the
    camera faced, along the ground), left, and up from the camera."""
    x, y = _unroll(x, y, tilt or 0)
    p = math.radians(pitch or 0)
    # The camera's "down" is (sin p, 0, -cos p) in the room, its axis (cos p, 0, sin p), its right (0, -1, 0).
    return z * math.cos(p) + y * math.sin(p), -x, z * math.sin(p) - y * math.cos(p)


def face(box, landmarks, width, height, f):
    """One face: how far (along the camera's axis), measured how, and where in the picture (from its middle,
    in units of the focal length)."""
    x1, y1, x2, y2 = box
    eyes = None
    if landmarks and len(landmarks) >= 5:
        (lx, ly), (rx, ry), (nx, _) = landmarks[0], landmarks[1], landmarks[2]
        eyes = math.hypot((rx - lx) * width, (ry - ly) * height)
        cx, cy = (lx + rx) / 2 * width, (ly + ry) / 2 * height
        # Facing the camera: the nose between the eyes, and the eyes as far apart as the box says.
        frontal = eyes > 0 and abs(nx * width - cx) < 0.15 * eyes and (x2 - x1) * width / eyes < 2.6
    else:
        cx, cy, frontal = (x1 + x2) / 2 * width, (y1 * 0.6 + y2 * 0.4) * height, False
    wide = (x2 - x1) * width
    if frontal:
        z, how = f * EYES_M / eyes, "eyes"
    elif wide > 0:
        z, how = f * BOX_M / wide, "face"
    else:
        return None
    return {"z": z, "how": how, "x": (cx - width / 2) / f, "y": (cy - height / 2) / f, "px": round(wide)}


def faces_in(connection, file_id, geometry):
    """The faces of a photo, each placed in front of the camera (None without the focal length)."""
    g = geometry or {}
    f = focal_px(g.get("focal35"), g.get("width"), g.get("height"))
    if not f:
        return []
    out = []
    for row in connection.execute(
            "SELECT fa.id, fa.x1, fa.y1, fa.x2, fa.y2, fa.landmarks, p.name FROM faces fa LEFT JOIN people p ON p.id = fa.person_id "
            "WHERE fa.file_id = ? AND fa.t = -1 AND NOT EXISTS (SELECT 1 FROM face_marks m WHERE m.face_id = fa.id AND m.person_id = 0) "
            "ORDER BY fa.x1", (int(file_id),)):
        try:
            points = json.loads(row["landmarks"]) if row["landmarks"] else None
        except ValueError:
            points = None
        seen = face((row["x1"], row["y1"], row["x2"], row["y2"]), points, g["width"], g["height"], f)
        if not seen:
            continue
        ahead, left, up = place(seen["x"] * seen["z"], seen["y"] * seen["z"], seen["z"], g.get("pitch"), g.get("tilt"))
        out.append({"id": row["id"], "name": row["name"] or "", "box": [round(row[k], 4) for k in ("x1", "y1", "x2", "y2")],
                    "distance": round(math.sqrt(seen["z"] ** 2 * (1 + seen["x"] ** 2 + seen["y"] ** 2)), 2),
                    "z": round(seen["z"], 3), "how": seen["how"], "ahead": round(ahead, 2), "left": round(left, 2), "up": round(up, 2)})
    return out


def _read_depth(path):
    """The depth image of a HEIF photo, as distances (relative) in an array, and where the sky is; or None."""
    import pillow_heif

    heif = pillow_heif.open_heif(path, convert_hdr_to_8bit=True)
    found = heif.info.get("depth_images") or []
    if not found:
        return None
    image = found[0]
    meta = image.info.get("metadata") or {}
    low, high, kind = meta.get("d_min"), meta.get("d_max"), meta.get("representation_type")
    if low is None or high is None or kind not in (0, 1, 2):
        return None
    grey = image.to_pillow()
    value = low + np.asarray(grey, dtype=np.float32) / 255.0 * (high - low)
    # 0 and 1: as inverse distance (disparity), 2: as distance.
    with np.errstate(divide="ignore"):
        depth = 1.0 / value if kind in (0, 1) else value
    sky = None
    for name, ids in (heif.info.get("aux") or {}).items():
        if name.endswith("semanticskymatte") and ids:
            try:
                matte = heif.get_aux_image(int(ids[0])).to_pillow().convert("L").resize(grey.size)
                sky = np.asarray(matte) > 128
            except (ValueError, KeyError, RuntimeError, OSError):
                sky = None
    return depth, sky


def depth_of(path, faces, geometry):
    """The depth image, small (its long side GRID), in centimetres along the camera's axis (0: none), scaled
    to the faces when it can be; or None."""
    if not path.lower().endswith((".heic", ".heif")):
        return None
    try:
        read = _read_depth(path)
    except (ImportError, ValueError, RuntimeError, OSError):
        return None
    if not read:
        return None
    depth, sky = read
    h, w = depth.shape
    g = geometry or {}
    # Scaled to the faces: the depth at each face's eyes against its distance from its size.
    f = focal_px(g.get("focal35"), g.get("width"), g.get("height"))
    ratios = []
    for one in faces:
        z = one["z"]
        if f:
            x1, y1, x2, y2 = one["box"]
            i = min(h - 1, max(0, int((y1 * 0.6 + y2 * 0.4) * h)))
            j = min(w - 1, max(0, int((x1 + x2) / 2 * w)))
            there = depth[max(0, i - 1):i + 2, max(0, j - 1):j + 2]
            there = there[np.isfinite(there)]
            if there.size:
                ratios.append(z / float(np.median(there)))
    scale = float(np.median(ratios)) if ratios else 1.0
    step = max(1, math.ceil(max(w, h) / GRID))
    small = depth[step // 2::step, step // 2::step] * scale
    small = np.where(np.isfinite(small) & (small > 0.05) & (small < FAR), small, 0)
    if sky is not None:
        small = np.where(sky[step // 2::step, step // 2::step], 0, small)
    return {"w": int(small.shape[1]), "h": int(small.shape[0]), "cm": [int(round(v * 100)) for v in small.ravel()],
            "scaled": "faces" if ratios else "phone", "scale": round(scale, 3), "faces": len(ratios)}


def of_file(connection, library, row, geometry):
    """What /files/{id}/scene sends: the faces placed, and the depth image if the photo has one."""
    found = faces_in(connection, row["id"], geometry)
    depth = depth_of(os.path.join(library, row["path"]), found, geometry) if row["kind"] == "photo" else None
    return {"faces": found, "depth": depth}
