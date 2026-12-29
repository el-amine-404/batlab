"""The circles people are known from: a school or class, a workplace, a club, a neighbourhood or building. A
person is in a circle with a role (classmate, teacher, coworker, neighbour...) and, when said, the years.

One person can be in many circles, and in one circle with more than one role over time: a classmate (2008 to
2011), then a coworker (2016 to now), and a friend besides (their kind, people.py). A new school, job or home
is a new circle, never a new kind of person: the roles stay few.

The roles and kinds are as schema.org has them, so they map when exported: a school is an EducationalOrganization
(alumniOf: classmate, student; a teacher worksFor it), a workplace an Organization (worksFor: coworker, manager;
two coworkers are each other's colleague), a club an Organization (memberOf), a neighbourhood a Place (two
neighbours know each other: knows).

A circle is made with its first person and goes with its last. Every change is in the history (people.py):
a person's circles are kept with their row."""

import re

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS circles (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,              -- Lycée Test, class of 2010; Acme, Rabat office; Building 12
    kind        TEXT NOT NULL,              -- KINDS
    place       TEXT NOT NULL DEFAULT '',   -- the town, as said
    created     TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS circle_members (
    circle_id   INTEGER NOT NULL,
    person_id   INTEGER NOT NULL,
    role        TEXT NOT NULL,              -- ROLES
    since       TEXT NOT NULL DEFAULT '',   -- a year (2008), as said
    until       TEXT NOT NULL DEFAULT '',   -- a year, or '' (still, or not said)
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (circle_id, person_id, role)
);
CREATE INDEX IF NOT EXISTS circle_members_person ON circle_members(person_id);
"""
KINDS = {"school": "School or class", "work": "Workplace", "club": "Club or team", "home": "Neighbourhood or building",
         "other": "Other"}
ROLES = {"classmate": "Classmate", "student": "Student", "teacher": "Teacher", "coworker": "Coworker",
         "manager": "Manager", "neighbour": "Neighbour", "member": "Member"}
# The roles each kind of circle offers first (any role can be given in any circle).
ROLES_FOR = {"school": ["classmate", "student", "teacher"], "work": ["coworker", "manager"],
             "club": ["member", "teacher"], "home": ["neighbour"], "other": ["member"]}
SCHEMA_ORG = {"school": "EducationalOrganization", "work": "Organization", "club": "Organization", "home": "Place",
              "other": "Organization"}
YEAR = re.compile(r"^(19|20)\d\d$")


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)


def _clean(text, most, what):
    from .people import Refused
    text = " ".join(str(text or "").split())
    if len(text) > most:
        raise Refused(f"{what}: at most {most} characters.")
    return text


def _year(text, what):
    from .people import Refused
    text = str(text or "").strip()
    if text and not YEAR.match(text):
        raise Refused(f"{what}: a year, such as 2008 (or nothing).")
    return text


def search(connection, text="", limit=30):
    """The circles, by name or place: [{id, name, kind, place, people}], the biggest first."""
    ensure(connection)
    like = f"%{text.strip()}%"
    return [dict(r) for r in connection.execute(
        "SELECT c.id, c.name, c.kind, c.place, COUNT(DISTINCT m.person_id) AS people FROM circles c "
        "LEFT JOIN circle_members m ON m.circle_id = c.id WHERE c.name LIKE ? OR c.place LIKE ? "
        "GROUP BY c.id ORDER BY people DESC, c.name LIMIT ?", (like, like, int(limit)))]


def of_person(connection, pid):
    """A person's circles: [{circle, name, kind, place, role, since, until}], the latest first."""
    ensure(connection)
    return [dict(r) for r in connection.execute(
        "SELECT c.id AS circle, c.name, c.kind, c.place, m.role, m.since, m.until FROM circle_members m "
        "JOIN circles c ON c.id = m.circle_id WHERE m.person_id = ? "
        "ORDER BY m.until = '' DESC, m.until DESC, m.since DESC, c.name", (int(pid),))]


def members(connection, circle_id):
    """A circle and its people: {id, name, kind, place, people: [{key, name, role, since, until}]}."""
    ensure(connection)
    row = connection.execute("SELECT id, name, kind, place FROM circles WHERE id = ?", (int(circle_id),)).fetchone()
    if not row:
        return None
    return {**dict(row), "people": [
        {"key": f"p{r['person_id']}", "name": r["name"] or "someone not named", "role": r["role"], "since": r["since"],
         "until": r["until"]} for r in connection.execute(
            "SELECT m.person_id, p.name, m.role, m.since, m.until FROM circle_members m JOIN people p ON p.id = m.person_id "
            "WHERE m.circle_id = ? ORDER BY m.role, p.name", (int(circle_id),))]}


# ---- the history's part: a person's circles are kept with them -----------------------------------------------


def snap_people(connection, people):
    from .people import _rows
    ensure(connection)
    rows = _rows(connection, "SELECT circle_id, person_id, role, since, until, at, by_whom FROM circle_members "
                             "WHERE person_id IN ({})", list(people))
    used = sorted({r[0] for r in rows})
    return {"members": sorted(rows),
            "circles": sorted(_rows(connection, "SELECT id, name, kind, place, created, by_whom FROM circles WHERE id IN ({})",
                                    used))}


def put_back_people(connection, before, people):
    if "members" not in before:
        return
    connection.executemany("DELETE FROM circle_members WHERE person_id = ?", [(int(p),) for p in people])
    connection.executemany("INSERT OR REPLACE INTO circles (id, name, kind, place, created, by_whom) VALUES (?, ?, ?, ?, ?, ?)",
                           before["circles"])
    connection.executemany("INSERT OR REPLACE INTO circle_members (circle_id, person_id, role, since, until, at, by_whom) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?)", before["members"])
    tidy(connection)


def tidy(connection):
    """A circle no one is in any more goes."""
    connection.execute("DELETE FROM circles WHERE NOT EXISTS (SELECT 1 FROM circle_members m WHERE m.circle_id = circles.id)")


def move(connection, source, target):
    """A person joined into another: their circles go with them."""
    connection.execute("UPDATE OR IGNORE circle_members SET person_id = ? WHERE person_id = ?", (int(target), int(source)))
    connection.execute("DELETE FROM circle_members WHERE person_id = ?", (int(source),))


def set_for(connection, key, wanted, by):
    """Puts a person in exactly these circles: wanted = [{circle: id, or new: {name, kind, place}; role; since;
    until}]. A new circle of the same name, kind and place as one there is that one. One change in the history."""
    from . import people as P
    ensure(connection)
    rows = []
    for w in wanted[:50]:
        role = str(w.get("role") or "")
        if role not in ROLES:
            raise P.Refused(f"Role: one of {', '.join(ROLES)}.")
        since, until = _year(w.get("since"), "Since"), _year(w.get("until"), "Until")
        if since and until and until < since:
            raise P.Refused("Until comes after since.")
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
                new = w.get("new") or {}
                name, kind = _clean(new.get("name"), 120, "Name"), str(new.get("kind") or "")
                place = _clean(new.get("place"), 80, "Place")
                if not name:
                    raise P.Refused("Name the circle: the school, the workplace, the club or the building.")
                if kind not in KINDS:
                    raise P.Refused(f"Kind of circle: one of {', '.join(KINDS)}.")
                found = connection.execute("SELECT id FROM circles WHERE name = ? COLLATE NOCASE AND kind = ? "
                                           "AND place = ? COLLATE NOCASE", (name, kind, place)).fetchone()
                cid = found["id"] if found else connection.execute(
                    "INSERT INTO circles (name, kind, place, created, by_whom) VALUES (?, ?, ?, ?, ?)",
                    (name, kind, place, now, by)).lastrowid
            keep.append((cid, pid, role, since, until, now, by))
        had = {(r[0], r[2], r[3], r[4]) for r in connection.execute(
            "SELECT circle_id, person_id, role, since, until FROM circle_members WHERE person_id = ?", (pid,))}
        if {(k[0], k[2], k[3], k[4]) for k in keep} != had:
            connection.execute("DELETE FROM circle_members WHERE person_id = ?", (pid,))
            connection.executemany("INSERT OR REPLACE INTO circle_members (circle_id, person_id, role, since, until, at, by_whom) "
                                   "VALUES (?, ?, ?, ?, ?, ?, ?)", keep)
            tidy(connection)
        name = connection.execute("SELECT name FROM people WHERE id = ?", (pid,)).fetchone()["name"] or "Someone not named"
        said = ", ".join(f"{ROLES[k[2]].lower()} in {connection.execute('SELECT name FROM circles WHERE id = ?', (k[0],)).fetchone()[0]}"
                         for k in keep[:3]) + (f" and {len(keep) - 3} more" if len(keep) > 3 else "")
        return P._record(connection, f"{name}: {said or 'in no circle'}", by, people, faces, before, key=f"p{pid}")
