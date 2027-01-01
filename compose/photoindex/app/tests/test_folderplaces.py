"""Places for whole folders (folderplaces.py): which guess comes first, and that a wrong town is not guessed."""

import sqlite3
import unittest
from types import SimpleNamespace as NS

from photoindex import folderplaces


class Towns:
    """Two made-up towns; a word that is a town somewhere else (Ain) is one too, in another country."""

    names = {"testville": (45.50, -7.25, "Testville", "Testland", 90000), "ain": (10.0, 10.0, "Ain", "Farland", 20000)}

    def named(self, text):
        town = self.names.get(text.lower())
        return town[:4] if town else None


def item(i, folder, lat=None, lon=None, date=(2015, 7, 20), kind="photo"):
    return NS(id=i, folder=folder, kind=kind, lat=lat, lon=lon, date=date)


def town_name(lat, lon):
    return "Testville, Testland"


HOME = {"id": 9, "name": "Home on Test Street, Testville", "lat": 45.51, "lon": -7.26, "error_m": 10, "radius_m": 60,
        "private": 1, "kind": "home", "details": {"whose": "ours", "since": "2010", "until": "2016"}}
CAPE = {"id": 3, "name": "Cap Testel", "lat": 45.33, "lon": -7.40, "error_m": 10, "radius_m": 60, "private": 0, "kind": "nature", "details": {}}


def cards(items, saved=(HOME, CAPE)):
    return {c["folder"]: c for c in folderplaces.cards(items, list(saved), towns=Towns(), town_name=town_name)}


class Guesses(unittest.TestCase):
    def test_the_folders_beside_it_within_1_km(self):
        items = [item(1, "06_TRIPS/TESTLAND/TESTVILLE/2015-07-20_BEACH", 45.60, -7.10),
                 item(2, "06_TRIPS/TESTLAND/TESTVILLE/2015-07-21_BEACH", 45.6001, -7.1001),
                 item(3, "06_TRIPS/TESTLAND/TESTVILLE/2016-01-02", 45.6002, -7.1),
                 item(4, "06_TRIPS/TESTLAND/TESTVILLE/2017-03-03"), item(5, "06_TRIPS/TESTLAND/TESTVILLE/2017-03-03")]
        c = cards(items)["06_TRIPS/TESTLAND/TESTVILLE/2017-03-03"]
        self.assertEqual((c["level"], c["files"], c["suggestions"][0]["how"]), ("likely", 2, "others"))
        self.assertAlmostEqual(c["suggestions"][0]["lat"], 45.6001, places=3)
        self.assertLess(c["suggestions"][0]["error_m"], 1000)
        # Its town is a second guess: the folder above is named after it.
        self.assertIn("town", [s["how"] for s in c["suggestions"]])

    def test_a_middle_at_a_saved_place_is_that_place(self):
        items = [item(k, "06_TRIPS/TESTLAND/CAPE/2015-0%d" % k, 45.3301, -7.4001) for k in range(1, 5)] + [item(9, "06_TRIPS/TESTLAND/CAPE/2020")]
        s = cards(items)["06_TRIPS/TESTLAND/CAPE/2020"]["suggestions"][0]
        self.assertEqual((s["saved"], s["label"], s["how"]), (3, "Cap Testel", "others"))

    def test_named_after_a_town(self):
        c = cards([item(1, "06_TRIPS/TESTLAND/TESTVILLE")])["06_TRIPS/TESTLAND/TESTVILLE"]
        s = c["suggestions"][0]
        self.assertEqual((s["how"], s["label"], s["error_m"], c["level"]), ("town", "Testville, Testland", 5000, "likely"))

    def test_a_word_of_a_name_alone_is_no_town(self):
        # "AIN_TEST_PLACE" has a town's name as one word of it: not guessed (it was 1,600 km off on the library).
        c = cards([item(1, "06_TRIPS/TESTLAND/AIN_TEST_PLACE")])["06_TRIPS/TESTLAND/AIN_TEST_PLACE"]
        self.assertEqual((c["level"], c["suggestions"]), ("none", []))

    def test_a_town_of_another_country_is_not_guessed(self):
        c = cards([item(1, "06_TRIPS/TESTLAND/AIN")])["06_TRIPS/TESTLAND/AIN"]
        self.assertEqual(c["level"], "none")
        self.assertEqual(cards([item(1, "06_TRIPS/TESTLAND/TESTVILLE")])["06_TRIPS/TESTLAND/TESTVILLE"]["level"], "likely")
        # With no country folder above, the town is taken wherever it is.
        self.assertEqual(cards([item(1, "06_TRIPS/AIN")])["06_TRIPS/AIN"]["suggestions"][0]["label"], "Ain, Farland")

    def test_a_date_before_the_town_is_left_out(self):
        c = cards([item(1, "06_TRIPS/2015-07-20_TESTVILLE")])["06_TRIPS/2015-07-20_TESTVILLE"]
        self.assertEqual(c["suggestions"][0]["how"], "town")

    def test_a_place_of_yours_in_the_name(self):
        c = cards([item(1, "12_PHOTOGRAPHY/SKY/CAP_TESTEL_SUNSET")])["12_PHOTOGRAPHY/SKY/CAP_TESTEL_SUNSET"]
        self.assertEqual((c["suggestions"][0]["how"], c["suggestions"][0]["saved"]), ("saved", 3))

    def test_a_place_named_after_its_town_is_no_guess_for_the_town(self):
        town_home = {**HOME, "id": 20, "name": "Home in Testville", "details": {"whose": "ours"}}
        c = cards([item(1, "06_TRIPS/TESTLAND/TESTVILLE")], saved=(town_home,))["06_TRIPS/TESTLAND/TESTVILLE"]
        self.assertEqual([s["how"] for s in c["suggestions"]], ["town"])
        street = cards([item(1, "11_HOUSES/01_TESTVILLE_AV_TEST_STREET")])["11_HOUSES/01_TESTVILLE_AV_TEST_STREET"]
        self.assertEqual((street["suggestions"][0]["how"], street["suggestions"][0]["saved"]), ("saved", 9))

    def test_home_in_its_years_is_a_guess_to_look_at(self):
        c = cards([item(1, "02_BIRTHDAYS/01_TEST/2012", date=(2012, 5, 1)), item(2, "02_BIRTHDAYS/01_TEST/2012", date=(2012, 5, 1))])["02_BIRTHDAYS/01_TEST/2012"]
        s = c["suggestions"][0]
        self.assertEqual((s["how"], s["saved"], s["level"], c["level"]), ("home", 9, "check", "check"))

    def test_no_home_guess_out_of_its_years_or_for_a_trip(self):
        self.assertEqual(cards([item(1, "02_BIRTHDAYS/01_TEST/2019", date=(2019, 5, 1))])["02_BIRTHDAYS/01_TEST/2019"]["level"], "none")
        self.assertEqual(cards([item(1, "06_TRIPS/X/2012", date=(2012, 5, 1))])["06_TRIPS/X/2012"]["level"], "none")

    def test_two_homes_at_once_make_no_guess(self):
        other = {**HOME, "id": 10, "name": "Home on Second Street, Testville", "details": {"whose": "ours", "since": "2011"}}
        c = cards([item(1, "09_ME/SELFIES/2012", date=(2012, 5, 1))], saved=(HOME, other))["09_ME/SELFIES/2012"]
        self.assertEqual(c["level"], "none")

    def test_the_same_day_elsewhere_is_only_a_hint(self):
        items = [item(k, f"09_ME/PHONE/DAY_{k}", 45.70, -7.00, date=(2018, 8, 1)) for k in range(1, 4)]
        items.append(item(9, "01_FAMILY/ENSEMBLE/2018/CAMERA", date=(2018, 8, 1)))
        c = cards(items)["01_FAMILY/ENSEMBLE/2018/CAMERA"]
        self.assertEqual((c["suggestions"][0]["how"], c["level"]), ("day", "check"))

    def test_folders_with_a_place_are_left_out_and_order(self):
        items = [item(1, "A/B/HAS", 45.6, -7.1), item(2, "A/B/HAS"), item(3, "06_TRIPS/TESTLAND/TESTVILLE"),
                 item(4, "09_ME/NOTHING", date=None), item(5, "09_ME/NOTHING", date=None), item(6, "09_ME/NOTHING", date=None)]
        out = folderplaces.cards(items, [HOME, CAPE], towns=Towns(), town_name=town_name)
        self.assertEqual([c["folder"] for c in out], ["06_TRIPS/TESTLAND/TESTVILLE", "09_ME/NOTHING"])
        self.assertIsNone(out[1]["first"])

    def test_skipped_last(self):
        items = [item(1, "06_TRIPS/TESTLAND/TESTVILLE"), item(2, "09_ME/NOTHING")]
        out = folderplaces.cards(items, [HOME], skipped={"06_TRIPS/TESTLAND/TESTVILLE"}, towns=Towns(), town_name=town_name)
        self.assertEqual([c["folder"] for c in out], ["09_ME/NOTHING", "06_TRIPS/TESTLAND/TESTVILLE"])

    def test_homes_without_years(self):
        no_years = {**HOME, "id": 11, "details": {"whose": "ours"}}
        family = {**HOME, "id": 12, "details": {"whose": "family"}}
        self.assertEqual([h["id"] for h in folderplaces.homes_without_years([HOME, no_years, family, CAPE])], [11])

    def test_skip_and_back(self):
        c = sqlite3.connect(":memory:")
        self.addCleanup(c.close)
        folderplaces.skip(c, "A/B")
        self.assertEqual(folderplaces.skipped(c), {"A/B"})
        folderplaces.skip(c, "A/B", back=True)
        self.assertEqual(folderplaces.skipped(c), set())


if __name__ == "__main__":
    unittest.main()


class Homes(unittest.TestCase):
    def test_each_home_says_the_folders_it_guesses_and_two_at_once_are_a_clash_left_unguessed(self):
        later = {**HOME, "id": 10, "name": "Home on Test Avenue", "details": {"whose": "ours", "since": "2015"}}
        aunt = {**HOME, "id": 11, "name": "Aunt Lina's home", "details": {"whose": "family", "who": "Aunt Lina", "since": "2001", "until": "2003"}}
        bare = {**HOME, "id": 12, "name": "Home with no years", "details": {"whose": "ours"}}
        items = [item(1, "01_FAMILY/2012_A", date=(2012, 5, 1)), item(2, "01_FAMILY/2012_A", date=(2012, 5, 1)),
                 item(3, "01_FAMILY/2015_B", date=(2015, 5, 1)), item(4, "01_FAMILY/2019_C", date=(2019, 5, 1))]
        saved = [HOME, later, aunt, bare, CAPE]
        made = folderplaces.cards(items, saved, towns=Towns(), town_name=town_name)
        out = folderplaces.homes(items, saved, made, 2027)
        by = {h["id"]: h for h in out["homes"]}
        self.assertEqual([h["id"] for h in out["homes"]], [9, 10, 12, 11])  # yours by year, no years after, others last
        self.assertEqual((by[9]["folders"], by[9]["files"]), (1, 2))  # 2012: only the first
        self.assertEqual((by[10]["folders"], by[10]["since"], by[10]["until"]), (1, 2015, None))  # 2019: only the later one
        self.assertEqual(out["clashes"], [{"from": 2015, "to": 2016, "homes": [9, 10]}])
        self.assertEqual(out["unguessed"], {"folders": 1, "files": 1})  # 2015: both, which one?
        self.assertEqual((out["first"], out["last"]), (2001, 2027))


class Events(unittest.TestCase):
    def test_a_folder_s_placeless_files_split_into_events_by_a_two_hours_gap_or_a_new_day(self):
        def at(i, when, lat=None):
            x = item(i, "01_FAMILY/2019_TRIP", lat=lat)
            x.when, x.path = when, f"01_FAMILY/2019_TRIP/{i}.jpg"
            return x
        items = [at(1, "2019-07-20T10:00:00"), at(2, "2019-07-20T11:30:00"), at(3, "2019-07-20T14:00:00"),
                 at(4, "2019-07-21T00:30:00"), at(5, "2019-07-20T10:10:00", lat=45.5), at(6, None)]
        got = folderplaces.events_of(items, "01_FAMILY/2019_TRIP")
        self.assertEqual([[f["id"] for f in e["files"]] for e in got], [[1, 2], [3], [4], [6]])
        self.assertEqual((got[0]["first"], got[0]["last"], got[-1]["first"]), ("2019-07-20T10:00", "2019-07-20T11:30", None))
