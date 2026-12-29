"""Where someone is on the web: their Instagram, Facebook, LinkedIn, their own site. Only the addresses are kept,
with what each one is (worked out from the address when it is saved: the page draws its icon) and the name it
shows (@name). Nothing is ever asked of those sites: a link opens in a new tab when clicked, and only then.

As schema.org has it, these are a Person's sameAs. Every change is in the history (people.py)."""

import re
import urllib.parse

from . import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS person_links (
    person_id   INTEGER NOT NULL,
    url         TEXT NOT NULL,             -- as given, made https:// when no scheme was typed
    kind        TEXT NOT NULL,             -- KINDS
    handle      TEXT NOT NULL DEFAULT '',  -- the name in it: @name, in/name
    label       TEXT NOT NULL DEFAULT '',  -- as said (My blog), or ''
    position    INTEGER NOT NULL DEFAULT 0,
    at          TEXT NOT NULL,
    by_whom     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (person_id, url)
);
"""
KINDS = {"instagram": "Instagram", "facebook": "Facebook", "linkedin": "LinkedIn", "x": "X (Twitter)",
         "tiktok": "TikTok", "youtube": "YouTube", "github": "GitHub", "whatsapp": "WhatsApp", "telegram": "Telegram",
         "snapchat": "Snapchat", "threads": "Threads", "pinterest": "Pinterest", "website": "Website"}
# The site each address is on, by its domain (and the domains under it: m.facebook.com, fr.linkedin.com).
HOSTS = {"instagram.com": "instagram", "instagr.am": "instagram", "facebook.com": "facebook", "fb.com": "facebook",
         "fb.me": "facebook", "linkedin.com": "linkedin", "lnkd.in": "linkedin", "x.com": "x", "twitter.com": "x",
         "tiktok.com": "tiktok", "youtube.com": "youtube", "youtu.be": "youtube", "github.com": "github",
         "wa.me": "whatsapp", "whatsapp.com": "whatsapp", "t.me": "telegram", "telegram.me": "telegram",
         "snapchat.com": "snapchat", "threads.net": "threads", "threads.com": "threads", "pinterest.com": "pinterest"}
# Path words that are a page of the site, not someone's name.
NOT_NAMES = {"", "profile.php", "people", "pages", "p", "reel", "reels", "stories", "watch", "channel", "c", "user",
             "add", "share", "groups", "events", "explore", "home", "login", "search", "intent", "hashtag"}
MOST = 20


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)


def kind_of(host):
    host = host.lower().removeprefix("www.")
    for known, kind in HOSTS.items():
        if host == known or host.endswith("." + known):
            return kind
    return "website"


def read(text):
    """What an address is: {url, kind, handle}. Refused (ValueError) when it isn't a web address."""
    text = str(text or "").strip()
    if not text or len(text) > 500 or any(c.isspace() for c in text):
        raise ValueError("A web address, such as https://www.instagram.com/name (at most 500 characters).")
    if not re.match(r"^[a-z][a-z0-9+.-]*://", text, re.I):
        text = "https://" + text
    parts = urllib.parse.urlsplit(text)
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("http", "https") or "." not in host or host.endswith("."):
        raise ValueError("A web address, such as https://www.instagram.com/name.")
    kind = kind_of(host)
    words = [urllib.parse.unquote(w) for w in parts.path.split("/") if w]
    handle = ""
    if kind == "linkedin" and len(words) >= 2 and words[0] in ("in", "company", "school"):
        handle = words[1] if words[0] == "in" else f"{words[0]}/{words[1]}"
    elif kind == "facebook" and words[:1] == ["profile.php"]:
        handle = ""
    elif kind == "youtube" and words and words[0].startswith("@"):
        handle = words[0]
    elif kind == "whatsapp":
        handle = ""  # a phone number: not shown
    elif kind != "website" and words and words[0].lower() not in NOT_NAMES:
        handle = words[0] if words[0].startswith("@") else "@" + words[0]
        if kind == "github":
            handle = words[0]
    return {"url": urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, parts.query, "")),
            "kind": kind, "handle": handle[:80]}


def check(text):
    """What an address is, before it is kept, worked out here (the site itself is not asked, so it learns
    nothing): {ok, url, kind, site, handle, problem}. problem: why it may not be their page."""
    try:
        found = read(text)
    except ValueError as e:
        return {"ok": False, "problem": str(e)}
    problem = ""
    if found["kind"] not in ("website", "whatsapp", "facebook") and not found["handle"]:
        problem = f"No name in this address: it opens {KINDS[found['kind']]} itself, not their page."
    return {"ok": True, **found, "site": KINDS[found["kind"]], "problem": problem}


def of_person(connection, pid):
    ensure(connection)
    return [{**dict(r), "site": KINDS[r["kind"]]} for r in connection.execute(
        "SELECT url, kind, handle, label FROM person_links WHERE person_id = ? ORDER BY position, url", (int(pid),))]


# ---- the history's part ------------------------------------------------------------------------------------


def snap_people(connection, people):
    from .people import _rows
    ensure(connection)
    return {"links": sorted(_rows(connection, "SELECT person_id, url, kind, handle, label, position, at, by_whom "
                                              "FROM person_links WHERE person_id IN ({})", list(people)))}


def same_people(now, then):
    if "links" not in then:
        return True
    return sorted(tuple(r[:6]) for r in now.get("links", [])) == sorted(tuple(r[:6]) for r in then["links"])


def put_back_people(connection, before, people):
    if "links" not in before:
        return
    connection.executemany("DELETE FROM person_links WHERE person_id = ?", [(int(p),) for p in people])
    connection.executemany("INSERT OR REPLACE INTO person_links (person_id, url, kind, handle, label, position, at, by_whom) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", before["links"])


def move(connection, source, target):
    connection.execute("UPDATE OR IGNORE person_links SET person_id = ? WHERE person_id = ?", (int(target), int(source)))
    connection.execute("DELETE FROM person_links WHERE person_id = ?", (int(source),))


def set_for(connection, key, wanted, by):
    """Exactly these links: wanted = [{url, label}], in this order. One change in the history."""
    from . import people as P
    ensure(connection)
    if len(wanted) > MOST:
        raise P.Refused(f"At most {MOST} links.")
    rows, seen = [], set()
    for i, w in enumerate(wanted):
        try:
            found = read(w.get("url"))
        except ValueError as error:
            raise P.Refused(str(error)) from error
        if found["url"] in seen:
            continue
        seen.add(found["url"])
        label = " ".join(str(w.get("label") or "").split())
        if len(label) > 80:
            raise P.Refused("A link's name: at most 80 characters.")
        rows.append((found["url"], found["kind"], found["handle"], label, i))
    with db.transaction(connection):
        people, faces = P._scope(connection, [key])
        before = P._snap(connection, people, faces)
        pid = P._person_for(connection, key, by)
        had = [tuple(r) for r in connection.execute(
            "SELECT url, kind, handle, label, position FROM person_links WHERE person_id = ? ORDER BY position", (pid,))]
        if had != rows:
            now = db.now()
            connection.execute("DELETE FROM person_links WHERE person_id = ?", (pid,))
            connection.executemany("INSERT INTO person_links (person_id, url, kind, handle, label, position, at, by_whom) "
                                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [(pid, *r, now, by) for r in rows])
        name = connection.execute("SELECT name FROM people WHERE id = ?", (pid,)).fetchone()["name"] or "Someone not named"
        sites = ", ".join(dict.fromkeys(KINDS[r[1]] for r in rows)) or "no links"
        return P._record(connection, f"{name} on the web: {sites}", by, people, faces, before, key=f"p{pid}")
