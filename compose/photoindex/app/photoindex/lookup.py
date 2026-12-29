"""Known places looked up on the web, to name a place shown right (Eiffel Tower, not "eifel tower"): Wikipedia's
search (it corrects spelling), then Wikidata for the picked one's town, country and point.

Only what was typed is sent (the words, and a town or country if given): never a photo, its GPS or a name of
someone. Asked on request only (a button), answers kept an hour. Pictures come through here too (the page
loads its own pictures only), from Wikimedia's picture server only."""

import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

AGENT = "photoindex/1.0 (self-hosted photo index)"
WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
WIKIDATA = "https://www.wikidata.org/w/api.php"
PICTURES = {"upload.wikimedia.org", "thumb.wikimedia.org"}
TIMEOUT = 8
KEEP = 3600
# What a town is on Wikidata (instance of): city, town, village, commune of France, municipality, big city,
# capital, metropolis, million city, comune of Italy, municipality of Spain, Germany, Belgium, urban commune.
TOWNS = {"Q515", "Q3957", "Q532", "Q484170", "Q15284", "Q1549591", "Q5119", "Q200250", "Q1637706", "Q747074",
         "Q2074737", "Q262166", "Q493522", "Q1093829", "Q7930989", "Q1840161", "Q2989398", "Q3184121"}
COUNTRIES = {"Q6256", "Q3624078", "Q7275", "Q3024240"}


class Unreachable(RuntimeError):
    pass


_kept, _lock = {}, threading.Lock()


def _get(url, params):
    key = url + "?" + urllib.parse.urlencode(sorted(params.items()))
    with _lock:
        hit = _kept.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
    request = urllib.request.Request(key, headers={"User-Agent": AGENT, "Accept": "application/json"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                data = json.loads(response.read(2_000_000))
            break
        except urllib.error.HTTPError as error:  # too many at once: once more, after the wait it asks (at most 3 s)
            if error.code != 429 or attempt:
                raise Unreachable(f"Wikipedia didn't answer just now ({error.code}): try again in a moment.") from error
            try:
                wait = float(error.headers.get("Retry-After") or 1)
            except ValueError:
                wait = 1
            time.sleep(min(max(wait, 0.5), 3))
        except (OSError, ValueError) as error:
            raise Unreachable(f"Wikipedia can't be reached just now ({error.__class__.__name__}).") from error
    with _lock:
        if len(_kept) > 500:
            _kept.clear()
        _kept[key] = (time.time() + KEEP, data)
    return data


def _picture(url):
    """The page's address for a Wikimedia picture: through photoindex (without Wikipedia's tracking words)."""
    url = url.split("?", 1)[0] if url else url
    return f"/api/v1/shown/picture?u={urllib.parse.quote(url, safe='')}" if url else None


def search(text, city="", country="", get=_get):
    """Known places for what was typed: [{qid, name, about, picture, lat, lon, url}], with a better spelling
    when Wikipedia has one. Only pages with a point on the map: places, not films or races of the same name."""
    words = " ".join(" ".join(str(x or "").split()) for x in (text, city, country)).strip()[:200]
    if not words:
        return {"suggestion": "", "found": []}
    data = get(WIKIPEDIA, {
        "action": "query", "format": "json", "formatversion": "2", "generator": "search", "gsrsearch": words,
        "gsrlimit": "12", "prop": "pageimages|description|coordinates|pageprops|info", "piprop": "thumbnail",
        "pithumbsize": "160", "ppprop": "wikibase_item", "inprop": "url", "list": "search", "srsearch": words,
        "srlimit": "1", "srinfo": "suggestion", "srprop": ""})
    query = data.get("query") or {}
    suggestion = (query.get("searchinfo") or {}).get("suggestion") or ""
    pages = sorted(query.get("pages") or [], key=lambda p: p.get("index", 99))
    if suggestion and suggestion.lower() != words.lower():  # the better spelling's places first
        better = get(WIKIPEDIA, {
            "action": "query", "format": "json", "formatversion": "2", "generator": "search", "gsrsearch": suggestion,
            "gsrlimit": "8", "prop": "pageimages|description|coordinates|pageprops|info", "piprop": "thumbnail",
            "pithumbsize": "160", "ppprop": "wikibase_item", "inprop": "url"})
        pages = sorted((better.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 99)) + pages
    found, seen = [], set()
    for page in pages:
        point = (page.get("coordinates") or [None])[0]
        qid = (page.get("pageprops") or {}).get("wikibase_item")
        if not point or not qid or qid in seen:
            continue
        seen.add(qid)
        found.append({"qid": qid, "name": page["title"], "about": page.get("description") or "",
                      "picture": _picture((page.get("thumbnail") or {}).get("source")),
                      "lat": point.get("lat"), "lon": point.get("lon"), "url": page.get("fullurl") or ""})
    return {"suggestion": suggestion, "found": found[:8]}


def _entities(ids, props, get):
    data = get(WIKIDATA, {"action": "wbgetentities", "format": "json", "ids": "|".join(ids), "props": props,
                          "languages": "en", "sitefilter": "enwiki"})
    return data.get("entities") or {}


def _claims(entity, prop):
    out = []
    for claim in (entity.get("claims") or {}).get(prop, []):
        value = (claim.get("mainsnak") or {}).get("datavalue", {}).get("value")
        if isinstance(value, dict) and value.get("id"):
            out.append(value["id"])
    return out


def _label(entity):
    return ((entity.get("labels") or {}).get("en") or {}).get("value", "")


def details(qid, get=_get):
    """One known place: {qid, name, city, country, lat, lon, url}. Its town: the first up the 'located in'
    chain that is a town (the Eiffel Tower is in the 7th arrondissement, in Paris)."""
    if not re.fullmatch(r"Q\d{1,12}", str(qid)):
        raise ValueError("A Wikidata id: Q243.")
    entity = _entities([qid], "claims|labels|sitelinks/urls", get).get(qid)
    if not entity or "missing" in entity:
        raise ValueError("Not on Wikidata.")
    point = next((c["mainsnak"]["datavalue"]["value"] for c in (entity.get("claims") or {}).get("P625", [])
                  if "datavalue" in c.get("mainsnak", {})), None)
    country_ids = _claims(entity, "P17")[:1]
    city, seen, up, labels = "", set(), _claims(entity, "P131")[:1], {}
    for hop in range(5):
        if not up or up[0] in seen:
            break
        seen.add(up[0])
        found = _entities(up + (country_ids if hop == 0 else []), "claims|labels", get)  # the country's name with it
        labels.update({k: _label(v) for k, v in found.items()})
        above = found.get(up[0]) or {}
        kinds = set(_claims(above, "P31"))
        if kinds & COUNTRIES:
            break
        if kinds & TOWNS:
            city = _label(above)
            break
        up = _claims(above, "P131")[:1]
    if country_ids and country_ids[0] not in labels:
        labels[country_ids[0]] = _label(_entities(country_ids, "labels", get).get(country_ids[0], {}))
    country = labels.get(country_ids[0], "") if country_ids else ""
    return {"qid": qid, "name": _label(entity), "city": city, "country": country,
            "lat": point.get("latitude") if point else None, "lon": point.get("longitude") if point else None,
            "url": ((entity.get("sitelinks") or {}).get("enwiki") or {}).get("url", "")}


def picture(url, cache):
    """A Wikimedia picture (a search result's), fetched once and kept: bytes, or None for any other address."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in PICTURES:
        return None
    path = os.path.join(cache, "known", hashlib.sha1(url.encode()).hexdigest() + ".img")
    if os.path.isfile(path):
        with open(path, "rb") as file:
            return file.read()
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = response.read(600_000)
    except OSError as error:
        raise Unreachable("The picture can't be fetched just now.") from error
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "wb") as file:
        file.write(data)
    os.replace(path + ".part", path)
    return data
