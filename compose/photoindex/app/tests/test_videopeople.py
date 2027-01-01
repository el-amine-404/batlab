import os
import shutil
import tempfile
import unittest

import numpy as np

from photoindex import db, fixes, people, videopeople
from test_dashboard import add


def vector(direction, wobble=0.0, seed=0):
    v = np.zeros(512, np.float32)
    v[direction] = 1.0
    v += np.random.default_rng(seed).normal(scale=wobble, size=512).astype(np.float32)
    return (v / np.linalg.norm(v)).astype(np.float16).tobytes()


class VideoPeopleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.c = db.connect(os.path.join(self.tmp, "index.db"))
        people.ensure(self.c)
        fixes.ensure(self.c)
        self.c.execute("INSERT INTO people (id, name, created, changed) VALUES (1, 'Karim', 'x', 'x'), (2, 'Test Person', 'x', 'x')")

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.tmp)

    def face(self, file_id, vec, person=None, t=-1.0):
        self.c.execute("INSERT INTO faces (file_id, t, x1, y1, x2, y2, score, size_px, vector, person_id) "
                       "VALUES (?, ?, .1, .1, .3, .3, .9, 90, ?, ?)", (file_id, t, vec, person))

    def test_a_person_seen_in_two_frames_is_likely_in_the_video_until_answered(self):
        for k in range(3):
            self.face(add(self.c, f"a/2020-01-01_TESTVILLE/k{k}.jpg"), vector(0, 0.01, k), person=1)
            self.face(add(self.c, f"a/2020-01-01_TESTVILLE/t{k}.jpg"), vector(1, 0.01, 10 + k), person=2)
        both = add(self.c, "a/2020-01-01_TESTVILLE/v.mp4", kind="video")
        once = add(self.c, "a/2020-01-01_TESTVILLE/w.mp4", kind="video")
        for t in range(3):
            self.face(both, vector(0, 0.02, 20 + t), t=float(t))
        self.face(both, vector(1, 0.02, 30), t=4.0)  # Test Person in one frame only: not said
        self.face(once, vector(1, 0.02, 31), t=0.0)
        self.face(once, vector(1, 0.02, 32), t=1.0)
        self.face(once, vector(7, 0.02, 33), t=2.0)  # someone not named: like no one
        self.assertEqual(videopeople.refresh(self.c)["videos"], 2)
        self.assertEqual([(x["key"], x["frames"]) for x in videopeople.of_video(self.c, both)], [("p1", 3)])
        self.assertEqual([(x["key"], x["frames"]) for x in videopeople.of_video(self.c, once)], [("p2", 2)])
        self.assertEqual(videopeople.refresh(self.c, force=False), {"unchanged": 1})
        # Yes: in it (said by hand, in the History), no longer suggested. No: not suggested again, even made again.
        key = videopeople.answer(self.c, [both], "p1", True, "me")
        self.assertIsNotNone(key.change)
        self.assertEqual(fixes.people_in(self.c), {both: [1]})
        self.assertEqual(videopeople.of_video(self.c, both), [])
        self.assertIsNone(videopeople.answer(self.c, [once], "p2", False, "me"))
        videopeople.refresh(self.c)
        self.assertEqual(videopeople.of_person(self.c, 2), {"total": 0, "videos": []})
        self.assertEqual(videopeople.counts(self.c), {})
        with self.assertRaises(people.Refused):
            videopeople.answer(self.c, [], "p1", True, "me")

    def test_faces_of_filtered_photos_and_faces_marked_not_family_are_left_out(self):
        from photoindex import filtered
        filtered.ensure(self.c)
        styled = add(self.c, "a/b/s.jpg")
        self.face(styled, vector(0, 0.01, 1), person=1)
        self.c.execute("INSERT INTO photo_filter (file_id, found, by_hand, at) VALUES (?, 1, NULL, 'x')", (styled,))
        video = add(self.c, "a/b/v.mp4", kind="video")
        for t in range(2):
            self.face(video, vector(0, 0.02, 5 + t), t=float(t))
        self.assertEqual(videopeople.refresh(self.c)["videos"], 0)
        # Named in a normal photo too: likely; one of the two frames marked not family: no longer.
        self.face(add(self.c, "a/b/n.jpg"), vector(0, 0.01, 2), person=1)
        self.assertEqual(videopeople.refresh(self.c)["videos"], 1)
        frame = self.c.execute("SELECT id FROM faces WHERE file_id = ? LIMIT 1", (video,)).fetchone()[0]
        self.c.execute("INSERT INTO face_marks (face_id, person_id, at) VALUES (?, ?, 'x')", (frame, people.STRANGER))
        self.assertEqual(videopeople.refresh(self.c)["videos"], 0)


    def test_a_video_s_faces_come_one_row_per_person_with_guesses_and_a_row_is_named_at_once(self):
        for k in range(2):
            self.face(add(self.c, f"a/2020-01-01_TESTVILLE/k{k}.jpg"), vector(0, 0.01, k), person=1)
            self.face(add(self.c, f"a/2020-01-01_TESTVILLE/t{k}.jpg"), vector(1, 0.01, 10 + k), person=2)
        video = add(self.c, "a/2020-01-01_TESTVILLE/v.mp4", kind="video")
        for t in range(3):  # Karim-like in three frames; Test Person-like beside him in the first two
            self.face(video, vector(0, 0.03, 20 + t), t=float(t))
        for t in range(2):
            self.face(video, vector(1, 0.03, 30 + t), t=float(t))
        self.face(video, vector(9, 0.02, 40), t=2.0)  # like no one named
        rows = videopeople.faces_in(self.c, video)
        self.assertEqual([len(r["faces"]) for r in rows], [3, 2, 1])
        self.assertEqual([r["at"] for r in rows], [[0.0, 1.0, 2.0], [0.0, 1.0], [2.0]])
        self.assertEqual([r["like"][0]["key"] if r["like"] else None for r in rows], ["p1", "p2", None])
        self.assertTrue(all(x["score"] >= videopeople.GUESS_FROM for r in rows for x in r["like"]))
        self.assertIsNone(videopeople.faces_in(self.c, add(self.c, "a/b/p.jpg")))
        # Named: all the faces of the row at once, one change; the video is found with Karim, no longer suggested.
        videopeople.refresh(self.c)
        self.assertEqual([x["key"] for x in videopeople.of_video(self.c, video)], ["p1", "p2"])
        key = people.set_faces(self.c, rows[0]["faces"], "p1", "me")
        self.assertIn("Named 3 faces in v.mp4: Karim", key.what)
        self.assertEqual([x["key"] for x in videopeople.of_video(self.c, video)], ["p2"])
        again = videopeople.faces_in(self.c, video)
        self.assertEqual((again[0]["key"], again[0]["name"], len(again[0]["faces"]), again[0]["like"]), ("p1", "Karim", 3, []))
        with self.assertRaises(people.Refused):
            people.set_faces(self.c, rows[0]["faces"], "p1", "me")
        people.undo(self.c, key.change, "me")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM faces WHERE file_id = ? AND person_id IS NOT NULL", (video,)).fetchone()[0], 0)

    def test_faces_named_in_one_video_help_guess_the_others(self):
        # Karim named in a photo (one direction); in videos he looks otherwise (smaller, blurred: another direction).
        self.face(add(self.c, "a/2020-01-01_TESTVILLE/k.jpg"), vector(0, 0.01, 1), person=1)
        seen = np.zeros(512, np.float32)
        seen[0], seen[5] = 0.3, 1.0
        blurred = lambda seed: (seen / np.linalg.norm(seen) + np.random.default_rng(seed).normal(scale=0.01, size=512)).astype(np.float16).tobytes()  # noqa: E731
        first = add(self.c, "a/2020-01-01_TESTVILLE/v1.mp4", kind="video")
        other = add(self.c, "a/2020-01-01_TESTVILLE/v2.mp4", kind="video")
        for t in range(2):
            self.face(first, blurred(10 + t), t=float(t))
            self.face(other, blurred(20 + t), t=float(t))
        self.assertEqual(videopeople.refresh(self.c)["videos"], 0)  # 0.29 alike his photo: no guess
        self.assertEqual(videopeople.faces_in(self.c, other)[0]["like"], [])
        self.assertEqual(videopeople.learnt_from(self.c), {"photos": 1, "videos": 0})
        self.assertEqual(videopeople.measure(self.c)["note"], "nothing to measure yet")
        rows = videopeople.faces_in(self.c, first)
        people.set_faces(self.c, rows[0]["faces"], "p1", "me")
        # Named in the first video: the second is guessed from those faces, and said so.
        self.assertEqual(videopeople.learnt_from(self.c), {"photos": 1, "videos": 2})
        like = videopeople.faces_in(self.c, other)[0]["like"]
        self.assertEqual((like[0]["key"], like[0]["from_video"]), ("p1", True))
        self.assertEqual([x["key"] for x in (videopeople.refresh(self.c, force=False) and videopeople.of_video(self.c, other))], ["p1"])
        got = videopeople.measure(self.c)
        self.assertEqual((got["videos"], got["faces"], got["photos"]["right"], got["with_videos"]["right"]), (1, 2, 1.0, 1.0))
        self.assertEqual(got["photos"]["by_cut"]["0.4"]["shown"], 0.0)  # from the photos only: no guess shown

    def test_a_video_s_face_is_cut_from_its_own_frame(self):
        from unittest import mock
        from PIL import Image
        from photoindex import faces
        video = add(self.c, "a/b/v.mp4", kind="video")
        self.face(video, vector(0), t=10.0)
        face = self.c.execute("SELECT id FROM faces WHERE file_id = ?", (video,)).fetchone()[0]
        cache = os.path.join(self.tmp, "faces")
        with mock.patch("photoindex.media.frame", return_value=Image.new("RGB", (640, 480), "gray")) as frame:
            data = faces.crop(self.c, self.tmp, cache, face)
        self.assertEqual(data[:2], b"\xff\xd8")
        self.assertEqual(frame.call_args.args[1:], (10.0,))
        self.assertIs(frame.call_args.kwargs["first"], False)
        with mock.patch("photoindex.media.frame", side_effect=RuntimeError("no frame could be read")):
            os.remove(os.path.join(cache, f"{face}.jpg"))
            self.assertIsNone(faces.crop(self.c, self.tmp, cache, face))


if __name__ == "__main__":
    unittest.main()
