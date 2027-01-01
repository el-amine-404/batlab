"""What to do next (the To do page, #/todo): every task left, each with how many, what it gives, where to do it,
and how far the library is with it, ranked so the first ones do the most for the least work.

Ranked by kind, then size: first what one press does for many and is sure (the sure dates and places, copies that
are the same photo, the trash to empty); then what needs an eye and gives the most (the biggest groups of faces
of no one, the videos someone is likely in, the places found); then the long ones (bursts, look-alikes, places to
check one by one). Only counts are read here, from what the pages already keep (web.py, GET /todo)."""

SURE, EYE, LONG = "sure", "eye", "long"
KINDS = {SURE: "Quick and sure", EYE: "Needs your eye", LONG: "Takes a while"}
ORDER = {SURE: 0, EYE: 1, LONG: 2}


def _pct(done, total):
    """Rounded, but under 100 until all are done (24,495 of 24,501 is not all)."""
    if not total:
        return 100.0
    return round(100 * done / total, 1) if done >= total else min(round(100 * done / total, 1), 99.9)


def _gain(label, done, total, more):
    """How far the library is, and how far once this task is done: {label, done, total, pct, after}."""
    return {"label": label, "done": done, "total": total, "pct": _pct(done, total), "after": _pct(min(done + more, total), total)}


def _plural(n, one, many=None):
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def tasks(counts):
    """counts: what each page keeps (see web.py's todo_counts); a source missing is left out. -> [task], ranked:
    {key, kind, title, about, count, href, action, progress: {label, done, total, pct} or None, faces: [...]}."""
    out = []
    add = out.append
    gaps = counts.get("gaps")
    if gaps:
        cover = counts.get("coverage", {})
        for what, href, word, words, have in (("dates", "#/fill", "date", "dates", "date"), ("places", "#/fill?tab=places", "place", "places", "gps")):
            levels = gaps[what]
            sure = levels.get("sure", 0) + levels.get("likely", 0)
            done, total = cover.get(have, (0, 0))
            label = "Dated" if what == "dates" else "With a place"
            if sure:
                add({"key": f"fill-{what}", "kind": SURE, "title": f"Set {_plural(sure, word, words)} worked out from the files round them",
                     "about": f"Tried on the library: right {'every time' if what == 'dates' else '97 to 99.5 % of the time'}. "
                              "Pick the ones that are right, then one press.", "count": sure, "href": href, "action": "Check and set",
                     "progress": _gain(label, done, total, sure)})
            if levels.get("check"):
                add({"key": f"fill-{what}-check", "kind": LONG, "title": f"Check {_plural(levels['check'], word, words)} that may be right",
                     "about": "Worked out from photos further away in time: right about half the time, so each is looked at.",
                     "count": levels["check"], "href": href, "action": "Check them", "progress": _gain(label, done, total, levels["check"])})
    dupes = {t["tab"]: t for t in counts.get("dupes", [])}
    if dupes.get("exact", {}).get("open"):
        t = dupes["exact"]
        add({"key": "dupes-exact", "kind": SURE, "title": f"Keep one of {_plural(t['open'], 'photo')} saved more than once",
             "about": "The same photo taken at the same second: the best copy is picked for you.", "count": t["open"],
             "href": "#/duplicates?tab=exact", "action": "Look and keep one", "progress": None})
    trash = counts.get("trash")
    if trash and trash.get("files"):
        add({"key": "trash", "kind": SURE, "title": f"Empty the trash: {_plural(trash['files'], 'file')}, {trash['size']}",
             "about": "Restore any first if one went in by mistake.", "count": trash["files"], "href": "#/trash", "action": "Open the trash", "progress": None})
    tidy = counts.get("names_tidy", 0)
    if tidy:
        add({"key": "names", "kind": SURE, "title": f"Write {_plural(tidy, 'name')} the usual way",
             "about": "Capitals where they go (lina el amrani: Lina El Amrani), all at once.", "count": tidy, "href": "#/people", "action": "Tidy the names",
             "progress": None})
    faces = counts.get("faces")
    if faces:
        groups = faces.get("groups", [])
        if groups:
            biggest = groups[:3]
            add({"key": "faces-groups", "kind": EYE, "title": f"Say who {_plural(len(groups), 'group')} of faces are",
                 "about": f"The same person's faces, grouped, no one named. The biggest has {_plural(biggest[0]['faces'], 'face')}: "
                          "a name there names them all.", "count": len(groups), "href": f"#/people/{biggest[0]['key']}", "action": "Start with the biggest",
                 "progress": _gain("Faces named", faces["named"], faces["faces"], sum(g["faces"] for g in groups)), "faces": biggest})
        if faces.get("suggested"):
            add({"key": "faces-suggested", "kind": EYE, "title": f"Check {_plural(faces['suggested'], 'face')} suggested for someone",
                 "about": "Faces that look like someone named: yes or no.", "count": faces["suggested"], "href": "#/people", "action": "Check them",
                 "progress": _gain("Faces named", faces["named"], faces["faces"], faces["suggested"])})
    if counts.get("maybes"):
        add({"key": "maybes", "kind": EYE, "title": f"Say which of {_plural(counts['maybes'], 'picture')} are faces",
             "about": "The face finder wasn't sure: small or turned faces, kept aside to ask.", "count": counts["maybes"], "href": "#/people/maybe", "action": "Answer them", "progress": None})
    videos = counts.get("videos", [])
    if videos:
        total = sum(v["videos"] for v in videos)
        first = videos[0]
        add({"key": "videos", "kind": EYE, "title": f"Say who is in {_plural(total, 'video')}",
             "about": f"Someone named is likely in each, from the faces seen in it. {first['name']}: {_plural(first['videos'], 'video')}.",
             "count": total, "href": f"#/people/{first['key']}", "action": f"Start with {first['name']}", "progress": None,
             "faces": videos[:3]})
    found = counts.get("found", 0)
    if found:
        add({"key": "places-found", "kind": EYE, "title": f"Name {_plural(found, 'place')} where many photos were taken",
             "about": "Spots with photos and no place of yours near: a name there puts all their photos in it.", "count": found,
             "href": "#/my-places?tab=found", "action": "Name them", "progress": None})
    tree = counts.get("tree")
    if tree:
        if tree.get("missing"):
            add({"key": "tree-missing", "kind": EYE, "title": f"Link {_plural(tree['missing'], 'person', 'people')} named here to the family tree",
                 "about": "Named in photos, no one in the tree yet: link them or add them.", "count": tree["missing"], "href": "#/tree",
                 "action": "Link them", "progress": None})
        if tree.get("checks"):
            add({"key": "tree-checks", "kind": EYE, "title": f"Look at {_plural(tree['checks'], 'thing')} the family tree may have wrong",
                 "about": "A family name missing, dates that can't both be right.", "count": tree["checks"], "href": "#/tree", "action": "Look at them",
                 "progress": None})
    early = counts.get("before_birth")
    if early and early.get("files"):
        add({"key": "before_birth", "kind": EYE, "title": f"{_plural(early['files'], 'photo')} show someone before they were born",
             "about": "A wrong date, or a wrong name (a parent named as their child): the tree's birth date says it can't be. "
                      "Fix the date or the name.",
             "count": early["files"], "href": "#/photos?ids=" + ",".join(str(i) for i in early["ids"][:300]), "action": "See them",
             "progress": None})
    write = counts.get("write")
    if write and write.get("files"):
        stop = write.get("stop", 0)
        add({"key": "write", "kind": EYE, "title": f"See what step 7 will write into {_plural(write['files'], 'file')}",
             "about": ("Something stops it first: " if stop else "Names, places, turns and moves, folder by folder, before anything is written. ")
                      + (f"{_plural(stop, 'thing')} to fix." if stop else "It runs only when you say so."),
             "count": write["files"], "href": "#/write", "action": "See it", "progress": None})
    for tab, title, about in (("copies", "Look at {n} that are probably copies", "Look the same, no time to compare: look before choosing."),
                              ("videos", "Keep one of {n} saved more than once", "Often one re-encoded smaller by a messaging app."),
                              ("overlap", "Look at {n} that overlap", "Part of one is in the other: a cut, or joined from others.")):
        t = dupes.get(tab)
        if t and t.get("open"):
            add({"key": f"dupes-{tab}", "kind": EYE, "title": title.format(n=_plural(t["open"], "video" if tab != "copies" else "photo")),
                 "about": about, "count": t["open"], "href": f"#/duplicates?tab={tab}", "action": "Look at them", "progress": None})
    for tab, title, about in (("bursts", "Keep the best of {n}", "Photos taken within a minute that look the same."),
                              ("lookalikes", "Look at {n} of photos that look alike", "Taken at other times: a print photographed twice.")):
        t = dupes.get(tab)
        if t and t.get("open"):
            add({"key": f"dupes-{tab}", "kind": LONG, "title": title.format(n=_plural(t["open"], "burst" if tab == "bursts" else "group")),
                 "about": about, "count": t["open"], "href": f"#/duplicates?tab={tab}", "action": "Look at them", "progress": None})
    cover = counts.get("coverage", {})
    placeless = counts.get("placeless_folders")
    if placeless:
        done, total = cover.get("gps", (0, 0))
        add({"key": "places-folders", "kind": LONG,
             "title": f"Give a place to {_plural(placeless['files'], 'photo')} in {_plural(placeless['folders'], 'folder')} where none has one",
             "about": "Each folder comes with what is known of where it was (a place of yours, the other folders beside it, "
                      "the town it is named after, your home then): look, then one press a folder.",
             "count": placeless["files"], "href": "#/fill?tab=folders", "action": "Start with the likely ones",
             "progress": _gain("With a place", done, total, placeless["files"])})
    out.sort(key=lambda t: ORDER[t["kind"]])  # stable: within a kind, in the order above
    return out


def summary(counts):
    """How far the library is: [{key, label, done, total, pct}], for the page's head."""
    cover = counts.get("coverage", {})
    out = []
    for key, label in (("date", "Dated"), ("gps", "With a place")):
        if key in cover:
            done, total = cover[key]
            out.append({"key": key, "label": label, "done": done, "total": total, "pct": _pct(done, total)})
    faces = counts.get("faces")
    if faces:
        out.append({"key": "faces", "label": "Faces named", "done": faces["named"], "total": faces["faces"], "pct": _pct(faces["named"], faces["faces"])})
    tree = counts.get("tree")
    if tree and tree.get("people"):
        linked = tree["people"] - tree.get("missing", 0)
        out.append({"key": "tree", "label": "People in the tree", "done": linked, "total": tree["people"], "pct": _pct(linked, tree["people"])})
    return out
