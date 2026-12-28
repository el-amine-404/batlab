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

import json
import os
import re
import secrets
import threading
import time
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


class Unreachable(RuntimeError):
    pass


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)


# ---- names ------------------------------------------------------------------------------------------------


def _word(word):
    # "EL AMRANI" (as Gramps imports surnames) reads "El Amrani"; "McDonald" or "de" stay as written.
    return word[:1] + word[1:].lower() if len(word) > 1 and word.isupper() else word


def display(given, surname):
    return " ".join(x for x in (given.strip(), " ".join(_word(w) for w in surname.split())) if x)


def name_state(name):
    """'unsure' when the name has a * (spelling not sure), 'temporary' when it has a digit (3amti, l7ala9:
    a word for the relation, until the real name is known), else ''. Such names are shown with a mark and
    are not written into the photos."""
    if "*" in name:
        return "unsure"
    if any(ch.isdigit() for ch in name):
        return "temporary"
    return ""


# ---- Gramps Web ---------------------------------------------------------------------------------------------


class Client:
    """Gramps Web's API as one user: a token from /api/token/, asked again when it runs out."""

    def __init__(self, url, user, password, timeout=20):
        self.url, self.user, self.password, self.timeout = url.rstrip("/"), user, password, timeout
        self.token = None
        self.lock = threading.Lock()

    def _send(self, method, path, body=None, token=None):
        request = urllib.request.Request(self.url + path, method=method,
                                         data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "Accept": "application/json",
                                                  **({"Authorization": f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = response.read()
                return response.status, json.loads(data) if data else None
        except urllib.error.HTTPError as error:
            detail = error.read()[:400].decode("utf-8", "replace")
            try:
                detail = json.loads(detail).get("error", {}).get("message") or detail
            except (ValueError, AttributeError):
                pass
            return error.code, detail
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            raise Unreachable(f"The family tree doesn't answer ({error}).") from error

    def _sign_in(self):
        status, answer = self._send("POST", "/api/token/", {"username": self.user, "password": self.password})
        if status != 200 or not isinstance(answer, dict) or "access_token" not in answer:
            raise Unreachable(f"The family tree refused photoindex's sign-in ({status}).")
        self.token = answer["access_token"]

    def call(self, method, path, body=None):
        with self.lock:
            if not self.token:
                self._sign_in()
            token = self.token
        status, answer = self._send(method, path, body, token)
        if status == 401:
            with self.lock:
                self._sign_in()
                token = self.token
            status, answer = self._send(method, path, body, token)
        if status >= 300:
            raise Unreachable(f"The family tree answered {status}: {answer}")
        return answer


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
                                "parent_family_list,note_list,profile")
    families = client.call("GET", "/api/families/?keys=handle,gramps_id,father_handle,mother_handle,child_ref_list")
    notes = {n["handle"]: _note_text(n) for n in client.call("GET", "/api/notes/?keys=handle,text")}
    rows = []
    for p in people:
        profile = p.get("profile") or {}
        birth, death = profile.get("birth") or {}, profile.get("death") or {}
        rows.append((p["handle"], p["gramps_id"], profile.get("name_given", ""), profile.get("name_surname", ""),
                     SEX.get(p.get("gender"), "U"), birth.get("date", ""), birth.get("place_name") or birth.get("place", ""),
                     death.get("date", ""), death.get("place_name") or death.get("place", ""),
                     json.dumps([notes[h] for h in p.get("note_list", []) if notes.get(h)]),
                     json.dumps(p.get("parent_family_list", [])), json.dumps(p.get("family_list", []))))
    with db.transaction(connection):
        connection.execute("DELETE FROM tree_people")
        connection.execute("DELETE FROM tree_families")
        connection.executemany("INSERT OR REPLACE INTO tree_people VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        connection.executemany("INSERT OR REPLACE INTO tree_families VALUES (?,?,?,?,?)", [
            (f["handle"], f["gramps_id"], f.get("father_handle") or "", f.get("mother_handle") or "",
             json.dumps([c["ref"] for c in f.get("child_ref_list", [])])) for f in families])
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
    families = {r["handle"]: {**dict(r), "children": json.loads(r["children"])}
                for r in connection.execute("SELECT * FROM tree_families")}
    return people, families


def _year(date):
    found = re.search(r"\b(\d{4})\b", date or "")
    return int(found.group(1)) if found else None


class Tree:
    """The copy, with each person's relations worked out."""

    def __init__(self, connection):
        self.people, self.families = _load(connection)
        self.by_id = {p["gramps_id"]: p for p in self.people.values()}

    def get(self, gramps_id):
        return self.by_id.get(gramps_id)

    def name(self, p):
        return display(p["given"], p["surname"])

    def parents(self, p):
        out = []
        for f in p["parent_families"]:
            family = self.families.get(f)
            if family:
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

    def siblings(self, p):
        return list(dict.fromkeys(c for f in p["parent_families"] for c in self.families.get(f, {}).get("children", [])
                                  if c != p["handle"] and c in self.people))

    def hint(self, p):
        """What tells a person apart from another of the same name: born 1994 · son of Karim."""
        bits = []
        year = _year(p["birth"])
        if year:
            bits.append(f"born {year}")
        parents = [self.people[h]["given"] or self.name(self.people[h]) for h in self.parents(p)]
        if parents:
            word = {"M": "son", "F": "daughter"}.get(p["sex"], "child")
            bits.append(f"{word} of {' and '.join(parents)}")
        return " · ".join(bits)

    def card(self, p):
        """A person as the page lists them."""
        return {"id": p["gramps_id"], "name": self.name(p), "sex": p["sex"], "birth_year": _year(p["birth"]),
                "hint": self.hint(p), "state": name_state(self.name(p))}

    def detail(self, p):
        """Everything the tree says about one person."""
        def short(handles):
            return [self.card(self.people[h]) for h in handles]
        return {**self.card(p), "given": p["given"], "surname": p["surname"], "birth": p["birth"],
                "birth_place": p["birth_place"], "death": p["death"], "death_place": p["death_place"],
                "notes": p["notes"], "parents": short(self.parents(p)), "siblings": short(self.siblings(p)),
                "spouses": short(self.spouses(p)), "children": short(self.children(p))}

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


def _clean(text, most, what):
    text = " ".join(str(text or "").split())
    if len(text) > most:
        raise Refused(f"{what}: at most {most} characters.")
    return text


def check(spec):
    """The form, checked: {given, surname, sex, birth, relation, of, family}."""
    out = {"given": _clean(spec.get("given"), 80, "First name"), "surname": _clean(spec.get("surname"), 80, "Family name"),
           "sex": str(spec.get("sex") or "U"), "birth": str(spec.get("birth") or "").strip(),
           "relation": str(spec.get("relation") or "none"), "of": str(spec.get("of") or "").strip(),
           "family": str(spec.get("family") or "").strip()}
    if not out["given"]:
        raise Refused("Give at least a first name.")
    if out["sex"] not in GENDER:
        raise Refused("Man, woman or not known.")
    if out["relation"] not in RELATIONS:
        raise Refused("Child, parent, spouse or brother or sister of someone, or not linked yet.")
    if out["birth"]:
        found = DATE.match(out["birth"])
        if not found:
            raise Refused("Born: a year (1994), or a full date (1994-06-21).")
        year, month, day = int(found.group(1)), int(found.group(2) or 0), int(found.group(3) or 0)
        if not 1000 <= year <= time.localtime().tm_year or month > 12 or day > 31 or (day and not month):
            raise Refused("Born: that date doesn't exist.")
    if out["relation"] != "none" and not out["of"]:
        raise Refused("Pick the person they are related to.")
    return out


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


def plan(tree, spec):
    """What adding the person would do: {steps (plain words), question (a choice to make first, or None),
    work (what add() sends)}. Nothing is sent from here."""
    spec = check(spec)
    new = display(spec["given"], spec["surname"])
    born = f", born {spec['birth']}" if spec["birth"] else ""
    steps = [f"New person {new}{born}, {({'M': 'a man', 'F': 'a woman'}).get(spec['sex'], 'man or woman not known')}."]
    work = {"spec": spec, "family": None, "slot": None, "new_family": None}
    if spec["relation"] == "none":
        steps.append("Not linked to anyone yet: add the relation in the family tree later, or here again.")
        return {"steps": steps, "question": None, "work": work}
    of = tree.get(spec["of"])
    if not of:
        raise Refused("That person is not in the family tree (any more): reload the page.")
    x, me = tree.name(of), of["handle"]
    word = {"M": ("son", "father", "husband", "brother"), "F": ("daughter", "mother", "wife", "sister")}.get(
        spec["sex"], ("child", "parent", "spouse", "brother or sister"))

    def choose(families, question, extra=None):
        """The family the page picked, or the one there is, or a question."""
        options = [{"value": f, "label": _family_label(tree, tree.families[f], me)} for f in families]
        if extra:
            options.append(extra)
        values = [o["value"] for o in options]
        if spec["family"] in values:
            return spec["family"], None
        if len(options) == 1:
            return options[0]["value"], None
        return None, {"text": question, "options": options}

    if spec["relation"] == "child":
        mine = [f for f in of["families"] if f in tree.families]
        alone = [f for f in mine if not (tree.families[f]["father"] and tree.families[f]["mother"])]
        extra = None if alone else {"value": "new", "label": "the other parent isn't in the tree"}
        picked, question = choose(mine, f"Who is the other parent of {new}?", extra) if mine else ("new", None)
        if question:
            return {"steps": steps, "question": question, "work": work}
        if picked == "new":
            slot = "mother" if of["sex"] == "F" else "father"
            work["new_family"] = {slot: me, "children": ["NEW"]}
            steps.append(f"{new} is the {word[0]} of {x}. A new family is made for them, the other parent not known.")
        else:
            family = tree.families[picked]
            parents = [h for h in (family["father"], family["mother"]) if h]
            work["family"] = picked
            steps.append(f"{new} is the {word[0]} of {_who(tree, parents)}, in their family {family['gramps_id']}.")
            if family["children"]:
                steps.append(f"So {new} is also the {word[3]} of {_who(tree, family['children'])}.")
    elif spec["relation"] == "parent":
        if spec["sex"] == "U":
            raise Refused("Say if they are a man or a woman: a parent goes in the father's or the mother's place.")
        slot = "father" if spec["sex"] == "M" else "mother"
        theirs = [f for f in of["parent_families"] if f in tree.families]
        picked, question = choose(theirs, f"Which parents' family of {x}?") if theirs else ("new", None)
        if question:
            return {"steps": steps, "question": question, "work": work}
        if picked == "new":
            work["new_family"] = {slot: "NEW", "children": [me]}
            steps.append(f"{new} is the {word[1]} of {x}. A new family is made for them.")
        else:
            family = tree.families[picked]
            if family[slot]:
                raise Refused(f"{x} already has a {slot} in the tree: {tree.name(tree.people[family[slot]])}. "
                              "If that is wrong, change it in the family tree.")
            work["family"], work["slot"] = picked, slot
            other = "mother" if slot == "father" else "father"
            steps.append(f"{new} becomes the {slot} in family {family['gramps_id']}"
                         + (f", with {tree.name(tree.people[family[other]])}." if family[other] else "."))
            if len(family["children"]) > 1:
                steps.append(f"So {new} is the {slot} of all its children: {_who(tree, family['children'])}.")
    elif spec["relation"] == "spouse":
        single = [f for f in of["families"] if f in tree.families
                  and not (tree.families[f]["father"] and tree.families[f]["mother"])]
        options = [f for f in single if tree.families[f]["children"]]
        extra = {"value": "new", "label": "a new couple: no children in the tree yet"}
        picked, question = choose(options, f"Is {new} also the other parent of {x}'s children?", extra) \
            if options else ("new", None)
        if question:
            for option in question["options"]:
                if option["value"] != "new":
                    kids = tree.families[option["value"]]["children"]
                    option["label"] = f"yes, of {_who(tree, kids)}"
            return {"steps": steps, "question": question, "work": work}
        if picked == "new":
            mine = "mother" if of["sex"] == "F" or (of["sex"] == "U" and spec["sex"] == "M") else "father"
            work["new_family"] = {mine: me, ("father" if mine == "mother" else "mother"): "NEW", "children": []}
            steps.append(f"{new} is the {word[2]} of {x}: a new family for the two of them.")
        else:
            family = tree.families[picked]
            work["family"], work["slot"] = picked, "mother" if family["father"] else "father"
            steps.append(f"{new} is the {word[2]} of {x}, and the {word[1]} of {_who(tree, family['children'])}.")
    else:  # sibling
        theirs = [f for f in of["parent_families"] if f in tree.families]
        picked, question = choose(theirs, f"Which parents' family of {x}?") if theirs else ("new", None)
        if question:
            return {"steps": steps, "question": question, "work": work}
        if picked == "new":
            work["new_family"] = {"children": [me, "NEW"]}
            steps.append(f"{new} is the {word[3]} of {x}. Their parents aren't in the tree: a family without "
                         "parents holds the two of them, to fill in later.")
        else:
            family = tree.families[picked]
            parents = [h for h in (family["father"], family["mother"]) if h]
            work["family"] = picked
            steps.append(f"{new} is the {word[3]} of {_who(tree, family['children'])}"
                         + (f", child of {_who(tree, parents)}." if parents else "."))
    return {"steps": steps, "question": None, "work": work}


def _handle():
    return f"{int(time.time() * 1e6):x}{secrets.token_hex(6)}"


def _date(text):
    found = DATE.match(text)
    year, month, day = int(found.group(1)), int(found.group(2) or 0), int(found.group(3) or 0)
    return {"_class": "Date", "dateval": [day, month, year, False], "modifier": 0, "quality": 0, "calendar": 0,
            "newyear": 0, "text": "", "sortval": 0}


def add(client, tree, spec):
    """Adds the person as plan() says, and returns their new Gramps id. The person (with their birth) and a
    new family go in one change; joining a family already there is a second change to that family."""
    planned = plan(tree, spec)
    if planned["question"]:
        raise Refused(planned["question"]["text"])
    work, spec = planned["work"], planned["work"]["spec"]
    person = {"_class": "Person", "handle": _handle(), "gender": GENDER[spec["sex"]],
              "primary_name": {"_class": "Name", "first_name": spec["given"],
                               "surname_list": [{"_class": "Surname", "surname": spec["surname"], "primary": True}]}}
    objects = []
    if spec["birth"]:
        event = {"_class": "Event", "handle": _handle(), "type": {"_class": "EventType", "string": "Birth"},
                 "date": _date(spec["birth"])}
        objects.append(event)
        person["event_ref_list"] = [{"_class": "EventRef", "ref": event["handle"],
                                     "role": {"_class": "EventRoleType", "string": "Primary"}}]
        person["birth_ref_index"] = 0
    objects.append(person)
    if work["new_family"]:
        shape = work["new_family"]

        def who(h):
            return person["handle"] if h == "NEW" else h
        objects.append({"_class": "Family", "handle": _handle(), "father_handle": who(shape.get("father", "")),
                        "mother_handle": who(shape.get("mother", "")),
                        "child_ref_list": [{"_class": "ChildRef", "ref": who(h)} for h in shape["children"]]})
    answer = client.call("POST", "/api/objects/", objects)
    made = next((o["new"] for o in answer or [] if o.get("_class") == "Person"), None)
    if work["family"]:
        family = client.call("GET", f"/api/families/{work['family']}")
        if work["slot"]:
            if family.get(f"{work['slot']}_handle"):
                raise Refused(f"Someone was put in that family meanwhile: {made and made['gramps_id']} was added "
                              "but not linked. Link them in the family tree.")
            family[f"{work['slot']}_handle"] = person["handle"]
        else:
            family.setdefault("child_ref_list", []).append({"_class": "ChildRef", "ref": person["handle"]})
        client.call("PUT", f"/api/families/{work['family']}", family)
    if not made:
        made = client.call("GET", f"/api/people/{person['handle']}")
    return made["gramps_id"]
