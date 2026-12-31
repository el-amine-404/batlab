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


if __name__ == "__main__":
    unittest.main()
