"""What the family tree may have wrong or missing, found in the copy here: each check says what and why, and a
fix when the right answer is sure (a family name taken from the father by birth). Nothing is changed without a
confirm: the fix is planned in words first, then written into Gramps (tree.rename) and the copy read again."""

from . import tree
from .tree import Refused

YOUNGEST_PARENT = 13  # years: younger at a child's birth is surely a wrong year or a wrong link


def _year(p):
    return tree._year(p["birth"]), tree._year(p["death"])


def _father(known, p):
    """Their father by birth with a family name, or None."""
    for fam in p["parent_families"]:
        family = known.families.get(fam)
        if not family or family["kinds"].get(p["handle"], "Birth") not in tree.BIRTH_KINDS:
            continue
        f = known.people.get(family["father"])
        if f and f["surname"].strip():
            return f
    return None


def checks(known):
    """[{kind, id, name, text, fix}], the surest first: fix is {"surname": ...} when there is a sure one."""
    out = []
    for p in sorted(known.people.values(), key=lambda p: known.name(p).lower()):
        name = known.name(p) or f"({p['gramps_id']})"
        born, died = _year(p)
        if not p["surname"].strip():
            father = _father(known, p)
            if father:
                out.append({"kind": "surname", "id": p["gramps_id"], "name": name, "fix": {"surname": father["surname"].strip()},
                            "text": f"No family name: their father {known.name(father)} is {father['surname'].strip()}, "
                                    "taken from him by birth."})
            else:
                out.append({"kind": "surname", "id": p["gramps_id"], "name": name, "fix": None,
                            "text": "No family name, and no father by birth in the tree to take it from."})
        if not p["given"].strip() or tree.name_state(name) == "temporary":
            out.append({"kind": "name", "id": p["gramps_id"], "name": name, "fix": None,
                        "text": "The first name isn't known yet: kept with a word for who they are until it is."})
        if born and died and died < born:
            out.append({"kind": "dates", "id": p["gramps_id"], "name": name, "fix": None,
                        "text": f"Died ({died}) before being born ({born})."})
        for h in known.parents(p, birth=True):
            parent = known.people[h]
            pb = _year(parent)[0]
            if born and pb and born - pb < YOUNGEST_PARENT:
                out.append({"kind": "dates", "id": p["gramps_id"], "name": name, "fix": None,
                            "text": f"Born {born}, when their parent {known.name(parent)} (born {pb}) was "
                                    f"{'not born yet' if born < pb else f'{born - pb}'}: a year or the link is wrong."})
    order = {"surname": 0, "dates": 1, "name": 2}
    return sorted(out, key=lambda c: (c["fix"] is None, order.get(c["kind"], 9), c["name"].lower()))


def plan_fix(connection, gramps_ids):
    """The family names to give (the sure fixes for these people), in words: {steps, warnings, rows}."""
    known = tree.Tree(connection)
    sure = {c["id"]: c for c in checks(known) if c["fix"]}
    rows, steps = [], []
    for gid in gramps_ids:
        c = sure.get(gid)
        if not c:
            raise Refused(f"{gid} has nothing sure to fix any more: reload the page.")
        p = known.get(gid)
        rows.append((gid, p["given"], c["fix"]["surname"]))
        steps.append(f"Give {c['name']} the family name {c['fix']['surname']} (their father's).")
    return {"steps": steps, "warnings": [], "rows": rows}


def fix(client, connection, gramps_ids):
    planned = plan_fix(connection, gramps_ids)
    return tree.rename(client, tree.Tree(connection), planned["rows"])
