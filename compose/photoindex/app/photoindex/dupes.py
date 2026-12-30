"""Groups of copies to review side by side, the best copy of each, and what the
person chose to keep. Nothing here deletes anything: a choice is only saved
(the decisions table); the library is read-only to photoindex, and a choice is
carried out on lab2 by the photo tools (core.py), which first copy the tags a
kept file lacks from the copies that go.

A group is every file joined by the pairs of one tab's kinds (similar.py)."""

import collections
import hashlib
import json
import re

from . import dashboard, db

COPY_KINDS = ("exact", "same-picture", "copy")
TABS = {
    "exact": {"kinds": COPY_KINDS, "sure": True, "label": "Same photo, same second",
              "about": "The same photo more than once, every copy taken at the same second (or byte for byte the "
                       "same): saved again by a messaging app or another program. Safe to keep one."},
    "copies": {"kinds": COPY_KINDS, "sure": False, "label": "Probably copies",
               "about": "Look the same, but a copy has no time taken to compare (or only a day), so it may be a "
                        "copy or another moment: look before choosing."},
    "videos": {"kinds": ("video-copy",), "label": "Copies of a video",
               "about": "The same video more than once, often re-encoded smaller by a messaging app."},
    "bursts": {"kinds": ("similar-shot",), "label": "Bursts",
               "about": "Photos taken within a minute that look the same. Often worth keeping one or two."},
    "lookalikes": {"kinds": ("look-alike",), "label": "Look-alikes",
                   "about": "Photos that look the same but were taken at other times, such as a print photographed twice."},
    "filtered": {"kinds": ("filtered-copy",), "label": "Filtered copies",
                 "about": "A photo changed by a filter or effect (outlines, colours, like in Snapchat or Instagram), "
                          "and the normal photo taken in the same second: usually the same moment twice. Keep the "
                          "normal one, both, or only the filtered one."},
    "overlap": {"kinds": ("video-overlap",), "label": "Videos that overlap",
                "about": "Part of one video is in the other: a cut, or a video joined from others."},
}
KIND_TEXT = {"exact": "Byte-for-byte the same", "same-picture": "The same picture, other tags",
             "copy": "Saved again, looks the same", "video-copy": "The same video", "similar-shot": "Taken moments apart",
             "look-alike": "Looks the same", "video-overlap": "Part of the same video",
             "filtered-copy": "The same moment, one with a filter"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    key        TEXT PRIMARY KEY,
    tab        TEXT NOT NULL,
    files      TEXT NOT NULL,
    keep       TEXT NOT NULL,
    drop_ids   TEXT NOT NULL,
    by_name    TEXT,
    at         TEXT NOT NULL,
    applied_at TEXT
);
"""


def ensure(connection):
    from . import trash
    connection.executescript(SCHEMA)
    trash.ensure(connection)  # a pair with a file in the trash is not shown


def key_of(ids):
    return hashlib.blake2s(",".join(str(i) for i in sorted(ids)).encode(), digest_size=8).hexdigest()


def _taken(connection, ids):
    """Each file's time taken (its tags file's first, as similar.py reads it): (day, second or None)."""
    texts = {}
    for start in range(0, len(ids), 900):
        part = ids[start:start + 900]
        marks = ",".join("?" * len(part))
        texts.update({r[0]: r[1] for r in connection.execute(
            f"SELECT file_id, date_taken FROM meta WHERE file_id IN ({marks})", part)})
        for owner, taken in connection.execute(
                f"SELECT s.sidecar_of, m.date_taken FROM files s JOIN meta m ON m.file_id = s.id "
                f"WHERE s.sidecar_of IN ({marks}) AND s.present = 1 AND s.ext = 'xmp' AND m.date_taken IS NOT NULL", part):
            texts[owner] = taken
    out = {}
    for i in ids:
        text = str(texts.get(i) or "")
        day = text[:10] if len(text) >= 10 and text[:4].isdigit() and text[:4] != "0000" else None
        second = text[:19] if day and len(text) >= 19 and text[11:19] != "00:00:00" else None
        out[i] = (day, second)
    return out


def _clash(times_a, times_b):
    """Whether two sets of copies were taken at other moments: another second, or another day."""
    for day_a, second_a in times_a:
        for day_b, second_b in times_b:
            if second_a and second_b and second_a != second_b:
                return True
            if day_a and day_b and day_a != day_b:
                return True
    return False


STRENGTH = {"exact": 0, "same-picture": 1, "copy": 2}


def _groups(connection, kinds, guard=False):
    """Files joined by pairs of these kinds, strongest pairs first. A pair never joins two sets of files taken at
    other moments: a copy without a time looks like each shot of a burst, and once joined the whole burst through
    it as copies of one photo. Without a time, it joins the copy it is most like."""
    rows = connection.execute(
        f"SELECT s.a, s.b, s.kind, s.score FROM similar s JOIN files fa ON fa.id = s.a AND fa.present = 1 "
        f"JOIN files fb ON fb.id = s.b AND fb.present = 1 WHERE s.kind IN ({','.join('?' * len(kinds))}) "
        "AND s.a NOT IN (SELECT file_id FROM trash_set) AND s.b NOT IN (SELECT file_id FROM trash_set)", kinds).fetchall()
    rows.sort(key=lambda r: (STRENGTH.get(r["kind"], 9), -(r["score"] or 0)))
    # The time check is for copies only: a burst's shots are seconds apart by definition.
    when = _taken(connection, sorted({x for r in rows for x in (r["a"], r["b"])})) if rows and guard else {}
    parent, times = {}, {}

    def find(x):
        if x not in parent:
            parent[x] = x
            times[x] = {when.get(x, (None, None))}
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    found = collections.defaultdict(set)
    for a, b, kind, _ in rows:
        ra, rb = find(a), find(b)
        if ra == rb:
            found[ra].add(kind)
            continue
        if guard and kind != "exact" and _clash(times[ra], times[rb]):
            continue
        keep, gone = min(ra, rb), max(ra, rb)
        parent[gone] = keep
        times[keep] |= times.pop(gone)
        found[keep] |= found.pop(gone, set()) | {kind}
    members = collections.defaultdict(list)
    for x in list(parent):
        members[find(x)].append(x)
    groups = []
    for root, ids in members.items():
        ids.sort()
        stamps = times[root]
        # Sure: byte for byte the same, or every copy has the same second.
        sure = found[root] == {"exact"} or (len(stamps) == 1 and next(iter(stamps))[1] is not None)
        groups.append({"ids": ids, "kinds": [k for k in kinds if k in found[root]], "sure": sure})
    return groups


def _tab_groups(connection, tab):
    spec = TABS[tab]
    groups = _groups(connection, spec["kinds"], guard="sure" in spec)
    if "sure" in spec:
        groups = [g for g in groups if g["sure"] == spec["sure"]]
    return groups


def _facts(connection, ids, items):
    marks = ",".join("?" * len(ids))
    pictures = {r["file_id"]: r for r in connection.execute(
        f"SELECT file_id, width, height FROM pictures WHERE file_id IN ({marks})", ids)}
    meta = {r["file_id"]: r for r in connection.execute(
        f"SELECT file_id, width, height, date_taken, people, tags FROM meta WHERE file_id IN ({marks})", ids)}
    sidecars = {r["sidecar_of"] for r in connection.execute(
        f"SELECT sidecar_of FROM files WHERE present = 1 AND sidecar_of IN ({marks})", ids)}
    seen = {r["id"]: r["first_seen"] for r in connection.execute(f"SELECT id, first_seen FROM files WHERE id IN ({marks})", ids)}
    out = []
    for i in ids:
        item = items.get(i)
        if item is None:
            continue
        p, m = pictures.get(i), meta.get(i)
        width = (p and p["width"]) or (m and m["width"]) or None
        height = (p and p["height"]) or (m and m["height"]) or None
        people = [x for x in json.loads(m["people"] or "[]")] if m and m["people"] else []
        tags = [x for x in json.loads(m["tags"] or "[]")] if m and m["tags"] else []
        place = None if item.lat is None else dashboard.precision(item.error_m)
        out.append({
            "id": i, "path": item.path, "name": item.path.rsplit("/", 1)[-1], "folder": item.folder, "kind": item.kind,
            "format": item.ext.upper(), "size": item.size, "width": width, "height": height,
            "pixels": (width or 0) * (height or 0), "measured": bool(p and p["width"]), "duration": item.duration,
            "date": (m["date_taken"] if m and m["date_taken"] else ("%04d-%02d-%02d" % item.date if item.date else None)),
            "has_date": bool(item.date), "place": place, "camera": item.camera, "people": people, "tags": tags,
            "faces": item.faces or 0, "sidecar": i in sidecars, "first_seen": seen.get(i),
        })
    return out


def _tag_points(f):
    return ((2 if f["place"] == "exact" else 1 if f["place"] else 0) + (1 if f["has_date"] else 0)
            + (1 if f["camera"] else 0) + (1 if f["people"] else 0) + (1 if f["tags"] else 0) + (1 if f["sidecar"] else 0))


def _missing(f):
    return [name for name, has in (("date", f["has_date"]), ("place", f["place"]), ("camera", f["camera"]),
                                   ("people", f["people"]))
            if not has]


COPY_MARK = re.compile(r"\(\d+\)|[-_ ]cop(y|ie)\b|^copy of |-WA\d{4}", re.I)
TAG_NAMES = (("date", lambda f: f["has_date"]), ("place", lambda f: f["place"]), ("camera", lambda f: f["camera"]),
             ("people", lambda f: f["people"]), ("keywords", lambda f: f["tags"]), ("tags file", lambda f: f["sidecar"]))


def _name_is_plain(f):
    return not COPY_MARK.search(f["name"])


def _tag_list(f):
    return [name for name, has in TAG_NAMES if has(f)]


def best(files):
    """The copy to keep: the most real pixels (as decoded, not as the tags say; within 2 % counts as as many),
    then the most tags, then the bigger file (saved with less compression), then a name without a copy mark
    such as "(1)" or "-WA0001", then the one found first. Each file says what it has more or less than the
    others, and the best copy why it won, the ties included."""
    most = max(f["pixels"] for f in files) or 1
    rules = [
        ("pixels", lambda f: f["pixels"] >= 0.98 * most),
        ("tags", _tag_points),
        ("size", lambda f: f["size"]),
        ("name", _name_is_plain),
        ("first", lambda f: -f["id"]),
    ]
    left = list(files)
    why = []
    for rule, value in rules:
        if len(left) == 1:
            break
        top = max(value(f) for f in left)
        winners = [f for f in left if value(f) == top]
        like = f", like {len(winners) - 1} other{'s' if len(winners) > 2 else ''}" if len(winners) > 1 else ""
        if len(winners) == len(left) and rule != "first":
            if rule in ("pixels", "tags"):
                why.append(f"As many {rule} as the other{'s' if len(left) > 2 else ''}")
        elif rule == "pixels":
            f = winners[0]
            why.append(f"Most pixels ({f['width']} × {f['height']}){like}")
        elif rule == "tags":
            has = _tag_list(winners[0])
            why.append(f"Most tags{': ' + ', '.join(has) if has else ''}{like}")
        elif rule == "size":
            why.append(f"Biggest file ({_size(top)}): saved with the least compression, so the most detail kept{like}")
        elif rule == "name":
            why.append(f"Its name has no copy mark such as (1) or -WA0001{like}")
        else:
            why.append("All else equal: the one found first")
        left = winners
    chosen = left[0]
    for f in files:
        reasons, worse = [], []
        if f["pixels"]:
            if f["pixels"] >= 0.98 * most and any(g["pixels"] < 0.98 * most for g in files):
                reasons.append("Most pixels")
            elif f["pixels"] < 0.98 * most:
                worse.append(f"Smaller: {round(100 * f['pixels'] / most)} % of the pixels")
        points = _tag_points(f)
        if points == max(_tag_points(g) for g in files) and any(_tag_points(g) < points for g in files):
            reasons.append("Most tags")
        lacks = _missing(f)
        others_have = [x for x in lacks if any(x not in _missing(g) for g in files if g is not f)]
        if others_have:
            worse.append("No " + ", no ".join(others_have))
        if not _name_is_plain(f) and any(_name_is_plain(g) for g in files):
            worse.append("Name with a copy mark")
        f["best"] = f is chosen
        f["reasons"], f["worse"] = reasons, worse
        f["why"] = why if f is chosen else []
    # What the kept copy would get from the others when the photo tools carry out the choice.
    gains = [x for x in _missing(chosen) if any(x not in _missing(g) for g in files if g is not chosen)]
    return chosen["id"], gains


def _size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return str(n)


def tabs(connection):
    ensure(connection)
    decided = {r["key"] for r in connection.execute("SELECT key FROM decisions")}
    out = []
    for name, tab in TABS.items():
        groups = _tab_groups(connection, name)
        open_ = sum(1 for g in groups if key_of(g["ids"]) not in decided)
        out.append({"tab": name, "label": tab["label"], "about": tab["about"], "groups": len(groups), "open": open_,
                    "files": sum(len(g["ids"]) for g in groups)})
    return out


def page(connection, items, tab, state="open", offset=0, limit=12):
    ensure(connection)
    choices = {r["key"]: r for r in connection.execute("SELECT * FROM decisions WHERE tab = ?", (tab,))}
    groups = _tab_groups(connection, tab)
    wanted = [g for g in groups if (key_of(g["ids"]) in choices) == (state == "decided")]
    # Biggest savings first: the most bytes the other copies take.
    sized = []
    for g in wanted:
        sizes = [items[i].size for i in g["ids"] if i in items]
        sized.append((sum(sizes) - max(sizes, default=0), g))
    sized.sort(key=lambda x: (-x[0], x[1]["ids"][0]))
    shown = []
    for spare, g in sized[offset:offset + limit]:
        files = _facts(connection, g["ids"], items)
        if len(files) < 2:
            continue
        best_id, gains = best(files)
        key = key_of(g["ids"])
        choice = choices.get(key)
        shown.append({"key": key, "kinds": [KIND_TEXT[k] for k in g["kinds"]], "files": files, "best": best_id,
                      "gains": gains, "spare": spare,
                      "choice": {"keep": json.loads(choice["keep"]), "at": choice["at"], "by": choice["by_name"],
                                 "applied": choice["applied_at"]} if choice else None})
    totals = connection.execute(
        "SELECT COUNT(*), COALESCE(SUM(f.size), 0) FROM decisions d, json_each(d.drop_ids) j CROSS JOIN files f ON f.id = j.value "
        "WHERE d.applied_at IS NULL AND f.present = 1").fetchone()
    return {"tab": tab, "state": state, "total": len(wanted), "offset": offset, "groups": shown,
            "chosen": {"files_to_go": totals[0], "bytes_to_free": totals[1]}}


class Refused(ValueError):
    pass


def decide(connection, tab, key, keep, by):
    ensure(connection)
    group = next((g for g in _tab_groups(connection, tab) if key_of(g["ids"]) == key), None)
    if group is None:
        raise Refused("That group isn't there any more: the copies changed since the page was loaded.")
    keep = sorted({int(i) for i in keep})
    if not keep:
        raise Refused("Keep at least one copy.")
    if not set(keep) <= set(group["ids"]):
        raise Refused("Only files of this group can be kept.")
    drop = [i for i in group["ids"] if i not in keep]
    with db.transaction(connection):
        connection.execute(
            "INSERT OR REPLACE INTO decisions (key, tab, files, keep, drop_ids, by_name, at, applied_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
            (key, tab, json.dumps(group["ids"]), json.dumps(keep), json.dumps(drop), by, db.now()))
    return {"key": key, "keep": keep, "drop": drop}


def undo(connection, key):
    ensure(connection)
    with db.transaction(connection):
        gone = connection.execute("DELETE FROM decisions WHERE key = ? AND applied_at IS NULL", (key,)).rowcount
    return gone > 0


def plan(connection):
    """The saved choices not yet carried out, for the photo tools: per group the files to keep, the files to
    delete and, for each kept file, the tags it lacks with the file to copy them from."""
    ensure(connection)
    items = {i.id: i for i in dashboard.Snapshot(connection).items}
    out = []
    for row in connection.execute("SELECT * FROM decisions WHERE applied_at IS NULL ORDER BY at"):
        ids = json.loads(row["files"])
        files = {f["id"]: f for f in _facts(connection, ids, items)}
        keep, drop = json.loads(row["keep"]), json.loads(row["drop_ids"])
        if any(i not in files for i in keep + drop):
            out.append({"key": row["key"], "skip": "a file moved or went since the choice"})
            continue
        copy = []
        for k in keep:
            for field in _missing(files[k]):
                source = next((d for d in drop if field not in _missing(files[d])), None)
                if source:
                    copy.append({"to": files[k]["path"], "field": field, "from": files[source]["path"]})
        out.append({"key": row["key"], "keep": [files[i]["path"] for i in keep],
                    "delete": [files[i]["path"] for i in drop], "copy_tags": copy})
    return out
