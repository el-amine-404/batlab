"""Named here, not in the family tree yet: the people named on the People page that are linked to no one in
the tree, each with the people of the tree they may be (the same name; the same first name, with no family
name there or one that looks alike), so that one click links them, or they are added.

Nothing is guessed into the tree: a match is only offered. Linking names the person here as the tree does;
when the tree has only their first name and the name here has a family name, that family name may be written
in the tree too (asked, shown in the plan)."""

from . import surnames, tree
from .tree import proper

# How sure a match is, best first.
SAME, SAME_FIRST_NO_FAMILY, SAME_FIRST_ALIKE, SAME_FIRST, FIRST_ALIKE = 0, 1, 2, 3, 4
WHY = {SAME: "Same name", SAME_FIRST_NO_FAMILY: "Same first name; the tree has no family name for them",
       SAME_FIRST_ALIKE: "Same first name, a family name that looks alike", SAME_FIRST: "Same first name only",
       FIRST_ALIKE: "A first name that looks alike"}


def _words(name):
    """The words of a name here, without the * (spelling not sure) and the words with digits (3amti)."""
    return [w for w in name.replace("*", " ").split() if not any(ch.isdigit() for ch in w)]


def family_name(name, tree_names):
    """(the family name in a name here, sure): a part starting with el, al, ben… (El Amrani), or the last part,
    sure only when the tree knows it as a family name (Nora Hassan: Hassan may be her father). (None, False) when
    there is none: one word, or a name that says whose child (bnt Yezza, Ayoub wld Houria)."""
    words = _words(name)
    if len(words) < 2 or any(w.lower() in surnames.LINKS for w in words):
        return None, False
    phrases = surnames._phrases(" ".join(words))
    prefixed = [p for p in phrases if p.split()[0].lower() in surnames.PREFIXES and " " in p]
    if prefixed:
        return proper(prefixed[0]), True
    last = proper(words[-1])
    return last, last.lower() in tree_names


def _firsts(words):
    """The first name, as it sounds, written in one word or two (Siomar, Si Omar)."""
    out = {surnames.key(words[0])}
    if len(words) > 1:
        out.add(surnames.key(words[0] + words[1]))
    return out - {""}


def _matches(name, known, linked, tree_names):
    words = _words(name)
    if not words or words[0].lower() in surnames.LINKS:
        return []
    clean = " ".join(words).lower()
    firsts = _firsts(words)
    mine, sure = family_name(name, tree_names)
    out = []
    for p in known.people.values():
        if p["gramps_id"] in linked or not p["given"].strip():
            continue
        given = p["given"].split()
        theirs = {surnames.key(given[0]), surnames.key("".join(given))} - {""}
        if known.name(p).lower() == clean:
            rank = SAME
        elif not firsts & theirs:
            k, t = surnames.key(words[0]), surnames.key(given[0])
            # A letter apart, but not at the end: Oussama and Osama, Samira and Samera; Mounia and Mounir, Karim and
            # Karima are a woman and a man.
            if min(len(k), len(t)) < 4 or k[-1] != t[-1] or surnames._apart(k, t) > 1:
                continue
            rank = FIRST_ALIKE
        elif not p["surname"].strip():
            rank = SAME_FIRST_NO_FAMILY
        elif mine and surnames.alike(p["surname"], mine):
            rank = SAME_FIRST_ALIKE
        else:
            rank = SAME_FIRST
        add = mine if not p["surname"].strip() and mine else None
        out.append({"gramps_id": p["gramps_id"], "name": known.name(p), "hint": known.hint(p), "sex": p["sex"],
                    "rank": rank, "why": WHY[rank], "family_name": add, "family_sure": bool(add and sure and rank <= SAME_FIRST_ALIKE)})
    out.sort(key=lambda m: (m["rank"], m["name"]))
    return out[:4]


def overview(connection):
    """{people: [{key, name, faces, face, matches}]}: who is named here and in the tree as no one, the ones that
    may be someone of the tree first."""
    tree.ensure(connection)
    known = tree.Tree(connection)
    linked = {r["gramps_id"] for r in connection.execute("SELECT gramps_id FROM people WHERE gramps_id != ''")}
    tree_names = {p["surname"].strip().lower() for p in known.people.values() if p["surname"].strip()}
    cards = connection.execute("""
        SELECT p.id, p.name, COUNT(f.id) AS faces,
               (SELECT b.id FROM faces b WHERE b.person_id = p.id ORDER BY b.score * MIN(b.size_px, 256) DESC LIMIT 1) AS face
        FROM people p LEFT JOIN faces f ON f.person_id = p.id
        WHERE p.name != '' AND p.gramps_id = '' AND p.kind NOT IN ('friend', 'figure') GROUP BY p.id""").fetchall()
    out = [{"key": f"p{c['id']}", "name": c["name"], "faces": c["faces"], "face": c["face"],
            "state": tree.name_state(c["name"]),
            "matches": _matches(c["name"], known, linked, tree_names)} for c in cards]
    out.sort(key=lambda x: (min((m["rank"] for m in x["matches"]), default=9), -x["faces"], x["name"]))
    return {"people": out, "ready": bool(known.by_id)}


def plan_link(connection, key, gramps_id, family=False):
    """What linking this person here to gramps_id does, in plain words; with family, the family name of the name
    here is written in the tree too (only when the tree has none for them)."""
    known = tree.Tree(connection)
    p = known.get(gramps_id)
    if not p:
        raise tree.Refused(f"{gramps_id} is not in the family tree (any more): reload the page.")
    row = connection.execute("SELECT name, gramps_id FROM people WHERE id = ?", (int(key[1:]) if key[1:].isdigit() else -1,)
                             ).fetchone() if key.startswith("p") else None
    if not row:
        raise tree.Refused("That person is not named here (any more): reload the page.")
    if row["gramps_id"]:
        raise tree.Refused(f"{row['name']} is linked to {row['gramps_id']} already: reload the page.")
    holder = connection.execute("SELECT name FROM people WHERE gramps_id = ?", (gramps_id,)).fetchone()
    if holder:
        raise tree.Refused(f"{holder['name']} is already linked to {gramps_id}: on the People page, join the two.")
    tree_names = {x["surname"].strip().lower() for x in known.people.values() if x["surname"].strip()}
    offered, sure = family_name(row["name"], tree_names) if not p["surname"].strip() else (None, False)
    add = offered if family else None
    after = tree.display(p["given"], add) if add else known.name(p)
    hint = known.hint(p)
    steps = [f"The faces named {row['name']} are linked to {known.name(p)} ({gramps_id}{', ' + hint if hint else ''})."]
    if add:
        steps.append(f"In the family tree, {known.name(p)} gets the family name {add}: {after}.")
    if after != row["name"]:
        steps.append(f"Here they are then named as in the tree: {after}"
                     + (" (the * goes: the tree has the spelling)." if "*" in row["name"] else "."))
    return {"steps": steps, "rename": (gramps_id, p["given"], add) if add else None, "name": row["name"],
            "family_name": offered, "family_sure": sure}
