"""Someone twice in the family tree, or someone who should not be there: merge two people, or delete one.

A merge is Gramps' own (POST /api/people/<kept>/merge/<removed>, Gramps Web 26.12: MergePersonQuery): the kept
person takes the other's names (as other names), dates, places, notes and families; two families that become
the same (both children of one couple) are made one. A delete is Gramps' DELETE /api/people/<handle>; a family
left linking no one then is deleted too. On this side the photos follow: the faces linked to the removed person
are linked to the kept one (two people with photos here are joined), and a deleted person's faces stay, named,
no longer linked. Each is planned in plain words first; nothing is done without a confirm."""

from . import people, tree
from .tree import Refused


def _person(known, gramps_id):
    p = known.get(gramps_id)
    if not p:
        raise Refused(f"{gramps_id} is not in the family tree (any more): reload the page.")
    return p


def _word(p, man, woman, other):
    return {"M": man, "F": woman}.get(p["sex"], other)


def _photos(connection, gramps_id):
    """The person linked here to gramps_id, with how many faces: (key, name, faces) or None."""
    row = connection.execute("""SELECT p.id, p.name, (SELECT COUNT(*) FROM faces f WHERE f.person_id = p.id) AS n
                                FROM people p WHERE p.gramps_id = ?""", (gramps_id,)).fetchone()
    return (f"p{row['id']}", row["name"], row["n"]) if row else None


def _relations(known, p):
    """[(family handle, as child?, words)]: each family of theirs, said from their side."""
    out = []
    for f in p["parent_families"]:
        family = known.families.get(f)
        if family:
            parents = [known.name(known.people[h]) for h in (family["father"], family["mother"]) if h in known.people]
            out.append((f, True, f"the {_word(p, 'son', 'daughter', 'child')} of {' and '.join(parents) or 'no one known'}"
                                 f" ({family['gramps_id']})"))
    for f in p["families"]:
        family = known.families.get(f)
        if not family:
            continue
        other = [known.name(known.people[h]) for h in (family["father"], family["mother"])
                 if h and h != p["handle"] and h in known.people]
        kids = [known.name(known.people[c]) for c in family["children"] if c in known.people]
        bits = []
        if other:
            bits.append(f"the {_word(p, 'husband', 'wife', 'partner')} of {other[0]}")
        if kids:
            bits.append(f"the {_word(p, 'father', 'mother', 'parent')} of {', '.join(kids)}")
        out.append((f, False, (" and ".join(bits) or "in a family of no one else") + f" ({family['gramps_id']})"))
    return out


def plan_merge(connection, keep_id, drop_id, name="keep"):
    """What making two people one does: {steps, warnings, work}. name: 'keep' (the kept one's name) or 'drop'
    (the removed one's name, written on the kept one after)."""
    known = tree.Tree(connection)
    keep, drop = _person(known, keep_id), _person(known, drop_id)
    if keep_id == drop_id:
        raise Refused("Pick two different people.")
    if {keep["sex"], drop["sex"]} == {"M", "F"}:
        raise Refused(f"{known.name(keep)} is a {_word(keep, 'man', 'woman', '')} and {known.name(drop)} a "
                      f"{_word(drop, 'man', 'woman', '')}: they can't be one person. Change one first if it is wrong.")
    close = set(known.parents(keep)) | set(known.children(keep)) | set(known.spouses(keep))
    if drop["handle"] in close:
        raise Refused(f"{known.name(drop)} is the parent, child or partner of {known.name(keep)}: they can't be one person.")
    kept_name = known.name(drop) if name == "drop" else known.name(keep)
    steps = [f"{known.name(keep)} ({keep_id}) and {known.name(drop)} ({drop_id}) become one person in the family tree: "
             f"{keep_id}, named {kept_name}. {drop_id} is removed."]
    other = known.name(keep) if name == "drop" else known.name(drop)
    if other != kept_name:
        steps.append(f"{other} is kept in Gramps as another name of {_word(keep if keep['sex'] != 'U' else drop, 'his', 'her', 'theirs')}.")
    mine = {f for f, _, _ in _relations(known, keep)}
    for f, child, words in _relations(known, drop):
        if f in mine:
            steps.append(f"Both are {words}: once from now on.")
        else:
            steps.append(f"{kept_name} becomes {words}, as {drop_id} was.")
    facts = [(k, drop[k]) for k in ("birth", "birth_place", "death", "death_place") if drop[k] and not keep[k]]
    if facts:
        steps.append("From " + drop_id + ": " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in facts) + ".")
    if drop["notes"]:
        steps.append(f"The notes of {drop_id} go with it.")
    warnings = []
    years = (tree._year(keep["birth"]), tree._year(drop["birth"]))
    if all(years) and abs(years[0] - years[1]) > 1:
        warnings.append(f"Born {years[0]} and {years[1]}: are they really one person? Gramps keeps both dates.")
    parents = [f for f in keep["parent_families"]] + [f for f in drop["parent_families"] if f not in keep["parent_families"]]
    if len(parents) > 1:
        warnings.append(f"{kept_name} will then have two sets of parents: take the wrong line away after (Family page, Edit).")
    photos_keep, photos_drop = _photos(connection, keep_id), _photos(connection, drop_id)
    if photos_drop and photos_keep:
        steps.append(f"Here, {photos_drop[1]} ({photos_drop[2]} faces) joins {photos_keep[1]} ({photos_keep[2]} faces): one person.")
    elif photos_drop:
        steps.append(f"Here, the faces named {photos_drop[1]} ({photos_drop[2]} faces) are linked to {keep_id}, named {kept_name}.")
    return {"steps": steps, "warnings": warnings,
            "work": {"keep": keep["handle"], "drop": drop["handle"], "name": (drop["given"], drop["surname"]) if name == "drop" else None,
                     "photos_keep": photos_keep and photos_keep[0], "photos_drop": photos_drop and photos_drop[0]}}


def merge(client, connection, keep_id, drop_id, name, by, log=None):
    """Does what plan_merge says: Gramps' merge, the name if asked, a copy of the tree again, then the photos."""
    work = plan_merge(connection, keep_id, drop_id, name)["work"]
    try:
        client.call("POST", f"/api/people/{work['keep']}/merge/{work['drop']}", {"family_merger": True})
    except tree.Unreachable as error:
        if " 409:" in str(error) or " 403:" in str(error):
            raise Refused(f"Gramps would not merge them: {str(error).split(':', 1)[1].strip()}") from error
        raise
    if work["name"]:
        _swap_name(client, work["keep"], *work["name"])
    tree.sync(connection, client, log)
    known = tree.Tree(connection)
    kept = known.get(keep_id)
    tree_name = known.name(kept) if kept else None
    if work["photos_drop"] and work["photos_keep"]:
        people.merge(connection, [work["photos_keep"], work["photos_drop"]], work["photos_keep"], by, sure=True)
    elif work["photos_drop"]:
        people.name(connection, work["photos_drop"], tree_name or "", keep_id, by, tree_name)
    if work["photos_keep"] and tree_name:
        row = connection.execute("SELECT name FROM people WHERE id = ?", (int(work["photos_keep"][1:]),)).fetchone()
        if row and row["name"] != tree_name:
            people.name(connection, work["photos_keep"], tree_name, keep_id, by, tree_name)


def _same(name, given, surname):
    first = (name.get("first_name") or "").strip().lower()
    last = " ".join((x.get("surname") or "") for x in name.get("surname_list") or []).strip().lower()
    return first == given.strip().lower() and last == surname.strip().lower()


def _swap_name(client, handle, given, surname):
    """After a merge, the removed person's name (now one of the other names) made the main one, and the kept
    person's name one of the other names: nothing lost. Read again once if changed meanwhile."""
    for attempt in (1, 2):
        person, etag = client.call("GET", f"/api/people/{handle}", etag=True)
        others = person.get("alternate_names") or []
        found = next((i for i, n in enumerate(others) if _same(n, given, surname)), None)
        if found is None:
            raise Refused("Merged, but Gramps has not kept the other name: change the name in Gramps Web.")
        person["primary_name"], others[found] = others[found], person["primary_name"]
        person["alternate_names"] = others
        try:
            client.call("PUT", f"/api/people/{handle}", person, if_match=etag)
            return
        except tree.Changed:
            if attempt == 2:
                raise Refused("Merged, but the name could not be changed (changed meanwhile): change it in Gramps Web.")


def plan_delete(connection, gramps_id):
    """What taking someone out of the family tree does: {steps, warnings, work}."""
    known = tree.Tree(connection)
    p = _person(known, gramps_id)
    who = known.name(p)
    steps = [f"{who} ({gramps_id}) is deleted from the family tree."]
    empty = []
    for f, child, words in _relations(known, p):
        family = known.families[f]
        left = [h for h in (family["father"], family["mother"]) if h and h != p["handle"]] + \
            [c for c in family["children"] if c != p["handle"]]
        if left:
            steps.append(f"{_word(p, 'He', 'She', 'They')} {'is' if p['sex'] != 'U' else 'are'} no longer {words}.")
        if len(left) < 2:
            empty.append(family)
            steps.append(f"The family {family['gramps_id']} then links no one: it is removed.")
    if p["notes"]:
        steps.append("Their notes in the tree go with them.")
    photos = _photos(connection, gramps_id)
    warnings = []
    if photos:
        steps.append(f"Here, the faces named {photos[1]} ({photos[2]} faces) stay, named, no longer linked to the tree.")
    if known.children(p) or known.spouses(p):
        warnings.append(f"{who} has a partner or children in the tree: if this is the same person as someone else, "
                        "merge them instead (Same person as…), so nothing is lost.")
    warnings.append("Gramps Web keeps it in its history: it can be put back from there, not from here.")
    return {"steps": steps, "warnings": warnings,
            "work": {"handle": p["handle"], "empty": [f["handle"] for f in empty], "photos": photos and photos[0]}}


def delete(client, connection, gramps_id, by, log=None):
    work = plan_delete(connection, gramps_id)["work"]
    client.call("DELETE", f"/api/people/{work['handle']}")
    for handle in work["empty"]:
        try:
            family = client.call("GET", f"/api/families/{handle}")
        except tree.Unreachable:
            continue  # gone already
        left = [h for h in (family.get("father_handle"), family.get("mother_handle")) if h] + family.get("child_ref_list", [])
        if len(left) < 2:
            client.call("DELETE", f"/api/families/{handle}")
    tree.sync(connection, client, log)
    if work["photos"]:
        row = connection.execute("SELECT name FROM people WHERE id = ?", (int(work["photos"][1:]),)).fetchone()
        people.name(connection, work["photos"], row["name"] if row else "", "", by)
