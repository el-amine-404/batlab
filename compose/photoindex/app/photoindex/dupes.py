"""Groups of copies to review side by side, the best copy of each, and what the
person chose to keep. Nothing here deletes anything: a choice is only saved
(the decisions table); the library is read-only to photoindex, and a choice is
carried out on lab2 by the photo tools (core.py), which first copy the tags a
kept file lacks from the copies that go.

A group is every file joined by the pairs of one tab's kinds (similar.py)."""

import collections
import hashlib
import json

from . import dashboard, db

TABS = {
    "copies": {"kinds": ("exact", "same-picture", "copy"), "label": "Copies of a photo",
               "about": "The same photo more than once: byte for byte, with other tags, or saved again smaller."},
    "videos": {"kinds": ("video-copy",), "label": "Copies of a video",
               "about": "The same video more than once, often re-encoded smaller by a messaging app."},
    "bursts": {"kinds": ("similar-shot",), "label": "Bursts",
               "about": "Photos taken within a minute that look the same. Often worth keeping one or two."},
    "lookalikes": {"kinds": ("look-alike",), "label": "Look-alikes",
                   "about": "Photos that look the same but were taken at other times, such as a print photographed twice."},
    "overlap": {"kinds": ("video-overlap",), "label": "Videos that overlap",
                "about": "Part of one video is in the other: a cut, or a video joined from others."},
}
KIND_TEXT = {"exact": "Byte-for-byte the same", "same-picture": "The same picture, other tags",
             "copy": "Saved again, looks the same", "video-copy": "The same video", "similar-shot": "Taken moments apart",
             "look-alike": "Looks the same", "video-overlap": "Part of the same video"}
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
    connection.executescript(SCHEMA)


def key_of(ids):
    return hashlib.blake2s(",".join(str(i) for i in sorted(ids)).encode(), digest_size=8).hexdigest()


def _groups(connection, kinds):
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    strongest = {}
    rows = connection.execute(
        f"SELECT s.a, s.b, s.kind, s.score FROM similar s JOIN files fa ON fa.id = s.a AND fa.present = 1 "
        f"JOIN files fb ON fb.id = s.b AND fb.present = 1 WHERE s.kind IN ({','.join('?' * len(kinds))})", kinds)
    for a, b, kind, score in rows:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
        strongest[(a, b)] = kind
    members = collections.defaultdict(list)
    for x in list(parent):
        members[find(x)].append(x)
    groups = []
    for ids in members.values():
        ids.sort()
        found = {k for (a, b), k in strongest.items() if a in ids}
        groups.append({"ids": ids, "kinds": [k for k in kinds if k in found]})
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


def best(files):
    """The copy to keep: the most real pixels (as decoded, not as the tags say), then the most tags, then the
    bigger file, then the one found first. Within 2 % of the most pixels counts as as many."""
    most = max(f["pixels"] for f in files) or 1

    def rank(f):
        return (f["pixels"] >= 0.98 * most, _tag_points(f), f["pixels"], f["size"], -f["id"])

    chosen = max(files, key=rank)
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
        f["best"] = f is chosen
        f["reasons"], f["worse"] = reasons, worse
    # What the kept copy would get from the others when the photo tools carry out the choice.
    gains = [x for x in _missing(chosen) if any(x not in _missing(g) for g in files if g is not chosen)]
    return chosen["id"], gains


def tabs(connection):
    ensure(connection)
    decided = {r["key"] for r in connection.execute("SELECT key FROM decisions")}
    out = []
    for name, tab in TABS.items():
        groups = _groups(connection, tab["kinds"])
        open_ = sum(1 for g in groups if key_of(g["ids"]) not in decided)
        out.append({"tab": name, "label": tab["label"], "about": tab["about"], "groups": len(groups), "open": open_,
                    "files": sum(len(g["ids"]) for g in groups)})
    return out


def page(connection, items, tab, state="open", offset=0, limit=12):
    ensure(connection)
    kinds = TABS[tab]["kinds"]
    choices = {r["key"]: r for r in connection.execute("SELECT * FROM decisions WHERE tab = ?", (tab,))}
    groups = _groups(connection, kinds)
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
        "SELECT COUNT(*), COALESCE(SUM(f.size), 0) FROM decisions d, json_each(d.drop_ids) j JOIN files f ON f.id = j.value "
        "WHERE d.applied_at IS NULL AND f.present = 1").fetchone()
    return {"tab": tab, "state": state, "total": len(wanted), "offset": offset, "groups": shown,
            "chosen": {"files_to_go": totals[0], "bytes_to_free": totals[1]}}


class Refused(ValueError):
    pass


def decide(connection, tab, key, keep, by):
    ensure(connection)
    group = next((g for g in _groups(connection, TABS[tab]["kinds"]) if key_of(g["ids"]) == key), None)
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
