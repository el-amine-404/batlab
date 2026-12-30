"""What kind of place a place of one's own is, what is said of it, and how it is named.

Each kind is one entry of KINDS: its fields, the parts of the address it shows, its icon, whether it is private
by default, and its naming rule. The page draws its form from this list (GET /place-types), and every name
is made here, so a new kind is one entry here and nothing else: no form or rule is written twice.

  - Homes: a home (ours, a family member's, a friend's, someone else's; who lived there, linked to the family
    tree; the years), a stay (hotel, rental, camping).
  - Out and about: a landmark, nature (a beach, a forest, a mountain), a street or square, a road between towns,
    a venue (restaurant, hall, shop), a school or workplace.
  - Something else: named by hand.

A place's details are a flat dict of strings (the fields and the address parts): kept as JSON with the place, so a
field added later needs no change to the table. clean() keeps only what its kind says, so nothing else gets in.

Names: "Home on Avenue X, Testville", "Grandparents' home (mother's side), Testville", "Beach near Testbay,
Testville", "Road from Testville to Testtown". A part not known is left out, never guessed.
"""

import re
from dataclasses import dataclass, field
from typing import Callable

# The address, filled from the map (address.at) and changed by hand: the same parts for every kind.
ADDRESS = (("street", "Street"), ("number", "Number"), ("district", "District"), ("village", "Village or area"),
           ("town", "Town"), ("region", "Region"), ("country", "Country"))
ADDRESS_KEYS = tuple(k for k, _ in ADDRESS)
GROUPS = (("homes", "Homes"), ("out", "Out and about"), ("other", "Something else"))


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str = "text"  # text | year | choice | people (Gramps ids of the family tree, comma-separated)
    hint: str = ""
    choices: tuple = ()  # ((value, label, icon), …)
    fill: str = ""  # an address part or "near" (the nearest named thing on the map) it starts from


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    group: str
    icon: str  # a lucide icon's name; a choice's own icon wins (a beach, a forest)
    about: str
    fields: tuple
    address: tuple  # the address parts shown, in order
    namer: Callable = field(repr=False, compare=False)
    private_when: Callable = field(default=lambda d: False, repr=False, compare=False)

    def choice(self, key, value):
        for f in self.fields:
            if f.key == key:
                return next((c for c in f.choices if c[0] == value), None)
        return None

    def icon_for(self, details):
        for f in self.fields:
            if f.kind == "choice":
                hit = self.choice(f.key, details.get(f.key, ""))
                if hit and len(hit) > 2 and hit[2]:
                    return hit[2]
        return self.icon


# ---- naming helpers ---------------------------------------------------------------------------------------------


def _first(d, *keys):
    return next((d[k] for k in keys if d.get(k)), "")


def join(*parts):
    """Parts with ", ", leaving out the empty ones and one already said (Testville, Testville)."""
    out = []
    for part in parts:
        part = " ".join(str(part or "").split())
        if part and not any(part.lower() == o.lower() or part.lower() in o.lower().split(", ") for o in out):
            out.append(part)
    return ", ".join(out)


def possessive(who):
    """"Grandparents (mother's side)" → "Grandparents' home (mother's side)": the words in brackets after home."""
    who = " ".join(str(who or "").split())
    match = re.match(r"^(.*?)\s*(\([^)]*\))$", who)
    main, side = (match[1], " " + match[2]) if match else (who, "")
    own = f"{main}'" if main.lower().endswith("s") else f"{main}'s"
    return f"{own} home{side}"


def _label(kind, key, value):
    hit = kind.choice(key, value)
    return hit[1] if hit else ""


def _in(d):
    """The smallest part of where it is: the street, else the district, else the village."""
    return _first(d, "street", "district", "village")


# ---- the kinds ----------------------------------------------------------------------------------------------------


def _home(d):
    if d.get("whose", "ours") == "ours":
        street = d.get("street")
        start = f"Home on {street}" if street else f"Home in {_first(d, 'district', 'village')}" if _first(d, "district", "village") else "Home"
        return join(start, d.get("town"))
    who = d.get("who") or {"family": "Family", "friend": "A friend", "other": "Someone"}.get(d.get("whose", ""), "Someone")
    return join(possessive(who), _in(d), d.get("town"))


def _stay(d):
    what = d.get("what", "hotel")
    if what == "rental":
        where = _in(d)
        name = join(f"Rental in {where}" if where else "Rental", d.get("town"))
        return f"{name} ({d['year']})" if d.get("year") else name
    return join(d.get("map_name") or _label(STAY, "what", what) or "Stay", d.get("town"))


def _named_or_kind(kind, near_word="in"):
    def name(d):
        if d.get("map_name"):
            return join(d["map_name"], d.get("town"))
        what = _label(kind(), "what", d.get("what", "")) or kind().label
        where = _first(d, "village", "district") if near_word == "near" else _first(d, "district", "street")
        return join(f"{what} {near_word} {where}" if where else what, d.get("town"))
    return name


def _street(d):
    return join(d.get("map_name") or d.get("street") or "Street", d.get("town"))


def _road(d):
    if d.get("from_town") and d.get("to_town"):
        return f"Road from {d['from_town']} to {d['to_town']}"
    road = d.get("road") or d.get("street")
    near = _first(d, "village", "town")
    return join(road or "Road", f"near {near}" if near else "")


def _other(d):
    return join(d.get("map_name"), d.get("town"))


WHOSE = (("ours", "Ours", "house"), ("family", "A family member's", "house-heart"), ("friend", "A friend's", "house"),
         ("other", "Someone else's", "house"))
HOME = Kind("home", "A home", "homes", "house", "A house or flat someone lived in: only its town goes into the photos.",
            (Field("whose", "Whose", "choice", choices=WHOSE),
             Field("who", "Whose, in words", hint="Grandparents (mother's side), Uncle Karim: said in its name"),
             Field("people", "Who lived there", "people", hint="From the family tree"),
             Field("since", "From", "year"), Field("until", "Until", "year")),
            ADDRESS_KEYS, _home, lambda d: True)
STAY = Kind("stay", "A stay", "homes", "bed-double", "Where one slept on a trip: a hotel, a rental, a camp site.",
            (Field("what", "What", "choice", choices=(("hotel", "Hotel", "hotel"), ("rental", "Rental", "key-round"),
                                                       ("guest_house", "Guest house", "bed-double"), ("camp_site", "Camp site", "tent"))),
             Field("map_name", "Its name", hint="As the map or the booking names it", fill="near"), Field("year", "Year", "year")),
            ADDRESS_KEYS, _stay, lambda d: d.get("what") == "rental")
LANDMARK_WHAT = (("mosque", "Mosque", "landmark"), ("church", "Church", "church"), ("monument", "Monument", "landmark"),
                 ("museum", "Museum", "landmark"), ("castle", "Castle or fort", "castle"), ("palace", "Palace", "landmark"),
                 ("medina", "Medina or old town", "landmark"), ("tower", "Tower or lighthouse", "tower-control"),
                 ("ruins", "Ruins", "landmark"), ("other", "Something else", "landmark"))
LANDMARK = Kind("landmark", "A landmark", "out", "landmark", "A monument, a mosque, a museum: its name goes into the photos.",
                (Field("what", "What", "choice", choices=LANDMARK_WHAT), Field("map_name", "Its name", fill="near")),
                ("district", "town", "region", "country"), _named_or_kind(lambda: LANDMARK))
NATURE_WHAT = (("beach", "Beach", "umbrella"), ("forest", "Forest", "trees"), ("mountain", "Mountain", "mountain"),
               ("lake", "Lake", "waves-horizontal"), ("river", "River", "waves-horizontal"), ("waterfall", "Waterfall", "droplets"),
               ("desert", "Desert", "sun"), ("countryside", "Countryside", "wheat"), ("park", "Park or garden", "tree-deciduous"),
               ("viewpoint", "Viewpoint", "binoculars"), ("cave", "Cave", "mountain"), ("island", "Island", "tree-palm"))
NATURE = Kind("nature", "Nature", "out", "trees", "A beach, a forest, a mountain, a park.",
              (Field("what", "What", "choice", choices=NATURE_WHAT), Field("map_name", "Its name", hint="Left empty: named by what is near", fill="near")),
              ("village", "district", "town", "region", "country"), _named_or_kind(lambda: NATURE, "near"))
STREET = Kind("street", "A street or square", "out", "signpost", "Out in a town: a street, a square, a market street.",
              (Field("map_name", "Its name", hint="When the street on the map is not the one meant", fill="street"),),
              ("street", "district", "town", "region", "country"), _street)
ROAD = Kind("road", "On the road", "out", "route", "Between towns: a road, a rest stop, a view on the way.",
            (Field("road", "The road", hint="N1, A7, the coast road", fill="road_ref"), Field("from_town", "From"), Field("to_town", "To")),
            ("village", "town", "region", "country"), _road)
VENUE_WHAT = (("restaurant", "Restaurant", "utensils"), ("cafe", "Café", "coffee"), ("hall", "Party or wedding hall", "party-popper"),
              ("shop", "Shop or market", "store"), ("stadium", "Stadium or sports", "trophy"), ("hospital", "Hospital or clinic", "hospital"),
              ("station", "Station or airport", "train-front"), ("other", "Something else", "store"))
VENUE = Kind("venue", "A venue", "out", "store", "A restaurant, a hall, a shop, a station.",
             (Field("what", "What", "choice", choices=VENUE_WHAT), Field("map_name", "Its name", fill="near")),
             ("street", "district", "town", "region", "country"), _named_or_kind(lambda: VENUE))
SCHOOL = Kind("school", "A school or workplace", "out", "school", "Where someone studied or worked.",
              (Field("what", "What", "choice", choices=(("school", "School", "school"), ("university", "University", "graduation-cap"),
                                                         ("work", "Workplace", "briefcase"))),
               Field("map_name", "Its name", fill="near")),
              ("district", "town", "region", "country"), _named_or_kind(lambda: SCHOOL))
OTHER = Kind("other", "Something else", "other", "map-pin", "Named by hand.", (), ("town", "region", "country"), _other)

KINDS = {k.key: k for k in (HOME, STAY, LANDMARK, NATURE, STREET, ROAD, VENUE, SCHOOL, OTHER)}
YEAR = re.compile(r"^\d{4}$")


def clean(kind, details):
    """Only the details the kind has (its fields and the address), as trimmed strings; a choice only one of its
    values, a year only four digits, people only Gramps ids."""
    spec = KINDS.get(kind)
    if spec is None:
        return {}
    details = details if isinstance(details, dict) else {}
    out = {}
    for f in spec.fields:
        value = " ".join(str(details.get(f.key) or "").split())[:120]
        if f.kind == "choice" and value not in {c[0] for c in f.choices}:
            value = ""
        if f.kind == "year" and not YEAR.match(value):
            value = ""
        if f.kind == "people":
            value = ",".join(p for p in re.split(r"[\s,]+", value) if re.match(r"^[A-Za-z]?\w{1,20}$", p))
        if value:
            out[f.key] = value
    for key in ADDRESS_KEYS:
        value = " ".join(str(details.get(key) or "").split())[:120]
        if value:
            out[key] = value
    return out


def name(kind, details):
    """The name its kind's rule gives ("" when the kind names nothing: Something else with no name)."""
    spec = KINDS.get(kind)
    return " ".join(spec.namer(clean(kind, details)).split())[:80] if spec else ""


def private(kind, details):
    spec = KINDS.get(kind)
    return bool(spec.private_when(clean(kind, details))) if spec else None


def fill(kind, found):
    """A kind's details from the map's address (address.at): what its fields start from."""
    spec = KINDS.get(kind)
    if spec is None:
        return {}
    out = {k: found.get(k, "") for k in ADDRESS_KEYS if found.get(k)}
    for f in spec.fields:
        if f.fill == "near" and found.get("near"):
            out[f.key] = found["near"][0]["name"]
        elif f.fill and f.fill != "near" and found.get(f.fill):
            out[f.key] = found[f.fill]
    if kind == "nature" and not out.get("map_name") and found.get("water") and "beach" in {n.get("kind") for n in found.get("near", [])}:
        out["map_name"] = found["water"]
    return out


def guess(name_, private_):
    """The kind and details an older place's name suggests (shown to be checked, never applied unseen). What the
    name already says is kept: the street of "Home on <street>, <town>", the name of "<name>, <town>"; the map
    fills only the rest."""
    text = " ".join(str(name_ or "").split())
    low = text.lower()
    own = text.rsplit(", ", 1)[0] if ", " in text else text  # the name without its town
    if private_ or re.search(r"\b(home|house|maison|dar|villa|flat|apartment)\b", low):
        who = re.match(r"^(.*?)(?:'s|')\s+home\b(\s*\([^)]*\))?", text, re.I)
        if who and who[1].strip().lower() not in ("our", "my"):
            return "home", {"whose": "family", "who": (who[1] + (who[2] or "")).strip()}
        street = re.match(r"^home on (.+?)(?:,|$)", text, re.I)
        return "home", {"whose": "ours", **({"street": street[1]} if street else {})}
    for word, kind, what in (("beach", "nature", "beach"), ("plage", "nature", "beach"), ("forest", "nature", "forest"),
                             ("foret", "nature", "forest"), ("park", "nature", "park"), ("parc", "nature", "park"),
                             ("cap ", "nature", "viewpoint"), ("cape", "nature", "viewpoint"), ("mosque", "landmark", "mosque"),
                             ("mosquee", "landmark", "mosque"), ("museum", "landmark", "museum"), ("hotel", "stay", "hotel"),
                             ("school", "school", "school"), ("ecole", "school", "school"), ("restaurant", "venue", "restaurant"),
                             ("cafe", "venue", "cafe"), ("road", "road", ""), ("route", "road", ""), ("avenue", "street", ""),
                             ("rue ", "street", ""), ("place ", "street", ""), ("square", "street", ""), ("boulevard", "street", "")):
        if word in low:
            details = {"what": what} if what else {}
            if kind == "road":
                return kind, {**details, "road": own}
            return kind, {**details, "map_name": own}
    return "", {}


def catalogue():
    """The kinds as the page draws them."""
    return {"groups": [{"key": k, "label": label} for k, label in GROUPS],
            "address": [{"key": k, "label": label} for k, label in ADDRESS],
            "kinds": [{"key": k.key, "label": k.label, "group": k.group, "icon": k.icon, "about": k.about, "address": list(k.address),
                       "private": bool(k.private_when({})),
                       "fields": [{"key": f.key, "label": f.label, "kind": f.kind, "hint": f.hint, "fill": f.fill,
                                   "choices": [{"value": c[0], "label": c[1], "icon": c[2] if len(c) > 2 else ""} for c in f.choices]}
                                  for f in k.fields]}
                      for k in KINDS.values()]}


# What a map entry (OpenStreetMap's category and type) is as one's kind of place: (category, type) or
# (category, "*"): kind, what.
FROM_MAP = {
    ("man_made", "lighthouse"): ("landmark", "tower"), ("man_made", "tower"): ("landmark", "tower"),
    ("amenity", "place_of_worship"): ("landmark", "mosque"), ("building", "mosque"): ("landmark", "mosque"),
    ("building", "church"): ("landmark", "church"), ("building", "cathedral"): ("landmark", "church"),
    ("historic", "castle"): ("landmark", "castle"), ("historic", "fort"): ("landmark", "castle"),
    ("historic", "ruins"): ("landmark", "ruins"), ("historic", "archaeological_site"): ("landmark", "ruins"),
    ("historic", "monument"): ("landmark", "monument"), ("historic", "memorial"): ("landmark", "monument"),
    ("historic", "*"): ("landmark", "other"), ("tourism", "museum"): ("landmark", "museum"),
    ("tourism", "attraction"): ("landmark", "other"), ("tourism", "viewpoint"): ("nature", "viewpoint"),
    ("tourism", "hotel"): ("stay", "hotel"), ("tourism", "guest_house"): ("stay", "rental"), ("tourism", "apartment"): ("stay", "rental"),
    ("natural", "beach"): ("nature", "beach"), ("natural", "wood"): ("nature", "forest"), ("landuse", "forest"): ("nature", "forest"),
    ("natural", "peak"): ("nature", "mountain"), ("natural", "water"): ("nature", "lake"), ("waterway", "river"): ("nature", "river"),
    ("waterway", "waterfall"): ("nature", "waterfall"), ("natural", "cave_entrance"): ("nature", "cave"),
    ("place", "island"): ("nature", "island"), ("natural", "cape"): ("nature", "viewpoint"),
    ("leisure", "park"): ("nature", "park"), ("leisure", "garden"): ("nature", "park"), ("natural", "*"): ("nature", ""),
    ("amenity", "restaurant"): ("venue", "restaurant"), ("amenity", "fast_food"): ("venue", "restaurant"),
    ("amenity", "cafe"): ("venue", "cafe"), ("shop", "*"): ("venue", "shop"), ("amenity", "marketplace"): ("venue", "shop"),
    ("leisure", "stadium"): ("venue", "stadium"), ("leisure", "sports_centre"): ("venue", "stadium"),
    ("amenity", "hospital"): ("venue", "hospital"), ("amenity", "clinic"): ("venue", "hospital"),
    ("railway", "station"): ("venue", "station"), ("aeroway", "aerodrome"): ("venue", "station"),
    ("amenity", "school"): ("school", "school"), ("amenity", "university"): ("school", "university"),
    ("amenity", "college"): ("school", "university"),
    ("place", "square"): ("street", ""), ("highway", "pedestrian"): ("street", ""),
}


def from_map(category, type_):
    """{kind, what} for a map entry's category and type (a lighthouse: a landmark, tower), or empty ones."""
    kind, what = FROM_MAP.get((category, type_)) or FROM_MAP.get((category, "*")) or ("", "")
    return {"kind": kind, "what": what}
