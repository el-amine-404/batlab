import os
import shutil
import tempfile
import unittest

from photoindex import ages, browse, dashboard, db, people, tree
from test_dashboard import add


class AgeRulesTest(unittest.TestCase):
    def test_birth_dates_as_the_tree_keeps_them(self):
        self.assertEqual(ages.parse_birth("2014-05-03"), (2014, 5, 3))
        self.assertEqual(ages.parse_birth("2014-05"), (2014, 5, None))
        self.assertEqual(ages.parse_birth("2014"), (2014, None, None))
        self.assertEqual(ages.parse_birth("about 2014"), (2014, None, None))  # a word before: the year only
        self.assertEqual(ages.parse_birth("2014-13-40"), (2014, None, None))
        self.assertIsNone(ages.parse_birth(""))
        self.assertIsNone(ages.parse_birth("not known"))

    def test_an_age_is_exact_with_a_full_date_and_a_range_without(self):
        full = (2014, 5, 3)
        self.assertEqual(ages.say(ages.age(full, (2026, 5, 3))), "12")
        self.assertEqual(ages.say(ages.age(full, (2026, 5, 2))), "11")
        self.assertEqual(ages.say(ages.age(full, (2015, 1, 10))), "8 months")
        self.assertEqual(ages.say(ages.age(full, (2014, 5, 20))), "under a month")
        self.assertEqual(ages.say(ages.age(full, (2015, 6, 3))), "13 months")
        self.assertEqual(ages.say(ages.age(full, (2016, 5, 3))), "2")
        self.assertEqual(ages.age(full, (2014, 5, 2)), {"before": True})
        self.assertEqual(ages.say(ages.age((2014, None, None), (2026, 8, 1))), "11 or 12")
        self.assertEqual(ages.say(ages.age((2014, None, None), (2014, 8, 1))), "0")
        self.assertEqual(ages.age((2014, None, None), (2013, 12, 31)), {"before": True})
        self.assertEqual(ages.say(ages.age((2014, 5, None), (2026, 6, 1))), "12")
        self.assertEqual(ages.say(ages.age((2014, 5, None), (2026, 5, 20))), "11 or 12")  # the month of the birthday
        self.assertEqual(ages.say(ages.age((2014, 5, None), (2026, 4, 1))), "11")
        self.assertIsNone(ages.age(full, None))
        self.assertIsNone(ages.age(None, (2026, 1, 1)))


class AgesInTheLibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        tree.ensure(self.c)
        for gid, birth in (("I0001", "2014-05-03"), ("I0002", "1980")):
            self.c.execute("INSERT INTO tree_people (handle, gramps_id, given, surname, sex, birth, birth_place, death, death_place, notes, "
                           "parent_families, families) VALUES (?, ?, 'Test', 'Person', 'U', ?, '', '', '', '[]', '[]', '[]')", (gid.lower(), gid, birth))
        self.c.execute("INSERT INTO people (id, name, gramps_id, created, changed) VALUES (1, 'Karim', 'I0001', 'x', 'x'), "
                       "(2, 'Test Person', 'I0002', 'x', 'x'), (3, 'Not In The Tree', '', 'x', 'x')")

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def photo(self, path, taken, *who):
        fid = add(self.c, path, taken=taken)
        for pid in who:
            self.c.execute("INSERT INTO faces (file_id, t, x1, y1, x2, y2, score, size_px, person_id) VALUES (?, -1, .1, .1, .3, .3, .9, 90, ?)", (fid, pid))
        return fid

    def test_ages_per_person_before_birth_and_this_day_years_ago(self):
        a = self.photo("a/2020-05-03_TESTVILLE/a.jpg", "2020:05:03 10:00:00", 1, 2, 3)
        self.photo("a/2020-05-03_TESTVILLE/b.jpg", "2020:05:03 11:00:00", 1)
        c = self.photo("a/2023-05-03_TESTVILLE/c.jpg", "2023:05:03 11:00:00", 1)
        early = self.photo("a/2010-01-01_TESTVILLE/d.jpg", "2010:01:01 09:00:00", 1, 2)  # Karim not born yet: a mistake
        self.photo("a/none/e.jpg", None, 1)
        snap = dashboard.Snapshot(self.c)
        x = browse.extras(self.c, snap)
        born = ages.births(self.c)
        self.assertEqual(born, {1: (2014, 5, 3), 2: (1980, None, None)})
        self.assertEqual(ages.in_file(born, x.people[a], (2020, 5, 3)), {1: {"lo": 6, "hi": 6}, 2: {"lo": 39, "hi": 40}})
        mine = ages.of_person(born, 1, snap.items, x.people)
        self.assertEqual(mine, {"birth": "2014-05-03", "sure": True, "ages": [{"age": 6, "count": 2}, {"age": 9, "count": 1}],
                                "no_date": 1, "before_birth": 1})
        self.assertIsNone(ages.of_person(born, 3, snap.items, x.people))
        self.assertEqual(ages.with_age(born, 1, snap.items, x.people, 9), {c})
        self.assertEqual(ages.before_birth(born, snap.items, x.people), {1: [early]})
        days = ages.this_day(born, snap.items, x.people, 5, 3, 2027)
        self.assertEqual([(d["year"], d["ago"], d["count"]) for d in days], [(2023, 4, 1), (2020, 7, 2)])
        self.assertEqual(days[1]["files"][0], a)  # the most faces first
        self.assertEqual(days[1]["people"], [{"id": 1, "age": "6"}, {"id": 2, "age": "39 or 40"}, {"id": 3, "age": ""}])
        self.assertEqual(ages.this_day(born, snap.items, x.people, 5, 3, 2020), [])  # this year's own: not "years ago"


if __name__ == "__main__":
    unittest.main()
