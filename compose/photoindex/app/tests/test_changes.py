import json
import os
import time

from photoindex import changes, db, vision

from test_index import Library, make_jpeg, write_tags


class TurnTest(Library):
    def test_points_turn_as_the_photo_does(self):
        # Turned a quarter right (orientation 1 → 6): the top left corner goes to the top right.
        self.assertEqual(changes.moved_point(1, 6, 0.0, 0.0), (1.0, 0.0))
        self.assertEqual(changes.moved_point(1, 6, 0.1, 0.2), (0.8, 0.1))
        for old in range(1, 9):
            for new in range(1, 9):
                x, y = changes.moved_point(old, new, 0.3, 0.7)
                back = changes.moved_point(new, old, x, y)
                self.assertAlmostEqual(back[0], 0.3)
                self.assertAlmostEqual(back[1], 0.7)
        self.assertEqual(changes.turn_of("video", None, 90), 6)
        self.assertEqual(changes.turn_of("photo", 8, None), 8)
        self.assertEqual(changes.turn_of("photo", None, None), 1)


class ChangesTest(Library):
    def setUp(self):
        super().setUp()
        self.thumbs = os.path.join(self.tmp, "thumbs")
        self.facecache = os.path.join(self.tmp, "faces")
        make_jpeg(self.path("01_FAMILY/a.jpg"), size=(80, 40))
        make_jpeg(self.path("01_FAMILY/b.jpg"), (0, 0, 255))
        self.full_run()
        self.ids = {path: row["id"] for path, row in self.files().items()}
        a = self.ids["01_FAMILY/a.jpg"]
        self.connection.execute("INSERT INTO pictures (file_id, data_md5, width, height, frames, faces, at) "
                                "SELECT id, data_md5, 80, 40, 1, 1, 'x' FROM files WHERE id = ?", (a,))
        self.face = self.connection.execute(
            "INSERT INTO faces (file_id, t, x1, y1, x2, y2, landmarks, score, size_px, person_id) "
            "VALUES (?, -1, 0.1, 0.2, 0.3, 0.5, '[[0.15, 0.3]]', 0.9, 50, 7)", (a,)).lastrowid
        for path in (os.path.join(self.thumbs, f"{a}.jpg"), os.path.join(self.thumbs, "big", f"{a}.jpg"),
                     os.path.join(self.facecache, f"{self.face}.jpg"),
                     os.path.join(self.thumbs, f"{self.ids['01_FAMILY/b.jpg']}.jpg")):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "wb").write(b"old")

    def edit(self, rel, *args):
        """As the photo tools write: the tags change, the modified time is kept."""
        info = os.stat(self.path(rel))
        write_tags(self.path(rel), *args)
        os.utime(self.path(rel), ns=(info.st_atime_ns, info.st_mtime_ns))

    def read(self):
        return changes.read_again(self.connection, self.root, self.thumbs, self.facecache, tool=self.tool)

    def test_a_turned_photo_keeps_its_named_faces_turned_with_it(self):
        self.edit("01_FAMILY/a.jpg", "-IFD0:Orientation#=6")
        changes.ask(self.connection, ["01_FAMILY/a.jpg"], "photo-tools")
        counts = self.read()
        self.assertEqual((counts["asked"], counts["changed"]), (1, 1))
        face = self.connection.execute("SELECT * FROM faces WHERE id = ?", (self.face,)).fetchone()
        self.assertEqual(face["person_id"], 7, "the name stays")
        self.assertEqual([round(face[k], 6) for k in ("x1", "y1", "x2", "y2")], [0.5, 0.1, 0.8, 0.3])
        self.assertEqual(json.loads(face["landmarks"]), [[0.7, 0.15]])
        a = self.ids["01_FAMILY/a.jpg"]
        self.assertFalse(os.path.exists(os.path.join(self.thumbs, f"{a}.jpg")))
        self.assertFalse(os.path.exists(os.path.join(self.thumbs, "big", f"{a}.jpg")))
        self.assertFalse(os.path.exists(os.path.join(self.facecache, f"{self.face}.jpg")))
        self.assertTrue(os.path.exists(os.path.join(self.thumbs, f"{self.ids['01_FAMILY/b.jpg']}.jpg")))
        self.assertEqual(self.connection.execute("SELECT width, height FROM pictures WHERE file_id = ?", (a,)).fetchone()[:],
                         (40, 80))
        waiting = {r["id"]: r["turned_only"] for r in vision.pending(self.connection)}
        self.assertEqual(waiting.get(a), 1, "only its fingerprint is made again, its faces are kept")
        self.assertEqual(changes.waiting(self.connection)["waiting"], 0)

    def test_a_date_edit_redoes_no_picture(self):
        self.edit("01_FAMILY/a.jpg", "-DateTimeOriginal=2020:01:02 03:04:05")
        changes.ask(self.connection, ["01_FAMILY/a.jpg"], "photo-tools")
        self.read()
        date = self.connection.execute("SELECT date_taken FROM meta WHERE file_id = ?",
                                       (self.ids["01_FAMILY/a.jpg"],)).fetchone()[0]
        self.assertTrue(str(date).startswith("2020:01:02 03:04:05"), date)
        self.assertTrue(os.path.exists(os.path.join(self.thumbs, f"{self.ids['01_FAMILY/a.jpg']}.jpg")))
        self.assertNotIn(self.ids["01_FAMILY/a.jpg"], [r["id"] for r in vision.pending(self.connection)])

    def test_edited_twice_before_it_is_read_is_read_once_as_it_is_last(self):
        self.edit("01_FAMILY/a.jpg", "-DateTimeOriginal=2020:01:02 03:04:05")
        changes.ask(self.connection, ["01_FAMILY/a.jpg"], "photo-tools")
        self.edit("01_FAMILY/a.jpg", "-DateTimeOriginal=2021:05:06 07:08:09")
        changes.ask(self.connection, ["01_FAMILY/a.jpg", "01_FAMILY/a.jpg"], "photo-tools")
        self.assertEqual(changes.waiting(self.connection)["waiting"], 1)
        self.assertEqual(self.read()["changed"], 1)
        date = self.connection.execute("SELECT date_taken FROM meta WHERE file_id = ?",
                                       (self.ids["01_FAMILY/a.jpg"],)).fetchone()[0]
        self.assertTrue(str(date).startswith("2021:05:06"), date)

    def test_an_edit_asked_while_reading_waits_for_the_next_reading(self):
        changes.ask(self.connection, ["01_FAMILY/a.jpg"], "photo-tools")
        self.connection.execute("UPDATE change_queue SET asked_at = ?", (time.time() + 60,))  # asked after the start
        self.read()
        self.assertEqual(changes.waiting(self.connection)["waiting"], 1)

    def test_bad_and_unknown_paths(self):
        result = changes.ask(self.connection, ["../etc/passwd", "/01_FAMILY/b.jpg", "01_FAMILY/new.jpg", ""], "t")
        self.assertEqual(result["queued"], 2)
        self.assertEqual(result["refused"], ["../etc/passwd", ""])
        counts = self.read()
        self.assertEqual((counts["changed"], counts["same"], counts["unknown"]), (0, 1, 1))
        with self.assertRaises(changes.Refused):
            changes.ask(self.connection, "01_FAMILY/b.jpg", "t")

    def test_waits_for_a_quiet_moment_but_not_forever(self):
        changes.ask(self.connection, ["01_FAMILY/a.jpg"], "t")
        now = time.time()
        self.assertFalse(changes.due(self.connection, now + 1))
        self.assertTrue(changes.due(self.connection, now + changes.QUIET + 1))
        self.connection.execute("UPDATE change_queue SET asked_at = ?", (now - changes.PATIENCE - 1,))
        changes.ask(self.connection, ["01_FAMILY/b.jpg"], "t")  # still busy, but the first waited long enough
        self.assertTrue(changes.due(self.connection, now + 1))

    def test_a_run_empties_what_it_saw(self):
        changes.ask(self.connection, ["01_FAMILY/a.jpg"], "t")
        changes.seen_by_run(self.connection, time.time() + 1)
        self.assertEqual(changes.waiting(self.connection)["waiting"], 0)
        self.assertIsNotNone(db)
