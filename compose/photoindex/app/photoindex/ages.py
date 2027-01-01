"""How old people are in each photo, from their birth dates in the family tree (tree.py's copy).

A person named here and linked to the tree (people.gramps_id) with a birth date has an age in each photo with a
date: exact with a full birth date (years, or months under 2), a range with only a year or a month ("11 or 12").
Shown by their name in the viewer, as a row of ages on Photos for one person, and on this day years ago.

A photo taken before someone in it was born is a sure mistake: a wrong date, or a wrong name (a parent named as
their child). before_birth() lists them, to check; nothing is changed by itself."""

import collections
import re

from . import tree

MONTHS_UNTIL = 2  # years: younger, an age in months (8 months)
_DATE = re.compile(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?$")


def parse_birth(text):
    """'1990-04-12', '1990-04' or '1990' (Gramps' dates as tree.sync keeps them): (year, month, day) with None
    for what is not known; None when there is no year. 'about 1990', 'before 1990' and the like: the year only."""
    text = (text or "").strip()
    found = _DATE.match(text)
    if found:
        year, month, day = int(found[1]), int(found[2]) if found[2] else None, int(found[3]) if found[3] else None
    else:
        loose = re.search(r"\b(\d{4})\b", text)
        if not loose:
            return None
        year, month, day = int(loose[1]), None, None
    if not 1800 <= year <= 2100:
        return None
    if month is not None and not 1 <= month <= 12:
        month, day = None, None
    if day is not None and not 1 <= day <= 31:
        day = None
    return year, month, day


def _years(birth, date):
    """Whole years from a full birth date to a date (y, m, d)."""
    return date[0] - birth[0] - ((date[1], date[2]) < (birth[1], birth[2]))


def age(birth, date):
    """How old someone born on birth (parse_birth) is on date (y, m, d): {lo, hi, months?} (lo == hi when sure;
    months when under MONTHS_UNTIL with a full birth date), or {before: True} when they were surely not born yet,
    or None when nothing can be said."""
    if not birth or not date:
        return None
    by, bm, bd = birth
    if bm and bd:
        if date < (by, bm, bd):
            return {"before": True}
        years = _years((by, bm, bd), date)
        out = {"lo": years, "hi": years}
        if years < MONTHS_UNTIL:
            out["months"] = (date[0] - by) * 12 + date[1] - bm - (date[2] < bd)
        return out
    if bm:
        if (date[0], date[1]) < (by, bm):
            return {"before": True}
        years = date[0] - by - (date[1] < bm)
        return {"lo": max(years - (date[1] == bm), 0), "hi": years}
    if date[0] < by:
        return {"before": True}
    years = date[0] - by
    return {"lo": max(years - 1, 0), "hi": years}


def say(found):
    """An age as shown by a name: '12', '11 or 12', '8 months', 'under a month', or '' when none."""
    if not found or found.get("before"):
        return ""
    if "months" in found:
        m = found["months"]
        return "under a month" if m < 1 else "1 month" if m == 1 else f"{m} months"
    lo, hi = found["lo"], found["hi"]
    return str(hi) if lo == hi else f"{lo} or {hi}"


def births(connection):
    """Each person named here and linked to the tree with a birth date: {person id: (year, month, day)}."""
    tree.ensure(connection)
    out = {}
    for pid, text in connection.execute("SELECT p.id, t.birth FROM people p JOIN tree_people t ON t.gramps_id = p.gramps_id "
                                        "WHERE p.gramps_id != '' AND t.birth != ''"):
        parsed = parse_birth(text)
        if parsed:
            out[pid] = parsed
    return out


def in_file(born, people_ids, date):
    """The ages of the people of one file on its date: {person id: age()}, only those with one."""
    out = {}
    for pid in people_ids:
        found = age(born.get(pid), date)
        if found:
            out[pid] = found
    return out


def of_person(born, pid, items, in_it):
    """The ages one person has in their photos: [{age, count}] by age (the higher of a range), and how many of their
    files have none (no date), and how many are before their birth. in_it: file id -> the people in it."""
    birth = born.get(pid)
    counts, none, before = collections.Counter(), 0, 0
    if not birth:
        return None
    for item in items:
        if pid not in in_it.get(item.id, ()):
            continue
        found = age(birth, item.date)
        if not found:
            none += 1
        elif found.get("before"):
            before += 1
        else:
            counts[found["hi"]] += 1
    return {"birth": "-".join(f"{v:02d}" if k else str(v) for k, v in enumerate(birth) if v),
            "sure": bool(birth[1] and birth[2]), "ages": [{"age": a, "count": n} for a, n in sorted(counts.items())],
            "no_date": none, "before_birth": before}


def with_age(born, pid, items, in_it, wanted):
    """The ids of one person's files at an age (the higher of a range, as of_person counts them)."""
    birth = born.get(pid)
    if not birth:
        return set()
    out = set()
    for item in items:
        if pid in in_it.get(item.id, ()):
            found = age(birth, item.date)
            if found and not found.get("before") and found["hi"] == wanted:
                out.add(item.id)
    return out


def before_birth(born, items, in_it):
    """The files that show someone before they were born: {person id: [file ids]}."""
    out = collections.defaultdict(list)
    for item in items:
        if not item.date:
            continue
        for pid in in_it.get(item.id, ()):
            found = age(born.get(pid), item.date)
            if found and found.get("before"):
                out[pid].append(item.id)
    return dict(out)


def this_day(born, items, in_it, month, day, today_year, most=12):
    """The photos and videos taken on this day (month, day) in the years before: [{year, ago, count, files (the
    ones with the most faces first, at most `most`), people: [{id, age}] the people in most of them}], the latest
    first."""
    years = collections.defaultdict(list)
    for item in items:
        if item.date and item.date[1] == month and item.date[2] == day and item.date[0] < today_year:
            years[item.date[0]].append(item)
    out = []
    for year in sorted(years, reverse=True):
        mine = sorted(years[year], key=lambda i: (-(i.faces or 0), i.kind != "photo", i.when or ""))
        seen = collections.Counter(p for i in mine for p in in_it.get(i.id, ()))
        people = []
        for pid, _ in seen.most_common(6):
            people.append({"id": pid, "age": say(age(born.get(pid), (year, month, day)))})
        out.append({"year": year, "ago": today_year - year, "count": len(mine), "files": [i.id for i in mine[:most]],
                    "people": people})
    return out
