"""Known places looked up on the web, to name a place shown right (Eiffel Tower, not "eifel tower"): Wikipedia's
search (it corrects spelling) for the famous ones, then Wikidata for the picked one's town, country and point;
and OpenStreetMap's (Nominatim) for every beach, café or square on a map (a small beach), which is
tried in a few spellings since it doesn't guess ("el bahr beach": also "elbahr beach", "elbahr").

Only what was typed is sent (the words, and a town or country if given): never a photo, its GPS or a name of
someone. Asked on request only (a button), answers kept an hour. Pictures come through here too (the page
loads its own pictures only), from Wikimedia's picture server only."""

import difflib
import hashlib
import json
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

AGENT = "photoindex/1.0 (self-hosted photo index)"
WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
WIKIDATA = "https://www.wikidata.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
NOMINATIM_REVERSE = "https://nominatim.openstreetmap.org/reverse"
OSM_PAGE = "https://www.openstreetmap.org/{}/{}"
# Nominatim's rule: at most one question a second, from the whole of photoindex.
OSM_GAP = 1.1
# The countries the border files know, for Nominatim's country filter (ISO 3166 two letters).
ISO2 = {"morocco": "ma", "france": "fr", "spain": "es", "belgium": "be", "algeria": "dz", "tunisia": "tn",
        "portugal": "pt", "italy": "it", "germany": "de", "netherlands": "nl", "united kingdom": "gb", "switzerland": "ch",
        "turkey": "tr", "egypt": "eg", "saudi arabia": "sa", "united arab emirates": "ae", "united states": "us",
        "canada": "ca", "luxembourg": "lu", "austria": "at", "senegal": "sn", "mauritania": "mr", "qatar": "qa",
        "greece": "gr", "ireland": "ie", "maroc": "ma", "espagne": "es", "belgique": "be", "algérie": "dz"}
# Not places a photo shows: roads, borders, railway lines, power lines (a street of that name is no beach).
ROADS = {"highway", "boundary", "railway", "power", "route"}
# Words joined to the next in place names (el bahr: elbahr), and words saying what a place is, left out on a
# last try (elbahr beach: elbahr), in the languages of the library.
JOINED = {"al", "el", "ar", "as", "at", "ad", "an", "ash", "es", "et"}
KINDS = {"beach", "plage", "playa", "praia", "the", "of", "de", "du", "la", "le", "les", "tower", "tour", "mosque",
         "mosquée", "mosquee", "park", "parc", "square", "place", "plaza", "garden", "jardin", "lake", "lac",
         "museum", "musée", "musee", "palace", "palais", "bridge", "pont", "port", "market", "marché", "souk"}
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
_osm_lock, _osm_last = threading.Lock(), [0.0]
_wd_lock, _wd_last, WD_GAP = threading.Lock(), [0.0], 0.6


def _get(url, params):
    key = url + "?" + urllib.parse.urlencode(sorted(params.items()))
    with _lock:
        hit = _kept.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
    source = {NOMINATIM: "OpenStreetMap", NOMINATIM_REVERSE: "OpenStreetMap", WIKIDATA: "Wikidata",
              COMMONS: "Wikimedia Commons"}.get(url, "Wikipedia")
    if url in (NOMINATIM, NOMINATIM_REVERSE):  # one at a time, a second apart
        with _osm_lock:
            time.sleep(max(0.0, _osm_last[0] + OSM_GAP - time.time()))
            _osm_last[0] = time.time()
    elif url in (WIKIDATA, COMMONS):  # a little apart: it says too many when asked several times at once
        with _wd_lock:
            time.sleep(max(0.0, _wd_last[0] + WD_GAP - time.time()))
            _wd_last[0] = time.time()
    request = urllib.request.Request(key, headers={"User-Agent": AGENT, "Accept": "application/json"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                data = json.loads(response.read(2_000_000))
            break
        except urllib.error.HTTPError as error:  # too many at once: once more, after the wait it asks (at most 3 s)
            if error.code != 429 or attempt:
                raise Unreachable(f"{source} didn't answer just now ({error.code}): try again in a moment.") from error
            try:
                wait = float(error.headers.get("Retry-After") or 1)
            except ValueError:
                wait = 1
            time.sleep(min(max(wait, 0.5), 3))
        except (OSError, ValueError) as error:
            raise Unreachable(f"{source} can't be reached just now ({error.__class__.__name__}).") from error
    with _lock:
        if len(_kept) > 500:
            _kept.clear()
        _kept[key] = (time.time() + KEEP, data)
    return data


def _picture(url):
    """The page's address for a Wikimedia picture: through photoindex (without Wikipedia's tracking words)."""
    url = url.split("?", 1)[0] if url else url
    return f"/api/v1/shown/picture?u={urllib.parse.quote(url, safe='')}" if url else None


def _plain(text):
    """Lower case, without accents or signs: what two spellings of a word are compared on."""
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in text if c.isalnum() or c.isspace())


def _words(text):
    return [w for w in _plain(text).split() if len(w) > 1]


def _alike(word, other):
    return word == other or (min(len(word), len(other)) >= 4 and (word in other or other in word)) \
        or (len(word) >= 4 and difflib.SequenceMatcher(None, word, other).ratio() >= 0.8)


def _match(asked, name):
    """How much of what was asked is in a found place's name, 0 to 1 (el bahr beach: Plage Elbahr is 1; Dubai 0).
    Joined words count (el bahr: elbahr); words saying what it is count for less."""
    asked = _words(asked)
    have = _words(name)
    have = have + ["".join(pair) for pair in zip(have, have[1:])]
    if not asked:
        return 0.0
    whole, got, i = 0.0, 0.0, 0
    while i < len(asked):
        word, weight = asked[i], 0.4 if asked[i] in KINDS else 1.0
        if word in JOINED and i + 1 < len(asked):
            word, weight, i = word + asked[i + 1], 2.0, i + 1
        whole += weight
        got += weight if any(_alike(word, h) for h in have) else 0
        i += 1
    return got / whole if whole else 0.0


def _tries(text):
    """The spellings OpenStreetMap is asked, best first: as typed, short words joined, then without the kind."""
    words = text.split()
    joined, i = [], 0
    while i < len(words):
        if words[i].lower() in JOINED and i + 1 < len(words):
            joined.append(words[i] + words[i + 1].lower())
            i += 2
        else:
            joined.append(words[i])
            i += 1
    bare = [w for w in joined if _plain(w) not in KINDS]
    out = []
    for t in (" ".join(words), " ".join(joined), " ".join(bare)):
        if t and t.lower() not in [o.lower() for o in out]:
            out.append(t)
    return out


def _osm_name(row):
    """A place's name as written on the map: in English or French when given, else its name, the Latin part
    when it is written in two scripts (Plage X شاطئ: Plage X)."""
    names = row.get("namedetails") or {}
    name = names.get("name:en") or names.get("name:fr") or names.get("name") or row.get("name") or ""
    latin = " ".join(w for w in name.split() if all(ord(c) < 0x0370 for c in w))
    return (latin if latin and len(latin) < len(name) else name).strip()


# What a map entry says of a place, worth keeping with it (OpenStreetMap's tags): label, the tag.
FACTS = (("Website", "website"), ("Website", "contact:website"), ("Opening hours", "opening_hours"), ("Phone", "phone"),
         ("Built", "start_date"), ("Height", "height"), ("Heritage", "heritage"), ("Operator", "operator"),
         ("About", "description"), ("Wikipedia", "wikipedia"))


def _facts(tags):
    """[{label, value, url?}] from a map entry's tags: its website, hours, phone, when built, height, heritage."""
    out, seen = [], set()
    for label, tag in FACTS:
        value = " ".join(str(tags.get(tag) or "").split())[:200]
        if not value or label in seen:
            continue
        seen.add(label)
        url = value if label == "Website" and value.startswith(("http://", "https://")) else ""
        if label == "Wikipedia" and ":" in value:
            lang, title = value.split(":", 1)
            url = f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
            value = title
        if label == "Height":
            value = f"{value} m" if value.replace(".", "").isdigit() else value
        if label == "Heritage":
            value = "listed"
        out.append({"label": label, "value": value, **({"url": url} if url else {})})
    return out


def _metres(a, b):
    import math
    la1, la2 = math.radians(a["lat"]), math.radians(b["lat"])
    d = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(math.radians(b["lon"] - a["lon"]) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(d))


# A Wikipedia page's point is often rough (a cape, a park, a whole town); the map's point of the same thing is the
# thing itself (the lighthouse): the same name this close is taken as the same place, with the map's point.
SAME_PLACE_M = 3000


def _osm(text, city, country, get):
    code = ISO2.get(_plain(country).strip()) or ISO2.get(str(country or "").strip().lower())
    found, seen = [], set()
    for words in _tries(text)[:3]:
        params = {"format": "jsonv2", "q": words if code or not country else f"{words}, {country}", "limit": "8",
                  "addressdetails": "1", "extratags": "1", "namedetails": "1", "accept-language": "en"}
        if code:
            params["countrycodes"] = code
        for row in get(NOMINATIM, params) or []:
            if row.get("category") in ROADS:
                continue
            key = f"{row.get('osm_type')}/{row.get('osm_id')}"
            name = _osm_name(row)
            if key in seen or not name:
                continue
            seen.add(key)
            address = row.get("address") or {}
            town = next((address[k] for k in ("city", "town", "village", "suburb", "hamlet", "municipality")
                         if address.get(k)), "")
            kind = str(row.get("type") or row.get("category") or "place").replace("_", " ")
            kind = "Place" if kind in ("yes", "unclassified") else kind.capitalize()
            extra = row.get("extratags") or {}
            found.append({"key": "osm:" + key, "source": "osm", "qid": extra.get("wikidata") or "",
                          "facts": _facts(extra), "map_kind": [str(row.get("category") or ""), str(row.get("type") or "")],
                          "name": name, "about": f"{kind} in {', '.join(x for x in (town, address.get('country', '')) if x)}",
                          "picture": None, "lat": float(row["lat"]), "lon": float(row["lon"]),
                          "url": OSM_PAGE.format(row.get("osm_type"), row.get("osm_id")),
                          "city": town, "country": address.get("country", ""), "near": bool(city and _match(city, town) == 1)})
        if len([f for f in found if _match(text, f["name"]) >= 0.5]) >= 3:
            break
    return found


def _wikipedia(text, country, get):
    words = " ".join(x for x in (text, country) if x)[:200]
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
    if country and suggestion.lower().endswith(" " + _plain(country)):  # its spelling of what was typed only
        suggestion = suggestion[: -len(country) - 1]
    found, seen = [], set()
    for page in pages:
        point = (page.get("coordinates") or [None])[0]
        qid = (page.get("pageprops") or {}).get("wikibase_item")
        if not point or not qid or qid in seen:
            continue
        seen.add(qid)
        found.append({"key": qid, "source": "wikipedia", "qid": qid, "name": page["title"], "about": page.get("description") or "",
                      "picture": _picture((page.get("thumbnail") or {}).get("source")),
                      "lat": point.get("lat"), "lon": point.get("lon"), "url": page.get("fullurl") or "",
                      "city": "", "country": "", "near": False})
    return suggestion, found


def search(text, city="", country="", get=_get):
    """Known places for what was typed, the closest names first: [{key, source, qid, name, about, picture, lat,
    lon, url, city, country}], with Wikipedia's better spelling when it has one. Wikipedia: only pages with a
    point on the map (places, not films of the same name); OpenStreetMap: what is on the map by that name.
    A place in both is shown once (Wikipedia's, with its picture). Names unlike what was typed are left out."""
    text = " ".join(str(text or "").split())[:120]
    city, country = " ".join(str(city or "").split())[:80], " ".join(str(country or "").split())[:80]
    if not text:
        return {"suggestion": "", "found": []}
    problems, suggestion, wiki, osm = [], "", [], []
    try:
        suggestion, wiki = _wikipedia(text, country, get)
    except Unreachable as error:
        problems.append(str(error))
    try:
        osm = _osm(text, city, country, get)
    except Unreachable as error:
        problems.append(str(error))
    if len(problems) == 2:
        raise Unreachable(" ".join(problems))
    asked = [text] + ([suggestion] if suggestion else [])
    found, qids = [], {}
    for place in wiki + osm:
        place.setdefault("facts", [])
        place.setdefault("map_kind", ["", ""])
        place["score"] = max(_match(a, place["name"]) for a in asked)
        if place["score"] < 0.5:
            continue
        twin = qids.get(place["qid"]) if place["qid"] else None
        if twin is None and place["source"] == "osm":  # the same name, close by, on Wikipedia
            twin = next((w for w in found if w["source"] == "wikipedia" and not w.get("map_point")
                         and _match(w["name"], place["name"]) >= 0.8 and _metres(w, place) <= SAME_PLACE_M), None)
        if twin is not None and place["source"] == "osm":  # on both: Wikipedia's page, the map's point and facts
            moved = _metres(twin, place)
            twin.update({"lat": place["lat"], "lon": place["lon"], "map_point": True, "map_url": place["url"],
                         "rough_m": round(moved) if moved >= 100 else 0, "map_kind": place["map_kind"],
                         "facts": place["facts"] + [f for f in twin["facts"] if f["label"] not in {x["label"] for x in place["facts"]}],
                         "city": twin["city"] or place["city"], "country": twin["country"] or place["country"]})
            twin["about"] = twin["about"] or place["about"]
            continue
        if place["qid"]:
            qids[place["qid"]] = place
        found.append(place)
    found.sort(key=lambda p: (-round(p["score"], 1), not p["near"]))
    from . import placetypes
    for place in found:
        place.pop("score")
        place.pop("near")
        place.update(placetypes.from_map(*place.pop("map_kind")))
        rough = place["source"] == "wikipedia" and not place.get("map_point")
        # The map's point of a building or a spot (a lighthouse, a café) is the spot; a beach, a park, a town: wider.
        place["error_m"] = 1000 if rough else 10 if place["kind"] in ("landmark", "venue", "stay", "school") else None
    exact = lambda words, name: set(_words(words)) <= set(_words(name))  # noqa: E731
    better = suggestion and any(exact(suggestion, p["name"]) and not exact(text, p["name"]) for p in found)
    return {"suggestion": suggestion if better else "",
            "found": found[:10], "problem": " ".join(problems)}


# What a found item is not, when an organization is looked for (a word, a name, a page of links).
NOT_ORGS = re.compile(r"\b(given name|family name|surname|word|letter|disambiguation|wikimedia|scientific article|"
                      r"genus|species|album|song|single by|episode)\b", re.I)


# Words that say what an organization is, often left out of its name on Wikidata: Groupe scolaire Al
# Andaloussia is Al Andaloussia there.
GENERIC = re.compile(r"^(groupe scolaire|complexe scolaire|groupe|ecole|école|lycee|lycée|college|collège|institut|"
                     r"université|universite|university|school|société|societe|association|club|cabinet)\s+(privée?\s+|prive\s+)?"
                     r"(de\s+|du\s+|des\s+|d'|l'|la\s+|le\s+)?", re.I)


def organizations(text, get=_get):
    """Known organizations for what was typed (NASA, a company, a university, a club), from Wikidata, which
    knows their other names and abbreviations: [{qid, name, about, match}], those whose other name is what
    was typed first. With nothing found, once more without the words saying what it is (Groupe scolaire).
    Only the words typed are sent."""
    text = " ".join(str(text or "").split())[:120]
    if not text:
        return []
    found = _organizations(text, get)
    shorter = GENERIC.sub("", text).strip()
    if not found and shorter and shorter != text:
        found = _organizations(shorter, get)
    return found


def _organizations(text, get):
    found, seen = [], set()
    for language in ("en", "fr"):
        data = get(WIKIDATA, {"action": "wbsearchentities", "format": "json", "search": text, "language": language,
                              "uselang": "en", "type": "item", "limit": "10"})
        for row in data.get("search") or []:
            qid, about = row.get("id", ""), row.get("description") or ""
            if not QID.fullmatch(qid) or qid in seen or NOT_ORGS.search(about) or (row.get("label") or "").startswith("Category:"):
                continue
            seen.add(qid)
            match = row.get("match") or {}
            found.append({"qid": qid, "name": row.get("label") or match.get("text") or qid, "about": about,
                          "match": match.get("text", "") if match.get("type") == "alias" else "",
                          "exact": _plain(match.get("text", "")) == _plain(text)})
    found.sort(key=lambda f: not f.pop("exact"))
    return found[:10]


QID = re.compile(r"Q\d{1,12}")


def _commons_thumb(name, get, width=160):
    """A Wikimedia Commons file's small picture (PNG for an SVG), as Commons gives its address; None if it can't."""
    try:
        data = get(COMMONS, {"action": "query", "format": "json", "formatversion": "2", "titles": f"File:{name}",
                             "prop": "imageinfo", "iiprop": "url", "iiurlwidth": str(width)})
    except Unreachable:
        return None
    pages = (data.get("query") or {}).get("pages") or [{}]
    info = (pages[0].get("imageinfo") or [{}])[0]
    return info.get("thumburl") or None


def _text_claims(entity, prop):
    out = []
    for claim in (entity.get("claims") or {}).get(prop, []):
        value = (claim.get("mainsnak") or {}).get("datavalue", {}).get("value")
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, dict) and isinstance(value.get("text"), str):
            out.append(value["text"])
    return out


def organization(qid, get=_get):
    """One known organization: {qid, name, names (its labels and Wikipedia titles, to choose from), short_names,
    aka, about, website, logo, city (its headquarters), country, founded, url, wikidata_url}."""
    if not QID.fullmatch(str(qid)):
        raise ValueError("A Wikidata id: Q95.")
    data = get(WIKIDATA, {"action": "wbgetentities", "format": "json", "ids": qid, "languages": "en|fr",
                          "props": "labels|aliases|descriptions|claims|sitelinks/urls", "sitefilter": "enwiki|frwiki"})
    entity = (data.get("entities") or {}).get(qid)
    if not entity or "missing" in entity:
        raise ValueError("Not on Wikidata.")
    labels = [v["value"] for k, v in sorted((entity.get("labels") or {}).items())]
    sites = entity.get("sitelinks") or {}
    titles = [urllib.parse.unquote(v["url"].rsplit("/", 1)[-1]).replace("_", " ") for k, v in sorted(sites.items()) if v.get("url")]
    aliases = [a["value"] for v in (entity.get("aliases") or {}).values() for a in v]
    names = list(dict.fromkeys(titles + labels))
    short = list(dict.fromkeys(_text_claims(entity, "P1813")
                               + [a for a in aliases if a.isupper() and 2 <= len(a) <= 12 and " " not in a]))
    descriptions = entity.get("descriptions") or {}
    about = (descriptions.get("en") or descriptions.get("fr") or {}).get("value", "")
    logo = (_text_claims(entity, "P154") or _text_claims(entity, "P18") or [None])[0]
    # Its headquarters, else where it is (often only a region on a small one's page), and its country.
    head = _claims(entity, "P159")[:1] or _claims(entity, "P131")[:1]
    places = head + _claims(entity, "P17")[:1]
    named = {}
    if places:
        found = get(WIKIDATA, {"action": "wbgetentities", "format": "json", "ids": "|".join(places), "props": "labels",
                               "languages": "en"}).get("entities") or {}
        named = {k: _label(v) for k, v in found.items()}
    country = _claims(entity, "P17")[:1]
    founded = next((c["mainsnak"]["datavalue"]["value"]["time"][1:5] for c in (entity.get("claims") or {}).get("P571", [])
                    if c.get("mainsnak", {}).get("datavalue")), "")
    return {"qid": qid, "name": names[0] if names else qid, "names": names, "short_names": short,
            "aka": list(dict.fromkeys(aliases + labels)), "about": about,
            "website": (_text_claims(entity, "P856") or [""])[0],
            "logo": _picture(_commons_thumb(logo, get)) if logo else None,
            "city": named.get(head[0], "") if head else "", "country": named.get(country[0], "") if country else "",
            "city_is": "headquarters" if _claims(entity, "P159") else "in",
            "founded": founded, "url": (sites.get("enwiki") or sites.get("frwiki") or {}).get("url", ""),
            "wikidata_url": f"https://www.wikidata.org/wiki/{qid}"}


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


AROUND_M = 300


def _named(fr, ar, en):
    """Its name as the photos' names are written here: French (or English), with the Arabic after it."""
    main = fr or en or ar
    return f"{main} ({ar})" if ar and main != ar else main


def around(lat, lon, get=_get):
    """What is at and near a point, asked online with only the point (no name, no photo): OpenStreetMap's address
    and the named thing there (Nominatim reverse), and Wikipedia's places within 300 m with their French, Arabic
    and English names (from Wikidata). {address, osm: [{name, about, metres}], wikidata: [...], problems}"""
    lat, lon = round(float(lat), 6), round(float(lon), 6)
    out = {"address": "", "town": "", "osm": [], "wikidata": [], "problems": []}
    try:
        found = get(NOMINATIM_REVERSE, {"format": "jsonv2", "lat": lat, "lon": lon, "zoom": 18, "addressdetails": 1,
                                        "namedetails": 1, "accept-language": "fr,en"})
        a = found.get("address") or {}
        out["town"] = a.get("city") or a.get("town") or a.get("village") or a.get("municipality") or ""
        street = " ".join(x for x in (a.get("house_number"), a.get("road")) if x)
        quarter = a.get("neighbourhood") or a.get("suburb") or a.get("quarter") or ""
        out["address"] = ", ".join(x for x in (street, quarter, out["town"], a.get("country")) if x)
        names = found.get("namedetails") or {}
        name = _named(names.get("name:fr") or (names.get("name") if not re.search(r"[\u0600-\u06ff]", names.get("name", "")) else ""),
                      names.get("name:ar") or (names.get("name") if re.search(r"[\u0600-\u06ff]", names.get("name", "")) else ""),
                      names.get("name:en"))
        if name:
            out["osm"].append({"name": name, "about": str(found.get("type") or found.get("category") or "").replace("_", " "), "metres": 0})
        if street:
            out["osm"].append({"name": street, "about": "the street", "metres": 0})
        if quarter:
            out["osm"].append({"name": quarter, "about": "the quarter", "metres": 0})
    except Unreachable as error:
        out["problems"].append(str(error))
    try:
        # Wikipedia's articles about places within 300 m (each has an article: no data sheet nor award), then
        # their names in French, Arabic and English from Wikidata.
        found = get(WIKIPEDIA, {"action": "query", "format": "json", "list": "geosearch", "gscoord": f"{lat}|{lon}",
                                "gsradius": AROUND_M, "gslimit": 12})
        pages = found.get("query", {}).get("geosearch", [])
        if pages:
            props = get(WIKIPEDIA, {"action": "query", "format": "json", "prop": "pageprops", "ppprop": "wikibase_item",
                                    "pageids": "|".join(str(p["pageid"]) for p in pages)})
            qids = {int(k): v.get("pageprops", {}).get("wikibase_item") for k, v in props.get("query", {}).get("pages", {}).items()}
            ids = [q for q in qids.values() if q]
            entities = get(WIKIDATA, {"action": "wbgetentities", "format": "json", "ids": "|".join(ids), "props": "labels",
                                      "languages": "fr|ar|en"}).get("entities", {}) if ids else {}
            for page in pages:
                qid = qids.get(page["pageid"])
                labels = {k: v.get("value") for k, v in (entities.get(qid, {}).get("labels") or {}).items()} if qid else {}
                name = _named(labels.get("fr"), labels.get("ar"), labels.get("en") or page.get("title"))
                out["wikidata"].append({"name": name, "about": "Wikipedia", "metres": round(page.get("dist", 0)),
                                        "url": f"https://www.wikidata.org/wiki/{qid}" if qid else ""})
    except Unreachable as error:
        out["problems"].append(str(error))
    return out
