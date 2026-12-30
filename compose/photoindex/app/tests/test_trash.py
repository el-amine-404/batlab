"""The trash: out of sight at once, back with Undo or Restore, deleted only in step 7."""
import os
import shutil
import tempfile
import unittest

from photoindex import dashboard, db, fixes, people, trash
from tests.test_dashboard import add


class Trash(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        self.ids = [add(self.c, f"01_FAMILY/{n}.jpg") for n in "abc"]

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def shown(self):
        return sorted(i.id for i in dashboard.Snapshot(self.c).items)

    def test_a_file_in_the_trash_is_shown_nowhere_and_comes_back_with_undo(self):
        key = trash.put(self.c, [self.ids[0], self.ids[1]], "test")
        self.assertEqual(self.shown(), [self.ids[2]])
        self.assertEqual(trash.listing(self.c)["count"], 2)
        people.undo(self.c, key.change, "test")
        self.assertEqual(self.shown(), self.ids)
        self.assertEqual(trash.listing(self.c)["count"], 0)

    def test_restore_puts_one_back(self):
        trash.put(self.c, [self.ids[0], self.ids[1]], "test")
        trash.restore(self.c, [self.ids[1]], "test")
        self.assertEqual(self.shown(), self.ids[1:])

    def test_emptying_deletes_nothing_and_lists_them_for_step_7(self):
        trash.put(self.c, [self.ids[0]], "test")
        self.assertEqual(fixes.pending(self.c)["deletes"], [])
        trash.empty(self.c, "test")
        self.assertEqual(fixes.pending(self.c)["deletes"], [{"path": "01_FAMILY/a.jpg"}])
        self.assertTrue(self.c.execute("SELECT present FROM files WHERE id = ?", (self.ids[0],)).fetchone()[0])
        trash.restore(self.c, [self.ids[0]], "test")
        self.assertEqual(fixes.pending(self.c)["deletes"], [])

    def test_a_kept_snapshot_shows_one_again_once_restored(self):
        path = os.path.join(self.tmp, "index.db")
        snap = dashboard.Snapshot(self.c)
        trash.put(self.c, [self.ids[0]], "test")
        snap = snap.patched(path, [self.ids[0]])
        self.assertEqual(sorted(i.id for i in snap.items), self.ids[1:])
        trash.restore(self.c, [self.ids[0]], "test")
        snap = snap.patched(path, [self.ids[0]])
        self.assertEqual([i.id for i in snap.items], self.ids)

    def test_emptying_an_empty_trash_is_refused(self):
        with self.assertRaises(people.Refused):
            trash.empty(self.c, "test")


if __name__ == "__main__":
    unittest.main()
