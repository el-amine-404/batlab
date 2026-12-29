"""Morocco's official school lists: read from a made-up .xlsx (the Ministry's columns), kept, looked up, and a
circle made from one. No network: the fetching is given made-up answers."""
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from xml.sax.saxutils import escape

from photoindex import circles, db, people, schools

HEAD = ["NOM_ETABL", "NOM_ETABA", "AdresseL", "AdresseA", "LL_COM", "LL_PROV", "LL_REG"]


def xlsx(rows, head=None):
    """A small .xlsx: shared strings, one sheet, as Excel writes them."""
    strings, sheet = [], []
    for r, row in enumerate((head if head is not None else [HEAD]) + rows, 1):
        cells = []
        for c, text in enumerate(row):
            strings.append(text)
            cells.append(f'<c r="{chr(65 + c)}{r}" t="s"><v>{len(strings) - 1}</v></c>')
        sheet.append(f'<row r="{r}">{"".join(cells)}</row>')
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as book:
        book.writestr("xl/sharedStrings.xml", f'<sst xmlns="{ns}">' + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings) + "</sst>")
        book.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{ns}"><sheetData>{"".join(sheet)}</sheetData></worksheet>')
    return out.getvalue()


PRIVATE = [["Al Testoussia", "التستية", "N° 1, Rue Test", "رقم 1", "Testville (Mun.)", "Préfecture: Test", "Test-Region"],
           ["AL Testousia 2", "التستية 2", "Lot 2", "", "Testville (Mun.)", "Préfecture: Test", "Test-Region"],
           ["Ecole Autre", "مدرسة", "Rue 3", "", "Otherville (Mun.)", "Préfecture: Other", "Other-Region"]] + \
          [[f"Ecole {i}", "", "", "", "Testville (Mun.)", "", ""] for i in range(10)]
HIGH = [["LQ AL MOUTANABI", "ثانوية المتنبي", "Quartier Test", "", "Testville (Mun.)", "", ""]] + \
       [[f"LQ NUMBER {i}", "", "", "", "Otherville (Mun.)", "", ""] for i in range(10)]


# The Ministry of Higher Education's list: a title row, then its own header.
UNI_HEAD = [["Etablissements de l'enseignement supérieur universitaire public, made up"],
            ["Université", "Etablissement", "Etablissement (Abr)", "Effectifs", "المؤسسة", "الجامعة", "Ville", "Adresse"]]
UNI = [["Université Test - Testville -", "Faculté des Sciences Testville", "FS Testville", "100", "كلية العلوم", "جامعة", "Testville", "Avenue Test"]] + \
      [["Université Test - Testville -", f"Ecole Supérieure {i}", f"ES{i}", "1", "", "", "Otherville", ""] for i in range(10)]


class SchoolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        self.asked = []
        self.files = {"liste-des-etablissements-prives-2023": xlsx(PRIVATE), "liste-des-etablissements-publics-qualifiants": xlsx(HIGH),
                      "etablissements-de-l-enseignement-superieur-universitaire-public-ouverts": xlsx(UNI, UNI_HEAD)}
        self.release = "r1"
        schools.log.disabled = True  # the lists not given in a test are said missing

    def tearDown(self):
        schools.log.disabled = False
        self.c.close()
        shutil.rmtree(self.tmp)

    def get(self, url):
        self.asked.append(url)
        if url.startswith(schools.API):
            name = url[len(schools.API):]
            if name not in self.files:
                raise OSError("not there")
            return json.dumps({"result": {"resources": [
                {"id": "old", "format": "XLSX", "last_modified": "2023-01-01", "url": f"file:{name}:old"},
                {"id": "new", "format": "XLSX", "last_modified": f"2026-07-{self.release}", "url": f"file:{name}"}]}}).encode()
        assert not url.endswith(":old"), "the newest file is the one fetched"
        return self.files[url.split(":")[1]]

    def test_the_lists_are_kept_and_a_missing_one_is_tried_again_tomorrow(self):
        out = schools.refresh(self.c, get=self.get)
        self.assertEqual(out["lists"], {"private": 13, "high": 11, "university": 11})
        self.assertEqual(len(out["problems"]), 5)  # the five other lists: not there in this test
        state = schools.state(self.c)
        self.assertEqual({x["level"]: x["schools"] for x in state["lists"] if x["schools"]}, {"private": 13, "high": 11, "university": 11})
        self.assertLess(state["checked"], __import__("time").time() - schools.EVERY + 2 * 86400)
        self.asked.clear()
        self.assertEqual(schools.refresh(self.c, get=self.get), {"checked": False})  # not a day later
        self.assertEqual(self.asked, [])

    def test_a_new_release_replaces_its_list_and_the_same_one_is_not_fetched_again(self):
        schools.refresh(self.c, get=self.get)
        self.asked.clear()
        schools.refresh(self.c, get=self.get, force=True)
        self.assertIn("file:liste-des-etablissements-prives-2023", self.asked)
        self.files["liste-des-etablissements-prives-2023"] = xlsx(PRIVATE[:1] + PRIVATE[3:])
        self.release = "r2"
        out = schools.refresh(self.c, get=self.get, force=True)
        self.assertEqual(out["lists"]["private"], 11)

    def test_a_school_is_found_by_its_name_written_several_ways_or_in_arabic(self):
        schools.refresh(self.c, get=self.get)
        first = schools.search(self.c, "Groupe scolaire Al Testoussia", "Testville")[0]
        self.assertEqual((first["name"], first["name_ar"], first["commune"], first["level"], first["address"]),
                         ("Al Testoussia", "التستية", "Testville", "private", "N° 1, Rue Test"))
        self.assertEqual([s["name"] for s in schools.search(self.c, "testousia")][:2], ["Al Testoussia", "AL Testousia 2"])
        self.assertEqual(schools.search(self.c, "التستية")[0]["name"], "Al Testoussia")
        self.assertEqual(schools.search(self.c, "moutanabi")[0]["name"], "LQ AL Moutanabi")  # capitals made readable
        self.assertEqual(schools.search(self.c, ""), [])

    def test_a_circle_made_from_the_list_keeps_its_entry_and_address(self):
        schools.refresh(self.c, get=self.get)
        s = schools.search(self.c, "al testoussia")[0]
        now = db.now()
        pid = self.c.execute("INSERT INTO people (name, created, changed) VALUES ('Anna Test', ?, ?)", (now, now)).lastrowid
        circles.set_for(self.c, f"p{pid}", [{"new": {"name": s["name"], "kind": "school", "place": s["commune"], "official": s["key"],
                                                     "address": s["address"], "aka": [s["name_ar"]], "about": s["level_label"]},
                                             "role": "student", "since": "2005", "until": "2010"}], "t")
        row = self.c.execute("SELECT name, place, official, address, aka, about FROM circles").fetchone()
        self.assertEqual(tuple(row), ("Al Testoussia", "Testville", s["key"], "N° 1, Rue Test", "التستية", "Private school"))
        with self.assertRaises(people.Refused):
            circles.set_for(self.c, f"p{pid}", [{"new": {"name": "X", "kind": "school", "official": "made up"}, "role": "student"}], "t")


class UniversitiesAndTownsTest(SchoolsTest):
    """The universities' list (a title row first, its abbreviations and universities), and a town typed after a
    name."""

    def test_a_university_is_found_by_its_abbreviation_with_its_university(self):
        schools.refresh(self.c, get=self.get)
        found = schools.search(self.c, "FS Testville")[0]
        self.assertEqual((found["name"], found["short_name"], found["parent"], found["level"]),
                         ("Faculté des Sciences Testville", "FS Testville", "Université Test - Testville", "university"))
        self.assertTrue(found["key"].startswith("mesrsi:university:"))
        self.assertIn("Higher Education", found["source"])

    def test_a_town_at_the_end_is_split_off(self):
        schools.refresh(self.c, get=self.get)
        self.assertEqual(schools.split(self.c, "Acme school testville"), ("Acme school", "Testville"))
        self.assertEqual(schools.split(self.c, "Acme school"), ("Acme school", ""))
        self.assertEqual(schools.split(self.c, "Testville"), ("Testville", ""))  # the name alone is never taken
