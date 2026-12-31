"""The Photos page's one search box: what is typed matched against folders, people and the places shown, each
with how many photos, while it is typed (GET /search/suggest), and against each file's folder and name.

Typed words and the names are compared in one form (norm): small letters, no accents, and _ - . / as spaces, so
"cap testel", "Cap_Testel" and "CAP-TESTEL" are one. A word typed matches the start of a word (cap: CAP_TESTEL,
not esCAPe), else anywhere in it, ranked lower. The folder a file is shown in is the one it is to go to
(fixes.move_set) until step 7 moves it, as on the rest of the page."""

import os
import re
import unicodedata

_SEPARATORS = re.compile(r"[^0-9a-z]+")


def norm(text):
    """Small letters without accents, every other sign a space: what a search compares."""
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(_SEPARATORS.sub(" ", plain).split())


def words_of(typed):
    return norm(typed).split()[:8]


def item_text(item):
    """A file as searched: the folder it is shown in, and its name."""
    return norm(f"{item.folder}/{os.path.basename(item.path)}")


def score(words, text):
    """3 every word starts a word of text (the first one too), 2 every word starts a word, 1 every word is in it,
    0 not every word is."""
    if not words:
        return 0
    tokens = text.split()
    starts = [any(t.startswith(w) for t in tokens) for w in words]
    if all(starts):
        return 3 if tokens and tokens[0].startswith(words[0]) else 2
    return 1 if all(w in text for w in words) else 0


def matches(words, text):
    return all(w in text for w in words)


class Index:
    """What the box suggests from: every folder (with the files in it and under it), made once per snapshot."""

    def __init__(self, snap):
        deep = {}
        for item in snap.items:
            parts = item.folder.split("/") if item.folder else []
            for i in range(1, len(parts) + 1):
                path = "/".join(parts[:i])
                deep[path] = deep.get(path, 0) + 1
        self.folders = [(path, path.rsplit("/", 1)[-1], n, norm(path.rsplit("/", 1)[-1])) for path, n in deep.items()]
        self.texts = [(item, item.search_text()) for item in snap.items]


def suggest(index, typed, folder="", people=(), places=(), most=6):
    """{words, here (files matching in the folder, None outside one), everywhere, folders, people, places}."""
    words = words_of(typed)
    if not words:
        return {"words": "", "here": None, "everywhere": 0, "folders": [], "people": [], "places": []}
    inside = folder.strip("/") + "/" if folder else ""
    everywhere = here = 0
    for item, text in index.texts:
        if matches(words, text):
            everywhere += 1
            if inside and (item.folder + "/").startswith(inside):
                here += 1

    def best(rows, text_of, key):
        found = [(score(words, text_of(r)), r) for r in rows]
        found = [(s, r) for s, r in found if s]
        found.sort(key=lambda sr: (-sr[0], key(sr[1])))
        return [r for _, r in found[:most]]

    folders = best(index.folders, lambda f: f[3], lambda f: (-f[2], f[0]))
    return {"words": " ".join(words), "here": here if folder else None, "everywhere": everywhere,
            "folders": [{"path": p, "name": name, "files": n} for p, name, n, _ in folders],
            "people": best(people, lambda p: norm(p["name"]), lambda p: p.get("rank", 0))[:4],
            "places": best(places, lambda p: norm(f"{p['name']} {p.get('city') or ''}"), lambda p: (-p["photos"], p["name"]))[:4]}
