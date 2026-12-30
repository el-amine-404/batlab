"""What a camera or phone is: its name as sold, a picture and its specs, for its page (Photos › a device).

The files name a device by its model code (samsung SM-A505F). Its name as sold comes from Google's list of
Android devices (supported_devices.csv, about 5 MB, fetched once a month: SM-A505F is the Galaxy A50); then
its Wikipedia page gives a picture and the specs of its infobox (released, chip, memory, cameras, battery…).
Only the device's name is sent. Each device is looked up once and kept (devices table), again after 90 days.
"""

import csv
import io
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from . import db, lookup

ANDROID_LIST = "https://storage.googleapis.com/play_public/supported_devices.csv"
MONTH, KEEP = 30 * 86400, 90 * 86400
VERSION = 2  # what was kept before is looked up again
SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    camera  TEXT PRIMARY KEY,   -- as the files say it: make and model
    data    TEXT NOT NULL,      -- JSON: name, brand, about, picture, url, specs
    at      REAL NOT NULL
);
"""
# The infobox fields shown, in this order, with their labels (phones, then cameras).
FIELDS = [("released", "Released"), ("first_release", "Released"), ("os", "Software"), ("soc", "Chip"), ("cpu", "Processor"),
          ("gpu", "Graphics"), ("memory", "Memory"), ("storage", "Storage"), ("memory_card", "Memory card"),
          ("display", "Screen"), ("rear_camera", "Back camera"), ("front_camera", "Front camera"),
          ("sensor", "Sensor"), ("sensor_type", "Sensor"), ("sensor_size", "Sensor size"), ("maxres", "Picture size"),
          ("lens", "Lens"), ("lens_mount", "Lens mount"), ("focal_length", "Focal length"), ("zoom", "Zoom"),
          ("iso", "ISO"), ("video", "Video"), ("battery", "Battery"), ("weight", "Weight"), ("dimensions", "Size"),
          ("networks", "Networks"), ("connectivity", "Connectivity"), ("predecessor", "Came after"), ("successor", "Followed by")]
_names, _names_lock = {"at": 0.0, "by": {}}, threading.Lock()


class Unreachable(lookup.Unreachable):
    pass


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)


def split(camera):
    """samsung SM-A505F → (samsung, SM-A505F); a model alone stays one."""
    parts = str(camera or "").split(None, 1)
    return (parts[0], parts[1]) if len(parts) == 2 else ("", parts[0] if parts else "")


def _android(folder, fetch=None):
    """Google's list, as {model code (upper case): (brand, name)}: read from the copy kept, fetched again a
    month after."""
    path = os.path.join(folder, "supported_devices.csv")
    with _names_lock:
        if _names["by"] and time.time() - _names["at"] < 3600:
            return _names["by"]
        if not os.path.exists(path) or time.time() - os.path.getmtime(path) > MONTH:
            try:
                data = (fetch or _fetch)(ANDROID_LIST)
                os.makedirs(folder, exist_ok=True)
                with open(path + ".new", "wb") as out:
                    out.write(data)
                os.replace(path + ".new", path)
            except (OSError, urllib.error.URLError):
                if not os.path.exists(path):
                    return {}
        with open(path, "rb") as f:
            raw = f.read()
        text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "replace")
        by = {}
        for row in csv.reader(io.StringIO(text)):
            if len(row) >= 4 and row[1] and row[3]:
                by.setdefault(row[3].strip().upper(), (row[0].strip(), row[1].strip()))
        _names.update(at=time.time(), by=by)
        return by


def _fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": lookup.AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read(20_000_000)


def sold_as(camera, folder, fetch=None):
    """(brand, name as sold) of a device: Samsung Galaxy A50 for samsung SM-A505F; the make and model as the
    files say them when the list doesn't know it."""
    make, model = split(camera)
    by = _android(folder, fetch)
    code = model.upper()
    hit = by.get(code) or by.get(code.split("/")[0])
    if hit:
        return hit[0] or make.capitalize(), hit[1]
    make_word = make.split()[0].capitalize() if make else ""
    if make_word and model.lower().startswith(make.lower()):  # Canon Canon EOS 5DS R
        model = model[len(make):].strip()
    return make_word, model


# ---- the Wikipedia page ----------------------------------------------------------------------------------------

def _infobox(text):
    start = re.search(r"\{\{\s*Infobox", text, re.I)
    if not start:
        return ""
    depth, i = 0, start.start()
    while i < len(text) - 1:
        pair = text[i:i + 2]
        if pair == "{{":
            depth += 1
            i += 2
        elif pair == "}}":
            depth -= 1
            i += 2
            if depth == 0:
                return text[start.start():i]
        else:
            i += 1
    return text[start.start():]


def clean(value):
    """Wiki markup as plain words: {{convert|163|mm|in}} → 163 mm, [[Android 11]] → Android 11, <br> → ; ."""
    v = re.sub(r"<!--.*?-->", "", value, flags=re.S)
    v = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", v, flags=re.S | re.I)
    v = re.sub(r"\{\{\s*convert\s*\|\s*([\d.,]+)\s*\|\s*([^|}]+)[^}]*\}\}", r"\1 \2", v, flags=re.I)
    v = re.sub(r"\{\{\s*(?:start date(?: and age)?|release date(?: and age)?|film date|end date)\s*\|\s*(?:df=\w+\|)?(\d{4})(?:\|(\d{1,2}))?(?:\|(\d{1,2}))?[^}]*\}\}",
               lambda m: "-".join(x.zfill(2) if i else x for i, x in enumerate(g for g in m.groups() if g)), v, flags=re.I)
    v = re.sub(r"\{\{\s*(?:nowrap|small|url|plainlist|unbulleted list|ubl|flatlist|hlist)\s*\|(.*?)\}\}", lambda m: m[1].replace("|", "; "), v, flags=re.I | re.S)
    v = re.sub(r"\{\{!\}\}", "|", v)
    for _ in range(3):
        v = re.sub(r"\{\{[^{}]*\}\}", "", v)
    v = re.sub(r"\[\[(?:File|Image):[^\]]*\]\]", "", v, flags=re.I)
    v = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", v)
    v = re.sub(r"\[\[([^\]]*)\]\]", r"\1", v)
    v = re.sub(r"\[https?://\S+ ([^\]]+)\]", r"\1", v)
    v = re.sub(r"<br\s*/?>|\n\s*\*", "; ", v, flags=re.I)
    v = re.sub(r"<[^>]+>", "", v)
    v = v.replace("'''", "").replace("''", "").replace("&nbsp;", " ").replace("&thinsp;", "")
    v = re.sub(r"\s*;\s*(;\s*)*", "; ", v)
    return " ".join(v.split()).strip(" ;,")


def specs(wikitext):
    """[{label, value}] of a page's infobox, the fields of FIELDS that have something."""
    box = _infobox(wikitext)
    fields, key = {}, None
    for line in box.split("\n"):
        m = re.match(r"\s*\|\s*([\w ]+?)\s*=(.*)", line)
        if m:
            key = m[1].strip().lower().replace(" ", "_")
            fields[key] = m[2]
        elif key and not line.strip().startswith("}}"):
            fields[key] += "\n" + line
    out, seen = [], set()
    for key, label in FIELDS:
        value = clean(fields.get(key, ""))
        if value and label not in seen:
            seen.add(label)
            out.append({"label": label, "value": value[:400]})
    return out


def _page(title, get):
    data = get(lookup.WIKIPEDIA, {"action": "query", "format": "json", "formatversion": "2", "titles": title, "redirects": "1",
                                  "prop": "revisions|pageimages|description|info", "rvprop": "content", "rvslots": "main",
                                  "rvsection": "0", "piprop": "thumbnail", "pithumbsize": "400", "inprop": "url"})
    pages = (data.get("query") or {}).get("pages") or []
    page = pages[0] if pages else {}
    if page.get("missing") or "revisions" not in page:
        return None
    return page


def _find(name, get):
    """The Wikipedia page of a device: its name as the title, else the best result of a search."""
    page = _page(name, get)
    if page and "may refer to" not in (page.get("description") or "").lower():
        return page
    data = get(lookup.WIKIPEDIA, {"action": "query", "format": "json", "formatversion": "2", "list": "search",
                                  "srsearch": name, "srlimit": "3", "srprop": ""})
    want = set(lookup._words(name))
    numbered = {w for w in want if any(c.isdigit() for c in w)}
    for hit in (data.get("query") or {}).get("search") or []:
        words = set(lookup._words(hit["title"]))
        if want and len(want & words) >= max(1, len(want) - 1) and numbered <= words:
            page = _page(hit["title"], get)
            if page:
                return page
    return None


def page_hint(camera):
    """The Wikipedia page of a device known under another name (ASUS K012: Asus Fonepad), as HAND says."""
    by_hand(camera)
    found = _hand.get(key(camera)) or {}
    return (found.get("page"), found.get("name")) if found.get("page") and "specs" not in found else (None, None)


def look_up(camera, folder, get=None, fetch=None):
    """{name, brand, about, picture, url, specs, found}: found false when no page was found (the name only)."""
    get = get or lookup._get
    brand, name = sold_as(camera, folder, fetch)
    hint, hinted = page_hint(camera)
    if hint:
        page = _page(hint, get)
        if page:
            text = page["revisions"][0]["slots"]["main"]["content"]
            return {"name": hinted or page["title"], "page": page["title"], "series": False, "brand": brand,
                    "about": page.get("description") or "", "url": page.get("fullurl") or "", "found": True,
                    "picture": lookup._picture((page.get("thumbnail") or {}).get("source")), "specs": specs(text)}
    full = name if not brand or name.lower().startswith(brand.lower()) or name.lower().startswith("iphone") else f"{brand} {name}"
    tries = [full]
    make, model = split(camera)
    for part in model.split("/"):  # Samsung WB600 / VLUU WB600 / SAMSUNG WB610: each name
        part = part.strip()
        if part and part.lower() != model.lower():
            tries.append(part if part.lower().startswith((brand or make).lower()) else f"{brand or make.capitalize()} {part}")
    page = None
    for name_ in dict.fromkeys(tries):
        page = _find(name_, get)
        if page:
            break
    if not page:
        return {"name": full, "page": "", "series": False, "brand": brand, "about": "", "picture": None, "url": "", "specs": [], "found": False}
    text = page["revisions"][0]["slots"]["main"]["content"]
    title = re.sub(r"^I(Phone|Pad|Pod)", lambda m: "i" + m[1], page["title"])
    # A page on a line of them (Nikon Coolpix for the Coolpix A100): the model's own words, with a number,
    # missing from the title. The iPhone 16 Pro's page for the Pro Max is its own.
    missing = [w for w in lookup._words(full) if w not in set(lookup._words(title))]
    return {"name": full, "page": title, "series": any(c.isdigit() for w in missing for c in w),
            "brand": brand, "about": page.get("description") or "",
            "picture": lookup._picture((page.get("thumbnail") or {}).get("source")), "url": page.get("fullurl") or "",
            "specs": specs(text), "found": True}


HAND = os.path.join(os.path.dirname(__file__), "data", "devices.json")
_hand = {}


def key(camera):
    """samsung SM-A505F, Canon Canon EOS 5DS R → samsung sm-a505f, canon eos 5ds r: how a device is found."""
    words = str(camera or "").lower().split()
    return " ".join(w for k, w in enumerate(words) if not k or w != words[k - 1])


def by_hand(camera):
    """The devices no list or page knows (old phones, small cameras), written here from the maker's and other
    pages (each says which): {name, about, picture, url, specs, sources} or None."""
    if not _hand and os.path.exists(HAND):
        with open(HAND, encoding="utf-8") as f:
            _hand.update({key(k): v for k, v in json.load(f).items()})
    found = _hand.get(key(camera))
    if not found or "specs" not in found:  # none, or only its Wikipedia page's name (look_up reads it)
        return None
    picture = found.get("picture")
    return {"page": "", "series": False, "brand": "", "found": True, "about": "", "url": "", "specs": [], **found,
            "picture": lookup._picture(picture) if picture and picture.startswith("https://upload.wikimedia.org/") else None,
            "by_hand": True}


def device(connection, camera, folder, get=None, fetch=None):
    """A device's page: written by hand when it is in HAND, else from what was kept, looked up when not yet
    (or 90 days after)."""
    ensure(connection)
    camera = " ".join(str(camera or "").split())[:120]
    hand = by_hand(camera)
    if hand:
        return hand
    row = connection.execute("SELECT data, at FROM devices WHERE camera = ?", (camera,)).fetchone()
    kept = json.loads(row[0]) if row else None
    if kept and kept.get("v") == VERSION and time.time() - row[1] < KEEP:
        return kept
    try:
        data = {**look_up(camera, folder, get, fetch), "v": VERSION}
    except lookup.Unreachable:
        if kept:
            return kept
        raise
    with db.transaction(connection):
        connection.execute("INSERT INTO devices (camera, data, at) VALUES (?, ?, ?) ON CONFLICT(camera) DO UPDATE SET "
                           "data = excluded.data, at = excluded.at", (camera, json.dumps(data), time.time()))
    return data
