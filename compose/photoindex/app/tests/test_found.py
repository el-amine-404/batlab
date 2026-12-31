import random
import types
import unittest

from photoindex import found

HOME = (45.5, -7.25)  # Testville, made up


def item(i, lat, lon, folder="01_FAMILY/HOME", day=1, error=8.0, by_hand=False):
    return types.SimpleNamespace(id=i, lat=lat, lon=lon, error_m=error, folder=folder, date=(2020, 1, day), place_by_hand=by_hand)


def around(start, n, centre, metres, **kw):
    r = random.Random(start)
    return [item(start + k, centre[0] + r.uniform(-1, 1) * metres / 111320, centre[1] + r.uniform(-1, 1) * metres / 78000,
                 day=1 + k % 28, **kw) for k in range(n)]


class FoundTest(unittest.TestCase):
    def test_a_home_whose_gps_wanders_is_one_group_not_many_points(self):
        snap = types.SimpleNamespace(items=around(1, 60, HOME, 35))
        f = found.Found(snap, [])
        self.assertEqual(len(f.groups), 1)
        self.assertEqual(f.groups[0]["photos"], 60)
        self.assertLess(found.metres(*HOME, f.groups[0]["lat"], f.groups[0]["lon"]), 15)
        self.assertEqual(len(f.groups[0]["previews"]), found.PREVIEWS)

    def test_photos_near_a_place_set_to_none_are_offered_under_it_not_as_a_new_spot(self):
        items = around(1, 30, HOME, 30) + around(100, 5, (45.52, -7.25), 10)  # 2 km away: a spot of its own
        f = found.Found(types.SimpleNamespace(items=items), [{"id": 7, "name": "Home in Testville", "lat": HOME[0], "lon": HOME[1], "error_m": 10}],
                        set_to={1: 7})
        self.assertEqual(len(f.files_of(7)), 1)
        self.assertEqual(len(f.near[7]), 29)
        self.assertEqual(f.ids_at("n7"), {i.id for i in items[1:30]})
        self.assertEqual([g["photos"] for g in f.groups], [5])
        self.assertEqual(len(f.groups[0]["points"]), 5)

    def test_set_to_a_place_by_name_counts_wherever_its_point_is(self):
        far = item(1, 46.0, -7.0)
        f = found.Found(types.SimpleNamespace(items=[far]), [{"id": 3, "name": "Cap Testel", "lat": HOME[0], "lon": HOME[1], "error_m": 10}],
                        set_to={1: 3})
        self.assertEqual(len(f.files_of(3)), 1)

    def test_approximate_places_and_few_photos_are_no_place_to_name(self):
        items = [item(1, 45.6, -7.3, error=5000), item(2, 45.6, -7.3, error=5000), item(3, 45.6, -7.3, error=5000),
                 item(4, 45.7, -7.1), item(5, 45.7, -7.1)]
        f = found.Found(types.SimpleNamespace(items=items), [])
        self.assertEqual(f.groups, [])
        self.assertEqual(f.lone, 2)

    def test_a_dismissed_spot_is_not_offered_again(self):
        f = found.Found(types.SimpleNamespace(items=around(1, 10, HOME, 20)), [], dismissed=[HOME])
        self.assertEqual(f.groups, [])

    def test_names_come_from_the_folder_the_map_and_a_place_near_it(self):
        g = {"lat": HOME[0], "lon": HOME[1], "days": 40, "folders": [{"path": "06_TRIPS/TESTLAND/2024-02-18_FAMILY_CAP_TESTEL", "photos": 9},
                                                                       {"path": "01_FAMILY/2014-08-04_FAMILY", "photos": 2}]}
        where = {"street": "Rue Test", "town": "Testville", "near": [{"name": "Testel Lighthouse", "about": "Lighthouse", "metres": 40}]}
        names = found.suggest(g, [{"id": 2, "name": "Grandparents' home", "lat": HOME[0] + 0.001, "lon": HOME[1]}], where)
        self.assertEqual([n["name"] for n in names], ["Cap Testel", "Testel Lighthouse", "Home on Rue Test, Testville", "Grandparents' home"])
        self.assertEqual(names[2].get("kind"), "home")
        self.assertEqual(names[3]["join"], 2)
        self.assertEqual(found.folder_name("2014-08-04_TO_2014-08-07_FAMILY"), "")


if __name__ == "__main__":
    unittest.main()
