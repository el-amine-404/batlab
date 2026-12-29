"""The family tree as a text file: written from a made-up Gramps, read back, changes planned with their lines,
problems found, and applied with If-Match. The Gramps here is a small store in memory, nothing real."""
import copy
import unittest

from photoindex import tree, treefile


def date(y, m=0, d=0, mod=0):
    return {"_class": "Date", "dateval": [d, m, y, False], "modifier": mod, "quality": 0}


class Store:
    """Gramps Web's API for the objects photoindex uses: lists with keys, one with its ETag, PUT with If-Match,
    POST /api/objects/ (ids given as Gramps does)."""

    def __init__(self):
        self.objects = {"people": {}, "families": {}, "events": {}, "places": {}, "notes": {}}
        self.version = {}
        self.counts = {"people": 0, "families": 0, "events": 0, "places": 0, "notes": 0}
        self.sent = []

    def put(self, kind, obj):
        prefix = {"people": "I", "families": "F", "events": "E", "places": "P", "notes": "N"}[kind]
        if "gramps_id" not in obj:
            self.counts[kind] += 1
            obj["gramps_id"] = f"{prefix}{self.counts[kind] + 100:04d}"
        self.objects[kind][obj["handle"]] = obj
        self.version[obj["handle"]] = self.version.get(obj["handle"], 0) + 1

    def call(self, method, path, body=None, if_match=None, etag=False):
        self.sent.append((method, path))
        kind = path.split("/")[2]
        if method == "POST" and path == "/api/objects/":
            for o in body:
                cls = {"Person": "people", "Family": "families", "Event": "events", "Place": "places", "Note": "notes"}[o["_class"]]
                self.put(cls, copy.deepcopy(o))
            return [{"_class": o["_class"], "new": {"gramps_id": self.objects[{"Person": "people", "Family": "families", "Event": "events",
                     "Place": "places", "Note": "notes"}[o["_class"]]][o["handle"]]["gramps_id"]}} for o in body]
        rest = path.split("/")[3]
        if method == "GET" and rest.startswith("?"):
            return [copy.deepcopy(o) for o in self.objects[kind].values()]
        if method == "GET":
            obj = copy.deepcopy(self.objects[kind][rest])
            return (obj, f"v{self.version[rest]}") if etag else obj
        if method == "PUT":
            if if_match != f"v{self.version[rest]}":
                raise tree.Changed("412")
            self.put(kind, copy.deepcopy(body))
            return {}
        raise AssertionError(path)


def made_up():
    g = Store()
    g.put("places", {"handle": "pl1", "gramps_id": "P0001", "name": {"value": "Testville"}})
    g.put("events", {"handle": "e1", "gramps_id": "E0001", "type": "Birth", "date": date(1960, 5, 1), "place": "pl1"})
    g.put("events", {"handle": "e2", "gramps_id": "E0002", "type": "Birth", "date": date(1990)})
    g.put("events", {"handle": "e3", "gramps_id": "E0003", "type": "Death", "date": date(2010, 1, 2)})
    g.put("events", {"handle": "e4", "gramps_id": "E0004", "type": "Birth", "date": date(1950, mod=3)})
    for h, gid, given, surname, gender, events, birth, death in (
            ("h1", "I0001", "Bilal", "Test", 1, ["e1"], 0, -1), ("h2", "I0002", "Carla", "Test", 0, ["e4", "e3"], 0, 1),
            ("h3", "I0003", "Adam", "Test", 1, ["e2"], 0, -1), ("h4", "I0004", "Dina", "Other", 0, [], -1, -1)):
        g.put("people", {"handle": h, "gramps_id": gid, "gender": gender, "event_ref_list": [{"ref": e} for e in events],
                         "birth_ref_index": birth, "death_ref_index": death, "note_list": [],
                         "primary_name": {"first_name": given, "nick": "", "surname_list": [{"surname": surname, "primary": True}]}})
    g.put("families", {"handle": "f1", "gramps_id": "F0001", "father_handle": "h1", "mother_handle": "h2", "type": "Married",
                       "child_ref_list": [{"ref": "h3", "frel": "Birth", "mrel": "Birth"}], "event_ref_list": []})
    return g


class TreeFileTest(unittest.TestCase):
    def setUp(self):
        self.g = made_up()
        self.text = treefile.export(treefile.read(self.g), made="2026-01-01 00:00")

    def plan(self, text):
        return treefile.plan(treefile.read(self.g), text)

    def test_the_file_says_the_tree_and_reads_back_as_no_change(self):
        for line in ("person I0001  # Bilal Test", "  born: 1960-05-01 in Testville", "  born: about 1950",
                     "  died: 2010-01-02", "  died: no", "family F0001  # Bilal Test + Carla Test", "  father: I0001  # Bilal Test",
                     "  type: married", "  child: I0003  # Adam Test", "# photoindex family tree, version 1: 4 people, 1 families, 2026-01-01 00:00"):
            self.assertIn(line, self.text)
        out = self.plan(self.text)
        self.assertEqual((out["steps"], out["problems"], out["warnings"]), ([], [], []))

    def test_changes_new_people_and_a_new_family_are_planned_with_their_lines_then_applied(self):
        text = self.text.replace("  given: Adam", "  given: adam noah").replace("  born: 1990", "  born: 1990-07-04 in Newtown")
        text += ("\nperson new:baby\n  given: Nour\n  surname: Test\n  sex: woman\n  born: 2020\n"
                 "\nfamily new\n  father: I0003\n  mother: I0004\n  type: married\n  married: 2015-06 in Testville\n"
                 "  child: new:baby\n  child: new:kid adopted\n\nperson new:kid\n  given: Rami\n  work: Student\n  note: Came in 2021\n")
        out = self.plan(text)
        self.assertEqual(out["problems"], [])
        said = [s["text"] for s in out["steps"]]
        self.assertIn("I0003 Adam Test: First names: Adam → Adam Noah; Born: 1990 → 1990-07-04 in Newtown", said)
        self.assertIn("Add Nour Test (new:baby): born 2020", said)
        self.assertTrue(any(s.startswith("New family: Adam Test + Dina Other, children Nour Test, Rami") for s in said), said)
        done = treefile.apply(self.g, text, out["fingerprint"])
        self.assertEqual(sorted(done["made"]), ["new:baby", "new:kid"])
        again = treefile.export(treefile.read(self.g))
        nour = done["made"]["new:baby"]
        self.assertIn("  given: Adam Noah", again)
        self.assertIn("  born: 1990-07-04 in Newtown", again)
        self.assertIn(f"person {nour}  # Nour Test", again)
        self.assertIn(f"  child: {done['made']['new:kid']} adopted  # Rami", again)
        self.assertIn("  married: 2015-06 in Testville", again)
        self.assertIn("  work: Student", again)
        self.assertIn("  # note: Came in 2021", again)
        self.assertEqual(self.plan(again)["steps"], [])  # read back: nothing more to do
        # The place said twice is made once.
        self.assertEqual(sorted(p["name"]["value"] for p in self.g.objects["places"].values()), ["Newtown", "Testville"])

    def test_a_child_taken_out_and_a_divorce_are_said_and_done(self):
        left = self.plan(self.text.replace("  child: I0003  # Adam Test\n", ""))
        self.assertEqual(left["steps"], [])  # no child line: left as it is, and said
        self.assertIn("has no child line: its 1 child is left in it", left["warnings"][0]["text"])
        text = self.text.replace("  child: I0003  # Adam Test", "  child: none").replace("  type: married", "  type: married\n  divorced: 2005")
        out = self.plan(text)
        self.assertEqual([s["text"] for s in out["steps"]],
                         ["F0001 Bilal Test + Carla Test: Divorced: not said → 2005; child Adam Test taken out of the family"])
        treefile.apply(self.g, text, out["fingerprint"])
        family = self.g.objects["families"]["f1"]
        self.assertEqual(family["child_ref_list"], [])
        self.assertEqual(self.g.objects["events"][family["event_ref_list"][0]["ref"]]["type"], "Divorce")

    def test_problems_come_with_their_line_and_nothing_is_written(self):
        text = ("person I0009\n  given: X\nperson I0001\n  born: 31-12-1960\n  colour: blue\nperson I0001\n"
                "family F0001\n  child: I0001\nfamily new\n  child: new:nobody\n  given: Y\nnot a block\n")
        out = self.plan(text)
        said = {(p["line"], p["text"].split(":")[0]) for p in out["problems"]}
        self.assertIn((1, "I0009 is not in the family tree (merged or deleted there?). Someone new is new"), said)
        self.assertTrue(any(n == 4 and "Born" in t for n, t in ((p["line"], p["text"]) for p in out["problems"])))
        self.assertTrue(any(p["line"] == 5 and "Not a line of a person" in p["text"] for p in out["problems"]))
        self.assertTrue(any(p["line"] == 6 and "twice" in p["text"] for p in out["problems"]))
        self.assertTrue(any(p["line"] == 8 and "a parent and a child" in p["text"] for p in out["problems"]))
        self.assertTrue(any(p["line"] == 10 and "new:nobody is not in the file" in p["text"] for p in out["problems"]))
        self.assertTrue(any(p["line"] == 12 and "starts with person or family" in p["text"] for p in out["problems"]))
        before = copy.deepcopy(self.g.objects)
        with self.assertRaises(tree.Refused):
            treefile.apply(self.g, text, out["fingerprint"])
        self.assertEqual(self.g.objects, before)

    def test_someone_their_own_ancestor_is_refused(self):
        text = "family new\n  father: I0003\n  child: I0001\n"
        self.assertTrue(any("their own ancestor" in p["text"] for p in self.plan(text)["problems"]))

    def test_a_name_already_in_the_tree_and_two_birth_families_are_warned(self):
        text = "person new:k\n  given: Bilal\n  surname: test\n\nfamily new\n  father: I0004\n  child: I0003\n"
        out = self.plan(text)
        said = " ".join(w["text"] for w in out["warnings"])
        self.assertIn("Bilal Test (new:k) may already be I0001 (born 1960-05-01 in Testville)", said)
        self.assertIn("I0003 Adam Test would be a child by birth of two families", said)

    def test_a_death_is_not_taken_away_and_a_date_it_cant_show_is_kept(self):
        text = self.text.replace("  died: 2010-01-02", "  died: no")
        out = self.plan(text)
        self.assertEqual(out["steps"], [])
        self.assertTrue(any("not taken away" in w["text"] for w in out["warnings"]))

    def test_changed_in_gramps_meanwhile_nothing_is_written(self):
        text = self.text.replace("  given: Dina", "  given: Dora")
        out = self.plan(text)
        self.g.put("people", {**self.g.objects["people"]["h4"], "primary_name": {"first_name": "Dina", "nick": "Lili",
                   "surname_list": [{"surname": "Other", "primary": True}]}})
        with self.assertRaises(tree.Refused) as said:
            treefile.apply(self.g, text, out["fingerprint"])
        self.assertIn("changed since the file was checked", str(said.exception))
        self.assertEqual(self.g.objects["people"]["h4"]["primary_name"]["first_name"], "Dina")
