"""The family tree: Gramps Web, read and added to through its API.

Gramps is the one place family facts live. photoindex signs in as its own Gramps user (photoindex, role
Editor: it may add people and families, and every change shows under that name in Gramps' history), keeps a
copy of the people and families (tree_people, tree_families) made again every few minutes, and shows it on
the People page and the family tree page.

A group of faces is linked to a person of the tree by their Gramps id (people.gramps_id). The linked
person's name comes from the tree: change it in Gramps and the page follows at the next copy.

Adding someone (add) is planned first, in plain words, and done only once the page confirms the same plan.
A relation is never guessed: when a person has two families, the page asks which one is meant.
"""

import calendar
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
import urllib.error
import urllib.request

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS tree_people (
    handle          TEXT PRIMARY KEY,
    gramps_id       TEXT NOT NULL,
    given           TEXT NOT NULL DEFAULT '',
    surname         TEXT NOT NULL DEFAULT '',
    sex             TEXT NOT NULL DEFAULT 'U',
    birth           TEXT NOT NULL DEFAULT '',
    birth_place     TEXT NOT NULL DEFAULT '',
    death           TEXT NOT NULL DEFAULT '',
    death_place     TEXT NOT NULL DEFAULT '',
    notes           TEXT NOT NULL DEFAULT '[]',
    parent_families TEXT NOT NULL DEFAULT '[]',
    families        TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS tree_people_id ON tree_people(gramps_id);
CREATE TABLE IF NOT EXISTS tree_places (
    handle      TEXT PRIMARY KEY,
    gramps_id   TEXT NOT NULL,
    name        TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tree_families (
    handle      TEXT PRIMARY KEY,
    gramps_id   TEXT NOT NULL,
    father      TEXT NOT NULL DEFAULT '',
    mother      TEXT NOT NULL DEFAULT '',
    children    TEXT NOT NULL DEFAULT '[]'
);
"""

EVERY = 300  # seconds between two copies of the tree
RELATIONS = ("child", "parent", "spouse", "sibling", "none")
SEX = {0: "F", 1: "M", 2: "U"}
GENDER = {"F": 0, "M": 1, "U": 2}
DATE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")


class Refused(ValueError):
    pass


class Taken(Refused):
    """The place asked for has someone already (a father, a mother): who, so that the page can ask "is it them?"."""

    def __init__(self, text, who):
        super().__init__(text)
        self.who = who


class Changed(RuntimeError):
    """The object was changed in Gramps since it was read (If-Match refused)."""


class Unreachable(RuntimeError):
    pass


def _add(connection, table, column):
    """ALTER TABLE ADD COLUMN, when another connection didn't just add it (two first requests at once)."""
    try:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
    except sqlite3.OperationalError as error:
        if "duplicate column" not in str(error):
            raise


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)
        have = {r[1] for r in connection.execute("PRAGMA table_info(tree_families)")}
        # The couple's kind (married…) and how each child is theirs (adopted…), for the drawing's lines.
        if "rel" not in have:
            _add(connection, "tree_families", "rel TEXT NOT NULL DEFAULT ''")
        if "kinds" not in have:
            _add(connection, "tree_families", "kinds TEXT NOT NULL DEFAULT '{}'")
        # Also called (Gramps' nickname), and died without a date known.
        have = {r[1] for r in connection.execute("PRAGMA table_info(tree_people)")}
        if "nick" not in have:
            _add(connection, "tree_people", "nick TEXT NOT NULL DEFAULT ''")
        if "died" not in have:
            _add(connection, "tree_people", "died INTEGER NOT NULL DEFAULT 0")


# ---- names ------------------------------------------------------------------------------------------------


def _word(word):
    # "EL AMRANI" (as Gramps imports surnames) reads "El Amrani"; "McDonald" or "de" stay as written.
    return word[:1] + word[1:].lower() if len(word) > 1 and word.isupper() else word


def _proper_part(part):
    letters = [ch for ch in part if ch.isalpha()]
    if not letters or any(ch.isdigit() for ch in part):
        return part  # 3amti: a word for now, as written
    if not (all(ch.islower() for ch in letters) or all(ch.isupper() for ch in letters)):
        return part  # McDonald: mixed on purpose, as written
    first = next(i for i, ch in enumerate(part) if ch.isalpha())
    return part[:first] + part[first].upper() + part[first + 1:].lower()


def proper(name):
    """A name written the usual way: each word with a capital, the rest small (lina el amrani and LINA EL
    AMRANI: Lina El Amrani; fatima-zahra: Fatima-Zahra). A word mixed on purpose (McDonald), a word with a
    digit (3amti) and the * stay as written; so does the ending (name not known): Karim's wife (name not known)."""
    at = " ".join(name.split()).lower().find(NOT_KNOWN)
    if at >= 0:
        # The names (up to the one with 's) as names, the words saying who they are small: Lina Rose's husband.
        words = " ".join(name.split())[:at].split()
        cut = next((i + 1 for i, w in enumerate(words) if w.lower().endswith(("'s", "’s"))), len(words))
        said = [w.lower() if w.lower() == "and" else proper(w) for w in words[:cut]] + [w.lower() for w in words[cut:]]
        return " ".join(said + [NOT_KNOWN])
    return " ".join("-".join(_proper_part(p) for p in word.split("-")) for word in " ".join(name.split()).split(" "))


def display(given, surname):
    return " ".join(x for x in (given.strip(), " ".join(_word(w) for w in surname.split())) if x)


NOT_KNOWN = "(name not known)"


def name_state(name):
    """'unsure' when the name has a * (spelling not sure), 'temporary' when it has a digit (3amti, l7ala9:
    a word for the relation) or says it (Karim's wife (name not known)): until the real name is known; else ''.
    Such names are shown with a mark and are not written into the photos (step 7 asks this)."""
    if "*" in name:
        return "unsure"
    if any(ch.isdigit() for ch in name) or NOT_KNOWN in name.lower():
        return "temporary"
    return ""


# ---- Gramps Web ---------------------------------------------------------------------------------------------


class Client:
    """Gramps Web's API as one user: a token from /api/token/, asked again when it runs out."""

    def __init__(self, url, user, password, timeout=20):
        self.url, self.user, self.password, self.timeout = url.rstrip("/"), user, password, timeout
        self.token = None
        self.lock = threading.Lock()

    def _send(self, method, path, body=None, token=None, if_match=None):
        request = urllib.request.Request(self.url + path, method=method,
                                         data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "Accept": "application/json",
                                                  **({"Authorization": f"Bearer {token}"} if token else {}),
                                                  **({"If-Match": if_match} if if_match else {})})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = response.read()
                etag = (response.headers.get("ETag") or "").strip('"') or None
                return response.status, json.loads(data) if data else None, etag
        except urllib.error.HTTPError as error:
            detail = error.read()[:400].decode("utf-8", "replace")
            try:
                detail = json.loads(detail).get("error", {}).get("message") or detail
            except (ValueError, AttributeError):
                pass
            return error.code, detail, None
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            raise Unreachable(f"The family tree doesn't answer ({error}).") from error

    def _sign_in(self):
        status, answer, _ = self._send("POST", "/api/token/", {"username": self.user, "password": self.password})
        if status != 200 or not isinstance(answer, dict) or "access_token" not in answer:
            raise Unreachable(f"The family tree refused photoindex's sign-in ({status}).")
        self.token = answer["access_token"]

    def call(self, method, path, body=None, if_match=None, etag=False):
        """The answer; with etag=True, (answer, its ETag). With if_match, Gramps refuses the change (Changed)
        when the object is no longer as it was read: changed there meanwhile."""
        with self.lock:
            if not self.token:
                self._sign_in()
            token = self.token
        status, answer, tag = self._send(method, path, body, token, if_match)
        if status == 401:
            with self.lock:
                self._sign_in()
                token = self.token
            status, answer, tag = self._send(method, path, body, token, if_match)
        if status == 412:
            raise Changed(f"Changed in the family tree meanwhile: {answer}")
        if status >= 300:
            raise Unreachable(f"The family tree answered {status}: {answer}")
        return (answer, tag) if etag else answer


def client_from_env():
    """The client, or None when photoindex has no Gramps account (compose/.env)."""
    password = os.environ.get("PHOTOINDEX_GRAMPS_PASSWORD", "")
    if not password:
        return None
    return Client(os.environ.get("PHOTOINDEX_GRAMPS_URL", "http://grampsweb:5000"),
                  os.environ.get("PHOTOINDEX_GRAMPS_USER", "photoindex"), password)


def _save(connection, key, value):
    connection.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))


def _setting(connection, key):
    row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else ""


# ---- the copy ---------------------------------------------------------------------------------------------


def _note_text(note):
    text = note.get("text")
    if isinstance(text, dict):
        text = text.get("string", "")
    return " ".join(str(text or "").split())


def sync(connection, client, log=None):
    """Copies the tree's people and families, and gives linked people their name from the tree."""
    ensure(connection)
    people = client.call("GET", "/api/people/?profile=self&keys=handle,gramps_id,gender,family_list,"
                                "parent_family_list,note_list,primary_name,profile")
    families = client.call("GET", "/api/families/?keys=handle,gramps_id,father_handle,mother_handle,child_ref_list,type")
    notes = {n["handle"]: _note_text(n) for n in client.call("GET", "/api/notes/?keys=handle,text")}
    places = [(pl["handle"], pl.get("gramps_id", ""), " ".join(str((pl.get("name") or {}).get("value", "")).split()))
              for pl in client.call("GET", "/api/places/?keys=handle,gramps_id,name") or []]
    rows = []
    for p in people:
        profile = p.get("profile") or {}
        birth, death = profile.get("birth") or {}, profile.get("death") or {}
        rows.append((p["handle"], p["gramps_id"], profile.get("name_given", ""), profile.get("name_surname", ""),
                     SEX.get(p.get("gender"), "U"), birth.get("date", ""), birth.get("place_name") or birth.get("place", ""),
                     death.get("date", ""), death.get("place_name") or death.get("place", ""),
                     json.dumps([notes[h] for h in p.get("note_list", []) if notes.get(h)]),
                     json.dumps(p.get("parent_family_list", [])), json.dumps(p.get("family_list", [])),
                     str((p.get("primary_name") or {}).get("nick") or "").strip(), int(bool(death))))
    with db.transaction(connection):
        connection.execute("DELETE FROM tree_people")
        connection.execute("DELETE FROM tree_families")
        connection.execute("DELETE FROM tree_places")
        connection.executemany("INSERT OR REPLACE INTO tree_places VALUES (?,?,?)", [r for r in places if r[2]])
        connection.executemany(
            "INSERT OR REPLACE INTO tree_people (handle, gramps_id, given, surname, sex, birth, birth_place, death,"
            " death_place, notes, parent_families, families, nick, died) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        connection.executemany(
            "INSERT OR REPLACE INTO tree_families (handle, gramps_id, father, mother, children, rel, kinds)"
            " VALUES (?,?,?,?,?,?,?)", [
                (f["handle"], f["gramps_id"], f.get("father_handle") or "", f.get("mother_handle") or "",
                 json.dumps([c["ref"] for c in f.get("child_ref_list", [])]), _type(f.get("type")),
                 json.dumps({c["ref"]: _type(c.get("frel")) or _type(c.get("mrel"))
                             for c in f.get("child_ref_list", []) if _type(c.get("frel")) not in ("", "Birth")}))
                for f in families])
        # A linked person is named as the tree names them.
        connection.executemany("UPDATE people SET name = ? WHERE gramps_id = ? AND name != ?",
                               [(display(r[2], r[3]), r[1], display(r[2], r[3])) for r in rows])
        _save(connection, "tree_synced", str(time.time()))
        _save(connection, "tree_problem", "")
    if log:
        log.info("family tree copied: %d people, %d families", len(rows), len(families))
    return {"people": len(rows), "families": len(families)}


def loop(settings, stop, client, log, on_done=None):
    """Copies the tree at start and every few minutes; a problem is kept for the page to show."""
    while not stop.is_set():
        connection = db.connect(settings.database)
        try:
            sync(connection, client, log)
            if on_done:
                on_done()
        except Exception as error:  # the tree down for a while: the last copy stays, the page says why
            log.warning("family tree not copied: %s", error)
            try:
                with db.transaction(connection):
                    _save(connection, "tree_problem", str(error)[:300])
            except Exception:  # noqa: S110 - the index busy: said next time
                pass
        finally:
            connection.close()
        stop.wait(EVERY)


# ---- what the pages show -------------------------------------------------------------------------------------


def _load(connection):
    ensure(connection)
    people = {r["handle"]: dict(r) for r in connection.execute("SELECT * FROM tree_people")}
    for p in people.values():
        for key in ("notes", "parent_families", "families"):
            p[key] = json.loads(p[key])
    # An index not yet given the new columns (read inside a transaction) has no kinds: none then.
    families = {r["handle"]: {**dict(r), "children": json.loads(r["children"]),
                              "kinds": json.loads(r["kinds"]) if "kinds" in r.keys() else {}}
                for r in connection.execute("SELECT * FROM tree_families")}
    return people, families


def _type(value):
    """A Gramps type as its words: {"string": "Married"}, or the bare string, or nothing."""
    if isinstance(value, dict):
        return str(value.get("string") or "")
    return value if isinstance(value, str) else ""


def places(connection):
    """The tree's places by name: {name lowered: (handle, name)}."""
    ensure(connection)
    return {r["name"].lower(): (r["handle"], r["name"]) for r in connection.execute("SELECT handle, name FROM tree_places")}


def _year(date):
    found = re.search(r"\b(\d{4})\b", date or "")
    return int(found.group(1)) if found else None


BIRTH_KINDS = ("Birth", "Unknown", "")


class Tree:
    """The copy, with each person's relations worked out."""

    def __init__(self, connection):
        self.people, self.families = _load(connection)
        self.by_id = {p["gramps_id"]: p for p in self.people.values()}

    def get(self, gramps_id):
        return self.by_id.get(gramps_id)

    def name(self, p):
        return display(p["given"], p["surname"])

    def parents(self, p, birth=None):
        """Their parents; birth=True only by birth, False only the others (who raised, adopted them)."""
        out = []
        for f in p["parent_families"]:
            family = self.families.get(f)
            if family and (birth is None or (family["kinds"].get(p["handle"], "Birth") in BIRTH_KINDS) == birth):
                out += [h for h in (family["father"], family["mother"]) if h and h in self.people]
        return list(dict.fromkeys(out))

    def spouses(self, p):
        out = []
        for f in p["families"]:
            family = self.families.get(f)
            if family:
                out += [h for h in (family["father"], family["mother"]) if h and h != p["handle"] and h in self.people]
        return list(dict.fromkeys(out))

    def children(self, p):
        return list(dict.fromkeys(c for f in p["families"] for c in self.families.get(f, {}).get("children", [])
                                  if c in self.people))

    def children_by_kind(self, p):
        """(Their children, by birth or adopted; the children they raised or of their husband or wife only)."""
        def own(c):
            return any(c in self.families[f]["children"] and self.families[f]["kinds"].get(c, "Birth")
                       in (*BIRTH_KINDS, "Adopted") for f in p["families"] if f in self.families)
        kids = self.children(p)
        return [c for c in kids if own(c)], [c for c in kids if not own(c)]

    def siblings(self, p, birth=False):
        """Brothers and sisters; birth=True only of the families they were born in (not those who raised them,
        nor those they raised)."""
        def theirs(f, h):
            return not birth or self.families[f]["kinds"].get(h, "Birth") in BIRTH_KINDS
        return list(dict.fromkeys(c for f in p["parent_families"] if f in self.families and theirs(f, p["handle"])
                                  for c in self.families[f]["children"]
                                  if c != p["handle"] and c in self.people and theirs(f, c)))

    def kin(self, a, b):
        """What a is to b, from the tree, as a word (mother, son, wife, sister, grandfather, aunt, cousin,
        mother-in-law, stepfather…), or "" when the tree doesn't link them that closely."""
        A, B = a["handle"], b["handle"]
        if A == B:
            return ""
        sex = a["sex"]
        w = lambda man, woman, other: {"M": man, "F": woman}.get(sex, other)  # noqa: E731
        par = lambda h: set(self.parents(self.people[h], birth=True))  # noqa: E731
        raised = lambda h: set(self.parents(self.people[h])) - par(h)  # noqa: E731
        kids = lambda h: {c for c in self.children(self.people[h]) if h in par(c)}  # noqa: E731
        mates = lambda h: set(self.spouses(self.people[h]))  # noqa: E731
        sibs = lambda h: {s for x in par(h) for s in kids(x)} - {h}  # noqa: E731
        if A in par(B):
            return w("father", "mother", "parent")
        if B in par(A):
            return w("son", "daughter", "child")
        if A in mates(B):
            return w("husband", "wife", "partner")
        if A in raised(B):
            return w("the man who raised", "the woman who raised", "who raised")
        if B in raised(A):
            return "raised by"
        if A in sibs(B):
            return w("brother", "sister", "sibling")
        if any(A in par(x) for x in par(B)):
            return w("grandfather", "grandmother", "grandparent")
        if any(B in par(x) for x in par(A)):
            return w("grandson", "granddaughter", "grandchild")
        if any(A in mates(x) for x in par(B)):
            return w("stepfather", "stepmother", "step-parent")
        if any(B in mates(x) for x in par(A)):
            return w("stepson", "stepdaughter", "stepchild")
        if any(A in sibs(x) for x in par(B)):
            return w("uncle", "aunt", "aunt or uncle")
        if any(B in sibs(x) for x in par(A)):
            return w("nephew", "niece", "niece or nephew")
        if any(y in sibs(x) for x in par(B) for y in par(A)):
            return "cousin"
        if any(A in par(m) for m in mates(B)):
            return w("father-in-law", "mother-in-law", "parent-in-law")
        if any(A in mates(c) for c in kids(B)):
            return w("son-in-law", "daughter-in-law", "child-in-law")
        if any(A in sibs(m) for m in mates(B)) or any(A in mates(s) for s in sibs(B)):
            return w("brother-in-law", "sister-in-law", "sibling-in-law")
        return ""

    def kinship(self, gramps_ids):
        """Every pair of these people the tree links: [{a, b, word, text}] (text: Fatima is Salma's mother)."""
        known = [self.get(g) for g in dict.fromkeys(gramps_ids)]
        known = [p for p in known if p]
        out = []
        for i, a in enumerate(known):
            for b in known[i + 1:]:
                for x, y in ((a, b), (b, a)):
                    word = self.kin(x, y)
                    if word:
                        first = lambda p: p["given"].strip() or self.name(p)  # noqa: E731
                        text = (f"{first(x)} was raised by {first(y)}" if word == "raised by" else
                                f"{first(x)} is {word} {first(y)}" if word.startswith("the ") or word == "who raised" else
                                f"{first(x)} is {first(y)}'s {word}")
                        out.append({"a": x["gramps_id"], "b": y["gramps_id"], "word": word, "text": text})
                        break
        return out

    def kin_groups(self, kin):
        """The pairs of `kinship` that say one thing together, as one line each: brothers and sisters (every
        two of three or more: Karim, Salma and Lina are siblings) and parents (the same two, or one, of the
        same two or more: Ahmed and Fatima are the parents of Karim and Salma). [{text, ids, pairs}], pairs the
        indexes in `kin` it stands for; a pair is in one line at most, and the others stay as they are."""
        first = lambda g: (lambda p: p["given"].strip() or self.name(p))(self.get(g))  # noqa: E731
        sex = lambda g: self.get(g)["sex"]  # noqa: E731
        both = lambda names: names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"  # noqa: E731
        order = list(dict.fromkeys(g for k in kin for g in (k["a"], k["b"])))
        used, out = set(), []
        # Brothers and sisters: each set of people who are all siblings of each other, three or more.
        sib = {frozenset((k["a"], k["b"])): i for i, k in enumerate(kin) if k["word"] in ("brother", "sister", "sibling")}
        near = {g: {h for pair in sib for h in pair if g in pair and h != g} for g in order}
        seen = set()
        for g in order:
            if g in seen or not near[g]:
                continue
            group, todo = [], [g]
            while todo:
                x = todo.pop(0)
                if x not in group:
                    group.append(x)
                    todo += [y for y in near[x] if y not in group]
            seen |= set(group)
            group.sort(key=order.index)
            pairs = [sib.get(frozenset((x, y))) for i, x in enumerate(group) for y in group[i + 1:]]
            if len(group) >= 3 and None not in pairs:
                kinds = {sex(x) for x in group}
                word = {frozenset("M"): "brothers", frozenset("F"): "sisters"}.get(frozenset(kinds), "siblings")
                out.append({"text": f"{both([first(x) for x in group])} are {word}", "ids": group, "pairs": pairs})
                used |= set(pairs)
        # Parents: one or two people who are the parents of the same two or more here.
        kids = {}
        for i, k in enumerate(kin):
            if k["word"] in ("father", "mother", "parent"):
                kids.setdefault(k["a"], {})[k["b"]] = i
            elif k["word"] in ("son", "daughter", "child"):
                kids.setdefault(k["b"], {})[k["a"]] = i
        by_kids = {}
        for parent, theirs in kids.items():
            if len(theirs) >= 2:
                by_kids.setdefault(frozenset(theirs), []).append(parent)
        for children, parents in by_kids.items():
            parents.sort(key=order.index)
            child = sorted(children, key=order.index)
            pairs = [kids[p][c] for p in parents for c in child]
            if len(parents) > 1:
                lead = f"{both([first(x) for x in parents])} are the parents of"
            else:
                lead = f"{first(parents[0])} is the {self.kin(self.get(parents[0]), self.get(child[0])) or 'parent'} of"
            out.append({"text": f"{lead} {both([first(x) for x in child])}", "ids": parents + child, "pairs": pairs})
            used |= set(pairs)
        return out

    def about(self, p, most=3):
        """Who they are in the family, in one line: born 1980 · son of Ahmed and Fatima · husband of Lina ·
        father of Youssef. First names (the whole name when there is none); past `most` children, +N."""
        short = lambda h: self.people[h]["given"].strip() or self.name(self.people[h])  # noqa: E731
        word = lambda man, woman, other: {"M": man, "F": woman}.get(p["sex"], other)  # noqa: E731
        bits = []
        year = _year(p["birth"])
        if year:
            bits.append(f"born {year}")
        child = word("son", "daughter", "child")
        parents = self.parents(p, birth=True)
        if parents:
            bits.append(f"{child} of {' and '.join(short(h) for h in parents)}")
        for f in p["parent_families"]:  # raised, adopted or a stepchild: said so, not "son of"
            family = self.families.get(f)
            kind = family["kinds"].get(p["handle"], "Birth") if family else "Birth"
            who = [short(h) for h in ((family["father"], family["mother"]) if family else ()) if h in self.people]
            if who and kind not in BIRTH_KINDS:
                lead = {"Adopted": f"adopted {child} of", "Stepchild": f"step{child} of"}.get(kind, "raised by")
                bits.append(f"{lead} {' and '.join(who)}")
        partners = self.spouses(p)
        if partners:
            bits.append(f"{word('husband', 'wife', 'partner')} of {', '.join(short(h) for h in partners)}")
        kids = self.children(p)
        if kids:
            more = f" +{len(kids) - most}" if len(kids) > most else ""
            bits.append(f"{word('father', 'mother', 'parent')} of {', '.join(short(h) for h in kids[:most])}{more}")
        return " · ".join(bits)

    def hint(self, p):
        """What tells a person apart from another of the same name: born 1994 · son of Karim."""
        bits = []
        year = _year(p["birth"])
        if year:
            bits.append(f"born {year}")
        parents = [self.people[h]["given"] or self.name(self.people[h]) for h in self.parents(p, birth=True)]
        if parents:
            word = {"M": "son", "F": "daughter"}.get(p["sex"], "child")
            bits.append(f"{word} of {' and '.join(parents)}")
        if not parents:  # only adopted, raised by someone, or a stepchild: said so, not "son of"
            for f in p["parent_families"]:
                family, kind = self.families.get(f), None
                if family:
                    kind = family["kinds"].get(p["handle"], "Birth")
                who = [self.people[h]["given"] or self.name(self.people[h])
                       for h in ((family["father"], family["mother"]) if family else ()) if h in self.people]
                if who and kind not in BIRTH_KINDS:
                    word = {"M": "son", "F": "daughter"}.get(p["sex"], "child")
                    lead = {"Foster": "raised by", "Adopted": f"adopted {word} of", "Stepchild": f"step{word} of"}
                    bits.append(f"{lead.get(kind, 'raised by')} {' and '.join(who)}")
                    break
        if not bits:
            # Nothing else to tell them apart (Grandfather, a name for now): their children, those they raised,
            # their partner, or a brother or sister.
            theirs, raised = self.children_by_kind(p)
            for kids, word in ((theirs, {"M": "father", "F": "mother"}.get(p["sex"], "parent") + " of"), (raised, "raised")):
                if kids:
                    kids = sorted((self.people[h] for h in kids), key=lambda k: _year(k["birth"]) or 9999)
                    named = [self.name(k) + (f" ({_year(k['birth'])})" if _year(k["birth"]) else "") for k in kids[:3]]
                    bits.append(f"{word} {', '.join(named)}{'…' if len(kids) > 3 else ''}")
                    break
            else:
                partners = [self.name(self.people[h]) for h in self.spouses(p)]
                others = [self.name(self.people[h]) for h in self.siblings(p, birth=True)]
                partner = {"M": "husband", "F": "wife"}.get(p["sex"], "partner")
                sibling = {"M": "brother", "F": "sister"}.get(p["sex"], "brother or sister")
                if partners:
                    bits.append(f"{partner} of {partners[0]}")
                elif others:
                    bits.append(f"{sibling} of {', '.join(others[:2])}{'…' if len(others) > 2 else ''}")
        return " · ".join(([f"called {p['nick']}"] if p.get("nick") else []) + bits)

    def card(self, p):
        """A person as the page lists them."""
        return {"id": p["gramps_id"], "name": self.name(p), "sex": p["sex"], "birth_year": _year(p["birth"]),
                "hint": self.hint(p), "state": name_state(self.name(p))}

    def detail(self, p):
        """Everything the tree says about one person."""
        def short(handles):
            return [self.card(self.people[h]) for h in handles]
        raised_kids = self.children_by_kind(p)[1]
        raised = []  # who adopted them, raised them, or are their step-parents: by kind
        for f in p["parent_families"]:
            family = self.families.get(f)
            kind = family["kinds"].get(p["handle"], "Birth") if family else "Birth"
            if kind not in BIRTH_KINDS:
                who = [h for h in (family["father"], family["mother"]) if h and h in self.people]
                if who:
                    raised.append({"kind": kind, "people": short(who)})
        return {**self.card(p), "given": p["given"], "surname": p["surname"], "nick": p.get("nick", ""),
                "birth": p["birth"], "birth_place": p["birth_place"], "death": p["death"],
                "death_place": p["death_place"], "died": bool(p.get("died")) or bool(p["death"] or p["death_place"]),
                "notes": p["notes"], "parents": short(self.parents(p, birth=True)), "raised": raised,
                "siblings": short(self.siblings(p, birth=True)),
                "spouses": short(self.spouses(p)),
                "children": short([c for c in self.children(p) if c not in raised_kids]), "raised_kids": short(raised_kids)}

    def family_list(self):
        """Every family as Gramps ids: father, mother, children (for the drawing of everyone)."""
        def gid(h):
            return self.people[h]["gramps_id"] if h in self.people else ""
        return [{"id": f["gramps_id"] or h, "father": gid(f["father"]), "mother": gid(f["mother"]),
                 "children": [gid(c) for c in f["children"] if c in self.people], "type": f.get("rel", ""),
                 "kinds": {gid(c): k for c, k in f.get("kinds", {}).items() if c in self.people}}
                for h, f in self.families.items()]

    def chart(self):
        """Everyone with their parents, partners and children, for the family tree picture."""
        return [{"id": p["gramps_id"], "name": self.name(p), "given": p["given"], "surname": p["surname"],
                 "sex": p["sex"], "birth_year": _year(p["birth"]), "death_year": _year(p["death"]),
                 "state": name_state(self.name(p)), "hint": self.hint(p),
                 "parents": [self.people[h]["gramps_id"] for h in self.parents(p)],
                 "spouses": [self.people[h]["gramps_id"] for h in self.spouses(p)],
                 "children": [self.people[h]["gramps_id"] for h in self.children(p)]}
                for p in self.people.values()]


def status(connection):
    ensure(connection)
    synced = _setting(connection, "tree_synced")
    return {"synced": float(synced) if synced else None, "problem": _setting(connection, "tree_problem")}


# ---- adding someone ---------------------------------------------------------------------------------------
#
# The form (check) is the person (names, born, died, work, a note) and any number of links: child of one or
# two parents, father or mother of someone, husband or wife of someone, brother or sister of someone. plan()
# says in plain words what that does in the tree, asks when a link could mean two things (which family), and
# warns of what looks wrong (born before a parent, someone of that name already there). add() does it.
#
# Two people adding at once: the page sends back the steps it showed; on add the tree is copied again first
# and planned again, and a different plan is shown again rather than added. A family already in Gramps is
# changed with If-Match: changed there meanwhile, it is read again and checked again.

CHILD_KINDS = ("Birth", "Adopted", "Stepchild", "Foster")
FAMILY_TYPES = ("Married", "Unmarried", "Civil Union", "Unknown")
MODIFIERS = {"": 0, "before": 1, "after": 2, "about": 3}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
MOST_LINKS = 8
NAME_MARKS = " -'’"


def _clean(text, most, what):
    text = " ".join(str(text or "").split())
    if len(text) > most:
        raise Refused(f"{what}: at most {most} characters.")
    return text


def letters_only(text, what, digits=False):
    """A name: letters (any script, with their accents), and between words a space, - or '. digits=True for a
    nickname (3amti). It may end with (name not known): Karim's wife (name not known)."""
    if text.lower().endswith(" " + NOT_KNOWN) and len(text) > len(NOT_KNOWN) + 1:
        return letters_only(text[:-len(NOT_KNOWN) - 1], what, digits) + " " + NOT_KNOWN
    for ch in text:
        if not (ch.isalpha() or unicodedata.category(ch).startswith("M") or ch in NAME_MARKS
                or (digits and ch.isdigit())):
            raise Refused(f"{what}: letters only{' and digits' if digits else ''}, and a space, - or ' "
                          f"between words (not “{ch}”).")
    if text and (text[0] in NAME_MARKS or text[-1] in NAME_MARKS or re.search(r"[-'’ ]{2,}", text)):
        raise Refused(f"{what}: a - or ' goes between two letters.")
    return text


def _when(value, what):
    """A date as the form gives it: {year, month, day, mod}; month and day may be empty. None when empty."""
    if not value:
        return None
    if isinstance(value, str):  # 1994, 1994-06, 1994-06-21
        found = DATE.match(value.strip())
        if not found:
            raise Refused(f"{what}: a year (1994), or a full date (1994-06-21).")
        value = {"year": found.group(1), "month": found.group(2), "day": found.group(3)}
    try:
        year, month, day = (int(value.get(k) or 0) for k in ("year", "month", "day"))
    except (TypeError, ValueError):
        raise Refused(f"{what}: the year, month and day are numbers.") from None
    mod = str(value.get("mod") or "")
    if not year and not month and not day:
        return None
    if mod not in MODIFIERS:
        raise Refused(f"{what}: exact, about, before or after.")
    if not year:
        raise Refused(f"{what}: give the year, at least.")
    today = time.localtime()
    if not 1000 <= year <= today.tm_year:
        raise Refused(f"{what}: a year between 1000 and {today.tm_year}.")
    if month > 12 or (day and not month):
        raise Refused(f"{what}: give the month with the day.")
    if day and day > calendar.monthrange(year, month)[1]:
        raise Refused(f"{what}: {MONTHS[month - 1]} {year} has {calendar.monthrange(year, month)[1]} days.")
    if (year, month or 1, day or 1) > (today.tm_year, today.tm_mon, today.tm_mday):
        raise Refused(f"{what}: that is after today.")
    return {"year": year, "month": month, "day": day, "mod": mod}


def say_date(when):
    """1994, June 1994, 21 June 1994; about 1950, before 1960."""
    text = " ".join(str(x) for x in (when["day"] or "", MONTHS[when["month"] - 1] if when["month"] else "",
                                     when["year"]) if x)
    return f"{when['mod']} {text}" if when["mod"] else text


def _link(link, i):
    relation = str(link.get("relation") or "")
    if relation == "child":
        of = [str(x).strip() for x in (link.get("of") if isinstance(link.get("of"), list) else [link.get("of")]) if x]
        if not 1 <= len(of) <= 2 or len(set(of)) != len(of):
            raise Refused("Child of: pick one parent, or two different ones.")
        kind = str(link.get("kind") or "Birth")
        if kind not in CHILD_KINDS:
            raise Refused("Child of: by birth, adopted, stepchild or foster.")
        return {"i": i, "relation": "child", "of": of, "kind": kind}
    if relation in ("parent", "spouse", "sibling"):
        of = str(link.get("of") or "").strip()
        if not of:
            raise Refused("Pick the person they are related to.")
        out = {"i": i, "relation": relation, "of": of}
        if relation == "spouse":
            out["type"] = str(link.get("type") or "Married")
            if out["type"] not in FAMILY_TYPES:
                raise Refused("Husband or wife: married, not married, civil union or not known.")
        return out
    raise Refused("Child, parent, husband or wife, or brother or sister of someone.")


def check(spec, names=True):
    """The form, checked and written the usual way. The old one-link form (relation, of, family) still
    goes: it becomes one link."""
    if "links" not in spec and spec.get("relation") not in (None, "", "none"):
        spec = {**spec, "links": [{"relation": spec["relation"], "of": spec.get("of")}],
                "answers": {"0": spec["family"]} if spec.get("family") else {}}
    given = proper(letters_only(_clean(spec.get("given"), 80, "First name"), "First name"))
    surname = proper(letters_only(_clean(spec.get("surname"), 80, "Family name"), "Family name"))
    nickname = letters_only(_clean(spec.get("nickname"), 40, "Also called"), "Also called", digits=True)
    if not given and names:
        raise Refused("Give at least a first name.")
    sex = str(spec.get("sex") or "U")
    if sex not in GENDER:
        raise Refused("Woman, man or not known.")
    birth = _when(spec.get("birth"), "Born")
    alive = spec.get("alive", True) is not False
    death = None if alive else _when(spec.get("death"), "Died")
    if birth and death and (death["year"], death["month"], death["day"]) < (birth["year"], birth["month"], birth["day"]):
        raise Refused("Died: that is before they were born.")
    links = spec.get("links") or []
    if not isinstance(links, list) or len(links) > MOST_LINKS:
        raise Refused(f"At most {MOST_LINKS} relations at once.")
    links = [_link(link if isinstance(link, dict) else {}, i) for i, link in enumerate(links)]
    if any(link["relation"] == "parent" for link in links) and sex == "U":
        raise Refused("Say if they are a woman or a man: a parent goes in the mother's or the father's place.")
    answers = {str(k): str(v) for k, v in (spec.get("answers") or {}).items()} if isinstance(spec.get("answers"), dict) else {}
    return {"given": given, "surname": surname, "nickname": nickname, "sex": sex, "birth": birth,
            "birth_place": proper(_clean(spec.get("birth_place"), 120, "Born in")), "alive": alive, "death": death,
            "death_place": "" if alive else proper(_clean(spec.get("death_place"), 120, "Died in")),
            "occupation": _clean(spec.get("occupation"), 80, "Work"), "note": str(spec.get("note") or "").strip()[:2000],
            "links": links, "answers": answers}


def _who(tree, handles):
    names = [tree.people[h]["given"] or tree.name(tree.people[h]) for h in handles]
    return ", ".join(names[:-1]) + f" and {names[-1]}" if len(names) > 1 else (names[0] if names else "")


def _family_label(tree, family, me):
    """A family as a choice, from one person's side: with Sara, children Rami and Lina."""
    other = [h for h in (family["father"], family["mother"]) if h and h != me and h in tree.people]
    kids = [c for c in family["children"] if c in tree.people]
    label = f"with {tree.name(tree.people[other[0]])}" if other else "no other parent in the tree"
    if kids:
        label += f" · children {_who(tree, kids)}"
    return label


def _gap(tree, older, younger_year, words):
    """A warning when a parent would have been under 12 at the birth, or born after."""
    year = _year(older["birth"])
    if not (year and younger_year):
        return None
    if younger_year <= year:
        return f"{words} was born {younger_year}, not after {tree.name(older)} ({year}): check the years."
    if younger_year - year < 12:
        return f"{tree.name(older)} would have been {younger_year - year} at {words}'s birth: check the years."
    return None


def plan_link(tree, gramps_id, links, answers=None):
    """What linking someone already in the tree to others would do (the drawing's lines): plan() for them,
    their names and sex as the tree has them."""
    p = tree.get(gramps_id)
    if not p:
        raise Refused(f"{gramps_id} is not in the family tree (any more): reload the page.")
    return plan(tree, {"sex": p["sex"], "links": links, "answers": answers or {}}, existing=gramps_id)


def link(client, tree, gramps_id, links, answers=None):
    """Makes the relations plan_link says: new families in one change, families already there with If-Match."""
    planned = plan_link(tree, gramps_id, links, answers)
    if planned["question"]:
        raise Refused(planned["question"]["text"])
    handle = tree.get(gramps_id)["handle"]
    families = _new_families(planned["work"], handle)
    if families:
        client.call("POST", "/api/objects/", families)
    _join(client, planned["work"]["joins"], handle, "that relation was not made")
    return planned


def _family(tree, family_id):
    for handle, f in tree.families.items():
        if f["gramps_id"] == family_id or handle == family_id:
            return handle, f
    raise Refused(f"The family {family_id} is not in the tree (any more): reload the page.")


def plan_unlink(tree, gramps_id, family_id):
    """What taking someone out of one family (a line of the drawing) would do, in plain words."""
    p = tree.get(gramps_id)
    if not p:
        raise Refused(f"{gramps_id} is not in the family tree (any more): reload the page.")
    handle, f = _family(tree, family_id)
    who = tree.name(p)
    others = [h for h in (f["father"], f["mother"]) if h and h != p["handle"] and h in tree.people]
    names = " and ".join(tree.name(tree.people[h]) for h in others)
    if p["handle"] in f["children"]:
        word = "daughter" if p["sex"] == "F" else "son" if p["sex"] == "M" else "child"
        step = f"{who} is no longer the {word} of {names or 'that family'} ({f['gramps_id']})."
        left = len(others) + len(f["children"]) - 1
    elif p["handle"] in (f["father"], f["mother"]):
        kids = [tree.name(tree.people[c]) for c in f["children"] if c in tree.people]
        role = ("wife" if p["sex"] == "F" else "husband") if names else "parent"
        step = (f"{who} is no longer the {role} of {names}" if names else f"{who} is taken out of the family") + \
            (f", nor the {'mother' if p['sex'] == 'F' else 'father'} of {', '.join(kids)}" if kids else "") + f" ({f['gramps_id']})."
        left = len(others) + len(f["children"])
    else:
        raise Refused(f"{who} is not in the family {f['gramps_id']} (any more): reload the page.")
    steps = [step]
    if left < 2:
        steps.append(f"The family {f['gramps_id']} then links no one: it is removed.")
    return {"steps": steps, "warnings": [], "question": None, "work": {"handle": handle, "person": p["handle"], "drop": left < 2}}


def unlink(client, tree, gramps_id, family_id):
    """Takes the person out of the family as plan_unlink says, with If-Match (read again once if it changed);
    a family left linking no one is deleted. Gramps takes the family off the person's own lists itself."""
    planned = plan_unlink(tree, gramps_id, family_id)
    work = planned["work"]
    for attempt in (1, 2):
        family, etag = client.call("GET", f"/api/families/{work['handle']}", etag=True)
        family["child_ref_list"] = [c for c in family.get("child_ref_list", []) if c["ref"] != work["person"]]
        for slot in ("father_handle", "mother_handle"):
            if family.get(slot) == work["person"]:
                family[slot] = None
        try:
            client.call("PUT", f"/api/families/{work['handle']}", family, if_match=etag)
            break
        except Changed:
            if attempt == 2:
                raise Refused("That family is being changed in Gramps right now: nothing was changed, try again.")
    if work["drop"]:
        client.call("DELETE", f"/api/families/{work['handle']}")
    return planned


def _line(tree, handle, up):
    """Everyone above (parents, theirs…) or below (children, theirs…) someone."""
    seen, todo = set(), [handle]
    while todo:
        p = tree.people.get(todo.pop())
        if not p:
            continue
        for h in (tree.parents(p) if up else tree.children(p)):
            if h not in seen:
                seen.add(h)
                todo.append(h)
    return seen


def _no_loop(tree, mine, links, new):
    """A relation that can't be: the child of one's own brother or sister, or of one's grandchild; the parent
    of one's own brother or sister, or of one's grandfather. Refused, as the tree could no longer be drawn."""
    def ids(link):
        return link["of"] if isinstance(link["of"], list) else [link["of"]]
    parents = [tree.get(g) for link in links if link["relation"] == "child" for g in ids(link)]
    children = [tree.get(g) for link in links if link["relation"] == "parent" for g in ids(link)]
    parents, children = [p for p in parents if p], [c for c in children if c]
    if mine:
        below, sibs = _line(tree, mine["handle"], False), set(tree.siblings(mine))
        above = _line(tree, mine["handle"], True)
        for p in parents:
            if p["handle"] in sibs or p["handle"] in below:
                what = "brother or sister" if p["handle"] in sibs else "child or grandchild"
                raise Refused(f"{tree.name(p)} is {new}'s {what}: they can't also be their parent. If the old relation "
                              "is the wrong one, take it away first (Family page, Edit, then click its line).")
        for c in children:
            if c["handle"] in sibs or c["handle"] in above:
                what = "brother or sister" if c["handle"] in sibs else "parent or grandparent"
                raise Refused(f"{tree.name(c)} is {new}'s {what}: they can't also be their child. If the old relation "
                              "is the wrong one, take it away first (Family page, Edit, then click its line).")
    for p in parents:
        for c in children:
            if c["handle"] == p["handle"] or c["handle"] in _line(tree, p["handle"], True) or c["handle"] in tree.siblings(p):
                raise Refused(f"{tree.name(c)} would be {new}'s child and also their parent, grandparent, brother or sister "
                              f"through {tree.name(p)}: check the relations.")


RELATION_WORDS = {"child": ("son", "daughter", "child"), "parent": ("father", "mother", "parent"),
                  "spouse": ("husband", "wife", "husband or wife"), "sibling": ("brother", "sister", "brother or sister")}


def name_by_relation(tree, spec):
    """The name of someone whose name isn't known, from their first relation, as the tree's others are written:
    Karim's wife (name not known), Ahmed and Fatima's son (name not known). Renamed when the name is known."""
    link = spec["links"][0]
    names = []
    for gid in link["of"] if isinstance(link["of"], list) else [link["of"]]:
        p = tree.get(gid)
        if not p:
            raise Refused(f"{gid} is not in the family tree (any more): reload the page.")
        given = (p["given"] or tree.name(p)).replace("*", "").strip()
        if given.lower().endswith(NOT_KNOWN):
            given = given[:-len(NOT_KNOWN)].strip()
        names.append(given or p["gramps_id"])
    word = RELATION_WORDS[link["relation"]][{"M": 0, "F": 1}.get(spec["sex"], 2)]
    return f"{' and '.join(names)}'s {word} {NOT_KNOWN}"


def plan(tree, spec, existing=None):
    """What adding the person would do: {steps (plain words), warnings, question (a choice to make first, or
    None: its link is question["link"]), work (what add() sends)}. Nothing is sent from here. existing: the Gramps
    id of someone already in the tree, to add relations to them (edit) rather than add a new person."""
    mine = tree.get(existing) if existing else None
    spec = check(spec, names=False)
    if not mine and not spec["given"]:
        if not spec["links"]:
            raise Refused("Give a first name, or how they are related to someone: without a name they are called by it "
                          f"(Karim's wife {NOT_KNOWN}), to be renamed when it is known.")
        spec["given"] = name_by_relation(tree, spec)
    new = display(spec["given"], spec["surname"]) if spec["given"] else tree.name(mine) if mine else ""
    if existing and not mine:
        raise Refused(f"{existing} is not in the family tree (any more): reload the page.")
    sex_word = {"M": "a man", "F": "a woman"}.get(spec["sex"], "man or woman not known")
    facts = [sex_word]
    if spec["birth"]:
        facts.append(f"born {say_date(spec['birth'])}" + (f" in {spec['birth_place']}" if spec["birth_place"] else ""))
    elif spec["birth_place"]:
        facts.append(f"born in {spec['birth_place']}")
    if not spec["alive"]:
        facts.append("died" + (f" {say_date(spec['death'])}" if spec["death"] else "")
                     + (f" in {spec['death_place']}" if spec["death_place"] else ""))
    if spec["nickname"]:
        facts.append(f"also called {spec['nickname']}")
    if spec["occupation"]:
        facts.append(spec["occupation"])
    steps = [] if mine else [f"New person {new}: {', '.join(facts)}."]
    warnings = []
    born = spec["birth"]["year"] if spec["birth"] else (_year(mine["birth"]) if mine else None)
    namesakes = [] if mine else [p for p in tree.people.values() if tree.name(p).lower() == new.lower()]
    for p in namesakes:
        warnings.append(f"{tree.name(p)} is in the tree already ({tree.hint(p) or p['gramps_id']}). If it is them, "
                        "use “Already in the tree” instead of adding them twice.")
    work = {"spec": spec, "new_families": [], "joins": []}
    word = {"M": ("son", "father", "husband", "brother"), "F": ("daughter", "mother", "wife", "sister")}.get(
        spec["sex"], ("child", "parent", "spouse", "brother or sister"))
    # Where the new person ends up: (family handle or ("new", n)), as "child" or "parent"; partners met.
    member, partners = set(), set()
    if mine:  # what they are already: said once, not made twice
        member.update((f, "child") for f in mine["parent_families"])
        member.update((f, "parent") for f in mine["families"])
        partners.update(tree.spouses(mine))
        if any(existing in (link["of"] if isinstance(link["of"], list) else [link["of"]]) for link in spec["links"]):
            raise Refused(f"{new} can't be related to themselves: pick someone else.")
    elif not spec["links"]:
        steps.append("Not linked to anyone yet: add the relation here again, or in the family tree.")
    _no_loop(tree, mine, spec["links"], new)

    def person(gid):
        p = tree.get(gid)
        if not p:
            raise Refused(f"{gid} is not in the family tree (any more): reload the page.")
        return p

    def choose(link, families, question, extra=None, me=None):
        options = [{"value": f, "label": _family_label(tree, tree.families[f], me)} for f in families]
        if extra:
            options.append(extra)
        answer = spec["answers"].get(str(link["i"]))
        if answer in [o["value"] for o in options]:
            return answer, None
        if len(options) == 1:
            return options[0]["value"], None
        return None, {"text": question, "options": options, "link": link["i"]}

    def new_family(shape, kind="Birth", ftype=None):
        work["new_families"].append({**shape, "kind": kind, "type": ftype})
        return ("new", len(work["new_families"]) - 1)

    def join(family, as_, slot=None, kind="Birth"):
        work["joins"].append({"family": family, "as": as_, "slot": slot, "kind": kind})
        member.add((family, as_))
        f = tree.families[family]
        partners.update(h for h in (f["father"], f["mother"]) if h and as_ == "parent")

    order = {"child": 0, "parent": 1, "spouse": 2, "sibling": 3}
    for link in sorted(spec["links"], key=lambda x: (order[x["relation"]], x["i"])):
        kind_word = {"Adopted": "adopted ", "Stepchild": "step", "Foster": "foster "}.get(link.get("kind"), "")
        if link["relation"] == "child":
            ps = [person(g) for g in link["of"]]
            for p in ps:
                warnings.append(_gap(tree, p, born, new))
            if len(ps) == 2:
                a, b = ps
                both = [f for f in a["families"] if f in tree.families
                        and {tree.families[f]["father"], tree.families[f]["mother"]} == {a["handle"], b["handle"]}]
                if both and (both[0], "child") in member:
                    steps.append(f"{new} is already the {word[0]} of {tree.name(a)} and {tree.name(b)}.")
                    continue
                if both:
                    family = tree.families[both[0]]
                    join(both[0], "child", kind=link["kind"])
                    steps.append(f"{new} is the {kind_word}{word[0]} of {tree.name(a)} and {tree.name(b)}, in their "
                                 f"family {family['gramps_id']}.")
                    if family["children"]:
                        steps.append(f"So {new} is also the {word[3]} of {_who(tree, family['children'])}.")
                    continue
                father, mother = (b, a) if a["sex"] == "F" or b["sex"] == "M" else (a, b)
                new_family({"father": father["handle"], "mother": mother["handle"], "children": ["NEW"]}, link["kind"])
                steps.append(f"{tree.name(father)} and {tree.name(mother)} have no family together in the tree yet: "
                             f"a new one is made, with {new} as their {kind_word}{word[0]}.")
                continue
            of, me = ps[0], ps[0]["handle"]
            mine = [f for f in of["families"] if f in tree.families]
            alone = [f for f in mine if not (tree.families[f]["father"] and tree.families[f]["mother"])]
            extra = None if alone else {"value": "new", "label": "the other parent isn't in the tree"}
            picked, question = choose(link, mine, f"Who is the other parent of {new}?", extra, me) if mine else ("new", None)
            if question:
                return {"steps": steps, "warnings": [w for w in warnings if w], "question": question, "work": work}
            if picked == "new":
                slot = "mother" if of["sex"] == "F" else "father"
                new_family({slot: me, "children": ["NEW"]}, link["kind"])
                steps.append(f"{new} is the {kind_word}{word[0]} of {tree.name(of)}. A new family is made for them, "
                             "the other parent not known.")
            elif (picked, "child") in member:
                steps.append(f"{new} is already the {word[0]} of {tree.name(of)}.")
            else:
                family = tree.families[picked]
                join(picked, "child", kind=link["kind"])
                steps.append(f"{new} is the {kind_word}{word[0]} of "
                             f"{_who(tree, [h for h in (family['father'], family['mother']) if h])}, in their family "
                             f"{family['gramps_id']}.")
                if family["children"]:
                    steps.append(f"So {new} is also the {word[3]} of {_who(tree, family['children'])}.")
        elif link["relation"] == "parent":
            of = person(link["of"])
            year = _year(of["birth"])
            if year and born:
                if year <= born:
                    warnings.append(f"{tree.name(of)} was born {year}, not after {new} ({born}): check the years.")
                elif year - born < 12:
                    warnings.append(f"{new} would have been {year - born} at {tree.name(of)}'s birth: check the years.")
            slot = "father" if spec["sex"] == "M" else "mother"
            theirs = [f for f in of["parent_families"] if f in tree.families]
            picked, question = choose(link, theirs, f"Which parents' family of {tree.name(of)}?") if theirs else ("new", None)
            if question:
                return {"steps": steps, "warnings": [w for w in warnings if w], "question": question, "work": work}
            if picked == "new":
                new_family({slot: "NEW", "children": [of["handle"]]})
                steps.append(f"{new} is the {word[1]} of {tree.name(of)}. A new family is made for them.")
            elif (picked, "parent") in member:
                steps.append(f"{new} is {'already ' if mine and not work['joins'] else ''}the {word[1]} of "
                             f"{tree.name(of)}{'' if mine else ' too, in the same family'}.")
            else:
                family = tree.families[picked]
                if family[slot]:
                    there = tree.people[family[slot]]
                    raise Taken(f"{tree.name(of)} already has a {slot} in the tree: {tree.name(there)}"
                                f"{' (' + tree.hint(there) + ')' if tree.hint(there) else ''}.",
                                {"gramps_id": there["gramps_id"], "name": tree.name(there), "hint": tree.hint(there),
                                 "slot": slot, "of": of["gramps_id"], "of_name": tree.name(of)})
                join(picked, "parent", slot)
                other = "mother" if slot == "father" else "father"
                steps.append(f"{new} becomes the {slot} in family {family['gramps_id']}"
                             + (f", with {tree.name(tree.people[family[other]])}." if family[other] else "."))
                if len(family["children"]) > 1:
                    steps.append(f"So {new} is the {slot} of all its children: {_who(tree, family['children'])}.")
        elif link["relation"] == "spouse":
            of, me = person(link["of"]), person(link["of"])["handle"]
            if me in partners:
                steps.append(f"{new} is already the {word[2]} of {tree.name(of)}"
                             + (", through the family above." if not mine or me not in tree.spouses(mine) else "."))
                continue
            single = [f for f in of["families"] if f in tree.families
                      and not (tree.families[f]["father"] and tree.families[f]["mother"])]
            options = [f for f in single if tree.families[f]["children"]]
            extra = {"value": "new", "label": "a new couple: no children in the tree yet"}
            picked, question = choose(link, options, f"Is {new} also the other parent of {tree.name(of)}'s children?",
                                      extra, me) if options else ("new", None)
            if question:
                for option in question["options"]:
                    if option["value"] != "new":
                        option["label"] = f"yes, of {_who(tree, tree.families[option['value']]['children'])}"
                return {"steps": steps, "warnings": [w for w in warnings if w], "question": question, "work": work}
            type_word = {"Married": "married", "Unmarried": "not married", "Civil Union": "a civil union",
                         "Unknown": "married or not, not known"}[link["type"]]
            if picked == "new":
                mine = "mother" if of["sex"] == "F" or (of["sex"] == "U" and spec["sex"] == "M") else "father"
                new_family({mine: me, ("father" if mine == "mother" else "mother"): "NEW", "children": []}, ftype=link["type"])
                partners.add(me)
                steps.append(f"{new} is the {word[2]} of {tree.name(of)} ({type_word}): a new family for the two of them.")
            else:
                family = tree.families[picked]
                join(picked, "parent", "mother" if family["father"] else "father")
                steps.append(f"{new} is the {word[2]} of {tree.name(of)}, and the {word[1]} of "
                             f"{_who(tree, family['children'])}.")
        else:  # sibling
            of = person(link["of"])
            theirs = [f for f in of["parent_families"] if f in tree.families]
            picked, question = choose(link, theirs, f"Which parents' family of {tree.name(of)}?") if theirs else ("new", None)
            if question:
                return {"steps": steps, "warnings": [w for w in warnings if w], "question": question, "work": work}
            if picked != "new" and (picked, "child") in member:
                steps.append(f"So {new} is the {word[3]} of {tree.name(of)} already.")
                continue
            if picked == "new":
                new_family({"children": [of["handle"], "NEW"]})
                steps.append(f"{new} is the {word[3]} of {tree.name(of)}. Their parents aren't in the tree: a family "
                             "without parents holds the two of them, to fill in later.")
            else:
                family = tree.families[picked]
                parents = [h for h in (family["father"], family["mother"]) if h]
                join(picked, "child")
                steps.append(f"{new} is the {word[3]} of {_who(tree, family['children'])}"
                             + (f", child of {_who(tree, parents)}." if parents else "."))
    # A husband or wife who, by the other links, is also their parent, child, or brother or sister.
    kin = {}
    for j in work["joins"]:
        f = tree.families[j["family"]]
        if j["as"] == "child":
            kin.update({h: word[0] for h in (f["father"], f["mother"]) if h})
            kin.update({h: word[3] for h in f["children"]})
        else:
            kin.update({h: word[1] for h in f["children"]})
    for shape in work["new_families"]:
        if "NEW" in shape["children"]:
            kin.update({shape[k]: word[0] for k in ("father", "mother") if shape.get(k) and shape[k] != "NEW"})
            kin.update({h: word[3] for h in shape["children"] if h != "NEW"})
    for link in spec["links"]:
        p = tree.get(link["of"]) if link["relation"] == "spouse" else None
        if p and p["handle"] in kin:
            warnings.append(f"{new} would be the {word[2]} of {tree.name(p)} and also their {kin[p['handle']]}: "
                            "check the relations.")
    joined = [j["family"] for j in work["joins"]]
    if len(joined) != len(set(joined)):
        raise Refused("Two of these relations put them in the same family twice: leave one out.")
    # A child of new parents who already has some: in two families as a child (often a mistake, the old line
    # kept by accident). Said, so the old one can be taken away after.
    me = tree.get(existing) if existing else None
    if me:
        new_parents = {tree.get(x)["handle"] for link in spec["links"] if link["relation"] == "child"
                       for x in (link["of"] if isinstance(link["of"], list) else [link["of"]]) if tree.get(x)}
        before = [h for h in tree.parents(me) if h not in new_parents]
        if new_parents and before:
            word = "daughter" if me["sex"] == "F" else "son" if me["sex"] == "M" else "child"
            warnings.append(f"{new} is already the {word} of {' and '.join(tree.name(tree.people[h]) for h in before)}: "
                            "they will then be the child of both. If that one is wrong, take that line away after "
                            "(Edit, then click the line).")
    return {"steps": steps, "warnings": list(dict.fromkeys(w for w in warnings if w)), "question": None, "work": work}


def _handle():
    return f"{int(time.time() * 1e6):x}{secrets.token_hex(6)}"


def _date(when):
    return {"_class": "Date", "dateval": [when["day"], when["month"], when["year"], False],
            "modifier": MODIFIERS[when["mod"]], "quality": 0, "calendar": 0, "newyear": 0, "text": "", "sortval": 0}


def _child_ref(handle, kind="Birth"):
    return {"_class": "ChildRef", "ref": handle, "frel": kind, "mrel": kind}


def add(client, tree, spec, known_places=None):
    """Adds the person as plan() says, and returns their new Gramps id. The person, their events, place,
    note and new families go in one change; joining a family already there changes that family, with
    If-Match: changed meanwhile in Gramps, it is read again and checked again (once)."""
    planned = plan(tree, spec)
    if planned["question"]:
        raise Refused(planned["question"]["text"])
    work, spec = planned["work"], planned["work"]["spec"]
    known_places = known_places or {}
    objects, events = [], []

    def place(name):
        if not name:
            return None
        if name.lower() in known_places:
            return known_places[name.lower()][0]
        handle = _handle()
        objects.append({"_class": "Place", "handle": handle, "name": {"_class": "PlaceName", "value": name},
                        "place_type": "Unknown"})
        known_places[name.lower()] = (handle, name)
        return handle

    def event(kind, when=None, where="", description=""):
        e = {"_class": "Event", "handle": _handle(), "type": kind,
             "description": description}
        if when:
            e["date"] = _date(when)
        if where:
            e["place"] = place(where)
        objects.append(e)
        events.append(e["handle"])
        return len(events) - 1

    person = {"_class": "Person", "handle": _handle(), "gender": GENDER[spec["sex"]],
              "primary_name": {"_class": "Name", "first_name": spec["given"], "nick": spec["nickname"],
                               "surname_list": [{"_class": "Surname", "surname": spec["surname"], "primary": True}]}}
    if spec["birth"] or spec["birth_place"]:
        person["birth_ref_index"] = event("Birth", spec["birth"], spec["birth_place"])
    if not spec["alive"]:
        person["death_ref_index"] = event("Death", spec["death"], spec["death_place"])
    if spec["occupation"]:
        event("Occupation", description=spec["occupation"])
    if events:
        person["event_ref_list"] = [{"_class": "EventRef", "ref": h, "role": "Primary"}
                                    for h in events]
    if spec["note"]:
        note = {"_class": "Note", "handle": _handle(), "text": {"_class": "StyledText", "string": spec["note"]},
                "type": "Person Note"}
        objects.append(note)
        person["note_list"] = [note["handle"]]
    objects.append(person)

    objects += _new_families(work, person["handle"])
    answer = client.call("POST", "/api/objects/", objects)
    made = next((o["new"] for o in answer or [] if o.get("_class") == "Person"), None)
    gramps_id = (made or client.call("GET", f"/api/people/{person['handle']}"))["gramps_id"]
    _join(client, work["joins"], person["handle"], f"{gramps_id} was added but not linked there")
    return gramps_id


def _new_families(work, handle):
    out = []
    for shape in work["new_families"]:
        def who(h):
            return handle if h == "NEW" else h
        family = {"_class": "Family", "handle": _handle(), "father_handle": who(shape.get("father", "")),
                  "mother_handle": who(shape.get("mother", "")),
                  "child_ref_list": [_child_ref(who(h), shape["kind"] if h == "NEW" else "Birth") for h in shape["children"]]}
        if shape.get("type"):
            family["type"] = shape["type"]
        out.append(family)
    return out


def _join(client, joins, handle, what):
    """Puts the person in families already in Gramps, each changed with If-Match (read again once if changed)."""
    for j in joins:
        for attempt in (1, 2):
            family, etag = client.call("GET", f"/api/families/{j['family']}", etag=True)
            if j["slot"]:
                if family.get(f"{j['slot']}_handle") not in (None, "", handle):
                    raise Refused(f"Someone was put in that family meanwhile: {what}. Link them in the family tree.")
                family[f"{j['slot']}_handle"] = handle
            elif not any(c.get("ref") == handle for c in family.get("child_ref_list", [])):
                family.setdefault("child_ref_list", []).append(_child_ref(handle, j["kind"]))
            try:
                client.call("PUT", f"/api/families/{j['family']}", family, if_match=etag)
                break
            except Changed:
                if attempt == 2:
                    raise Refused(f"That family keeps changing in Gramps right now: {what}. Try again in a minute, "
                                  "or do it in the family tree.") from None


# ---- changing someone already in the tree ------------------------------------------------------------------
#
# The same form, filled from Gramps as it is now (read_person). Saving changes the facts the form has and
# adds the relations given; what the form doesn't hold (other events, other names, sources) is kept as it is.
# Removing a relation, or a death, is left to Gramps: those are not undone from here.

LOCKED_DATE = "a date this form can't show (between, from–to…): change it in Gramps"


def _read_date(date):
    if not date or not (date.get("dateval") or [0, 0, 0])[2]:
        return None
    mods = {v: k for k, v in MODIFIERS.items()}
    if date.get("modifier", 0) not in mods or date.get("quality", 0):
        return {"locked": True, "text": date.get("text") or LOCKED_DATE}
    day, month, year = date["dateval"][:3]
    return {"year": str(year), "month": str(month or ""), "day": str(day or ""), "mod": mods[date.get("modifier", 0)]}


def _surname(person):
    names = (person.get("primary_name") or {}).get("surname_list") or []
    primary = next((n for n in names if n.get("primary")), names[0] if names else None)
    return primary


def rename(client, tree, rows):
    """rows: [(gramps_id, first name, family name)]: each person's name in Gramps, with If-Match (read again
    once if changed meanwhile). Returns how many were changed."""
    changed = 0
    for gramps_id, given, surname in rows:
        p = tree.get(gramps_id)
        if not p:
            raise Refused(f"{gramps_id} is not in the family tree (any more): reload the page.")
        for attempt in (1, 2):
            person, etag = client.call("GET", f"/api/people/{p['handle']}", etag=True)
            name = person.setdefault("primary_name", {"_class": "Name"})
            name["first_name"] = given
            primary = _surname(person)
            if primary is None:
                name["surname_list"] = [{"_class": "Surname", "surname": surname, "primary": True}]
            else:
                primary["surname"] = surname
            try:
                client.call("PUT", f"/api/people/{p['handle']}", person, if_match=etag)
                changed += 1
                break
            except Changed:
                if attempt == 2:
                    raise Refused(f"{gramps_id} is being changed in Gramps right now: {changed} done, try again.")
    return changed


def read_person(client, gramps_id):
    """Someone as Gramps has them now, as the form takes it, with what saving needs (handles, ETags)."""
    found = client.call("GET", f"/api/people/?gramps_id={gramps_id}&keys=handle")
    if not found:
        raise Refused(f"{gramps_id} is not in the family tree (any more): reload the page.")
    person, etag = client.call("GET", f"/api/people/{found[0]['handle']}", etag=True)
    events = {}
    for kind, index in (("birth", person.get("birth_ref_index", -1)), ("death", person.get("death_ref_index", -1))):
        refs = person.get("event_ref_list") or []
        if 0 <= index < len(refs):
            event, tag = client.call("GET", f"/api/events/{refs[index]['ref']}", etag=True)
            place = ""
            if event.get("place"):
                place = " ".join(str((client.call("GET", f"/api/places/{event['place']}").get("name") or {})
                                     .get("value", "")).split())
            events[kind] = {"event": event, "etag": tag, "place": place}
    name = person.get("primary_name") or {}
    surname = _surname(person)
    form = {"given": name.get("first_name", ""), "surname": (surname or {}).get("surname", ""),
            "nickname": name.get("nick", ""), "sex": SEX.get(person.get("gender"), "U"),
            "birth": _read_date(events.get("birth", {}).get("event", {}).get("date")),
            "birth_place": events.get("birth", {}).get("place", ""),
            "alive": "death" not in events,
            "death": _read_date(events.get("death", {}).get("event", {}).get("date")),
            "death_place": events.get("death", {}).get("place", "")}
    return {"form": form, "person": person, "etag": etag, "events": events}


def _changes(old, spec):
    """What saving changes, in plain words: [(what, before, after)]."""
    def date(w):
        return "" if not w else (w.get("text") if w.get("locked") else say_date(_when(w, "date")))
    out = []
    for key, label in (("given", "First name"), ("surname", "Family name"), ("nickname", "Also called"),
                       ("birth_place", "Born in"), ("death_place", "Died in")):
        if (old[key] or "") != (spec[key] or "") and not (key == "death_place" and spec["alive"]):
            out.append((label, old[key] or "—", spec[key] or "—"))
    if old["sex"] != spec["sex"]:
        words = {"F": "woman", "M": "man", "U": "not known"}
        out.append(("Woman or man", words[old["sex"]], words[spec["sex"]]))
    if not (old["birth"] or {}).get("locked") and date(old["birth"]) != (say_date(spec["birth"]) if spec["birth"] else ""):
        out.append(("Born", date(old["birth"]) or "not known", say_date(spec["birth"]) if spec["birth"] else "not known"))
    if not spec["alive"] and not (old["death"] or {}).get("locked") and (
            old["alive"] or date(old["death"]) != (say_date(spec["death"]) if spec["death"] else "")):
        out.append(("Died", "living" if old["alive"] else (date(old["death"]) or "date not known"),
                    say_date(spec["death"]) if spec["death"] else "date not known"))
    if spec["note"]:
        out.append(("New note", "", spec["note"][:80] + ("…" if len(spec["note"]) > 80 else "")))
    return out


def plan_edit(client, tree, gramps_id, spec):
    """What saving would change: the facts (from Gramps as it is now) and the relations (plan)."""
    live = read_person(client, gramps_id)
    spec = {**spec, "alive": False if not live["form"]["alive"] else spec.get("alive", True),
            "birth": live["form"]["birth"] if (live["form"]["birth"] or {}).get("locked") else spec.get("birth"),
            "death": live["form"]["death"] if (live["form"]["death"] or {}).get("locked") else spec.get("death")}
    locked = {k: spec[k] for k in ("birth", "death") if (spec.get(k) or {}).get("locked")}
    planned = plan(tree, {**spec, **{k: None for k in locked}}, existing=gramps_id)
    planned["work"]["spec"].update(locked)
    changes = _changes(live["form"], planned["work"]["spec"])
    steps = [f"{label}: {before} → {after}" if before else f"{label}: {after}" for label, before, after in changes]
    if not steps and not planned["steps"] and not planned["question"]:
        steps = ["Nothing to change."]
    planned["steps"] = steps + planned["steps"]
    planned["live"] = live
    return planned


def edit(client, tree, gramps_id, spec, known_places=None):
    """Saves the changes plan_edit says. The person is changed with If-Match: changed in Gramps meanwhile,
    nothing is saved and the page is told to check again."""
    planned = plan_edit(client, tree, gramps_id, spec)
    if planned["question"]:
        raise Refused(planned["question"]["text"])
    live, spec, work = planned["live"], planned["work"]["spec"], planned["work"]
    person, objects = live["person"], []
    known_places = known_places or {}

    def place(name):
        if not name:
            return None
        if name.lower() in known_places:
            return known_places[name.lower()][0]
        handle = _handle()
        objects.append({"_class": "Place", "handle": handle, "name": {"_class": "PlaceName", "value": name},
                        "place_type": "Unknown"})
        known_places[name.lower()] = (handle, name)
        return handle

    changed_events = []
    for kind, label in (("birth", "Birth"), ("death", "Death")):
        when, where = spec[kind], spec[f"{kind}_place"]
        if kind == "death" and spec["alive"]:
            continue
        old = live["events"].get(kind)
        if old:
            event = old["event"]
            before = (json.dumps(event.get("date"), sort_keys=True), event.get("place") or "")
            if not (when or {}).get("locked"):
                event["date"] = _date(when) if when else {"_class": "Date", "dateval": [0, 0, 0, False], "modifier": 0,
                                                          "quality": 0, "calendar": 0, "newyear": 0, "text": "",
                                                          "sortval": 0}
            event["place"] = place(where) or ""
            if (json.dumps(event.get("date"), sort_keys=True), event.get("place") or "") != before:
                changed_events.append((event, old["etag"]))
        elif when or where:
            event = {"_class": "Event", "handle": _handle(), "type": label}
            if when:
                event["date"] = _date(when)
            if where:
                event["place"] = place(where)
            objects.append(event)
            person.setdefault("event_ref_list", []).append(
                {"_class": "EventRef", "ref": event["handle"], "role": "Primary"})
            person[f"{kind}_ref_index"] = len(person["event_ref_list"]) - 1
    if spec["note"]:
        note = {"_class": "Note", "handle": _handle(), "text": {"_class": "StyledText", "string": spec["note"]},
                "type": "Person Note"}
        objects.append(note)
        person.setdefault("note_list", []).append(note["handle"])
    name = person.setdefault("primary_name", {"_class": "Name"})
    name["first_name"], name["nick"] = spec["given"], spec["nickname"]
    surname = _surname(person)
    if surname is None:
        name["surname_list"] = [{"_class": "Surname", "surname": spec["surname"], "primary": True}]
    else:
        surname["surname"] = spec["surname"]
    person["gender"] = GENDER[spec["sex"]]
    # First what the person will point to (places, events, a note); then the person, with If-Match; then the
    # families, which Gramps updates the person for itself. Refused meanwhile: what was made is taken back.
    if objects:
        client.call("POST", "/api/objects/", objects)
    try:
        client.call("PUT", f"/api/people/{person['handle']}", person, if_match=live["etag"])
    except Changed:
        for o in reversed(objects):
            try:
                client.call("DELETE", f"/api/{o['_class'].lower()}s/{o['handle']}")
            except Unreachable:  # noqa: PERF203 - left over in Gramps, unused: harmless
                pass
        raise Refused(f"{gramps_id} was changed in Gramps meanwhile: nothing was saved. Check again.") from None
    for event, etag in changed_events:
        try:
            client.call("PUT", f"/api/events/{event['handle']}", event, if_match=etag)
        except Changed:
            raise Refused(f"{gramps_id}'s birth or death was changed in Gramps meanwhile: the rest was saved, "
                          "not that. Check again.") from None
    families = _new_families(work, person["handle"])
    if families:
        client.call("POST", "/api/objects/", families)
    _join(client, work["joins"], person["handle"], f"{gramps_id}'s other changes were saved, not that relation")
    return planned
