"""Which way up (turns.py): the verdict, the guesses kept per picture, turned by itself once only, the photo list's
filter, and the model's sums. Made-up data only."""
import os
import shutil
import tempfile
import unittest

import numpy as np

from photoindex import browse, dashboard, db, fixes, people, turns
from tests.test_dashboard import add

UP = [0.97, 0.01, 0.01, 0.01]
LEFT = [0.001, 0.001, 0.002, 0.996]  # shown = upright turned 3 quarters clockwise: a quarter right stands it up


class Verdict(unittest.TestCase):
    def test_upright_or_not_sure(self):
        self.assertEqual(turns.verdict(UP, -0.05, None), ("up", 0))
        self.assertEqual(turns.verdict([0.2, 0.6, 0.1, 0.1], -0.05, 3), ("up", 0))

    def test_lying_down_is_left_as_it_is(self):
        self.assertEqual(turns.verdict(LEFT, 0.03, 1), ("lying", 0))

    def test_sure_only_when_both_agree(self):
        self.assertEqual(turns.verdict(LEFT, -0.02, 1), ("sure", 1))
        self.assertEqual(turns.verdict(LEFT, -0.02, 2), ("maybe", 1))   # Qwen3-VL chose another
        self.assertEqual(turns.verdict(LEFT, -0.02, -1), ("maybe", 1))  # no real top, it said
        self.assertEqual(turns.verdict(LEFT, -0.02, None), ("maybe", 1))  # not asked (a guess made on lab2)
        self.assertEqual(turns.verdict([0.02, 0.95, 0.02, 0.01], -0.02, 3), ("maybe", 3))  # 95 %: not sure enough

    def test_fix(self):
        self.assertEqual([turns.fix_of(np.eye(4)[k]) for k in range(4)], [0, 3, 2, 1])


class Kept(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        fixes.ensure(self.c)
        self.a = add(self.c, "01 Family/a/1.jpg")
        self.b = add(self.c, "01 Family/a/2.jpg")
        self.d = add(self.c, "01 Family/a/3.jpg")
        for f in (self.a, self.b, self.d):
            self.c.execute("UPDATE files SET data_md5 = ? WHERE id = ?", (f"md5-{f}", f))
        self.c.commit()

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def find(self, **kw):
        dashboard.forget()
        s = dashboard.Snapshot(self.c)
        return browse.find(s, browse.extras(self.c, s), **kw)

    def test_a_guess_is_for_the_picture_it_was_made_of(self):
        turns.store(self.c, [(self.a, f"md5-{self.a}", LEFT, -0.02, None)])
        self.assertEqual(turns.verdicts(self.c), {self.a: ("maybe", 1)})
        self.c.execute("UPDATE files SET data_md5 = 'another' WHERE id = ?", (self.a,))
        self.assertEqual(turns.verdicts(self.c), {})

    def test_sure_ones_turned_once_and_never_again(self):
        turns.store(self.c, [(self.a, f"md5-{self.a}", LEFT, -0.02, 1), (self.b, f"md5-{self.b}", LEFT, -0.02, None),
                             (self.d, f"md5-{self.d}", LEFT, -0.02, 1)])
        fixes.set_turn(self.c, [self.d], 2, "t")  # turned by hand before: left as the hand said
        out = turns.turn_sure(self.c)
        self.assertEqual((out["turned"], len(out["changes"])), (1, 1))
        self.assertEqual(fixes.turns(self.c), {self.a: 1, self.d: 2})
        self.assertEqual(turns.turned_by_itself(self.c), {self.a: 1})
        # Put back by hand: never turned by itself again.
        fixes.set_turn(self.c, [self.a], 0, "t", relative=False)
        self.assertEqual(turns.turn_sure(self.c)["turned"], 0)
        self.assertEqual((fixes.turns(self.c).get(self.a), turns.turned_by_itself(self.c)), (None, {}))

    def test_the_photo_list(self):
        turns.store(self.c, [(self.a, f"md5-{self.a}", LEFT, -0.02, 1), (self.b, f"md5-{self.b}", LEFT, -0.02, None),
                             (self.d, f"md5-{self.d}", LEFT, 0.04, 1)])
        turns.turn_sure(self.c)
        rows = {f["id"]: f for f in self.find()["files"]}
        self.assertEqual({f: rows[f]["is"]["turn"] for f in rows}, {self.a: "auto", self.b: "maybe", self.d: "ok"})
        self.assertEqual((rows[self.b]["turn_fix"], "turn_fix" in rows[self.a]), (1, False))
        self.assertEqual([f["id"] for f in self.find(wanted={"turn": ["maybe"]})["files"]], [self.b])
        self.assertEqual([f["id"] for f in self.find(wanted={"turn": ["auto"]})["files"]], [self.a])
        fixes.set_turn(self.c, [self.b], 1, "t")  # turned as it said: no longer maybe
        self.assertEqual({f["id"]: f["is"]["turn"] for f in self.find()["files"]}[self.b], "ok")


class ModelSums(unittest.TestCase):
    def test_four_views_together(self):
        # A made-up model whose view k says "turned k" when the picture is upright: every view agrees on upright.
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        W = np.zeros((768, 4), np.float32)
        for k in range(4):
            W[k, k] = 20
        words = np.zeros((8, 768), np.float32)
        words[:, 10] = 1
        upright = np.zeros((6, 768), np.float32)
        upright[:, 11] = 1
        np.savez(os.path.join(tmp, turns.MODEL), W=W, b=np.zeros(4, np.float32), lying=words, upright=upright)
        m = turns.Model(tmp)
        views = np.zeros((4, 768), np.float32)
        for q in range(4):
            views[q, q] = 1  # the upright picture turned q quarters
        views[:, 11] = 0.5   # closer to standing than to lying
        p, lying = m.guess(views)
        self.assertEqual(int(np.argmax(p)), 0)
        self.assertGreater(p[0], 0.99)
        self.assertLess(lying, 0)
        # Shown turned a quarter right: view q is the upright one turned q + 1.
        p, _ = m.guess(views[[1, 2, 3, 0]])
        self.assertEqual((int(np.argmax(p)), turns.fix_of(p)), (1, 3))

    def test_no_model_file(self):
        from photoindex import models
        with self.assertRaises(models.Missing):
            turns.Model(tempfile.gettempdir() + "/no-such-folder-here")


if __name__ == "__main__":
    unittest.main()
