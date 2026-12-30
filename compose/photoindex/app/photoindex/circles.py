"""The circles people are known from: a school or class, a workplace, a club, a neighbourhood or building. They
are organizations: a company is a circle of kind work, a school one of kind school. A circle can be part of
another (class 3B of a school, the Testville office of a company): everyone in its parts is in it too.

A person is in a circle with a role (classmate, teacher, coworker, neighbour...) and, when said, the dates: a
year (2008) or a month (2008-09). One person can be in many circles, and in one circle with more than one role
over time: a classmate (2008 to 2011), then a coworker (2016 to now), and a friend besides (their kind,
people.py). A new school, job or home is a new circle, never a new kind of person: the roles stay few. A line
with a start and no end is now.

Kept clean: a new circle is looked for first (by Wikidata id, then by name), names alike are shown before one
is made, and admins can rename, merge and delete. A known organization has its Wikidata id, so it is there once.

The roles and kinds are as schema.org has them, so they map when exported: a school is an EducationalOrganization
(alumniOf: classmate, student; a teacher worksFor it), a workplace an Organization (worksFor: coworker, manager;
two coworkers are each other's colleague), a club an Organization (memberOf), a neighbourhood a Place (two
neighbours know each other: knows); a part is a subOrganization.

A circle is made with its first person and goes with its last (and its last part). Every change is in the
history (people.py): a person's circles are kept with their row."""

import difflib
import re
import sqlite3
import unicodedata

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS circles (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,              -- Lycée Test; Class 3B; Acme; Testville office; Building 12
    kind        TEXT NOT NULL,              -- KINDS
    place       TEXT NOT NULL DEFAULT '',   -- the town, as said
    created     TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS circle_members (
    circle_id   INTEGER NOT NULL,
    person_id   INTEGER NOT NULL,
    role        TEXT NOT NULL,              -- ROLES
    since       TEXT NOT NULL DEFAULT '',   -- 2008 or 2008-09, as said
    until       TEXT NOT NULL DEFAULT '',   -- the same, or '' (still, or not said)
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (circle_id, person_id, role)
);
CREATE INDEX IF NOT EXISTS circle_members_person ON circle_members(person_id);
-- Two circles of names alike said to be different by an admin: not shown as maybe the same again.
CREATE TABLE IF NOT EXISTS circle_different (
    a           INTEGER NOT NULL,
    b           INTEGER NOT NULL,           -- a < b
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (a, b)
);
"""
# Added later: the circle it is part of, its Wikidata id (Q...), and what Wikidata says of it: its short name
# (NASA), other names (one per line), what it is, its site and logo (a small Wikimedia picture, through photoindex).
COLUMNS = (("parent_id", "INTEGER"), ("wikidata", "TEXT NOT NULL DEFAULT ''"), ("short_name", "TEXT NOT NULL DEFAULT ''"),
           ("aka", "TEXT NOT NULL DEFAULT ''"), ("about", "TEXT NOT NULL DEFAULT ''"), ("website", "TEXT NOT NULL DEFAULT ''"),
           ("logo", "TEXT NOT NULL DEFAULT ''"), ("address", "TEXT NOT NULL DEFAULT ''"), ("official", "TEXT NOT NULL DEFAULT ''"))
CIRCLE_COLUMNS = ("id, name, kind, place, created, by_whom, parent_id, wikidata, short_name, aka, about, website, logo, "
                  "address, official")
# What a known organization brings (Wikidata, or an official list such as the Ministry of Education's schools).
DESCRIBED = ("short_name", "aka", "about", "website", "logo", "address", "official")
OFFICIAL = re.compile(r"^(menps|mesrsi):[a-z_]+:[^\n]{1,200}$")
LOGO = re.compile(r"^/api/v1/shown/picture\?u=https%3A%2F%2F(upload|thumb)\.wikimedia\.org%2F[A-Za-z0-9%._~-]+$")
WEBSITE = re.compile(r"^https?://[^\s/]+\.[^\s]+$")
KINDS = {"school": "School or class", "work": "Workplace", "club": "Club or team", "home": "Neighbourhood or building",
         "other": "Other"}
ROLES = {"classmate": "Classmate", "student": "Student", "teacher": "Teacher", "coworker": "Coworker",
         "manager": "Manager", "neighbour": "Neighbour", "member": "Member"}
# The roles each kind of circle offers first (any role can be given in any circle).
ROLES_FOR = {"school": ["classmate", "student", "teacher"], "work": ["coworker", "manager"],
             "club": ["member", "teacher"], "home": ["neighbour"], "other": ["member"]}
SCHEMA_ORG = {"school": "EducationalOrganization", "work": "Organization", "club": "Organization", "home": "Place",
              "other": "Organization"}
DATE = re.compile(r"^(19|20)\d\d(-(0[1-9]|1[0-2]))?$")
QID = re.compile(r"^Q[1-9]\d{0,11}$")
# Words that don't tell two organizations apart: Acme, ACME Inc. and Groupe Acme are one name.
FILLER = {"inc", "ltd", "llc", "plc", "sa", "sarl", "sas", "sasu", "gmbh", "ag", "bv", "co", "corp", "company", "group",
          "groupe", "the", "le", "la", "les", "l", "de", "du", "des", "d", "of", "and", "et"}


def ensure(connection):
    if connection.in_transaction:
        return
    connection.executescript(SCHEMA)
    have = {r[1] for r in connection.execute("PRAGMA table_info(circles)")}
    for name, kind in COLUMNS:
        if name not in have:
            try:
                connection.execute(f"ALTER TABLE circles ADD COLUMN {name} {kind}")
            except sqlite3.OperationalError as error:  # added meanwhile by another connection
                if "duplicate column" not in str(error):
                    raise
    connection.execute("CREATE INDEX IF NOT EXISTS circles_parent ON circles(parent_id)")
    connection.commit()


def _refused(text):
    from .people import Refused
    return Refused(text)


def _clean(text, most, what):
    text = " ".join(str(text or "").split())
    if len(text) > most:
        raise _refused(f"{what}: at most {most} characters.")
    return text


def _date(text, what):
    text = str(text or "").strip()
    if text and not DATE.match(text):
        raise _refused(f"{what}: a year (2008) or a month (2008-09), or nothing.")
    return text


def _qid(text):
    text = str(text or "").strip().upper()
    if text and not QID.match(text):
        raise _refused("Wikidata: an id such as Q95.")
    return text


def start(date):
    """The first month a date can be: 2008 → 2008-01."""
    return date if len(date) == 7 else f"{date}-01"


def end(date):
    """The last month a date can be: 2008 → 2008-12."""
    return date if len(date) == 7 else f"{date}-12"


def _check_dates(since, until):
    if since and until and end(until) < start(since):
        raise _refused("Until comes after since.")


def plain(name):
    """A name as compared: no case, no accents, no punctuation, no Inc. or Groupe."""
    text = unicodedata.normalize("NFKD", name.casefold())
    text = "".join(c if c.isalnum() else " " for c in text if not unicodedata.combining(c))
    return " ".join(w for w in text.split() if w not in FILLER)


def alike(a, b):
    """Two names that are maybe one organization: the same once plain, one within the other, or near."""
    a, b = plain(a), plain(b)
    if not a or not b:
        return False
    if a == b:
        return True
    wa, wb = set(a.split()), set(b.split())
    if (wa <= wb or wb <= wa) and len(min(a, b, key=len)) >= 3:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


# ---- the tree of circles ------------------------------------------------------------------------------------


def _parents(connection):
    return {r[0]: r[1] for r in connection.execute("SELECT id, parent_id FROM circles")}


def ancestors(connection, cid, parents=None):
    parents = parents if parents is not None else _parents(connection)
    out, at = [], parents.get(cid)
    while at is not None and at not in out and at != cid:
        out.append(at)
        at = parents.get(at)
    return out


def descendants(connection, cid, parents=None):
    parents = parents if parents is not None else _parents(connection)
    children = {}
    for child, parent in parents.items():
        children.setdefault(parent, []).append(child)
    out, todo = [], [cid]
    while todo:
        for child in children.get(todo.pop(), []):
            if child not in out and child != cid:
                out.append(child)
                todo.append(child)
    return out


def _root(connection, cid, parents):
    up = ancestors(connection, cid, parents)
    return up[-1] if up else cid


def _card(row, names):
    return {"id": row["id"], "name": row["name"], "kind": row["kind"], "place": row["place"],
            "wikidata": row["wikidata"] or "", "parent": row["parent_id"],
            "parent_name": names.get(row["parent_id"], "") if row["parent_id"] else "",
            "short_name": row["short_name"], "aka": [a for a in row["aka"].split("\n") if a], "about": row["about"],
            "website": row["website"], "logo": row["logo"], "address": row["address"], "official": row["official"]}


def _all_names(row):
    """Every name it goes by: its name, its short name, its other names."""
    return [n for n in [row["name"], row["short_name"], *row["aka"].split("\n")] if n]


def _described(fields, row=None):
    """The fields Wikidata fills, checked: {short_name, aka, about, website, logo}."""
    out = {}
    for key in DESCRIBED:
        if key not in fields:
            out[key] = row[key] if row is not None else ""
            continue
        value = fields[key]
        if key == "aka":
            names = value if isinstance(value, list) else str(value or "").split("\n")
            kept, seen = [], set()
            for n in names[:20]:
                n = _clean(n, 160, "Another name")
                if n and plain(n) not in seen:  # one of names that differ only by capitals or accents
                    seen.add(plain(n))
                    kept.append(n)
            value = "\n".join(kept)
        else:
            value = _clean(value, {"short_name": 30, "about": 300, "website": 300, "logo": 400, "address": 300, "official": 260}[key],
                           key.replace("_", " ").capitalize())
        if key == "website" and value and not WEBSITE.match(value):
            raise _refused("Website: an address such as https://www.example.org.")
        if key == "logo" and value and not LOGO.match(value):
            raise _refused("Logo: only a Wikimedia picture, as Wikidata gives it.")
        if key == "official" and value and not OFFICIAL.match(value):
            raise _refused("Official: an entry of an official list, as photoindex gives it.")
        out[key] = value
    return out


def _names(connection):
    return {r[0]: r[1] for r in connection.execute("SELECT id, name FROM circles")}


def search(connection, text="", limit=30, kind=""):
    """The circles, by name, place or the name of what they are part of: [{id, name, kind, place, wikidata,
    parent, parent_name, people (in it and its parts), parts}], the biggest first."""
    ensure(connection)
    parents, names = _parents(connection), _names(connection)
    direct = {}
    for r in connection.execute("SELECT circle_id, person_id FROM circle_members"):
        direct.setdefault(r[0], set()).add(r[1])
    words = plain(text).split()
    out = []
    for row in connection.execute(f"SELECT {CIRCLE_COLUMNS} FROM circles" + (" WHERE kind = ?" if kind else ""),
                                  (kind,) if kind else ()):
        whole = " ".join([*(plain(n) for n in _all_names(row)), plain(row["place"]), plain(names.get(row["parent_id"], "") or "")])
        if words and not all(w in whole for w in words):
            continue
        below = descendants(connection, row["id"], parents)
        people = set(direct.get(row["id"], set()))
        for d in below:
            people |= direct.get(d, set())
        out.append({**_card(row, names), "people": len(people), "parts": len(below)})
    out.sort(key=lambda c: (-c["people"], c["name"].casefold()))
    return out[:int(limit)]


def _month(date, last):
    return int((end(date) if last else start(date)).replace("-", "")) if date else 0


def of_person(connection, pid):
    """A person's circles: [{circle, name, kind, place, wikidata, parent, parent_name, role, since, until, now}],
    now first, then the latest."""
    ensure(connection)
    names = _names(connection)
    rows = [{"circle": r["id"], "name": r["name"], "kind": r["kind"], "place": r["place"], "wikidata": r["wikidata"] or "",
             "parent": r["parent_id"], "parent_name": names.get(r["parent_id"], "") if r["parent_id"] else "",
             "role": r["role"], "since": r["since"], "until": r["until"], "now": bool(r["since"] and not r["until"]),
             "short_name": r["short_name"], "logo": r["logo"]}
            for r in connection.execute(
                "SELECT c.id, c.name, c.kind, c.place, c.wikidata, c.parent_id, c.short_name, c.logo, m.role, m.since, m.until "
                "FROM circle_members m JOIN circles c ON c.id = m.circle_id WHERE m.person_id = ?", (int(pid),))]
    rows.sort(key=lambda r: (not r["now"], -_month(r["until"], True), -_month(r["since"], False), r["name"]))
    return rows


def _people_rows(connection, ids):
    from .people import _rows
    return _rows(connection, "SELECT m.circle_id, m.person_id, p.name, m.role, m.since, m.until FROM circle_members m "
                             "JOIN people p ON p.id = m.person_id WHERE m.circle_id IN ({})", list(ids))


def members(connection, circle_id):
    """A circle, what it is part of, its parts, and its people with those of its parts: {id, name, kind, place,
    wikidata, parent, parent_name, path: [{id, name}], parts: [{id, name, people, parent}], people: [{key, name,
    role, since, until, now, part, part_id}], alike: [circles maybe the same]}."""
    ensure(connection)
    row = connection.execute(f"SELECT {CIRCLE_COLUMNS} FROM circles WHERE id = ?", (int(circle_id),)).fetchone()
    if not row:
        return None
    parents, names = _parents(connection), _names(connection)
    below = descendants(connection, row["id"], parents)
    people, counts = [], {}
    for cid, pid, name, role, since, until in _people_rows(connection, [row["id"], *below]):
        counts.setdefault(cid, set()).add(pid)
        people.append({"key": f"p{pid}", "name": name or "someone not named", "role": role, "since": since, "until": until,
                       "now": bool(since and not until), "part": names[cid] if cid != row["id"] else "",
                       "part_id": cid if cid != row["id"] else None})
    people.sort(key=lambda p: (not p["now"], p["part"], p["role"], p["name"].casefold()))
    parts = [{"id": c, "name": names[c], "people": len(counts.get(c, set())), "parent": parents.get(c)} for c in below]
    parts.sort(key=lambda p: p["name"].casefold())
    shorts = dict(connection.execute("SELECT id, short_name FROM circles WHERE short_name != ''"))
    path = [{"id": a, "name": names[a], "short_name": shorts.get(a, "")} for a in reversed(ancestors(connection, row["id"], parents))]
    told = {r[0] for r in connection.execute("SELECT b FROM circle_different WHERE a = ? UNION "
                                             "SELECT a FROM circle_different WHERE b = ?", (row["id"], row["id"]))}
    related = set(below) | set(ancestors(connection, row["id"], parents)) | told | {row["id"]}
    return {**_card(row, names), "path": path, "parts": parts, "people": people,
            "alike": [c for c in similar(connection, row["name"], row["kind"], row["place"]) if c["id"] not in related]}


def _overlaps(since, until, a, b):
    """A line from since to until ('' = still) is within [a, b] at some point ('' = no bound). False when the
    line has no dates at all."""
    if not since and not until:
        return False
    if b and since and start(since) > end(b):
        return False
    if a and until and end(until) < start(a):
        return False
    return True


def period(connection, circle_ids, since="", until="", unknown=False):
    """Who was in these circles (or their parts) at some point from since to until (dates as for members; empty
    for no bound): [{key, name, role, since, until, now, circle, circle_id, dates_known}]. With unknown, those
    whose dates aren't said too."""
    ensure(connection)
    since, until = _date(since, "From"), _date(until, "To")
    _check_dates(since, until)
    parents, names = _parents(connection), _names(connection)
    ids = []
    for cid in list(circle_ids)[:50]:
        if int(cid) in names:
            ids += [int(cid), *descendants(connection, int(cid), parents)]
    out = []
    for cid, pid, name, role, s, u in _people_rows(connection, sorted(set(ids))):
        known = bool(s or u)
        if (known and _overlaps(s, u, since, until)) or (not known and unknown):
            out.append({"key": f"p{pid}", "name": name or "someone not named", "role": role, "since": s, "until": u,
                        "now": bool(s and not u), "circle": names[cid], "circle_id": cid, "dates_known": known})
    out.sort(key=lambda r: (not r["dates_known"], r["name"].casefold(), _month(r["since"], False)))
    return out


def together(connection, pid):
    """Who was in the same place as someone at the same time (the same organization, any of its parts, dates
    that overlap): [{circle, circle_id, role, since, until, with: [{key, name, role, since, until, part}]}]."""
    ensure(connection)
    parents, names = _parents(connection), _names(connection)
    out = []
    for m in of_person(connection, pid):
        if not (m["since"] or m["until"]):
            continue
        root = _root(connection, m["circle"], parents)
        others = {}
        for cid, other, name, role, s, u in _people_rows(connection, [root, *descendants(connection, root, parents)]):
            if other == int(pid) or not (s or u):
                continue
            if _overlaps(s, u, m["since"], m["until"]) and _overlaps(m["since"], m["until"], s, u):
                others.setdefault(other, {"key": f"p{other}", "name": name or "someone not named", "role": role,
                                          "since": s, "until": u, "part": names[cid] if cid != root else ""})
        if others:
            out.append({"circle": names[root], "circle_id": root, "role": m["role"], "since": m["since"],
                        "until": m["until"], "with": sorted(others.values(), key=lambda o: o["name"].casefold())})
    return out


def similar(connection, name, kind, place="", limit=5):
    """The circles that are maybe this one: the same kind, names alike, the same town (or one not said)."""
    ensure(connection)
    place = plain(place)
    out = []
    for row in connection.execute(f"SELECT {CIRCLE_COLUMNS} FROM circles WHERE kind = ?", (kind,)):
        if any(alike(name, n) for n in _all_names(row)) and (not place or not plain(row["place"]) or plain(row["place"]) == place):
            out.append(row)
    names = _names(connection)
    counts = dict(connection.execute("SELECT circle_id, COUNT(DISTINCT person_id) FROM circle_members GROUP BY circle_id"))
    return [{**_card(r, names), "people": counts.get(r["id"], 0)} for r in out][:limit]


def duplicates(connection):
    """Pairs of circles that are maybe one (names alike or one Wikidata id, the same kind and town, neither part
    of the other, not said to be different): [{a: card, b: card}]."""
    ensure(connection)
    parents, names = _parents(connection), _names(connection)
    told = {(r[0], r[1]) for r in connection.execute("SELECT a, b FROM circle_different")}
    counts = dict(connection.execute("SELECT circle_id, COUNT(DISTINCT person_id) FROM circle_members GROUP BY circle_id"))
    rows = connection.execute(f"SELECT {CIRCLE_COLUMNS} FROM circles ORDER BY id").fetchall()
    out = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if a["kind"] != b["kind"] or (a["id"], b["id"]) in told:
                continue
            if a["wikidata"] and b["wikidata"] and a["wikidata"] != b["wikidata"]:
                continue
            pa, pb = plain(a["place"]), plain(b["place"])
            if pa and pb and pa != pb:
                continue
            if b["id"] in ancestors(connection, a["id"], parents) or a["id"] in ancestors(connection, b["id"], parents):
                continue
            if (a["wikidata"] and a["wikidata"] == b["wikidata"]) or any(alike(x, y) for x in _all_names(a) for y in _all_names(b)):
                out.append({"a": {**_card(a, names), "people": counts.get(a["id"], 0)},
                            "b": {**_card(b, names), "people": counts.get(b["id"], 0)}})
    return out[:200]


# ---- the history's part: a person's circles are kept with them -----------------------------------------------


def snap_people(connection, people):
    from .people import _rows
    ensure(connection)
    rows = _rows(connection, "SELECT circle_id, person_id, role, since, until, at, by_whom FROM circle_members "
                             "WHERE person_id IN ({})", list(people))
    used = {r[0] for r in rows}
    parents = _parents(connection)
    for cid in list(used):
        used.update(ancestors(connection, cid, parents))
    return {"members": sorted(rows),
            "circles": sorted(_rows(connection, f"SELECT {CIRCLE_COLUMNS} FROM circles WHERE id IN ({{}})", sorted(used)))}


def _circle_key(row, width):
    return tuple(row[:4]) + tuple(row[6:width])


def same_people(now, then):
    if "members" not in then:
        return True

    def rest(snap):
        return sorted({tuple(r[:5]) for r in snap.get("members", [])})
    if rest(now) != rest(then):
        return False
    width = min([len(r) for r in then.get("circles", [])] or [8])
    return (sorted({_circle_key(r, width) for r in now.get("circles", [])})
            == sorted({_circle_key(r, width) for r in then.get("circles", [])}))


def put_back_people(connection, before, people):
    if "members" not in before:
        return
    connection.executemany("DELETE FROM circle_members WHERE person_id = ?", [(int(p),) for p in people])
    for row in before["circles"]:
        cols = CIRCLE_COLUMNS.split(", ")[:len(row)]
        sets = ", ".join(f"{c} = excluded.{c}" for c in cols[1:])
        connection.execute(f"INSERT INTO circles ({', '.join(cols)}) VALUES ({', '.join('?' * len(row))}) "
                           f"ON CONFLICT(id) DO UPDATE SET {sets}", row)
    connection.executemany("INSERT OR REPLACE INTO circle_members (circle_id, person_id, role, since, until, at, by_whom) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?)", before["members"])
    tidy(connection)


def tidy(connection):
    """A circle no one is in any more, and with no parts left, goes."""
    while connection.execute(
            "DELETE FROM circles WHERE NOT EXISTS (SELECT 1 FROM circle_members m WHERE m.circle_id = circles.id) "
            "AND NOT EXISTS (SELECT 1 FROM circles c WHERE c.parent_id = circles.id)").rowcount:
        pass
    connection.execute("UPDATE circles SET parent_id = NULL WHERE parent_id IS NOT NULL "
                       "AND parent_id NOT IN (SELECT id FROM circles)")
    connection.execute("DELETE FROM circle_different WHERE a NOT IN (SELECT id FROM circles) "
                       "OR b NOT IN (SELECT id FROM circles)")


def move(connection, source, target):
    """A person joined into another: their circles go with them."""
    connection.execute("UPDATE OR IGNORE circle_members SET person_id = ? WHERE person_id = ?", (int(target), int(source)))
    connection.execute("DELETE FROM circle_members WHERE person_id = ?", (int(source),))


def _find_or_make(connection, new, by, now, depth=0):
    """A circle for {name, kind, place, wikidata, parent | parent_name}: the one with that Wikidata id, or that
    name, kind, place and parent; else a new one."""
    name, kind = _clean(new.get("name"), 120, "Name"), str(new.get("kind") or "")
    place, wikidata = _clean(new.get("place"), 80, "Place"), _qid(new.get("wikidata"))
    if not name:
        raise _refused("Name the circle: the school, the workplace, the club or the building.")
    if kind not in KINDS:
        raise _refused(f"Kind of circle: one of {', '.join(KINDS)}.")
    parent = None
    if new.get("parent"):
        found = connection.execute("SELECT id FROM circles WHERE id = ?", (int(new["parent"]),)).fetchone()
        if not found:
            raise _refused("What it is part of is gone: reload the page.")
        parent = found["id"]
    elif new.get("parent_name") and depth == 0:
        parent = _find_or_make(connection, {"name": new["parent_name"], "kind": kind, "place": place}, by, now, 1)
    told = _described(new) if wikidata or new.get("official") else {k: "" for k in DESCRIBED}
    if wikidata:
        found = connection.execute("SELECT id FROM circles WHERE wikidata = ?", (wikidata,)).fetchone()
        if found:
            return found["id"]
    found = connection.execute("SELECT id FROM circles WHERE name = ? COLLATE NOCASE AND kind = ? AND place = ? COLLATE NOCASE "
                               "AND parent_id IS ?", (name, kind, place, parent)).fetchone()
    if found:
        if wikidata or told["official"]:
            # What a known organization says fills a circle that knew nothing yet, and nothing said is lost.
            row = connection.execute(f"SELECT wikidata, {', '.join(DESCRIBED)} FROM circles WHERE id = ?", (found["id"],)).fetchone()
            kept = {k: row[k] or told[k] for k in DESCRIBED}
            connection.execute(f"UPDATE circles SET wikidata = ?, {', '.join(f'{k} = ?' for k in DESCRIBED)} WHERE id = ?",
                               (row["wikidata"] or wikidata, *[kept[k] for k in DESCRIBED], found["id"]))
        return found["id"]
    return connection.execute(
        f"INSERT INTO circles (name, kind, place, created, by_whom, parent_id, wikidata, {', '.join(DESCRIBED)}) "
        f"VALUES (?, ?, ?, ?, ?, ?, ?, {', '.join('?' * len(DESCRIBED))})",
        (name, kind, place, now, by, parent, wikidata, *[told[k] for k in DESCRIBED])).lastrowid


def _said(connection, cid):
    row = connection.execute("SELECT name, parent_id FROM circles WHERE id = ?", (cid,)).fetchone()
    parent = row["parent_id"] and connection.execute("SELECT name FROM circles WHERE id = ?", (row["parent_id"],)).fetchone()
    return f"{row['name']}, {parent['name']}" if parent else row["name"]


def set_for(connection, key, wanted, by):
    """Puts a person in exactly these circles: wanted = [{circle: id, or new: {name, kind, place, wikidata,
    parent | parent_name}; role; since; until}]. A new circle that is one there (its Wikidata id; its name,
    kind, place and parent) is that one. One change in the history."""
    from . import people as P
    ensure(connection)
    rows = []
    for w in wanted[:50]:
        role = str(w.get("role") or "")
        if role not in ROLES:
            raise P.Refused(f"Role: one of {', '.join(ROLES)}.")
        since, until = _date(w.get("since"), "Since"), _date(w.get("until"), "Until")
        _check_dates(since, until)
        rows.append((w, role, since, until))
    with db.transaction(connection):
        people, faces = P._scope(connection, [key])
        before = P._snap(connection, people, faces)
        pid = P._person_for(connection, key, by)
        now = db.now()
        keep = []
        for w, role, since, until in rows:
            if w.get("circle"):
                circle = connection.execute("SELECT id FROM circles WHERE id = ?", (int(w["circle"]),)).fetchone()
                if not circle:
                    raise P.Refused("That circle is gone: reload the page.")
                cid = circle["id"]
            else:
                cid = _find_or_make(connection, w.get("new") or {}, by, now)
            keep.append((cid, pid, role, since, until, now, by))
        had = {(r[0], r[2], r[3], r[4]) for r in connection.execute(
            "SELECT circle_id, person_id, role, since, until FROM circle_members WHERE person_id = ?", (pid,))}
        if {(k[0], k[2], k[3], k[4]) for k in keep} != had:
            connection.execute("DELETE FROM circle_members WHERE person_id = ?", (pid,))
            connection.executemany("INSERT OR REPLACE INTO circle_members (circle_id, person_id, role, since, until, at, by_whom) "
                                   "VALUES (?, ?, ?, ?, ?, ?, ?)", keep)
        tidy(connection)
        name = connection.execute("SELECT name FROM people WHERE id = ?", (pid,)).fetchone()["name"] or "Someone not named"
        said = ", ".join(f"{ROLES[k[2]].lower()} in {_said(connection, k[0])}" for k in keep[:3]) \
            + (f" and {len(keep) - 3} more" if len(keep) > 3 else "")
        return P._record(connection, f"{name}: {said or 'in no circle'}", by, people, faces, before, key=f"p{pid}")


# ---- the admins': rename, merge, delete -----------------------------------------------------------------------


def _scope_circles(connection, ids):
    """Everyone in these circles and their parts: the people a change to them touches."""
    from .people import _rows
    parents = _parents(connection)
    every = set()
    for cid in ids:
        every |= {cid, *descendants(connection, cid, parents)}
    return sorted({r[0] for r in _rows(connection, "SELECT person_id FROM circle_members WHERE circle_id IN ({})",
                                       sorted(every))})


def _one(connection, cid):
    row = connection.execute(f"SELECT {CIRCLE_COLUMNS} FROM circles WHERE id = ?", (int(cid),)).fetchone()
    if not row:
        raise _refused("That circle is gone: reload the page.")
    return row


def edit(connection, cid, fields, by):
    """An admin changes a circle: {name, kind, place, wikidata, parent (id or null), short_name, aka, about,
    website, logo}; what is left out stays."""
    from . import people as P
    ensure(connection)
    with db.transaction(connection):
        row = _one(connection, cid)
        name = _clean(fields["name"], 120, "Name") if "name" in fields else row["name"]
        if not name:
            raise P.Refused("A circle has a name.")
        kind = str(fields["kind"]) if "kind" in fields else row["kind"]
        if kind not in KINDS:
            raise P.Refused(f"Kind of circle: one of {', '.join(KINDS)}.")
        place = _clean(fields["place"], 80, "Place") if "place" in fields else row["place"]
        wikidata = _qid(fields["wikidata"]) if "wikidata" in fields else (row["wikidata"] or "")
        parent = row["parent_id"]
        if "parent" in fields:
            parent = int(fields["parent"]) if fields["parent"] else None
            if parent is not None:
                _one(connection, parent)
                if parent == row["id"] or parent in descendants(connection, row["id"]):
                    raise P.Refused("A circle can't be part of itself or of one of its parts.")
        if wikidata:
            other = connection.execute("SELECT name FROM circles WHERE wikidata = ? AND id != ?", (wikidata, row["id"])).fetchone()
            if other:
                raise P.Refused(f"{other['name']} has that Wikidata id: merge the two instead.")
        told = _described(fields, row)
        people = _scope_circles(connection, [row["id"]])
        before = P._snap(connection, people, [])
        connection.execute(f"UPDATE circles SET name = ?, kind = ?, place = ?, wikidata = ?, parent_id = ?, "
                           f"{', '.join(f'{k} = ?' for k in DESCRIBED)} WHERE id = ?",
                           (name, kind, place, wikidata, parent, *[told[k] for k in DESCRIBED], row["id"]))
        said = row["name"] if name == row["name"] else f"{row['name']} → {name}"
        return P._record(connection, f"Circle changed: {said}", by, people, [], before, key="")


def merge(connection, source, target, by):
    """An admin joins two circles that are one: the source's people and parts go to the target, which keeps its
    name; a person in both with the same role keeps the dates said (the target's first)."""
    from . import people as P
    ensure(connection)
    with db.transaction(connection):
        a, b = _one(connection, source), _one(connection, target)
        if a["id"] == b["id"]:
            raise P.Refused("Pick two different circles.")
        if b["id"] in descendants(connection, a["id"]):
            raise P.Refused(f"{b['name']} is part of {a['name']}: merge the other way round.")
        people = _scope_circles(connection, [a["id"], b["id"]])
        before = P._snap(connection, people, [])
        for m in connection.execute("SELECT * FROM circle_members WHERE circle_id = ?", (a["id"],)).fetchall():
            there = connection.execute("SELECT since, until FROM circle_members WHERE circle_id = ? AND person_id = ? AND role = ?",
                                       (b["id"], m["person_id"], m["role"])).fetchone()
            if there is None:
                connection.execute("UPDATE circle_members SET circle_id = ? WHERE circle_id = ? AND person_id = ? AND role = ?",
                                   (b["id"], a["id"], m["person_id"], m["role"]))
            else:
                connection.execute("UPDATE circle_members SET since = ?, until = ? WHERE circle_id = ? AND person_id = ? "
                                   "AND role = ?", (there["since"] or m["since"], there["until"] or m["until"], b["id"],
                                                    m["person_id"], m["role"]))
        connection.execute("DELETE FROM circle_members WHERE circle_id = ?", (a["id"],))
        connection.execute("UPDATE circles SET parent_id = ? WHERE parent_id = ?", (b["id"], a["id"]))
        if a["wikidata"] and not b["wikidata"]:
            connection.execute("UPDATE circles SET wikidata = '' WHERE id = ?", (a["id"],))
            connection.execute("UPDATE circles SET wikidata = ?, short_name = ?, aka = ?, about = ?, website = ?, logo = ? WHERE id = ?",
                               (a["wikidata"], *[a[k] for k in DESCRIBED], b["id"]))
        if not b["place"] and a["place"]:
            connection.execute("UPDATE circles SET place = ? WHERE id = ?", (a["place"], b["id"]))
        connection.execute("DELETE FROM circles WHERE id = ?", (a["id"],))
        tidy(connection)
        return P._record(connection, f"Circles merged: {a['name']} into {b['name']}", by, people, [], before, key="")


def remove(connection, cid, by):
    """An admin deletes a circle: no one is in it any more; its parts become part of what it was part of."""
    from . import people as P
    ensure(connection)
    with db.transaction(connection):
        row = _one(connection, cid)
        people = _scope_circles(connection, [row["id"]])
        before = P._snap(connection, people, [])
        connection.execute("DELETE FROM circle_members WHERE circle_id = ?", (row["id"],))
        connection.execute("UPDATE circles SET parent_id = ? WHERE parent_id = ?", (row["parent_id"], row["id"]))
        connection.execute("DELETE FROM circles WHERE id = ?", (row["id"],))
        tidy(connection)
        return P._record(connection, f"Circle deleted: {row['name']}", by, people, [], before, key="")


def different(connection, a, b, by):
    """An admin says two circles of names alike are not one: not shown as maybe the same again."""
    ensure(connection)
    a, b = sorted((int(a), int(b)))
    _one(connection, a)
    _one(connection, b)
    with db.transaction(connection):
        connection.execute("INSERT OR IGNORE INTO circle_different (a, b, at, by_whom) VALUES (?, ?, ?, ?)",
                           (a, b, db.now(), by))
