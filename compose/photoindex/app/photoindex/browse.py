"""The Photos page: every photo and video of the library with what is known of it (where it was taken and how
sure, the date, the faces and who they are, a filter, a turned picture, a place shown), to find the ones to fix.

Everything is worked out in memory from the dashboard's snapshot (the files, a minute old at most) and from
Extras (faces, names, filters: made again only when one of those changed), so a filter or a page is a pass over
the list, not a query. Filters are facets: values of one facet are OR (no place, or about 50 km), facets are AND
(and with faces to name). Each value's count is what the other facets leave, so a count says what a click gives.
"""

import collections
import threading

from . import dashboard, search
from .faces import roll

# A facet: its values in order, each with a label and what it means (for the chip's hover).
FACETS = {
    "kind": [("photo", "Photos", "Still pictures"), ("video", "Videos", "Moving pictures")],
    "place": [("exact", "Exact", "Within 1 km: from the phone's GPS, or a spot put on the map"),
              ("1km", "About 1 km", "A neighbourhood: set from a district or a rough spot"),
              ("5km", "About 5 km", "A town: set from the town's name"),
              ("50km", "About 50 km", "A region: set from a province or a country"),
              ("none", "No place", "Nothing says where it was taken")],
    "from": [("file", "The camera", "The phone or camera wrote it into the photo"),
             ("sidecar", "A photo tool", "In the photo's .xmp sidecar, written by the photo tools or Immich"),
             ("set", "Set here", "Set in photoindex; written into the file later, after the plan is agreed"),
             ("none", "Nowhere", "No place at all")],
    "date": [("zone", "Exact moment", "The date, the hour and the time zone"),
             ("nozone", "No time zone", "The right day and hour; the zone is unknown"),
             ("hand", "Set by hand", "In a sidecar: the photo tools or Immich"),
             ("none", "No date", "No date in the file")],
    "faces": [("none", "No face", "No face found or drawn"),
              ("named", "All named", "Every face is someone named (or said to be a stranger)"),
              ("to_name", "Faces to name", "At least one clear face nobody named yet"),
              ("small", "Small faces to name", "Only small or blurred faces left to name: often people in the background, "
                                               "sometimes the only face of an old phone photo")],
    "filter": [("yes", "Filtered", "A filter or effect changed how it looks (found, or said by hand)"),
               ("no", "No filter", "")],
    "turn": [("maybe", "Maybe turned", "The turn model says it is shown turned: look, and turn it the way it says "
                                       "(a person lying down or a shot from above is left as it is)"),
             ("auto", "Turned by itself", "Turned by photoindex: the turn model sure and Qwen3-VL choosing the same turn. "
                                          "Look, and undo any in the History"),
             ("ok", "Upright", "Upright, lying down or seen from above, or not sure")],
    "shown": [("yes", "A place shown", "A monument or building it shows is said"), ("no", "Nothing shown said", "")],
}
SORTS = ("date", "date_desc", "name", "faces", "size", "match")  # match: with shows (words), the closest first
SIDEWAYS = 65  # degrees: a face turned more than this is lying, sideways or upside down
GOOD_FACE = 0.6


_rolls = {}  # (face id, (width, height)) -> how far it lies, in degrees


class Extras:
    """What the files' rows don't hold, per file: the faces, who they are, a filter, a place shown, the turn."""

    def __init__(self, connection, pixels):
        marks = {r[0] for r in connection.execute("SELECT face_id FROM face_marks WHERE person_id IN (0, -2)")}
        names = {r[0]: r[1] for r in connection.execute("SELECT id, name FROM people WHERE name != ''")}
        self.faces = collections.Counter()
        self.to_name = collections.Counter()
        self.small = collections.Counter()  # unnamed faces too small or unsure to be "to name" (often the background)
        self.people = collections.defaultdict(list)
        turned, upright = collections.Counter(), collections.Counter()
        lying = []
        for fid, file_id, person, size, score, sure in connection.execute(
                "SELECT id, file_id, person_id, size_px, score, t = -1 AND landmarks IS NOT NULL AND landmarks != '' FROM faces"):
            if fid in marks and person is None:
                continue
            self.faces[file_id] += 1
            if person in names:
                if person not in self.people[file_id]:
                    self.people[file_id].append(person)
            elif (size or 0) >= 40 and (score or 0) >= GOOD_FACE:
                self.to_name[file_id] += 1
            else:  # in a group with no name yet, or in none
                self.small[file_id] += 1
            if sure and (score or 0) >= GOOD_FACE:
                lying.append((fid, file_id, pixels.get(file_id) or (1, 1)))
        # A face's roll is worked out from its landmarks once (they never change: a face found again is a new one).
        where = connection.execute("PRAGMA database_list").fetchone()[2]
        lying = [(fid, file_id, (where, size)) for fid, file_id, size in lying]
        missing, found = [fid for fid, _, size in lying if (fid, size) not in _rolls], {}
        for k in range(0, len(missing), 900):
            part = missing[k:k + 900]
            for fid, landmarks in connection.execute(f"SELECT id, landmarks FROM faces WHERE id IN ({','.join('?' * len(part))})", part):
                found[fid] = landmarks
        for fid, file_id, size in lying:
            if (fid, size) not in _rolls and fid in found:
                _rolls[(fid, size)] = abs(roll(found.pop(fid), *size[1]))
            (turned if _rolls.get((fid, size), 0) > SIDEWAYS else upright)[file_id] += 1
        self.names = names
        # The turn model's guess where there is one (turns.py); the faces' old guess only for the photos not guessed yet.
        from . import turns
        guessed = turns.verdicts(connection)
        self.turned = {f for f, (v, _) in guessed.items() if v in ("maybe", "sure")}
        self.turned |= {f for f, n in turned.items() if n > upright[f] and f not in guessed}
        self.turn_fix = {f: q for f, (v, q) in guessed.items() if v in ("maybe", "sure")}
        self.turned_auto = turns.turned_by_itself(connection)
        self.filtered = {r[0] for r in connection.execute(
            "SELECT file_id FROM photo_filter WHERE COALESCE(by_hand, found) = 1")}
        self.shown = {r[0] for r in connection.execute("SELECT DISTINCT file_id FROM photo_places")}
        # Someone said to be in a photo without a box round their face counts with its people.
        from . import fixes
        for file_id, persons in fixes.people_in(connection).items():
            for person in persons:
                if person in names and person not in self.people[file_id]:
                    self.people[file_id].append(person)


_lock = threading.Lock()
_extras = {"key": None, "value": None}

STAMP = """SELECT (SELECT COUNT(*) FROM faces), (SELECT COALESCE(MAX(id), 0) FROM faces),
                  (SELECT COALESCE(MAX(id), 0) FROM people_changes), (SELECT COUNT(*) FROM face_marks),
                  (SELECT COUNT(*) FROM photo_filter), (SELECT COUNT(*) FROM photo_places),
                  (SELECT COUNT(*) FROM photo_people), (SELECT COALESCE(MAX(rowid), 0) FROM photo_people),
                  (SELECT COALESCE(MAX(rowid), 0) FROM face_marks), (SELECT COALESCE(MAX(rowid), 0) FROM photo_filter),
                  (SELECT COALESCE(MAX(rowid), 0) FROM photo_places),
                  (SELECT COUNT(*) FROM turn_guess), (SELECT COALESCE(MAX(rowid), 0) FROM turn_guess),
                  (SELECT COUNT(*) FROM turn_auto), (SELECT COALESCE(MAX(rowid), 0) FROM turn_set)"""


def extras(connection, snap):
    """Extras, made again only when the faces, the names, the marks, the filters or the places shown changed."""
    from . import filtered, fixes, people, shown, turns
    people.ensure(connection)
    turns.ensure(connection)
    fixes.ensure(connection)
    filtered.ensure(connection)
    shown.ensure(connection)
    # Not made again for a new snapshot: the faces' rows say all it holds (a new photo's faces change the stamp).
    key = (connection.execute("PRAGMA database_list").fetchone()[2], *connection.execute(STAMP).fetchone())
    with _lock:
        if _extras["key"] != key:
            pixels = {i.id: i.pixels for i in snap.items if i.pixels}
            _extras["value"], _extras["key"] = Extras(connection, pixels), key
        return _extras["value"]


class _Table:
    """Each file's facet values and the files in each order, worked out once for a snapshot and its extras; and
    the last questions' answers (paging, Load more, back: no work)."""

    def __init__(self, snap, x, old=None):
        self.snap, self.x = snap, x
        self.orders, self.answers = {}, collections.OrderedDict()
        if old is None:
            self.rows = [(item, _values(item, x)) for item in snap.items]
            return
        # A few files edited by hand: only theirs worked out again, the orders kept and sorted again (nearly sorted
        # already: a few ms).
        changed = {i.id: (i, _values(i, x)) for i in snap.items if i.id in snap.patched_ids}
        def swap(rows):
            out = [changed.get(r[0].id, r) for r in rows if r[0].id not in snap.patched_ids or r[0].id in changed]
            had = {r[0].id for r in rows}
            return out + [row for i, row in changed.items() if i not in had]  # shown again (out of the trash)
        self.rows = swap(old.rows)
        for sort, rows in old.orders.items():
            self.orders[sort] = self._sorted(swap(rows), sort)

    def order(self, sort):
        if sort not in self.orders:
            self.orders[sort] = self._sorted(list(self.rows), sort)
        return self.orders[sort]

    def _sorted(self, rows, sort):
        x = self.x
        if sort == "name":
            rows.sort(key=lambda r: r[0].path)
        elif sort == "faces":
            rows.sort(key=lambda r: (-x.faces[r[0].id], r[0].path))
        elif sort == "size":
            rows.sort(key=lambda r: (-r[0].size, r[0].path))
        else:
            # Undated last either way: they are found with the Date filter.
            rows.sort(key=lambda r: (r[0].date or (0, 0, 0), r[0].path), reverse=sort == "date_desc")
            rows.sort(key=lambda r: r[0].date is None)
        return rows


_tables = []  # the last two (the one answering, and a new one made aside)
ANSWERS_KEPT = 48


def _table_for(snap, x):
    with _lock:
        for table in _tables:
            if table.snap is snap and table.x is x:
                return table
        before = getattr(snap, "patched_from", None)
        old = next((t for t in _tables if t.x is x and before is not None and t.snap is before), None)
        table = _Table(snap, x, old)
        _tables.insert(0, table)
        del _tables[2:]
        return table


def warm(connection, snap):
    """The photo list's work for a new snapshot, done aside (the first page then answers in a few ms)."""
    _table_for(snap, extras(connection, snap)).order("date")


def _values(item, x):
    """The value of each facet for one file."""
    place = "none" if item.lat is None else dashboard.precision(item.error_m)
    date = ("none" if not item.date else "hand" if item.date_by_hand else "zone" if item.zone else "nozone")
    faces = x.faces[item.id]
    return {"kind": item.kind, "place": place, "from": item.place_from or "none", "date": date,
            "faces": "none" if not faces else "to_name" if x.to_name[item.id] else "small" if x.small[item.id] else "named",
            "filter": "yes" if item.id in x.filtered else "no",
            "turn": "auto" if item.id in x.turned_auto else "maybe" if item.id in x.turned and not item.turn_by_hand else "ok",
            "shown": "yes" if item.id in x.shown else "no"}


def _row(item, values, x, shows=None):
    row = {"id": item.id, "path": item.path, "name": item.path.rsplit("/", 1)[-1], "folder": item.folder,
            "kind": item.kind, "date": "%04d-%02d-%02d" % item.date if item.date else None, "is": values,
            "error_m": item.error_m, "faces_n": x.faces[item.id], "to_name": x.to_name[item.id], "small_faces": x.small[item.id],
            "people": [{"key": f"p{p}", "name": x.names[p]} for p in x.people[item.id]],
            "size": item.size, "duration": round(item.duration) if item.duration else None, "camera": item.camera,
            "turn": item.turn, "moved_from": item.moved_from}
    if values.get("turn") == "maybe" and item.id in x.turn_fix:
        row["turn_fix"] = x.turn_fix[item.id]  # quarters clockwise the turn model would turn it
    if shows:
        row["match"] = round(shows.score[item.id], 3)
    return row


def find(snap, x, wanted=None, folder="", deep=True, words="", people=(), year=None, sort="date", offset=0, limit=120,
         camera="", ids=None, people_any=False, shows=None):
    """The files that pass every filter, a page of them, and each facet value's count among the files the other
    facets (and the folder, the words, the people, the year) leave. people: all of them in it (people_any: one of
    them); "people" in the answer: how many of the files the other filters leave each person is in. shows: what
    they show, found by words (words.Found): only those, and with sort "match" the closest first."""
    wanted = {k: set(v) for k, v in (wanted or {}).items() if k in FACETS and v}
    folder = folder.strip("/")
    camera = " ".join(str(camera or "").split()).lower()
    words = search.words_of(words)  # matched against the folder it is shown in and its name (search.py)
    people = [int(p[1:]) for p in people if p[1:].isdigit()]
    table = _table_for(snap, x)
    key = (tuple(sorted((k, frozenset(v)) for k, v in wanted.items())), folder, deep, tuple(words), tuple(people), year, sort,
           camera, frozenset(ids) if ids is not None else None, bool(people_any), shows.key if shows else None)
    if shows:
        ids = set(shows.score) if ids is None else ids & set(shows.score)
    with _lock:
        answer = table.answers.get(key)
        if answer is not None:
            table.answers.move_to_end(key)
    if answer is None:
        answer = _find(table, x, wanted, folder, deep, words, people, year, "date" if sort == "match" else sort, camera, ids, people_any)
        if shows and sort == "match":
            answer[0].sort(key=lambda row: -shows.score[row[0].id])
        with _lock:
            table.answers[key] = answer
            while len(table.answers) > ANSWERS_KEPT:
                table.answers.popitem(last=False)
    kept, counts, with_whom = answer
    if limit == 0:  # only which ones: to pick them all
        return {"total": len(kept), "ids": [item.id for item, _ in kept]}
    return {"total": len(kept), "offset": offset,
            "facets": [{"key": k, "values": [{"id": v, "label": label, "hint": hint, "count": counts[k][v]}
                                             for v, label, hint in FACETS[k]]} for k in FACETS],
            "people": [{"key": f"p{p}", "count": n} for p, n in with_whom.most_common()],
            "files": [_row(item, values, x, shows) for item, values in kept[offset:offset + limit]]}


def _find(table, x, wanted, folder, deep, words, people, year, sort, camera, ids, people_any=False):
    counts = {k: collections.Counter() for k in FACETS}
    with_whom = collections.Counter()  # each person: the files they are in among those the other filters leave
    kept = []
    inside = folder + "/"
    for item, values in table.order(sort):
        if folder and not (item.folder == folder or (deep and item.folder.startswith(inside))):
            continue
        if words and not search.matches(words, item.search_text()):
            continue
        if year and (not item.date or item.date[0] != year):
            continue
        if camera and item.camera.lower() != camera:
            continue
        if ids is not None and item.id not in ids:
            continue
        missed = None
        for k, v in wanted.items():
            if values[k] not in v:
                if missed is not None:
                    missed = False
                    break
                missed = k
        if missed is None:
            here = x.people[item.id]
            for p in here:
                with_whom[p] += 1
            if people and not (any if people_any else all)(p in here for p in people):
                continue
            kept.append((item, values))
            for k in FACETS:
                counts[k][values[k]] += 1
        elif missed:
            if people and not (any if people_any else all)(p in x.people[item.id] for p in people):
                continue
            counts[missed][values[missed]] += 1
    return kept, counts, with_whom


def folders(snap, under=""):
    """The folders in one (the library's top when ''): [{name, path, files, folders}], by name; files counts the
    ones in it and below, folders how many it holds."""
    under = under.strip("/")
    prefix = under + "/" if under else ""
    files, inner = collections.Counter(), collections.defaultdict(set)
    for item in snap.items:
        if not item.folder or not (item.folder + "/").startswith(prefix) or item.folder == under:
            continue
        rest = item.folder[len(prefix):].split("/")
        files[rest[0]] += 1
        if len(rest) > 1:
            inner[rest[0]].add(rest[1])
    return [{"name": n, "path": prefix + n, "files": files[n], "folders": len(inner[n])} for n in sorted(files)]


def parse(query):
    """The facets asked in a query string's own params: place=none,5km&faces=to_name."""
    return {k: [v for v in str(query.get(k, "")).split(",") if v in {x[0] for x in FACETS[k]}] for k in FACETS}


