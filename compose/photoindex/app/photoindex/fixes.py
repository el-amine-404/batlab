"""What is set here for many photos at once, besides the place (taken.py): the date, the turn, and the people
in it whose face isn't drawn. Kept apart from what was read from the files, as the place is, so what the file
says stays known and the History can put it back; written into the files in step 7, once the plan is agreed.

  - date_set: when it was taken (2013-11-02T21:45:49, and the zone when known): wins over the file's date.
  - turn_set: how the picture is to be turned to stand upright, in quarters clockwise from how it is shown
    now (what the file's orientation tag, or a video's rotation, already does is counted in "now"). Step 7
    writes the orientation tag (or a video's rotation), never the pixels.
  - photo_people: someone who is in the photo or video, said without a box round their face (a group
    photo, a video): counted with the people of the photo.
  - move_set: the folder it is to go to (01_FAMILY/2013-11-02_BIRTHDAY): shown in it at once, the file moved
    there in step 7 (with its sidecars), never over another file.
"""

import bisect
import collections
import re

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS date_set (
    file_id     INTEGER PRIMARY KEY,
    taken       TEXT NOT NULL,             -- 2013-11-02T21:45:49
    zone        TEXT NOT NULL DEFAULT '',  -- +01:00, or '' when not known
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    written_at  TEXT
);
CREATE TABLE IF NOT EXISTS turn_set (
    file_id     INTEGER PRIMARY KEY,
    quarters    INTEGER NOT NULL,          -- 1, 2 or 3 quarters clockwise, from how it is shown now
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    written_at  TEXT
);
CREATE TABLE IF NOT EXISTS photo_people (
    file_id     INTEGER NOT NULL,
    person_id   INTEGER NOT NULL,
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (file_id, person_id)
);
CREATE TABLE IF NOT EXISTS move_set (
    file_id     INTEGER PRIMARY KEY,
    folder      TEXT NOT NULL,             -- where it goes, from the library's top: 06_TRIPS/TESTLAND/TESTVILLE
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    written_at  TEXT
);
"""
SAME = {"date_set": 3, "turn_set": 2, "photo_people": 2, "move_set": 2}
# A folder's name: no slash or what Windows and phones refuse, not hidden, no space or dot at its ends.
FOLDER_PART = re.compile(r'^(?![. ])[^/\\\x00-\x1f<>:"|?*]{1,120}(?<![. ])$')
DEEPEST = 8
DATE = re.compile(r"^(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d))?)?$")
ZONE = re.compile(r"^[+-](0\d|1[0-4]):[0-5]\d$")
MOST = 5000


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)


def _ids(connection, file_ids):
    from . import people
    file_ids = sorted({int(f) for f in file_ids})[:MOST]
    if not file_ids:
        raise people.Refused("Pick the photos first.")
    known = {r[0]: r[1] for r in people._rows(connection, "SELECT id, path FROM files WHERE present = 1 "
                                                          "AND kind IN ('photo', 'video') AND id IN ({})", file_ids)}
    if len(known) != len(file_ids):
        raise people.Refused("A photo is gone: reload the page.")
    return file_ids, known


def _what(known, file_ids, one, many):
    first = known[file_ids[0]].rsplit("/", 1)[-1]
    return one.format(first) if len(file_ids) == 1 else many.format(f"{len(file_ids):,}", first)


def clean_date(text, zone=""):
    """'2013-11-02 21:45' → ('2013-11-02T21:45:00', ''); a day alone is noon. Refused when not a date."""
    from . import people
    match = DATE.match(str(text or "").strip())
    if not match:
        raise people.Refused("A date is 2013-11-02, or 2013-11-02 21:45.")
    year, month, day = int(match[1]), int(match[2]), int(match[3])
    hour, minute, second = int(match[4] or 12), int(match[5] or 0), int(match[6] or 0)
    if not (1900 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31 and hour < 24 and minute < 60 and second < 60):
        raise people.Refused("That isn't a date.")
    zone = str(zone or "").strip()
    if zone and not ZONE.match(zone):
        raise people.Refused("A time zone is like +01:00.")
    return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}", zone


def set_date(connection, file_ids, text, zone, by, shift_s=None):
    """When these were taken: one date for all, or (shift_s) each moved by that many seconds from the date it
    has (a camera's clock that was wrong). One change in the history."""
    from . import dashboard, people
    ensure(connection)
    with db.transaction(connection):
        file_ids, known = _ids(connection, file_ids)
        before = people._snap(connection, [], [], file_ids, [])
        now = db.now()
        rows = []
        if shift_s is not None:
            import datetime
            dates = _dates(connection, file_ids)
            for f in file_ids:
                if f not in dates:
                    continue
                moved = datetime.datetime.fromisoformat(dates[f][0]) + datetime.timedelta(seconds=int(shift_s))
                rows.append((f, moved.strftime("%Y-%m-%dT%H:%M:%S"), dates[f][1], now, by))
            if not rows:
                raise people.Refused("None of them has a date to move.")
            what = _what(known, file_ids, "Moved the date of {}", "Moved the date of {} photos ({} and others)")
        else:
            taken, zone = clean_date(text, zone)
            rows = [(f, taken, zone, now, by) for f in file_ids]
            what = _what(known, file_ids, f"Set when {{}} was taken: {taken.replace('T', ' ')}",
                         f"Set when {{}} photos were taken ({{}} and others): {taken.replace('T', ' ')}")
        connection.executemany("INSERT OR REPLACE INTO date_set (file_id, taken, zone, at, by_whom) VALUES (?, ?, ?, ?, ?)", rows)
        key = people._record(connection, what, by, [], [], before, key="", files=file_ids, places=[])
    dashboard.forget(file_ids)
    return key


def _dates(connection, file_ids):
    """{file_id: (2013-11-02T21:45:49, zone)}: the date known now (set here, the sidecar's, the file's)."""
    from . import dashboard, people
    out = {}
    for r in people._rows(connection, """
            SELECT f.id, d.taken, d.zone, s.date_taken AS side, m.date_taken AS own, m.date_offset
            FROM files f LEFT JOIN date_set d ON d.file_id = f.id LEFT JOIN meta m ON m.file_id = f.id
            LEFT JOIN (SELECT sidecar_of, MAX(id) AS id FROM files WHERE present = 1 AND lower(ext) = 'xmp'
                       AND sidecar_of IS NOT NULL GROUP BY sidecar_of) x ON x.sidecar_of = f.id
            LEFT JOIN meta s ON s.file_id = x.id WHERE f.id IN ({})""", file_ids):
        if r[1]:
            out[r[0]] = (r[1], r[2] or "")
            continue
        match = re.match(r"(\d{4})\D(\d\d)\D(\d\d)\D(\d\d)\D(\d\d)\D(\d\d)", str(r[3] or r[4] or ""))
        if match and dashboard.parse_date(match[0]):
            out[r[0]] = ("%s-%s-%sT%s:%s:%s" % match.groups(), r[5] or "")
    return out


def set_turn(connection, file_ids, quarters, by, relative=True):
    """Turns these photos: quarters clockwise (1, 2, 3; -1 is 3), added to a turn set before when relative,
    else from how the file shows it. 0 in all takes the turn away. One change in the history."""
    from . import dashboard, people
    ensure(connection)
    try:
        quarters = int(quarters) % 4
    except (TypeError, ValueError):
        raise people.Refused("A turn is 1, 2 or 3 quarters.") from None
    with db.transaction(connection):
        file_ids, known = _ids(connection, file_ids)
        before = people._snap(connection, [], [], file_ids, [])
        had = {r[0]: r[1] for r in people._rows(connection, "SELECT file_id, quarters FROM turn_set WHERE file_id IN ({})", file_ids)}
        now = db.now()
        for f in file_ids:
            q = (had.get(f, 0) + quarters) % 4 if relative else quarters
            if q:
                connection.execute("INSERT OR REPLACE INTO turn_set (file_id, quarters, at, by_whom) VALUES (?, ?, ?, ?)", (f, q, now, by))
            else:
                connection.execute("DELETE FROM turn_set WHERE file_id = ?", (f,))
        words = {0: "back as the file has it", 1: "a quarter right", 2: "upside down", 3: "a quarter left"}[quarters]
        what = _what(known, file_ids, f"Turned {{}} {words}", f"Turned {{}} photos ({{}} and others) {words}")
        key = people._record(connection, what, by, [], [], before, key="", files=file_ids, places=[])
    dashboard.forget(file_ids)
    return key


def turns(connection, file_ids=None):
    """{file_id: quarters} set here."""
    ensure(connection)
    if file_ids is None:
        return dict(connection.execute("SELECT file_id, quarters FROM turn_set").fetchall())
    from . import people
    return dict(people._rows(connection, "SELECT file_id, quarters FROM turn_set WHERE file_id IN ({})", list(file_ids)))


def add_people(connection, file_ids, person_keys, by, remove=False):
    """Says these people are in these photos (or are not, remove), without a box round their face."""
    from . import dashboard, people
    ensure(connection)
    ids = [int(k[1:]) for k in person_keys if str(k)[:1] == "p" and str(k)[1:].isdigit()][:20]
    if not ids:
        raise people.Refused("Pick who is in them.")
    with db.transaction(connection):
        file_ids, known = _ids(connection, file_ids)
        names = dict(people._rows(connection, "SELECT id, name FROM people WHERE id IN ({})", ids))
        if len(names) != len(ids):
            raise people.Refused("Someone picked is gone: reload the page.")
        before = people._snap(connection, [], [], file_ids, [])
        now = db.now()
        for f in file_ids:
            for p in ids:
                if remove:
                    connection.execute("DELETE FROM photo_people WHERE file_id = ? AND person_id = ?", (f, p))
                else:
                    connection.execute("INSERT OR IGNORE INTO photo_people (file_id, person_id, at, by_whom) VALUES (?, ?, ?, ?)",
                                       (f, p, now, by))
        who = ", ".join(names[p] or "someone not named" for p in ids)
        what = _what(known, file_ids, ("Not in {}: " if remove else "In {}: ") + who,
                     ("Not in {} photos ({} and others): " if remove else "In {} photos ({} and others): ") + who)
        key = people._record(connection, what, by, [], [], before, key="", files=file_ids, places=[])
    dashboard.forget(file_ids)
    return key


def clean_folder(text):
    """'06_TRIPS / TESTLAND/TESTVILLE/' → '06_TRIPS/TESTLAND/TESTVILLE'. Refused when a part can't be a folder's name."""
    from . import people
    parts = [p.strip() for p in str(text or "").replace("\\", "/").split("/") if p.strip()]
    if not parts:
        raise people.Refused("Choose a folder.")
    if len(parts) > DEEPEST:
        raise people.Refused(f"A folder is at most {DEEPEST} deep.")
    for part in parts:
        if part in (".", "..") or not FOLDER_PART.match(part):
            raise people.Refused(f"\u201c{part}\u201d can't be a folder's name: no / \\ : * ? \" < > |, and no dot or space at its start or end.")
    return "/".join(parts)


def _folder_of(path):
    return path.rsplit("/", 1)[0] if "/" in path else ""


def plan_move(connection, file_ids, folder):
    """What moving these to this folder would do, refused when it can't be done: a file of the same name is
    there (or goes there), two picked have the same name, or the folder isn't under one of the library's themes."""
    from . import people
    ensure(connection)
    folder = clean_folder(folder)
    file_ids, known = _ids(connection, file_ids)
    themes = {r[0].split("/", 1)[0] for r in connection.execute("SELECT path FROM files WHERE present = 1 AND path LIKE '%/%'")}
    if folder.split("/", 1)[0] not in themes:
        raise people.Refused(f"Folders go inside one of the library's themes ({', '.join(sorted(themes)[:4])}…), not at its top.")
    moving = dict(connection.execute("SELECT file_id, folder FROM move_set WHERE written_at IS NULL").fetchall())
    names = {}
    for f in file_ids:
        name = known[f].rsplit("/", 1)[-1]
        if name.lower() in names:
            raise people.Refused(f"Two picked have the same name ({name}): move them one at a time to different folders.")
        names[name.lower()] = f
    # What is in the folder (as on disk, less what leaves it, plus what is to go in), sidecars counted.
    there = {}
    for fid, path in connection.execute("SELECT id, path FROM files WHERE present = 1 AND (path LIKE ? ESCAPE '!')",
                                        (folder.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "/%",)):
        if _folder_of(path) == folder and moving.get(fid, folder) == folder:
            there[path.rsplit("/", 1)[-1].lower()] = fid
    for fid, to in moving.items():
        if to == folder:
            row = connection.execute("SELECT path FROM files WHERE id = ?", (fid,)).fetchone()
            if row:
                there[row[0].rsplit("/", 1)[-1].lower()] = fid
    clashes = sorted(known[names[n]].rsplit("/", 1)[-1] for n in names if n in there and there[n] != names[n])
    if clashes:
        raise people.Refused(f"Already a file of the same name in {folder}: {', '.join(clashes[:5])}"
                             f"{f' and {len(clashes) - 5:,} more' if len(clashes) > 5 else ''}. Nothing was moved.")
    exists = connection.execute("SELECT 1 FROM files WHERE present = 1 AND (path LIKE ? ESCAPE '!') LIMIT 1",
                                (folder.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "/%",)).fetchone()
    planned = any(to == folder or to.startswith(folder + "/") for to in moving.values())
    sources = {}
    for f in file_ids:
        now_in = moving.get(f) or _folder_of(known[f])
        sources[now_in] = sources.get(now_in, 0) + 1
    return {"folder": folder, "new": not exists and not planned, "files": len(file_ids),
            "already": sources.get(folder, 0), "from": [{"folder": k, "files": n} for k, n in sorted(sources.items(), key=lambda x: -x[1])]}


def move(connection, file_ids, folder, by):
    """Moves these to this folder (a new one is made in step 7): shown there at once, the files moved in step 7.
    To the folder a file is in on disk takes its move away. One change in the history."""
    from . import dashboard, people
    ensure(connection)
    with db.transaction(connection):
        plan = plan_move(connection, file_ids, folder)
        folder = plan["folder"]
        file_ids, known = _ids(connection, file_ids)
        before = people._snap(connection, [], [], file_ids, [])
        now = db.now()
        for f in file_ids:
            if _folder_of(known[f]) == folder:
                connection.execute("DELETE FROM move_set WHERE file_id = ?", (f,))
            else:
                connection.execute("INSERT OR REPLACE INTO move_set (file_id, folder, at, by_whom) VALUES (?, ?, ?, ?)", (f, folder, now, by))
        what = _what(known, file_ids, f"Moved {{}} to {folder}", f"Moved {{}} photos ({{}} and others) to {folder}")
        key = people._record(connection, what, by, [], [], before, key="", files=file_ids, places=[])
    dashboard.forget(file_ids)
    return key


def folders_all(connection):
    """Every folder, as it will be once the moves are done: [{path, files}] (the photos and videos in it and below), by path."""
    ensure(connection)
    moving = dict(connection.execute("SELECT file_id, folder FROM move_set WHERE written_at IS NULL").fetchall())
    count = {}
    for fid, path in connection.execute("SELECT id, path FROM files WHERE present = 1 AND kind IN ('photo', 'video')"):
        folder = moving.get(fid) or _folder_of(path)
        while folder:
            count[folder] = count.get(folder, 0) + 1
            folder = _folder_of(folder)
    return [{"path": k, "files": v} for k, v in sorted(count.items())]


def people_in(connection):
    """{file_id: [person_id]} said here without a face."""
    ensure(connection)
    out = {}
    for f, p in connection.execute("SELECT file_id, person_id FROM photo_people ORDER BY at"):
        out.setdefault(f, []).append(p)
    return out


def pending(connection):
    """The dates and turns set here not yet in their files, the moves, and the files to delete (the trash emptied),
    for the photo tools (step 7)."""
    from . import trash
    ensure(connection)
    return {"dates": [{"path": r[0], "taken": r[1], "zone": r[2]} for r in connection.execute(
                "SELECT f.path, d.taken, d.zone FROM date_set d JOIN files f ON f.id = d.file_id AND f.present = 1 "
                "WHERE d.written_at IS NULL ORDER BY f.path")],
            "turns": [{"path": r[0], "quarters": r[1]} for r in connection.execute(
                "SELECT f.path, t.quarters FROM turn_set t JOIN files f ON f.id = t.file_id AND f.present = 1 "
                "WHERE t.written_at IS NULL ORDER BY f.path")],
            "moves": _moves(connection), "deletes": trash.pending(connection)}


def _moves(connection):
    """Each file to move, with its sidecars (an .xmp, an .aae of the same name) going along: those of it
    (sidecar_of) and those whose path starts with its own without its extension and a dot, case aside (as SQL's
    LIKE 'stem.%'). The paths are read once and looked up sorted: 469 moves in 25,000 files took 9 s one LIKE each."""
    moves = connection.execute("SELECT f.id, f.path, m.folder FROM move_set m JOIN files f ON f.id = m.file_id AND f.present = 1 "
                               "WHERE m.written_at IS NULL ORDER BY f.path").fetchall()
    if not moves:
        return []
    side = lambda p: p.rsplit(".", 1)[-1].lower() in ("xmp", "aae", "json")  # noqa: E731
    rows = [(r[0], r[1], r[2]) for r in connection.execute("SELECT id, path, sidecar_of FROM files WHERE present = 1") if side(r[1])]
    by_owner = collections.defaultdict(list)
    for i, p, owner in rows:
        if owner is not None:
            by_owner[owner].append((i, p))
    ordered = sorted((p.lower(), i, p) for i, p, _ in rows)
    keys = [k for k, _, _ in ordered]
    out = []
    for fid, path, to in moves:
        start = path.rsplit(".", 1)[0].lower() + "."
        along = {p for i, p in by_owner.get(fid, ()) if i != fid}
        at = bisect.bisect_left(keys, start)
        while at < len(keys) and keys[at].startswith(start):
            if ordered[at][1] != fid:
                along.add(ordered[at][2])
            at += 1
        out.append({"path": path, "to": to, "sidecars": sorted(along)})
    return out


# ---- the history's part ----------------------------------------------------------------------------------------

TABLES = {"date_set": "file_id, taken, zone, at, by_whom, written_at", "turn_set": "file_id, quarters, at, by_whom, written_at",
          "photo_people": "file_id, person_id, at, by_whom", "move_set": "file_id, folder, at, by_whom, written_at"}


def snap(connection, files, places):
    from . import people
    ensure(connection)
    ids = sorted({int(f) for f in files})
    return {table: sorted(people._rows(connection, f"SELECT {columns} FROM {table} WHERE file_id IN ({{}})", ids))
            for table, columns in TABLES.items()}


def put_back(connection, before, files, places):
    for table, columns in TABLES.items():
        if table not in before:
            continue
        connection.executemany(f"DELETE FROM {table} WHERE file_id = ?", [(int(f),) for f in files])
        marks = ", ".join("?" for _ in columns.split(","))
        connection.executemany(f"INSERT INTO {table} ({columns}) VALUES ({marks})", before[table])
