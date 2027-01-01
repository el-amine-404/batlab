import os
import shutil
import tempfile
import unittest

import numpy as np
from PIL import Image

from photoindex import browse, dashboard, db, people, words
from test_dashboard import add


def unit(*values):
    v = np.zeros(768, np.float32)
    v[:len(values)] = values
    return v / np.linalg.norm(v)


class FakeLooks:
    """A picture's "description": its mean colour, so red and blue pictures are far apart."""

    def __init__(self):
        self.seen = 0

    def describe(self, images):
        self.seen += len(images)
        return np.stack([unit(*(np.asarray(i, np.float32).mean((0, 1)) + 1)) for i in images])


class FakeWords:
    def __init__(self):
        self.asked = []

    def describe(self, texts):
        self.asked += texts
        return np.stack([unit(255, 1, 1) if "red" in t else unit(1, 1, 255) for t in texts])


class WordsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "index.db")
        self.c = db.connect(self.path)
        people.ensure(self.c)
        self.cache = os.path.join(self.tmp, "thumbs")
        os.makedirs(self.cache)

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def picture(self, file_id, colour):
        Image.new("RGB", (36, 24), colour).save(os.path.join(self.cache, f"{file_id}.jpg"))

    def test_described_once_again_when_the_file_changes_and_only_with_a_small_picture(self):
        red = add(self.c, "a/red.jpg")
        blue = add(self.c, "a/blue.mp4", kind="video")
        add(self.c, "a/none.jpg")  # no small picture yet: next time
        self.picture(red, (250, 0, 0))
        self.picture(blue, (0, 0, 250))
        looks = FakeLooks()
        self.assertEqual(words.describe(self.c, self.cache, looks)["described"], 2)
        self.assertEqual(words.describe(self.c, self.cache, looks)["described"], 0)
        self.c.execute("UPDATE files SET data_md5 = 'other' WHERE id = ?", (red,))
        self.assertEqual(words.describe(self.c, self.cache, looks)["described"], 1)
        self.assertEqual(looks.seen, 3)

    def test_found_by_words_closest_first_with_the_other_filters(self):
        red = add(self.c, "a/red.jpg", taken="2020-01-01T10:00:00")
        pink = add(self.c, "a/pink.jpg", taken="2019-01-01T10:00:00")
        blue = add(self.c, "b/blue.jpg")
        elsewhere = add(self.c, "b/red2.jpg")
        for f, colour in ((red, (250, 0, 0)), (pink, (250, 90, 90)), (blue, (0, 0, 250)), (elsewhere, (240, 10, 10))):
            self.picture(f, colour)
        words.describe(self.c, self.cache, FakeLooks())
        model = FakeWords()
        finder = words.Search(lambda: model, lambda: db.connect(self.path))
        found = finder.find("  something   red ", least=0.85)
        self.assertEqual(found.text, "something red")
        self.assertEqual(set(found.score), {red, pink, elsewhere})
        self.assertGreater(found.score[red], found.score[pink])
        finder.find("something red", least=0.85)
        self.assertEqual(model.asked, ["something red"])  # described once, kept

        snap = dashboard.Snapshot(self.c)
        x = browse.extras(self.c, snap)
        out = browse.find(snap, x, sort="match", shows=found)
        self.assertEqual([f["id"] for f in out["files"]][-1], pink)  # the least alike last
        self.assertEqual(out["total"], 3)
        self.assertIn("match", out["files"][0])
        inside = browse.find(snap, x, folder="a", sort="match", shows=found)
        self.assertEqual([f["id"] for f in inside["files"]], [red, pink])
        dated = browse.find(snap, x, folder="a", sort="date", shows=found)
        self.assertEqual([f["id"] for f in dated["files"]], [pink, red])
        blues = browse.find(snap, x, sort="match", shows=finder.find("blue", least=0.85))
        self.assertEqual([f["id"] for f in blues["files"]], [blue])

    def test_the_model_is_let_go_when_unused(self):
        add(self.c, "a/x.jpg")
        finder = words.Search(FakeWords, lambda: db.connect(self.path))
        finder.IDLE_S = 0
        finder.find("red")
        self.assertTrue(finder.release())
        self.assertEqual(finder.find("") , None)

    def test_likelihood_is_siglip_s_own(self):
        self.assertAlmostEqual(float(words.likelihood(-words.BIAS / words.SCALE)), 0.5)


if __name__ == "__main__":
    unittest.main()
