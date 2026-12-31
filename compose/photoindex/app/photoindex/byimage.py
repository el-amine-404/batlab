"""The photo for the web's image search (Google Lens, Yandex, Bing, TinEye): sent by one's own browser, one engine a
click, to that engine's own upload form, or saved for one to drop on its page. photoindex never sends it itself: the engines
don't let a program search (they ask it if it is a robot), and a click is one's own choice of who gets the photo.

What the browser is given to send: the photo as one sees it, at most 1600 px, re-encoded with no tag (no GPS, no
camera, no date). Nothing else of the library goes with it."""

import io

from PIL import Image

LONG_SIDE = 1600
# Each engine: Google Lens and TinEye take a form posted to them (the photo in its field); Yandex and Bing upload
# through their pages' own scripts, so there the photo is saved and their page opened, to drop it in (tested
# 2026-12-31: their forms posted so gave "no result").
ENGINES = (
    {"name": "Google Lens", "how": "form", "action": "https://lens.google.com/v3/upload", "field": "encoded_image", "fields": {},
     "then": "https://www.google.com"},
    {"name": "Yandex", "how": "drop", "page": "https://yandex.com/images/"},
    {"name": "Bing", "how": "drop", "page": "https://www.bing.com/visualsearch"},
    {"name": "TinEye", "how": "form", "action": "https://tineye.com/search", "field": "image", "fields": {}},
)


def sites():
    """Where the page's forms may post (and be sent on to): each engine's site, for the page's policy."""
    out = set()
    for engine in ENGINES:
        if engine["how"] != "form":
            continue
        out.add("/".join(engine["action"].split("/")[:3]))
        if engine.get("then"):
            out.add(engine["then"])
    return sorted(out)


def prepared(data):
    """The picture to send: JPEG, at most 1600 px, with no tag (Pillow writes none unless given)."""
    with Image.open(io.BytesIO(data)) as image:
        image = image.convert("RGB")
    image.thumbnail((LONG_SIDE, LONG_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=88)
    return out.getvalue()
