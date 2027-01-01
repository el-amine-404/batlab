"""Morocco's official lists of schools, on data.gov.ma (ODbL): from the Ministry of Education (MENPS) every
private school, every public primary, middle (collège) and high school (lycée), and the preparatory (CPGE) and
technician (BTS) classes, each with its name and address in French and Arabic, its commune, province and region;
from the Ministry of Higher Education every faculty and school of the public universities, with its
abbreviation and its university. About 18,700 in all. Private higher education has no open list: such a school
is added by hand.

A school added on a person's page is suggested from them as it is typed, so it gets its official name, its
Arabic name and its address. The lists are fetched on lab2 (only the public files are asked for: nothing of
ours is sent), kept in the index, and looked at again once a month: a new release replaces its list.
"""

import io
import json
import logging
import re
import threading
import time
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

from . import db

log = logging.getLogger(__name__)

API = "https://www.data.gov.ma/data/api/3/action/package_show?id="
MENPS = "Ministry of Education (MENPS), data.gov.ma, ODbL"
HIGHER = "Ministry of Higher Education, data.gov.ma, ODbL"
# The datasets, and what their schools are.
DATASETS = {
    "liste-des-etablissements-prives-2023": ("private", "Private school"),
    "liste-des-etablissements-publics-primaire": ("primary", "Public primary school"),
    "liste-de-etablissements-publics-collegial": ("middle", "Public middle school (collège)"),
    "liste-des-etablissements-publics-qualifiants": ("high", "Public high school (lycée qualifiant)"),
    "liste-des-etablissements-publics-cpge-2013-2014": ("cpge", "Public preparatory classes (CPGE)"),
    "liste-des-etablissements-prive-cpge": ("cpge_private", "Private preparatory classes (CPGE)"),
    "liste-des-etablissements-publics-bts-2013-2014": ("bts", "Public technician classes (BTS)"),
    "etablissements-de-l-enseignement-superieur-universitaire-public-ouverts": ("university", "Public university (faculty or school)"),
}
SOURCES = {"university": HIGHER}
# The columns kept, by their name in the header: the Ministry of Education's, then Higher Education's.
COLUMNS = {"NOM_ETABL": "name", "NOM_ETABA": "name_ar", "AdresseL": "address", "AdresseA": "address_ar",
           "LL_COM": "commune", "LL_PROV": "province", "LL_REG": "region",
           "Etablissement": "name", "المؤسسة": "name_ar", "Adresse": "address", "Ville": "commune",
           "Etablissement (Abr)": "short_name", "Université": "parent"}
FIELDS = ["name", "name_ar", "address", "address_ar", "commune", "province", "region", "short_name", "parent"]
SOURCE = MENPS
EVERY = 30 * 86400  # looked at again after a month
MOST_BYTES = 30_000_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS official_schools (
    id          INTEGER PRIMARY KEY,
    level       TEXT NOT NULL,      -- DATASETS: private, primary, middle, high, cpge, cpge_private, bts
    name        TEXT NOT NULL,
    name_ar     TEXT NOT NULL DEFAULT '',
    address     TEXT NOT NULL DEFAULT '',
    address_ar  TEXT NOT NULL DEFAULT '',
    commune     TEXT NOT NULL DEFAULT '',
    province    TEXT NOT NULL DEFAULT '',
    region      TEXT NOT NULL DEFAULT '',
    short_name  TEXT NOT NULL DEFAULT '',  -- the university lists' abbreviation (FSJES Agdal Rabat)
    parent      TEXT NOT NULL DEFAULT ''   -- and their university
);
CREATE INDEX IF NOT EXISTS official_schools_level ON official_schools(level);
"""
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
# Words of a school's kind: left out when names are compared (Groupe scolaire Al Massira is Al Massira).
KIND_WORDS = {"ecole", "école", "groupe", "scolaire", "gs", "lycee", "lycée", "college", "collège", "ets", "etablissement",
              "établissement", "institution", "institut", "complexe", "prive", "privé", "privee", "privée", "primaire",
              "lc", "lq", "lp", "qualifiant", "collegial", "collégial", "annexe", "complexe", "educatif", "éducatif",
              "d", "l", "de", "du", "des", "la", "le", "les", "el", "al", "et"}


def ensure(connection):
    if not connection.in_transaction:
        connection.executescript(SCHEMA)
        have = {r[1] for r in connection.execute("PRAGMA table_info(official_schools)")}
        for column in ("short_name", "parent"):
            if column not in have:
                connection.execute(f"ALTER TABLE official_schools ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")


def plain(text):
    text = unicodedata.normalize("NFKD", str(text or "").casefold())
    return " ".join("".join(c if c.isalnum() else " " for c in text if not unicodedata.combining(c)).split())


def loose(word):
    """A word as it sounds, more or less, for names written several ways: Massira, Masira and
    Masirra are one; Moutanabi and Mutanabi too."""
    word = re.sub(r"(.)\1+", r"\1", word.replace("ou", "u").replace("ph", "f"))
    return re.sub(r"(?<=[^aeiou])h", "", word) if len(word) > 3 else word


def _core(text):
    return " ".join(w for w in plain(text).split() if w not in KIND_WORDS)


def commune(text):
    """Oujda (Mun.) → Oujda; Sidi Bernoussi (Arrond.) → Sidi Bernoussi."""
    return re.sub(r"\s*\((Mun|Arrond|Com|C\.R|CR|C\.U)\.?\)\s*$", "", str(text or "").strip())


def nice(name):
    """A name in capitals only gets small letters after each word's first (LQ AL MOUTANABI → LQ AL Moutanabi:
    words of two letters, often abbreviations, stay); else it is as the Ministry writes it."""
    name = " ".join(str(name or "").split())
    if name.isupper():
        return " ".join(w if len(w) <= 2 else w.capitalize() for w in name.split())
    return name


def read_xlsx(data):
    """The rows of an .xlsx file's first sheet, as {column letter: text}: the standard library only."""
    book = zipfile.ZipFile(io.BytesIO(data))
    shared = []
    if "xl/sharedStrings.xml" in book.namelist():
        for item in ET.fromstring(book.read("xl/sharedStrings.xml")).iter(f"{NS}si"):
            shared.append("".join(t.text or "" for t in item.iter(f"{NS}t")))
    sheets = sorted((n for n in book.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
                    key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[-1]).group()))
    if not sheets:
        raise ValueError("No sheet in the file.")
    for row in ET.fromstring(book.read(sheets[0])).iter(f"{NS}row"):
        out = {}
        for cell in row.iter(f"{NS}c"):
            column = re.match(r"[A-Z]+", cell.get("r", "")).group()
            value, kind = cell.find(f"{NS}v"), cell.get("t")
            if kind == "s" and value is not None:
                out[column] = shared[int(value.text)]
            elif kind == "inlineStr":
                out[column] = "".join(t.text or "" for t in cell.iter(f"{NS}t"))
            else:
                out[column] = value.text if value is not None and value.text else ""
        yield out


def schools_of(data):
    """The schools of one of the Ministries' files: [{FIELDS}], by the header's names (the columns may move;
    the header may come after a title row)."""
    rows = read_xlsx(data)
    where = {}
    for _ in range(6):
        head = next(rows, None)
        if head is None:
            break
        where = {letter: COLUMNS[" ".join(text.split())] for letter, text in head.items() if " ".join(str(text).split()) in COLUMNS}
        if "name" in where.values():
            break
    if "name" not in where.values():
        raise ValueError("Not a Ministry's list: no NOM_ETABL or Etablissement column.")
    out = []
    for row in rows:
        school = {key: " ".join(str(row.get(letter, "")).split()) for letter, key in where.items()}
        if school.get("name"):
            out.append({k: school.get(k, "") for k in FIELDS})
    return out


def _get(url, timeout=60):
    request = urllib.request.Request(url, headers={"User-Agent": "photoindex (a home photo library)"})
    with urllib.request.urlopen(request, timeout=timeout) as answer:
        data = answer.read(MOST_BYTES + 1)
    if len(data) > MOST_BYTES:
        raise ValueError("The file is too big.")
    return data


def _newest(package):
    """The newest .xlsx of a dataset: (its id and date, its address)."""
    files = [r for r in package.get("resources", []) if str(r.get("format", "")).upper() == "XLSX" or
             str(r.get("url", "")).lower().endswith(".xlsx")]
    if not files:
        return None
    best = max(files, key=lambda r: r.get("last_modified") or r.get("created") or "")
    return f"{best.get('id')}@{best.get('last_modified') or best.get('created')}", best["url"]


def _state(connection):
    row = connection.execute("SELECT value FROM settings WHERE key = 'official_schools'").fetchone()
    return json.loads(row[0]) if row else {"checked": 0, "releases": {}}


def refresh(connection, get=_get, force=False):
    """Fetches the lists that changed since the last time (all of them the first time). Returns what was done:
    {checked, lists: {level: count}, problems}. A list that can't be had keeps what was kept."""
    ensure(connection)
    state = _state(connection)
    if not force and time.time() - state.get("checked", 0) < EVERY:
        return {"checked": False}
    problems, done = [], {}
    for dataset, (level, _) in DATASETS.items():
        try:
            newest = _newest(json.loads(get(API + dataset))["result"])
            if not newest:
                raise ValueError("no .xlsx file")
            release, url = newest
            if state["releases"].get(dataset) == release and not force:
                continue
            schools = schools_of(get(url))
            if len(schools) < 10:
                raise ValueError(f"only {len(schools)} schools")
            with db.transaction(connection):
                connection.execute("DELETE FROM official_schools WHERE level = ?", (level,))
                connection.executemany(
                    f"INSERT INTO official_schools (level, {', '.join(FIELDS)}) VALUES (?, {', '.join('?' * len(FIELDS))})",
                    [(level, *[s[k] for k in FIELDS]) for s in schools])
            state["releases"][dataset] = release
            done[level] = len(schools)
        except Exception as error:  # noqa: BLE001 - one list that can't be had keeps the one kept
            problems.append(f"{dataset}: {error}")
            log.warning("official schools: %s: %s", dataset, error)
    # All had: next month. One missing: tomorrow.
    state["checked"] = time.time() - (EVERY - 86400 if problems else 0)
    with db.transaction(connection):
        connection.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('official_schools', ?)", (json.dumps(state),))
    _cache.clear()
    return {"checked": True, "lists": done, "problems": problems}


_cache = {}
_lock = threading.Lock()


def _all(connection):
    with _lock:
        count = connection.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM official_schools").fetchone()
        if _cache.get("key") != tuple(count):
            rows = [dict(r) for r in connection.execute("SELECT * FROM official_schools")]
            for r in rows:
                r["words"] = {loose(w) for w in plain(f"{r['name']} {r['name_ar']} {r['short_name']}").split()}
                r["core"] = _core(r["name"])
                r["town"] = plain(commune(r["commune"]))
            _cache.update(key=tuple(count), rows=rows)
        return _cache["rows"]


def card(row):
    level = next(label for lv, label in DATASETS.values() if lv == row["level"])
    source = SOURCES.get(row["level"], MENPS)
    prefix = "mesrsi" if source == HIGHER else "menps"
    return {"id": row.get("id"), "key": f"{prefix}:{row['level']}:{row['name']}|{commune(row['commune'])}", "name": nice(row["name"]),
            "official_name": row["name"], "name_ar": row["name_ar"], "address": row["address"],
            "address_ar": row["address_ar"], "commune": commune(row["commune"]), "province": row["province"],
            "region": row["region"], "level": row["level"], "level_label": level, "source": source,
            "short_name": row.get("short_name") or "", "parent": " ".join(str(row.get("parent") or "").split()).strip(" -")}


def search(connection, text, place="", limit=8):
    """The official schools named so (every word typed, in French or Arabic, the kind's words left out), in the
    town given first: exact names first."""
    ensure(connection)
    words = [w for w in plain(text).split() if w not in KIND_WORDS] or plain(text).split()
    if not words:
        return []
    town = plain(commune(place))
    core = " ".join(words)
    sounds = [loose(w) for w in words]
    found = []
    for r in _all(connection):
        if not all(any(x.startswith(w) for x in r["words"]) for w in sounds):
            continue
        town_words = r["town"] + " " + plain(r["province"])
        found.append(((r["core"] != core and plain(r["short_name"]) != core), not (town and town in town_words), len(r["core"]),
                      r["name"], r))
    found.sort(key=lambda f: f[:4])
    return [card(f[-1]) for f in found[:limit]]


def by_id(connection, school_id):
    """One school of the lists, as card() shows it, or None."""
    ensure(connection)
    row = next((r for r in _all(connection) if r["id"] == school_id), None)
    return card(row) if row else None


def towns(connection):
    """{plain name: the name as written} of every commune and province of the lists (the cache's)."""
    rows = _all(connection)
    if _cache.get("towns_key") != _cache.get("key"):
        out = {}
        for r in rows:
            for name in (commune(r["commune"]), re.sub(r"^\s*(Préfecture|Prefecture|Province)\s*(d'arrondissements)?\s*:?\s*(de |d'|du )?", "", str(r["province"] or ""), flags=re.I)):
                name = " ".join(str(name or "").split())
                if name and plain(name) not in out:
                    out[plain(name)] = nice(name) if not name.isupper() else " ".join(w.capitalize() for w in name.split())
        _cache.update(towns=out, towns_key=_cache.get("key"))
    return _cache["towns"]


def split(connection, text):
    """What was typed, as a name and a town, when it ends with a town of the lists: EMSI casablanca → (EMSI, Casablanca).
    The town as written in the lists; ("…", "") when no town ends it."""
    ensure(connection)
    words = " ".join(str(text or "").split()).split(" ")
    known = towns(connection)
    for n in (3, 2, 1):
        if len(words) > n:
            tail = plain(" ".join(words[-n:]))
            if tail in known:
                return " ".join(words[:-n]).strip(" ,-"), known[tail]
    return " ".join(words), ""


def state(connection):
    """When the lists were looked at, and how many schools of each are kept."""
    ensure(connection)
    counts = dict(connection.execute("SELECT level, COUNT(*) FROM official_schools GROUP BY level").fetchall())
    s = _state(connection)
    return {"checked": s.get("checked") or None, "source": f"{MENPS}; {HIGHER}",
            "lists": [{"level": lv, "label": label, "schools": counts.get(lv, 0)} for lv, label in DATASETS.values()]}


def keep_fresh(database, stop):
    """In the background: the lists fetched once a month (first an hour after a start, to leave the start
    alone). A failure is tried again the next day."""
    if stop.wait(3600):
        return
    while True:
        connection = db.connect(database)
        try:
            refresh(connection)
        except Exception:  # noqa: BLE001 - tried again tomorrow
            log.exception("official schools")
        finally:
            connection.close()
        if stop.wait(86400):
            return
