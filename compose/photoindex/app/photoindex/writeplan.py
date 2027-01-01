"""Step 7, before it is run: what it will write into the files and do on lab2, folder by folder, and what to look
at first (the Write into the files page, #/write). Reads only: nothing here writes a file.

Step 7 writes, into each file: the date set here (EXIF DateTimeOriginal and its zone), a turn (only the
orientation tag), the place (EXIF GPS with how sure, IPTC LocationCreated: taken.to_write), the places it shows
(IPTC LocationShown), and the names of the people in it (XMP PersonInImage: the faces named and the people said
to be in it, not names whose spelling is not sure or that stand for a relation, tree.name_state). On lab2 it
moves files to the folder chosen (with their sidecars, never over a file) and deletes the trash emptied."""

import collections
import math

from . import changes, fixes, shown, taken, trash, tree

# Kinds of file exiftool can't write tags into: they are left as they are (and said).
CANT_WRITE = {"avi", "mkv", "wmv", "mpg", "mpeg", "mts", "m2ts", "bmp", "3g2", "flv", "vob", "divx"}
FAR_M = 150  # a place set this far from the file's own GPS is looked at first
PARTS = ("date", "turn", "place", "shown", "people", "move", "delete")


def _metres(lat1, lon1, lat2, lon2):
    return math.hypot((lat1 - lat2) * 111_320, (lon1 - lon2) * 111_320 * math.cos(math.radians((lat1 + lat2) / 2)))


def names_in(connection):
    """{file id: {name}}: the people named on its faces and the people said to be in it."""
    out = collections.defaultdict(set)
    for fid, name in connection.execute(
            "SELECT f.file_id, p.name FROM faces f JOIN people p ON p.id = f.person_id WHERE p.name != '' "
            "UNION SELECT x.file_id, p.name FROM photo_people x JOIN people p ON p.id = x.person_id WHERE p.name != ''"):
        out[fid].add(name)
    return out


def changes_by_file(connection):
    """{file id: {part: what}} for every file step 7 changes, and the files it deletes (part 'delete')."""
    fixes.ensure(connection)
    taken.ensure(connection)
    shown.ensure(connection)
    trash.ensure(connection)
    by = collections.defaultdict(dict)
    for fid, when, zone, own in connection.execute(
            "SELECT d.file_id, d.taken, d.zone, m.date_taken FROM date_set d JOIN files f ON f.id = d.file_id AND f.present = 1 "
            "LEFT JOIN meta m ON m.file_id = d.file_id WHERE d.written_at IS NULL"):
        by[fid]["date"] = {"to": when, "zone": zone, "own": own}
    for fid, quarters in connection.execute(
            "SELECT t.file_id, t.quarters FROM turn_set t JOIN files f ON f.id = t.file_id AND f.present = 1 WHERE t.written_at IS NULL"):
        by[fid]["turn"] = {"quarters": quarters}
    ids = {p: i for i, p in connection.execute("SELECT id, path FROM files WHERE present = 1")}
    own_gps = {r[0]: (r[1], r[2]) for r in connection.execute(
        "SELECT m.file_id, m.gps_lat, m.gps_lon FROM gps_set g JOIN meta m ON m.file_id = g.file_id "
        "WHERE g.written_at IS NULL AND m.gps_lat IS NOT NULL")}
    for row in taken.to_write(connection):
        fid = ids.get(row["path"])
        if fid is None:
            continue
        own = own_gps.get(fid)
        loc = row["location_created"]
        by[fid]["place"] = {"lat": row["lat"], "lon": row["lon"], "error_m": row["error_m"],
                            "name": ", ".join(x for x in (loc["Sublocation"], loc["City"], loc["CountryName"]) if x),
                            "private": row["private"], "moved_m": round(_metres(row["lat"], row["lon"], *own)) if own else None}
    for fid, name in connection.execute(
            "SELECT pp.file_id, p.name FROM photo_places pp JOIN places p ON p.id = pp.place_id "
            "JOIN files f ON f.id = pp.file_id AND f.present = 1"):
        by[fid].setdefault("shown", {"names": []})["names"].append(name)
    for fid, names in names_in(connection).items():
        kept = sorted(n for n in names if not tree.name_state(n))
        held = sorted(n for n in names if tree.name_state(n))
        if kept or held:
            by[fid]["people"] = {"names": kept, "held": held}
    for fid, folder in connection.execute(
            "SELECT m.file_id, m.folder FROM move_set m JOIN files f ON f.id = m.file_id AND f.present = 1 WHERE m.written_at IS NULL"):
        by[fid]["move"] = {"to": folder}
    for (fid,) in connection.execute("SELECT t.file_id FROM trash_set t JOIN files f ON f.id = t.file_id AND f.present = 1 "
                                     "WHERE t.emptied_at IS NOT NULL AND t.deleted_at IS NULL"):
        by[fid] = {"delete": {}}  # deleted: nothing else of it is written
    return by


def plan(connection, items):
    """{totals, files, clashes, folders}: items, the dashboard's snapshot items (for paths, kinds, sizes)."""
    by = changes_by_file(connection)
    item_of = {i.id: i for i in items}
    item_of.update(_trashed(connection, set(by) - set(item_of)))
    present = {i.path.lower() for i in items}
    totals = collections.Counter()
    folders = collections.defaultdict(lambda: collections.Counter())
    held_names = collections.Counter()
    cant, far, own_date, onto, moved_gps = [], [], [], [], []
    for fid, parts in by.items():
        item = item_of.get(fid)
        if item is None:
            continue
        people = parts.get("people")
        for n in (people or {}).get("held", []):
            held_names[n] += 1
        real = {k for k in parts if k != "people" or people["names"]}
        if not real:
            continue
        folders[item.folder]["files"] += 1
        for k in real:
            totals[k] += 1
            folders[item.folder][k] += 1
        if item.ext.lower() in CANT_WRITE and real & {"date", "turn", "place", "shown", "people"}:
            cant.append(fid)
        place = parts.get("place")
        if place and place["moved_m"] is not None:
            (far if place["moved_m"] > FAR_M else moved_gps).append(fid)
        date = parts.get("date")
        if date and date["own"] and date["own"][:10].replace(":", "-") != date["to"][:10]:
            own_date.append(fid)
        move = parts.get("move")
        if move and f"{move['to']}/{item.path.rsplit('/', 1)[-1]}".lower() in present:
            onto.append(fid)
    totals["files"] = sum(f["files"] for f in folders.values())
    edited = changes.waiting(connection)["waiting"]
    clashes = []
    def clash(key, level, title, about, files=()):
        clashes.append({"key": key, "level": level, "title": title, "about": about, "count": len(files) if files else 0,
                        "files": sorted(files)[:2000]})
    if onto:
        clash("onto", "stop", f"{len(onto):,} moves onto a file of the same name",
              "Step 7 moves nothing over a file: these stay where they are until one is renamed or moved elsewhere.", onto)
    if edited:
        clashes.append({"key": "edited", "level": "stop", "title": f"{edited:,} files edited since they were last read",
                        "about": "Read again in the night's run (or now, from the Overview); step 7 waits for them.", "count": edited, "files": []})
    if far:
        clash("far", "look", f"{len(far):,} places more than {FAR_M} m from the file's own GPS",
              "The place set here replaces where the file says it was taken: check they are right.", far)
    if own_date:
        clash("date", "look", f"{len(own_date):,} dates other than the file's own",
              "The date set here replaces the day the file says it was taken.", own_date)
    if held_names:
        parts = ", ".join(f"{n} ({c:,})" for n, c in held_names.most_common(6))
        clashes.append({"key": "names", "level": "look", "title": f"{len(held_names):,} names not written until they are sure",
                        "about": f"A * (spelling not sure) or a word for the relation: {parts}. Rename them on People to have them written.",
                        "count": sum(held_names.values()), "files": [], "names": [n for n, _ in held_names.most_common()]})
    if cant:
        kinds = ", ".join(sorted({item_of[f].ext.upper() for f in cant}))
        clash("cant", "look", f"{len(cant):,} files that can't hold tags ({kinds})",
              "Left as they are: what was set stays in the index only.", cant)
    if moved_gps:
        clash("near", "note", f"{len(moved_gps):,} files' own GPS moved by less than {FAR_M} m",
              "To your place's exact point: photos of one place then say one point.", moved_gps)
    if totals["move"]:
        clashes.append({"key": "immich", "level": "note", "title": f"Immich sees {totals['move']:,} moved files as new ones",
                        "about": "Their albums and faces there are lost; here nothing is lost.", "count": totals["move"], "files": []})
    if totals["delete"]:
        clashes.append({"key": "delete", "level": "note", "title": f"{totals['delete']:,} files deleted for good",
                        "about": "The trash emptied: not in the library any more after step 7.", "count": totals["delete"], "files": []})
    rows = [{"folder": name, **{k: f[k] for k in ("files",) + PARTS}} for name, f in folders.items()]
    rows.sort(key=lambda r: (-r["files"], r["folder"]))
    return {"totals": {k: totals[k] for k in ("files",) + PARTS}, "clashes": clashes, "folders": rows}


class _File:
    """What plan needs of a file the snapshot leaves out (in the trash): its path, folder, kind and extension."""

    def __init__(self, file_id, path, kind, ext):
        self.id, self.path, self.kind, self.ext = file_id, path, kind, ext or ""
        self.folder = path.rsplit("/", 1)[0] if "/" in path else ""


def _trashed(connection, ids):
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r[0]: _File(*r) for r in connection.execute(f"SELECT id, path, kind, ext FROM files WHERE id IN ({marks})", sorted(ids))}


def folder_files(connection, items, folder, limit=500):
    """Each file of one folder that step 7 changes, with what: [{id, name, kind, parts}], by name."""
    by = changes_by_file(connection)
    items = list(items) + list(_trashed(connection, set(by) - {i.id for i in items}).values())
    out = []
    for i in sorted((i for i in items if i.folder == folder and i.id in by), key=lambda i: i.path):
        parts = by[i.id]
        if "people" in parts and not parts["people"]["names"] and len(parts) == 1:
            continue
        out.append({"id": i.id, "name": i.path.rsplit("/", 1)[-1], "kind": i.kind, "ext": i.ext.lower(),
                    "cant": i.ext.lower() in CANT_WRITE, "parts": parts})
        if len(out) >= limit:
            break
    return out
