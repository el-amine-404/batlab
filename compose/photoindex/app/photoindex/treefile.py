"""The family tree as a text file: to read it, to change many people at once, and to add people and families,
in any text editor; then import it back. The file is read and checked before anything is written: every
change is listed (who is added, what changes from what to what, who goes into or out of which family), with
the line it comes from, and the problems with their line; only then, on Apply, is Gramps changed.

The file (see HEADER, written at its top):

    person I0006  # Adam Test
      given: Adam
      surname: Test
      sex: man
      born: 1990-04-12 in Testville

    family F0003  # Bilal Test + Carla Test
      father: I0002  # Bilal Test
      mother: I0003  # Carla Test
      type: married
      married: 1995-06 in Testville
      child: I0006  # Adam Test
      child: new:dina adopted

A person or family not in the file is left as it is, so a file of three people changes those three. A
field not in a block is left as it is; a field there but empty clears it. New people have an id of the
file's own, new:<a word>, used for them anywhere in it; Gramps gives them their I-number. Nobody is deleted
from here, and a death is not taken away: those are done in Gramps.

Gramps is read again at Apply, and the plan made again: if it is not the plan that was shown (someone changed
the tree meanwhile), nothing is written. Each person or family is changed with If-Match.
"""

import hashlib
import json
import re
import time
import unicodedata

from . import tree
from .tree import Changed, Refused

VERSION = 1
HEADER = """\
# photoindex family tree, version {version}: {people} people, {families} families, {made}
#
# Change it in any text editor, then import it on the Family page: every change is shown, with its line,
# before anything is written into the family tree; nothing is written until you click Apply.
#
# A line starting with # is a note for you, and so is what follows # on a person, father, mother or child
# line (the name, to know who an id is). Blank lines and spaces at the start of a line don't matter.
#
# person I0006            Someone already in the tree, by their id. A new person: person new:dina (any
#                         word after new:), then use new:dina wherever they go (a child, a mother...).
#   given: Adam          First names.
#   surname: Test         Family name.
#   sex: man              man, woman or unknown.
#   nickname: Dodo        Also called (3amti, a name for now, is fine here).
#   born: 1990-04-12 in Testville
#                         A date: 1990, 1990-04 or 1990-04-12, or about 1950, before 1950, after 1950;
#                         and/or "in" a place. Empty: not known.
#   died: no              no (living); yes (died, date not known); or a date and place, as born.
#   work: Teacher         Their work.
#   note: ...             Adds a note (the notes already there are shown as "# note:" and kept).
#
# family F0003            A couple and their children, as in Gramps. A new family: family new.
#   father: I0002         One partner (in Gramps' father place; for two women or two men, put one here).
#   mother: I0003         The other partner. A family may have one partner, or none (brothers and sisters
#                         whose parents aren't known: only child lines).
#   type: married         married, unmarried, civil union or unknown.
#   married: 1995-06 in Testville    The wedding: a date and/or a place, as born.
#   divorced: 2010        The divorce: a date and/or a place.
#   child: I0006          A child of this family: by birth. After the id: adopted, stepchild (the
#   child: I0007 adopted  child of one partner only) or foster (raised by them). Brothers and sisters are
#                         the children of one family. No child line at all: the children are left as they
#                         are; child: none takes them all out.
#
# A person or family not in the file is left as it is. In a block, a line left out is left as it is; a
# line there but empty clears it (born: with nothing after it: the birth date and place are taken away).
# A child line taken out of a family takes that child out of it; a father or mother line emptied too.
# Nobody is deleted from here, and a death is not taken away: do those in Gramps.
"""

SEX = {"man": "M", "male": "M", "m": "M", "woman": "F", "female": "F", "f": "F", "w": "F",
       "unknown": "U", "u": "U", "?": "U", "": "U"}
SEX_WORD = {"M": "man", "F": "woman", "U": "unknown"}
TYPES = {"married": "Married", "unmarried": "Unmarried", "not married": "Unmarried", "civil union": "Civil Union",
         "unknown": "Unknown", "": "Unknown"}
KINDS = {"birth": "Birth", "adopted": "Adopted", "stepchild": "Stepchild", "step": "Stepchild", "foster": "Foster",
         "raised": "Foster"}
PERSON_KEYS = {"given": "given", "first name": "given", "first names": "given", "surname": "surname",
               "family name": "surname", "sex": "sex", "gender": "sex", "nickname": "nickname",
               "also called": "nickname", "born": "born", "birth": "born", "died": "died", "death": "died",
               "work": "work", "occupation": "work", "note": "note"}
FAMILY_KEYS = {"father": "father", "mother": "mother", "partner": "partner", "type": "type", "married": "married",
               "marriage": "married", "divorced": "divorced", "divorce": "divorced", "child": "child"}
ID = re.compile(r"^(I\d+|new:[\w-]{1,40})$", re.UNICODE)
FAMILY_ID = re.compile(r"^(F\d+|new)$")
WHEN = re.compile(r"^(?:(about|abt|before|bef|after|aft)\.?\s+)?(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?$", re.I)
MODS = {"abt": "about", "bef": "before", "aft": "after"}
MOST_LINES = 20000


class Line(str):
    """A value with the line it was on."""
    def __new__(cls, text, number):
        out = super().__new__(cls, text)
        out.number = number
        return out


# ---- reading Gramps -------------------------------------------------------------------------------------------


def _text(value):
    if isinstance(value, dict):
        return str(value.get("string") or value.get("value") or "")
    return str(value or "")


def read(client):
    """The whole tree as Gramps has it now: {people, families} by handle, each with what the file holds."""
    people = client.call("GET", "/api/people/?keys=handle,gramps_id,gender,primary_name,event_ref_list,"
                                "birth_ref_index,death_ref_index,note_list") or []
    events = {e["handle"]: e for e in client.call("GET", "/api/events/?keys=handle,type,date,place,description") or []}
    places = {p["handle"]: " ".join(_text(p.get("name")).split())
              for p in client.call("GET", "/api/places/?keys=handle,name") or []}
    notes = {n["handle"]: " ".join(_text(n.get("text")).split())
             for n in client.call("GET", "/api/notes/?keys=handle,text") or []}
    families = client.call("GET", "/api/families/?keys=handle,gramps_id,father_handle,mother_handle,child_ref_list,"
                                  "type,event_ref_list") or []

    def fact(handle):
        e = events.get(handle)
        if not e:
            return None
        return {"event": handle, "when": tree._read_date(e.get("date")), "place": places.get(e.get("place") or "", ""),
                "description": str(e.get("description") or "")}

    out_people = {}
    for p in people:
        refs = p.get("event_ref_list") or []

        def at(index):
            return fact(refs[index]["ref"]) if isinstance(index, int) and 0 <= index < len(refs) else None
        work = next((fact(r["ref"]) for r in refs if _text((events.get(r["ref"]) or {}).get("type")) == "Occupation"), None)
        name = p.get("primary_name") or {}
        surname = tree._surname(p) or {}
        out_people[p["handle"]] = {
            "handle": p["handle"], "gramps_id": p["gramps_id"], "given": name.get("first_name", "") or "",
            "surname": surname.get("surname", "") or "", "nickname": name.get("nick", "") or "",
            "sex": tree.SEX.get(p.get("gender"), "U"), "born": at(p.get("birth_ref_index", -1)),
            "died": at(p.get("death_ref_index", -1)), "work": work,
            "notes": [notes[n] for n in p.get("note_list") or [] if notes.get(n)]}
    out_families = {}
    for f in families:
        def family_fact(kind):
            for r in f.get("event_ref_list") or []:
                if _text((events.get(r["ref"]) or {}).get("type")) == kind:
                    return fact(r["ref"])
            return None
        out_families[f["handle"]] = {
            "handle": f["handle"], "gramps_id": f["gramps_id"], "father": f.get("father_handle") or "",
            "mother": f.get("mother_handle") or "", "type": _text(f.get("type")) or "Unknown",
            "children": [(c["ref"], _text(c.get("frel")) or _text(c.get("mrel")) or "Birth") for c in f.get("child_ref_list") or []],
            "married": family_fact("Marriage"), "divorced": family_fact("Divorce")}
    return {"people": out_people, "families": out_families}


# ---- writing the file -----------------------------------------------------------------------------------------


def _say_when(when):
    if not when:
        return ""
    if when.get("locked"):
        return None
    text = str(when["year"]) + (f"-{int(when['month']):02d}" if when.get("month") else "") + \
        (f"-{int(when['day']):02d}" if when.get("day") else "")
    return f"{when['mod']} {text}" if when.get("mod") else text


def _say_fact(fact):
    """born: 1990-04-12 in Testville; None when Gramps has a date the file can't say (between, from–to)."""
    if not fact:
        return ""
    when = _say_when(fact["when"])
    if when is None:
        return None
    return " ".join(x for x in (when, f"in {fact['place']}" if fact["place"] else "") if x)


def _name(p):
    return tree.display(p["given"], p["surname"]) or p["gramps_id"]


def export(live, made=None):
    """The tree as the file: everyone, then every family, by id."""
    people = sorted(live["people"].values(), key=lambda p: (len(p["gramps_id"]), p["gramps_id"]))
    families = sorted(live["families"].values(), key=lambda f: (len(f["gramps_id"]), f["gramps_id"]))
    by = live["people"]
    out = [HEADER.format(version=VERSION, people=len(people), families=len(families),
                         made=made or time.strftime("%Y-%m-%d %H:%M"))]

    def fact_line(key, fact):
        said = _say_fact(fact)
        if said is None:
            return f"  {key}: kept  # a date this file can't show ({fact['when'].get('text', '')}): change it in Gramps"
        return f"  {key}: {said}".rstrip()

    out.append("# ---- people " + "-" * 94)
    for p in people:
        lines = [f"person {p['gramps_id']}  # {_name(p)}", f"  given: {p['given']}", f"  surname: {p['surname']}",
                 f"  sex: {SEX_WORD[p['sex']]}"]
        if p["nickname"]:
            lines.append(f"  nickname: {p['nickname']}")
        lines.append(fact_line("born", p["born"]))
        if p["died"] is not None:
            said = _say_fact(p["died"])
            lines.append(fact_line("died", p["died"]) if said else "  died: yes")
        else:
            lines.append("  died: no")
        if p["work"] and p["work"]["description"]:
            lines.append(f"  work: {p['work']['description']}")
        lines += [f"  # note: {n}" for n in p["notes"]]
        out.append("\n".join(lines))
    out.append("# ---- families " + "-" * 92)
    for f in families:
        def who(h):
            return f"{by[h]['gramps_id']}  # {_name(by[h])}" if h in by else ""
        title = " + ".join(_name(by[h]) for h in (f["father"], f["mother"]) if h in by) or "parents not known"
        lines = [f"family {f['gramps_id']}  # {title}"]
        if f["father"] in by:
            lines.append(f"  father: {who(f['father'])}")
        if f["mother"] in by:
            lines.append(f"  mother: {who(f['mother'])}")
        lines.append(f"  type: {next(k for k, v in TYPES.items() if v == f['type'])}" if f["type"] in TYPES.values()
                     else f"  type: unknown  # Gramps says {f['type']}")
        if f["married"]:
            lines.append(fact_line("married", f["married"]))
        if f["divorced"]:
            lines.append(fact_line("divorced", f["divorced"]))
        for child, kind in f["children"]:
            if child in by:
                word = next((k for k, v in KINDS.items() if v == kind), "birth")
                lines.append(f"  child: {by[child]['gramps_id']}{'' if word == 'birth' else ' ' + word}  # {_name(by[child])}")
        out.append("\n".join(lines))
    return "\n\n".join(out) + "\n"


# ---- reading the file -----------------------------------------------------------------------------------------


def _uncomment(text):
    """A header or reference line without what follows # (the name said for people to read)."""
    return text.split("#", 1)[0].strip()


def parse(text):
    """The file's blocks: ({people: [block]}, {families: [block]}, problems [(line, text)]). A block:
    {id, line, fields: {key: Line or [Line] for child}}."""
    problems, people, families = [], [], []
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if len(lines) > MOST_LINES:
        return [], [], [(0, f"At most {MOST_LINES:,} lines.")]
    block = None
    for number, raw in enumerate(lines, 1):
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        head = re.match(r"^(person|family)\s+(\S+)", line, re.I) if raw[:1] not in (" ", "\t") else None
        if head:
            word, ident = head.group(1).lower(), _uncomment(line[len(head.group(1)):])
            if word == "person" and not ID.match(ident):
                problems.append((number, f"“{ident}” is not a person's id: I0006, or new:<a word> for someone new."))
                block = None
                continue
            if word == "family" and not FAMILY_ID.match(ident):
                problems.append((number, f"“{ident}” is not a family's id: F0003, or new for a new family."))
                block = None
                continue
            block = {"id": ident, "line": number, "fields": {}}
            (people if word == "person" else families).append(block)
            continue
        if raw[:1] not in (" ", "\t") and not head:
            problems.append((number, "A block starts with person or family at the start of the line; its lines start with spaces."))
            block = None
            continue
        if block is None:
            continue  # inside a block already said to be wrong
        found = re.match(r"^([A-Za-z][A-Za-z ]*?)\s*:\s*(.*)$", line)
        keys = PERSON_KEYS if block in people else FAMILY_KEYS
        if not found or found.group(1).lower() not in keys:
            known = ", ".join(sorted(set(keys.values()) - {"partner"}))
            problems.append((number, f"Not a line of a {'person' if block in people else 'family'}: {line[:60]}. "
                                     f"One of: {known}."))
            continue
        key, value = keys[found.group(1).lower()], found.group(2).strip()
        if key in ("father", "mother", "child", "partner"):
            value = _uncomment(value)
        if key == "partner":
            key = "father" if "father" not in block["fields"] else "mother"
        if key == "child":
            block["fields"].setdefault("child", []).append(Line(value, number))
        elif key in block["fields"]:
            problems.append((number, f"{key} is said twice for {block['id']} (lines {block['fields'][key].number} and {number})."))
        else:
            block["fields"][key] = Line(value, number)
    return people, families, problems


def _when(text, what):
    found = WHEN.match(text.strip())
    if not found:
        raise Refused(f"{what}: a date such as 1990, 1990-04, 1990-04-12 or about 1950 (then “in” a place), not “{text}”.")
    mod = (found.group(1) or "").lower()
    return tree._when({"year": found.group(2), "month": found.group(3) or "", "day": found.group(4) or "",
                       "mod": MODS.get(mod, mod)}, what)


def _fact(text, what):
    """born: 1990-04-12 in Testville → {when, place}; 'kept' → None (as it is); '' → {} (none)."""
    text = " ".join(text.split())
    if text.lower() == "kept":
        return None
    if not text or text.lower() in ("unknown", "not known"):
        return {"when": None, "place": ""}
    found = re.match(r"^(.*?)(?:^|\s+)in\s+(.+)$", text, re.I)
    date, place = (found.group(1), found.group(2)) if found else (text, "")
    place = tree._clean(place, 120, f"{what}, the place")
    if date.strip():
        return {"when": _when(date, what), "place": tree.proper(place) if place else ""}
    return {"when": None, "place": tree.proper(place)}


def _same_fact(old, new):
    """Whether what the file says is what Gramps has: a date as the file writes it, and the place."""
    old = old or {"when": None, "place": ""}
    return (_say_when(old["when"]) or "") == (_say_when(new["when"]) or "") and \
        (old["place"] or "").lower() == (new["place"] or "").lower()


def _plain(text):
    text = unicodedata.normalize("NFKD", str(text or "").casefold())
    return " ".join("".join(c for c in text if not unicodedata.combining(c) and (c.isalnum() or c == " ")).split())


# ---- the plan -------------------------------------------------------------------------------------------------


def plan(live, text):
    """What importing the file would do: {steps: [{line, text, kind}], problems: [{line, text}], warnings:
    [{line, text}], work (for apply), fingerprint}. Nothing is changed."""
    people_blocks, family_blocks, problems = parse(text)
    problems = [{"line": n, "text": t} for n, t in problems]
    warnings, steps = [], []
    by_id = {p["gramps_id"]: p for p in live["people"].values()}
    fam_by_id = {f["gramps_id"]: f for f in live["families"].values()}

    def problem(line, text_):
        problems.append({"line": line, "text": text_})

    # Every person block once; new ones defined once.
    seen = {}
    for b in people_blocks:
        if b["id"] in seen:
            problem(b["line"], f"{b['id']} is twice in the file (lines {seen[b['id']]} and {b['line']}): keep one.")
        seen[b["id"]] = b["line"]
        if not b["id"].startswith("new:") and b["id"] not in by_id:
            problem(b["line"], f"{b['id']} is not in the family tree (merged or deleted there?). Someone new is new:<a word>.")
    new_ids = {b["id"] for b in people_blocks if b["id"].startswith("new:")}

    def ref(value, line, what):
        ident = value.split()[0] if value.split() else ""
        if not ident:
            return ""
        if ident in by_id or ident in new_ids:
            return ident
        problem(line, f"{what}: {ident} is {'not in the file' if ident.startswith('new:') else 'not in the family tree'}"
                      f"{' (a new person has a person ' + ident + ' block)' if ident.startswith('new:') else ''}.")
        return None

    # People: new, and what changes.
    work_people = []
    for b in people_blocks:
        f, old = b["fields"], by_id.get(b["id"])
        if b["id"] not in by_id and not b["id"].startswith("new:"):
            continue
        spec, changes = {"id": b["id"]}, []
        at = [b["line"]]  # the line being read, for a problem
        try:
            for key, label in (("given", "First names"), ("surname", "Family name"), ("nickname", "Also called")):
                if key in f:
                    at[0] = f[key].number
                    value = tree._clean(f[key], 80 if key != "nickname" else 40, label)
                    if old is None or value != old[key]:
                        value = tree.letters_only(value, label, digits=key == "nickname")
                        if key != "nickname":
                            value = tree.proper(value)
                    if old is None or value != old[key]:
                        spec[key] = value
                    if old is not None and value != old[key]:
                        changes.append(f"{label}: {old[key] or '—'} → {value or '—'}")
            if "sex" in f:
                at[0] = f["sex"].number
                if f["sex"].lower() not in SEX:
                    raise Refused(f"sex: man, woman or unknown, not “{f['sex']}”.")
                sex = SEX[f["sex"].lower()]
                if old is None or sex != old["sex"]:
                    spec["sex"] = sex
                if old is not None and sex != old["sex"]:
                    changes.append(f"Sex: {SEX_WORD[old['sex']]} → {SEX_WORD[sex]}")
            for key, label in (("born", "Born"), ("died", "Died")):
                if key not in f:
                    continue
                at[0] = f[key].number
                value = f[key].strip().lower()
                if key == "died" and value in ("no", "living", "alive"):
                    if old is not None and old["died"] is not None:
                        warnings.append({"line": f[key].number, "text": f"{b['id']} has a death in the tree: it is "
                                         "not taken away from here (do it in Gramps). Left as it is."})
                    continue
                if key == "died" and value in ("yes", "dead", "died"):
                    if old is None or old["died"] is None:
                        spec["died"] = {"when": None, "place": ""}
                        if old is not None:
                            changes.append("Died: living → yes, date not known")
                    continue
                fact = _fact(f[key], label)
                if fact is None:
                    continue
                if old is not None and old[key] and (old[key]["when"] or {}).get("locked") and fact["when"]:
                    warnings.append({"line": f[key].number, "text": f"{b['id']}: {label.lower()} has a date this file "
                                     "can't show: the date is kept, change it in Gramps."})
                    fact["when"] = old[key]["when"]
                if old is None or not _same_fact(old[key], fact):
                    if key == "died" and not (fact["when"] or fact["place"]) and (old is None or old["died"] is None):
                        continue  # died: (empty) for someone living: nothing
                    spec[key] = fact
                    if old is not None:
                        changes.append(f"{label}: {_say_fact(old[key]) or 'not known'} → {_say_fact(fact) or 'not known'}")
            if "work" in f:
                at[0] = f["work"].number
                value = tree._clean(f["work"], 80, "Work")
                if old is None or value != ((old["work"] or {}).get("description") or ""):
                    spec["work"] = value
                    if old is not None:
                        changes.append(f"Work: {((old['work'] or {}).get('description')) or '—'} → {value or '—'}")
            if f.get("note"):
                spec["note"] = str(f["note"]).strip()[:2000]
                if old is None or spec["note"] not in old["notes"]:
                    changes.append(f"New note: {spec['note'][:80]}{'…' if len(spec['note']) > 80 else ''}")
                else:
                    del spec["note"]
        except Refused as error:
            problem(at[0], f"{b['id']}: {error}")
            continue
        if old is None:
            if not spec.get("given"):
                problem(b["line"], f"{b['id']}: a new person needs given: (their first names) at least.")
                continue
            spec.setdefault("sex", "U")
            name = tree.display(spec.get("given", ""), spec.get("surname", ""))
            facts = [f"born {_say_fact(spec['born'])}" if spec.get("born") and _say_fact(spec["born"]) else "",
                     "died" if spec.get("died") is not None and "died" in spec else ""]
            steps.append({"line": b["line"], "kind": "new", "text": f"Add {name} ({b['id']})"
                          + (f": {', '.join(x for x in facts if x)}" if any(facts) else "")})
            # Someone of the same name already: maybe them (said, not refused: cousins share names).
            same = [p for p in by_id.values() if _plain(tree.display(p["given"], p["surname"])) == _plain(name)]
            for p in same:
                born = _say_fact(p["born"]) if p["born"] else ""
                warnings.append({"line": b["line"], "text": f"{name} ({b['id']}) may already be {p['gramps_id']}"
                                 f"{f' (born {born})' if born else ''}: if so, use {p['gramps_id']} instead of {b['id']}."})
        elif changes:
            steps.append({"line": b["line"], "kind": "change", "text": f"{b['id']} {_name(old)}: " + "; ".join(changes)})
        spec["changed"] = old is None or bool(changes)
        if spec["changed"]:
            work_people.append(spec)
    # Two new people of one name in the file.
    names = {}
    for b in people_blocks:
        if b["id"].startswith("new:") and b["fields"].get("given"):
            key = _plain(f"{b['fields'].get('given', '')} {b['fields'].get('surname', '')}")
            if key in names:
                warnings.append({"line": b["line"], "text": f"{b['id']} and {names[key][0]} (line {names[key][1]}) have "
                                 "the same name: two people, or one written twice?"})
            names[key] = (b["id"], b["line"])

    # Families.
    new_names = {b["id"]: tree.display(b["fields"].get("given", ""), b["fields"].get("surname", "")) or b["id"]
                 for b in people_blocks if b["id"].startswith("new:")}
    work_families, fam_seen = [], {}
    in_birth = {}  # child id: the families they are a child of by birth, as the file leaves them
    for b in family_blocks:
        if b["id"] != "new" and b["id"] in fam_seen:
            problem(b["line"], f"{b['id']} is twice in the file (lines {fam_seen[b['id']]} and {b['line']}): keep one.")
            continue
        fam_seen[b["id"]] = b["line"]
        old = fam_by_id.get(b["id"]) if b["id"] != "new" else None
        if b["id"] != "new" and old is None:
            problem(b["line"], f"{b['id']} is not in the family tree (merged or deleted there?). A new family is family new.")
            continue
        f, spec, changes = b["fields"], {"id": b["id"], "line": b["line"]}, []
        gid = {h: p["gramps_id"] for h, p in live["people"].items()}

        def label(ident):
            return _name(by_id[ident]) if ident in by_id else new_names.get(ident, ident)
        bad = False
        for slot in ("father", "mother"):
            if slot in f:
                ident = ref(f[slot], f[slot].number, slot)
                if ident is None:
                    bad = True
                    continue
                before = gid.get(old[slot], "") if old else ""
                if old is None or ident != before:
                    spec[slot] = ident
                if old is not None and ident != before:
                    changes.append(f"{slot}: {label(before) if before else 'none'} → {label(ident) if ident else 'none'}")
        # The partners as the family will be: what the file says, else what Gramps has.
        partners = [spec.get(slot, gid.get(old[slot], "") if old else "") for slot in ("father", "mother")]
        if partners[0] and partners[0] == partners[1]:
            problem(b["line"], "The father and the mother are one person.")
            bad = True
        try:
            if "type" in f:
                if f["type"].lower() not in TYPES:
                    raise Refused(f"type: married, unmarried, civil union or unknown, not “{f['type']}”.")
                kind = TYPES[f["type"].lower()]
                if old is None or kind != old["type"]:
                    spec["type"] = kind
                if old is not None and kind != old["type"]:
                    changes.append(f"{old['type'].lower()} → {kind.lower()}")
            for key, label_ in (("married", "Married"), ("divorced", "Divorced")):
                if key in f:
                    fact = _fact(f[key], label_)
                    if fact is not None and (old is None or not _same_fact(old[key], fact)):
                        if old is None and not (fact["when"] or fact["place"]):
                            continue
                        spec[key] = fact
                        if old is not None:
                            changes.append(f"{label_}: {_say_fact(old[key]) or 'not said'} → {_say_fact(fact) or 'not said'}")
        except Refused as error:
            problem(b["line"], f"{b['id']}: {error}")
            bad = True
        children = []
        lines = f.get("child", [])
        if lines and all(c.strip().lower() == "none" for c in lines):
            lines = []  # child: none: no child (the ones there taken out)
        elif "child" not in f and old is not None and old["children"]:
            warnings.append({"line": b["line"], "text": f"{b['id']} has no child line: its {len(old['children'])} "
                             f"{'child is' if len(old['children']) == 1 else 'children are'} left in it. "
                             "To take them all out, write child: none."})
        for c in lines:
            words = c.split()
            ident = ref(c, c.number, "child")
            if ident is None:
                bad = True
                continue
            kind = KINDS.get(words[1].lower()) if len(words) > 1 else "Birth"
            if kind is None:
                problem(c.number, f"child {words[0]}: birth, adopted, stepchild or foster after the id, not “{words[1]}”.")
                bad = True
                continue
            if ident in partners:
                problem(c.number, f"{ident} is a parent and a child of this family.")
                bad = True
                continue
            if any(x == ident for x, _ in children):
                problem(c.number, f"{ident} is a child of this family twice.")
                bad = True
                continue
            children.append((ident, kind))
        if bad:
            continue
        if "child" in f or old is None:
            spec["children"] = children
            if old is not None:
                had = {gid.get(h, h): k for h, k in old["children"]}
                for ident, kind in children:
                    if ident not in had:
                        changes.append(f"child {label(ident)}{'' if kind == 'Birth' else f' ({kind.lower()})'} added")
                    elif had[ident] != kind:
                        changes.append(f"child {label(ident)}: {had[ident].lower()} → {kind.lower()}")
                for ident in had:
                    if ident not in {x for x, _ in children}:
                        changes.append(f"child {label(ident)} taken out of the family")
        if old is None:
            who = " + ".join(label(spec[s]) for s in ("father", "mother") if spec.get(s)) or "parents not known"
            kids = ", ".join(label(x) for x, _ in children)
            steps.append({"line": b["line"], "kind": "new", "text": f"New family: {who}" + (f", children {kids}" if kids else "")})
            if not (spec.get("father") or spec.get("mother") or children):
                problem(b["line"], "An empty family: give a father, a mother or a child.")
                continue
        elif changes:
            who = " + ".join(label(gid[old[s]]) for s in ("father", "mother") if old[s] in gid) or "parents not known"
            steps.append({"line": b["line"], "kind": "change", "text": f"{b['id']} {who}: " + "; ".join(changes)})
        spec["changed"] = old is None or bool(changes)
        work_families.append(spec)
        for ident, kind in spec.get("children", [(gid.get(h, h), k) for h, k in (old or {}).get("children", [])]):
            if kind == "Birth":
                in_birth.setdefault(ident, []).append(b["id"] if b["id"] != "new" else f"the new family of line {b['line']}")

    # Born to two families: a mistake most often (adopted, raised: say so on the child line).
    for fam in live["families"].values():
        if fam["gramps_id"] in fam_seen:
            continue
        for h, kind in fam["children"]:
            if kind == "Birth" and h in live["people"]:
                in_birth.setdefault(live["people"][h]["gramps_id"], []).append(fam["gramps_id"])
    for ident, fams in in_birth.items():
        if len(fams) > 1:
            warnings.append({"line": 0, "text": f"{ident} {(_name(by_id[ident]) if ident in by_id else '')} would be a child "
                             f"by birth of two families ({', '.join(fams)}): if one adopted or raised them, say so on the child line."})
    _check_loops(live, work_families, problems)
    work = {"people": work_people, "families": work_families}
    fingerprint = hashlib.sha256(json.dumps([steps, _fingerprint(live)], sort_keys=True, default=str).encode()).hexdigest()[:16]
    return {"steps": steps, "problems": sorted(problems, key=lambda p: p["line"]), "warnings": warnings,
            "work": work, "fingerprint": fingerprint, "people": len(people_blocks), "families": len(family_blocks)}


def _fingerprint(live):
    """The tree as read, in short: a change in Gramps meanwhile changes it."""
    return hashlib.sha256(json.dumps(live, sort_keys=True, default=str).encode()).hexdigest()


def _check_loops(live, families, problems):
    """No one their own ancestor, with the families as the file leaves them."""
    gid = {h: p["gramps_id"] for h, p in live["people"].items()}
    parents = {}
    shaped = {f["gramps_id"]: {"father": gid.get(f["father"], ""), "mother": gid.get(f["mother"], ""),
                               "children": [gid.get(h, h) for h, _ in f["children"]]} for f in live["families"].values()}
    for i, spec in enumerate(families):
        base = shaped.get(spec["id"], {"father": "", "mother": "", "children": []})
        shaped[spec["id"] if spec["id"] != "new" else f"new{i}"] = {
            "father": spec.get("father", base["father"]), "mother": spec.get("mother", base["mother"]),
            "children": [x for x, _ in spec["children"]] if "children" in spec else base["children"], "line": spec["line"]}
    for key, f in shaped.items():
        for child in f["children"]:
            parents.setdefault(child, set()).update(x for x in (f["father"], f["mother"]) if x)
    for start in list(parents):
        seen, stack = set(), list(parents.get(start, ()))
        while stack:
            up = stack.pop()
            if up == start:
                line = next((f.get("line", 0) for f in shaped.values() if start in f["children"] and f.get("line")), 0)
                problems.append({"line": line, "text": f"{start} would be their own ancestor: check the parents and children."})
                return
            if up not in seen:
                seen.add(up)
                stack.extend(parents.get(up, ()))


# ---- applying --------------------------------------------------------------------------------------------------


def apply(client, text, expect):
    """Imports the file: Gramps read again, the plan made again; written only if it is the plan shown
    (expect: its fingerprint). Returns {done: [texts], made: {new:x: I0123}}."""
    live = read(client)
    planned = plan(live, text)
    if planned["problems"]:
        raise Refused(f"Line {planned['problems'][0]['line']}: {planned['problems'][0]['text']}")
    if planned["fingerprint"] != expect:
        raise Refused("The family tree changed since the file was checked (in Gramps, or here): check it again.")
    known = {}
    for h, name in ((p["handle"], " ".join(_text(p.get("name")).split()))
                    for p in client.call("GET", "/api/places/?keys=handle,name") or []):
        if name:
            known.setdefault(name.lower(), h)
    by_id = {p["gramps_id"]: p for p in live["people"].values()}
    handles = {ident: p["handle"] for ident, p in by_id.items()}
    made, done = {}, []

    def place(name, objects):
        if not name:
            return ""
        if name.lower() not in known:
            handle = tree._handle()
            objects.append({"_class": "Place", "handle": handle, "name": {"_class": "PlaceName", "value": name},
                            "place_type": "Unknown"})
            known[name.lower()] = handle
        return known[name.lower()]

    def event(kind, fact, objects, description=""):
        e = {"_class": "Event", "handle": tree._handle(), "type": kind, "description": description}
        if fact and fact.get("when"):
            e["date"] = tree._date(fact["when"])
        if fact and fact.get("place"):
            e["place"] = place(fact["place"], objects)
        objects.append(e)
        return e["handle"]

    empty_date = {"_class": "Date", "dateval": [0, 0, 0, False], "modifier": 0, "quality": 0, "calendar": 0,
                  "newyear": 0, "text": "", "sortval": 0}

    def change_event(handle, fact, objects, description=None):
        e, etag = client.call("GET", f"/api/events/{handle}", etag=True)
        if fact is not None:
            e["date"] = tree._date(fact["when"]) if fact.get("when") else empty_date
            e["place"] = place(fact.get("place", ""), objects) if fact.get("place") else ""
        if description is not None:
            e["description"] = description
        return e, etag

    # 1. New people, in one change.
    objects = []
    for spec in planned["work"]["people"]:
        if not spec["id"].startswith("new:"):
            continue
        h = tree._handle()
        refs, person = [], {"_class": "Person", "handle": h, "gender": tree.GENDER[spec.get("sex", "U")],
                            "primary_name": {"_class": "Name", "first_name": spec.get("given", ""), "nick": spec.get("nickname", ""),
                                             "surname_list": [{"_class": "Surname", "surname": spec.get("surname", ""), "primary": True}]}}
        if spec.get("born") and (spec["born"]["when"] or spec["born"]["place"]):
            refs.append(event("Birth", spec["born"], objects))
            person["birth_ref_index"] = len(refs) - 1
        if "died" in spec:
            refs.append(event("Death", spec["died"], objects))
            person["death_ref_index"] = len(refs) - 1
        if spec.get("work"):
            refs.append(event("Occupation", None, objects, spec["work"]))
        if refs:
            person["event_ref_list"] = [{"_class": "EventRef", "ref": r, "role": "Primary"} for r in refs]
        if spec.get("note"):
            note = {"_class": "Note", "handle": tree._handle(), "type": "Person Note",
                    "text": {"_class": "StyledText", "string": spec["note"]}}
            objects.append(note)
            person["note_list"] = [note["handle"]]
        objects.append(person)
        handles[spec["id"]] = h
    if objects:
        client.call("POST", "/api/objects/", objects)
        for spec in planned["work"]["people"]:
            if spec["id"].startswith("new:"):
                made[spec["id"]] = client.call("GET", f"/api/people/{handles[spec['id']]}")["gramps_id"]
                done.append(f"Added {tree.display(spec.get('given', ''), spec.get('surname', ''))} as {made[spec['id']]}")

    # 2. People changed, each with If-Match.
    for spec in planned["work"]["people"]:
        if spec["id"].startswith("new:") or not spec["changed"]:
            continue
        old = by_id[spec["id"]]
        person, etag = client.call("GET", f"/api/people/{old['handle']}", etag=True)
        objects, events = [], []
        name = person.setdefault("primary_name", {"_class": "Name"})
        if "given" in spec:
            name["first_name"] = spec["given"]
        if "nickname" in spec:
            name["nick"] = spec["nickname"]
        if "surname" in spec:
            surname = tree._surname(person)
            if surname is None:
                name["surname_list"] = [{"_class": "Surname", "surname": spec["surname"], "primary": True}]
            else:
                surname["surname"] = spec["surname"]
        if "sex" in spec:
            person["gender"] = tree.GENDER[spec["sex"]]
        refs = person.setdefault("event_ref_list", [])
        for key, kind, index in (("born", "Birth", "birth_ref_index"), ("died", "Death", "death_ref_index")):
            if key not in spec:
                continue
            if old[key]:
                events.append(change_event(old[key]["event"], spec[key], objects))
            elif spec[key]["when"] or spec[key]["place"] or key == "died":
                refs.append({"_class": "EventRef", "ref": event(kind, spec[key], objects), "role": "Primary"})
                person[index] = len(refs) - 1
        if "work" in spec:
            if old["work"]:
                events.append(change_event(old["work"]["event"], None, objects, spec["work"]))
            elif spec["work"]:
                refs.append({"_class": "EventRef", "ref": event("Occupation", None, objects, spec["work"]), "role": "Primary"})
        if spec.get("note"):
            note = {"_class": "Note", "handle": tree._handle(), "type": "Person Note",
                    "text": {"_class": "StyledText", "string": spec["note"]}}
            objects.append(note)
            person.setdefault("note_list", []).append(note["handle"])
        if objects:
            client.call("POST", "/api/objects/", objects)
        try:
            client.call("PUT", f"/api/people/{old['handle']}", person, if_match=etag)
            for e, tag in events:
                client.call("PUT", f"/api/events/{e['handle']}", e, if_match=tag)
        except Changed:
            raise Refused(f"{spec['id']} was changed in Gramps meanwhile: {len(done)} changes were made before it, "
                          "the rest not. Export the file again and check.") from None
        done.append(f"Changed {spec['id']} {_name(old)}")

    # 3. Families: new ones in one change, the others each with If-Match.
    fam_by_id = {f["gramps_id"]: f for f in live["families"].values()}
    objects, new_families = [], []
    for spec in planned["work"]["families"]:
        if spec["id"] != "new":
            continue
        family = {"_class": "Family", "handle": tree._handle(), "father_handle": handles.get(spec.get("father", ""), ""),
                  "mother_handle": handles.get(spec.get("mother", ""), ""), "type": spec.get("type", "Unknown"),
                  "child_ref_list": [tree._child_ref(handles[x], kind) for x, kind in spec.get("children", [])]}
        refs = [{"_class": "EventRef", "ref": event(kind, spec[key], objects), "role": "Family"}
                for key, kind in (("married", "Marriage"), ("divorced", "Divorce")) if spec.get(key)]
        if refs:
            family["event_ref_list"] = refs
        objects.append(family)
        new_families.append(spec)
    if objects:
        client.call("POST", "/api/objects/", objects)
        done += [f"New family of line {s['line']}" for s in new_families]
    for spec in planned["work"]["families"]:
        if spec["id"] == "new" or not spec["changed"]:
            continue
        old = fam_by_id[spec["id"]]
        family, etag = client.call("GET", f"/api/families/{old['handle']}", etag=True)
        objects, events = [], []
        for slot in ("father", "mother"):
            if slot in spec:
                family[f"{slot}_handle"] = handles.get(spec[slot], "") if spec[slot] else ""
        if "type" in spec:
            family["type"] = spec["type"]
        if "children" in spec:
            kept = {c["ref"]: c for c in family.get("child_ref_list") or []}
            family["child_ref_list"] = []
            for ident, kind in spec["children"]:
                c = kept.get(handles[ident]) or tree._child_ref(handles[ident], kind)
                c["frel"] = c["mrel"] = kind
                family["child_ref_list"].append(c)
        for key, kind in (("married", "Marriage"), ("divorced", "Divorce")):
            if key not in spec:
                continue
            if old[key]:
                events.append(change_event(old[key]["event"], spec[key], objects))
            else:
                family.setdefault("event_ref_list", []).append(
                    {"_class": "EventRef", "ref": event(kind, spec[key], objects), "role": "Family"})
        if objects:
            client.call("POST", "/api/objects/", objects)
        try:
            client.call("PUT", f"/api/families/{old['handle']}", family, if_match=etag)
            for e, tag in events:
                client.call("PUT", f"/api/events/{e['handle']}", e, if_match=tag)
        except Changed:
            raise Refused(f"{spec['id']} was changed in Gramps meanwhile: {len(done)} changes were made before it, "
                          "the rest not. Export the file again and check.") from None
        done.append(f"Changed {spec['id']}")
    return {"done": done, "made": made}
