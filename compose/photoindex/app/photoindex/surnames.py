"""Family names: one spelling for each.

Lists the family names of the tree and of the names given here (the last part of a name, or a part that
starts with el, al, ben, bou, ait), and finds the ones that look alike: the same once ou/u, w/u, y/i, ch/sh,
dj/j, q/k, doubled letters, a final e and spaces are set aside, or one or two letters apart (Ben Naceur and
Bennaceur, El Ammrani and El Amrani). Two names said to be different stay apart (Hamrani and El Amrani are
far enough apart not to be put together at all). Nothing is changed from here without a confirm: choosing a
spelling rewrites the names here (one change of the history, one Undo) and the family names in the tree (each
person with If-Match)."""

import re
import unicodedata

from . import db
from .tree import proper

SCHEMA = """
CREATE TABLE IF NOT EXISTS family_names_distinct (
    a TEXT NOT NULL,
    b TEXT NOT NULL,
    PRIMARY KEY (a, b)
);
"""
# Words that start a family name of two (El Amrani, Ben Salem, Ben Naceur), and words that say whose child
# someone is (bnt Yezza, wld Houria): never a family name alone.
PREFIXES = {"el", "al", "ben", "bou", "ait", "ibn"}
LINKS = {"bnt", "bent", "bint", "bat", "wld", "ould", "ben", "bin"}
SOUNDS = (("ou", "u"), ("oo", "u"), ("w", "u"), ("ch", "sh"), ("dj", "j"), ("q", "k"), ("y", "i"), ("ee", "i"))


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)


def key(name):
    """What a name sounds like, roughly: El Amrani and el-amrani give the same."""
    text = "".join(ch for ch in unicodedata.normalize("NFKD", name.lower()) if ch.isalpha())
    for a, b in SOUNDS:
        text = text.replace(a, b)
    text = re.sub(r"(.)\1+", r"\1", text)
    return text[:-1] if len(text) > 3 and text.endswith("e") else text


def _apart(a, b):
    """Letters added, taken away, changed or swapped to go from one to the other."""
    rows = [list(range(len(b) + 1))]
    for i, ca in enumerate(a, 1):
        row = [i]
        for j, cb in enumerate(b, 1):
            row.append(min(rows[-1][j] + 1, row[j - 1] + 1, rows[-1][j - 1] + (ca != cb)))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                row[j] = min(row[j], rows[-2][j - 2] + 1)
        rows.append(row)
    return rows[-1][-1]


def alike(a, b):
    """The same once written the same way, or with el/al or not; a letter or two apart only for long names
    (a short one is too easily another name: Bennani, Benali)."""
    ka, kb = key(a), key(b)
    bare = lambda k: k[2:] if k[:2] in ("el", "al") and len(k) > 4 else k  # noqa: E731
    if ka == kb or bare(ka) == bare(kb):
        return True
    shortest = min(len(ka), len(kb))
    return _apart(ka, kb) <= (2 if shortest >= 8 else 1 if shortest >= 7 else 0)


def _phrases(name):
    """The parts of a name that may be a family name: the last part, and any part that starts with el, al…"""
    words = [w for w in name.replace("*", " ").split() if not any(ch.isdigit() for ch in w)]
    parts, i = [], 1
    while i < len(words):
        w = words[i].lower()
        if w in PREFIXES and i + 1 < len(words) and words[i + 1].lower() not in LINKS:
            parts.append((" ".join(words[i:i + 2]), True))
            i += 2
        else:
            if w not in LINKS:
                parts.append((words[i], False))
            i += 1
    out = [p for p, prefixed in parts if prefixed]
    if parts and parts[-1][0] not in out:
        out.append(parts[-1][0])
    return out


def _tree_names(connection):
    return [dict(r) for r in connection.execute("SELECT gramps_id, given, surname FROM tree_people")]


def _photo_names(connection):
    return [dict(r) for r in connection.execute(
        "SELECT id, name FROM people WHERE name != '' AND gramps_id = '' ORDER BY name")]


def _distinct(connection):
    ensure(connection)
    return {(r["a"], r["b"]) for r in connection.execute("SELECT a, b FROM family_names_distinct")}


def overview(connection):
    """{names: [{name, tree, photos, spellings}], alike: [{names, suggest}], cases: [{gramps_id, name, proper}]}."""
    found = {}

    def count(phrase, where):
        entry = found.setdefault(proper(phrase).lower(), {"name": proper(phrase), "tree": 0, "photos": 0, "spellings": set()})
        entry[where] += 1
        entry["spellings"].add(phrase)
    for p in _tree_names(connection):
        if p["surname"].strip():
            count(p["surname"].strip(), "tree")
    candidates = {}
    for p in _photo_names(connection):
        for phrase in _phrases(p["name"]):
            candidates.setdefault(phrase.lower(), []).append(phrase)
    tree_names = [e["name"] for e in found.values()]
    for low, seen in candidates.items():
        prefixed = low.split()[0] in PREFIXES and " " in low
        if prefixed or len(seen) >= 2 or low in found or any(alike(low, t) for t in tree_names):
            for phrase in seen:
                count(phrase, "photos")
    names = sorted(found.values(), key=lambda e: (-(e["tree"] + e["photos"]), e["name"]))
    # Look-alikes, put together (a with b, b with c: one group), but not two said to be different.
    distinct = _distinct(connection)
    group = {e["name"]: {e["name"]} for e in names}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            pair = tuple(sorted((a["name"].lower(), b["name"].lower())))
            if pair not in distinct and alike(a["name"], b["name"]) and group[a["name"]] is not group[b["name"]]:
                merged = group[a["name"]] | group[b["name"]]
                for n in merged:
                    group[n] = merged
    groups, seen_groups = [], set()
    for e in names:
        g = group[e["name"]]
        if len(g) > 1 and id(g) not in seen_groups:
            seen_groups.add(id(g))
            members = [x for x in names if x["name"] in g]
            groups.append({"names": [x["name"] for x in members], "suggest": members[0]["name"]})
    cases = [{"gramps_id": p["gramps_id"], "name": f"{p['given']} {p['surname']}".strip(),
              "proper": f"{proper(p['given'])} {proper(p['surname'])}".strip()}
             for p in _tree_names(connection) if proper(p["given"]) != p["given"] or proper(p["surname"]) != p["surname"]]
    return {"names": [{**e, "spellings": sorted(e["spellings"])} for e in names], "alike": groups, "cases": cases}


def different(connection, names):
    """These look alike but are different family names: not put together again."""
    ensure(connection)
    low = sorted({n.strip().lower() for n in names if n.strip()})
    with db.transaction(connection):
        connection.executemany("INSERT OR IGNORE INTO family_names_distinct VALUES (?, ?)",
                               [(a, b) for i, a in enumerate(low) for b in low[i + 1:]])
    return {"names": low}


def _replace(name, old, new):
    changed = re.sub(r"(?<![\w])" + re.escape(old) + r"(?![\w])", new, name, flags=re.IGNORECASE)
    return proper(changed) if changed != name else name


def plan_spelling(connection, names, to):
    """What writing these family names as `to` would change: {steps, photos: [(id, old, new)], tree: [(gramps_id,
    given, surname)]}."""
    to = proper(" ".join(str(to or "").split()))
    if not to or not any(ch.isalpha() for ch in to):
        raise ValueError("Give the spelling to keep.")
    others = sorted({n.strip() for n in names if n.strip() and n.strip().lower() != to.lower()}, key=len, reverse=True)
    photos, tree_rows, steps = [], [], []
    for p in _photo_names(connection):
        new = p["name"]
        for old in others:
            new = _replace(new, old, to)
        if new != p["name"]:
            photos.append((p["id"], p["name"], new))
            steps.append(f"{p['name']} → {new}")
    for p in _tree_names(connection):
        if p["surname"].strip().lower() in {o.lower() for o in others}:
            tree_rows.append((p["gramps_id"], p["given"], to))
            steps.append(f"In the family tree, {p['given']} ({p['gramps_id']}): {p['surname']} → {to}")
    if not steps:
        steps = ["Nothing to change."]
    return {"steps": steps, "photos": photos, "tree": tree_rows, "to": to}
