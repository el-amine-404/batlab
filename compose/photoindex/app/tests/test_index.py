import os
import shutil
import subprocess
import tempfile
import unittest

from PIL import Image

from photoindex import db, exif, hashing, metadata, notices, scan, scrub, stats, thermal


def make_jpeg(path, colour=(200, 30, 30), size=(64, 48)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new("RGB", size, colour).save(path, "JPEG", quality=90)


def write_tags(path, *args):
    subprocess.run(["exiftool", "-q", "-overwrite_original", *args, path], check=True)


class Library(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "library")
        os.makedirs(self.root)
        self.connection = db.connect(os.path.join(self.tmp, "config", "index.db"))
        self.tool = exif.ExifTool()

    def tearDown(self):
        self.tool.close()
        self.connection.close()
        shutil.rmtree(self.tmp)

    def path(self, rel):
        return os.path.join(self.root, rel)

    def files(self):
        return {row["path"]: row for row in self.connection.execute("SELECT * FROM files WHERE present = 1")}

    def kinds(self):
        return [row["kind"] for row in self.connection.execute("SELECT kind FROM events ORDER BY id")]

    def full_run(self):
        counts = scan.reconcile(self.connection, self.root)
        metadata.read(self.connection, self.tool, self.root)
        hashing.hash_files(self.connection, self.tool, self.root)
        return counts


class ScanTest(Library):
    def test_new_unchanged_changed(self):
        make_jpeg(self.path("01_FAMILY/a.jpg"))
        make_jpeg(self.path("01_FAMILY/b.jpg"), (0, 0, 255))
        self.assertEqual(scan.reconcile(self.connection, self.root)["new"], 2)
        self.assertEqual(scan.reconcile(self.connection, self.root)["new"], 0)
        info = os.stat(self.path("01_FAMILY/a.jpg"))
        write_tags(self.path("01_FAMILY/a.jpg"), "-Model=Test")
        os.utime(self.path("01_FAMILY/a.jpg"), ns=(info.st_atime_ns, info.st_mtime_ns))
        counts = scan.reconcile(self.connection, self.root)
        self.assertEqual(counts["changed"], 1, "a tag edit that keeps the mtime is still seen (ctime, inode)")

    def test_move_keeps_identity_and_hashes(self):
        make_jpeg(self.path("09_ME/x.jpg"))
        self.full_run()
        before = self.files()["09_ME/x.jpg"]
        os.makedirs(self.path("06_TRIPS"))
        os.rename(self.path("09_ME/x.jpg"), self.path("06_TRIPS/x.jpg"))
        counts = scan.reconcile(self.connection, self.root)
        self.assertEqual((counts["moved"], counts["new"], counts["gone"]), (1, 0, 0))
        after = self.files()["06_TRIPS/x.jpg"]
        self.assertEqual(after["id"], before["id"])
        self.assertEqual(after["data_md5"], before["data_md5"])
        moved = self.connection.execute("SELECT * FROM events WHERE kind = 'moved'").fetchone()
        self.assertEqual((moved["old_path"], moved["path"]), ("09_ME/x.jpg", "06_TRIPS/x.jpg"))

    def test_delete_keeps_the_row(self):
        make_jpeg(self.path("a/1.jpg"))
        for n in range(2, 7):
            make_jpeg(self.path(f"a/{n}.jpg"), (n * 30, 0, 0))
        self.full_run()
        os.unlink(self.path("a/1.jpg"))
        self.assertEqual(scan.reconcile(self.connection, self.root)["gone"], 1)
        row = self.connection.execute("SELECT * FROM files WHERE path = 'a/1.jpg'").fetchone()
        self.assertEqual(row["present"], 0)
        self.assertIsNotNone(row["blake3"], "a deleted file keeps its hashes")

    def test_copy_of_a_deleted_file_is_recognised(self):
        make_jpeg(self.path("a/1.jpg"))
        for n in range(2, 7):
            make_jpeg(self.path(f"a/{n}.jpg"), (n * 30, 0, 0))
        self.full_run()
        os.makedirs(self.path("b"))
        shutil.copy2(self.path("a/1.jpg"), self.path("b/1.jpg"))
        os.unlink(self.path("a/1.jpg"))
        counts = self.full_run()
        self.assertEqual((counts["new"], counts["gone"]), (1, 1))
        moved = self.connection.execute("SELECT * FROM events WHERE kind = 'moved'").fetchone()
        self.assertEqual((moved["old_path"], moved["path"]), ("a/1.jpg", "b/1.jpg"))

    def test_refuses_an_empty_or_vanished_library(self):
        for n in range(10):
            make_jpeg(self.path(f"t/{n}.jpg"), (n * 20, 0, 0))
        scan.reconcile(self.connection, self.root)
        for n in range(5):
            os.unlink(self.path(f"t/{n}.jpg"))
        with self.assertRaises(scan.Refused):
            scan.reconcile(self.connection, self.root)
        self.assertEqual(len(self.files()), 10, "nothing recorded as gone")
        shutil.rmtree(self.path("t"))
        with self.assertRaises(scan.Refused):
            scan.reconcile(self.connection, self.root)
        with self.assertRaises(scan.Refused):
            scan.reconcile(self.connection, os.path.join(self.tmp, "missing"))

    def test_hidden_leftovers_are_skipped(self):
        make_jpeg(self.path("a/1.jpg"))
        make_jpeg(self.path("a/.rotating-x.png"))
        os.makedirs(self.path(".Trash-1000"))
        make_jpeg(self.path(".Trash-1000/z.jpg"))
        self.assertEqual(list(scan.walk(self.root)), ["a/1.jpg"])

    def test_sidecars_find_their_photo_in_any_case(self):
        make_jpeg(self.path("p/a.jpg"))
        make_jpeg(self.path("p/b.JPG"))
        make_jpeg(self.path("p/c.jpg"))
        make_jpeg(self.path("p/c.heic"))
        for name in ("a.jpg.xmp", "b.JPG.XMP", "c.xmp"):
            subprocess.run(["exiftool", "-q", "-o", self.path(f"p/{name}"), "-XMP-dc:Title=x",
                            self.path("p/a.jpg")], check=True)
        scan.reconcile(self.connection, self.root)
        files = self.files()
        owner = {path: row["sidecar_of"] for path, row in files.items() if row["kind"] == "sidecar"}
        self.assertEqual(owner["p/a.jpg.xmp"], files["p/a.jpg"]["id"])
        self.assertEqual(owner["p/b.JPG.XMP"], files["p/b.JPG"]["id"])
        self.assertIsNone(owner["p/c.xmp"], "two photos named c: the sidecar is not guessed")


class TagsTest(Library):
    def test_gps_date_and_sidecar_first(self):
        make_jpeg(self.path("t/a.jpg"))
        write_tags(self.path("t/a.jpg"), "-DateTimeOriginal=2019:12:28 14:03:00", "-OffsetTimeOriginal=+01:00",
                   "-GPSLatitude=48.858370", "-GPSLatitudeRef=N", "-GPSLongitude=2.294481", "-GPSLongitudeRef=E",
                   "-Orientation#=6", "-Make=Apple", "-Model=iPhone 12")
        make_jpeg(self.path("t/b.jpg"))
        subprocess.run(["exiftool", "-q", "-o", self.path("t/b.jpg.xmp"), "-XMP-exif:GPSLatitude=51.50",
                        "-XMP-exif:GPSLongitude=-0.12", "-XMP-exif:GPSHPositioningError=5000",
                        "-XMP-exif:DateTimeOriginal=2015:08:01 10:00:00", self.path("t/b.jpg")], check=True)
        self.full_run()
        rows = {row["path"]: row for row in self.connection.execute(
            "SELECT f.path, m.* FROM files f JOIN meta m ON m.file_id = f.id")}
        a = rows["t/a.jpg"]
        self.assertAlmostEqual(a["gps_lat"], 48.858370, places=5)
        self.assertAlmostEqual(a["gps_lon"], 2.294481, places=5)
        self.assertEqual((a["date_taken"], a["date_offset"], a["orientation"]), ("2019:12:28 14:03:00", "+01:00", 6))
        self.assertEqual((a["width"], a["height"], a["model"]), (64, 48, "iPhone 12"))
        self.assertIsNone(rows["t/b.jpg"]["gps_lat"])
        self.assertAlmostEqual(rows["t/b.jpg.xmp"]["gps_lat"], 51.50)
        numbers = stats.library(self.connection)
        self.assertEqual((numbers["gps"]["files"], numbers["gps"]["approximate"], numbers["date"]["files"]), (2, 1, 2))

    def test_reading_tags_waits_for_the_heat(self):
        make_jpeg(self.path("t/a.jpg"))
        scan.reconcile(self.connection, self.root)
        waited = []

        class Gate:
            def wait(self, should_stop=None):
                waited.append(1)

        metadata.read(self.connection, self.tool, self.root, gate=Gate())
        self.assertEqual(waited, [1])

    def test_unchanged_files_are_not_read_again(self):
        make_jpeg(self.path("t/a.jpg"))
        self.full_run()
        self.assertEqual(metadata.pending(self.connection), [])
        self.assertEqual(hashing.pending(self.connection), [])


class DatesTest(unittest.TestCase):
    def test_zero_and_blank_dates_are_missing(self):
        self.assertFalse(metadata.real_date("0000:00:00 00:00:00"))
        self.assertFalse(metadata.real_date("    :  :     :  :  "))
        self.assertFalse(metadata.real_date(""))
        self.assertTrue(metadata.real_date("2011:1226:26 15:48:1"), "a broken format is still a real date")
        self.assertTrue(metadata.real_date("2019:12:28 14:03:00"))
        row = metadata.normalise("video", {"QuickTime:CreateDate": "0000:00:00 00:00:00",
                                           "XMP-xmp:CreateDate": "2016:06:26 10:00:00"})
        self.assertEqual((row["date_taken"], row["date_tag"]), ("2016:06:26 10:00:00", "XMP-xmp:CreateDate"))


class HashTest(Library):
    def test_data_hash_survives_tag_edits_and_matches_photo_tools(self):
        make_jpeg(self.path("h/a.jpg"))
        self.full_run()
        first = self.files()["h/a.jpg"]
        write_tags(self.path("h/a.jpg"), "-GPSLatitude=1", "-GPSLatitudeRef=N", "-GPSLongitude=1",
                   "-GPSLongitudeRef=E")
        self.full_run()
        second = self.files()["h/a.jpg"]
        self.assertNotEqual(first["blake3"], second["blake3"])
        self.assertEqual(first["data_md5"], second["data_md5"])
        expected = subprocess.run(["exiftool", "-s3", "-api", "ImageHashType=MD5", "-ImageDataHash",
                                   self.path("h/a.jpg")], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(second["data_md5"], expected)
        self.assertEqual(second["blake3"], hashing.blake3_of(self.path("h/a.jpg")))

    def test_exact_and_same_picture_duplicates(self):
        make_jpeg(self.path("d/a.jpg"))
        shutil.copy2(self.path("d/a.jpg"), self.path("d/a-copy.jpg"))
        shutil.copy2(self.path("d/a.jpg"), self.path("d/a-tagged.jpg"))
        write_tags(self.path("d/a-tagged.jpg"), "-Model=Other")
        self.full_run()
        dup = stats.library(self.connection)["duplicates"]
        self.assertEqual((dup["exact_groups"], dup["exact_extra_copies"], dup["same_picture_extra_copies"]),
                         (1, 1, 2))


class ScrubTest(Library):
    def setUp(self):
        super().setUp()
        make_jpeg(self.path("s/a.jpg"))
        make_jpeg(self.path("s/b.jpg"), (1, 2, 3))
        self.full_run()
        self.connection.execute("UPDATE files SET hashed_at = '2000-01-01T00:00:00+00:00', "
                                "verified_at = '2000-01-01T00:00:00+00:00'")

    def test_good_files_are_marked_checked(self):
        counts, found = scrub.scrub(self.connection, self.root, 10**9)
        self.assertEqual((counts["checked"], found), (2, []))

    def test_rot_needs_two_agreeing_reads_and_an_untouched_stamp(self):
        path = self.path("s/a.jpg")
        with open(path, "r+b") as file:
            file.seek(200)
            byte = file.read(1)
            file.seek(200)
            file.write(bytes([byte[0] ^ 0xFF]))
        row = self.connection.execute("SELECT * FROM files WHERE path = 's/a.jpg'").fetchone()
        # A real bit flip leaves the stamp alone; writing it here moved ctime, so pretend it did not.
        counts, found = scrub.scrub(self.connection, self.root, 10**9,
                                    stamp_of=lambda p: row["hash_stamp"] if p == path else hashing.current_stamp(p))
        self.assertEqual(counts["rotten"], 1)
        self.assertEqual([kind for kind, _, _ in found], ["rot"])
        sent = []
        notices.findings(found, send=lambda title, fields, kind: sent.append((title, kind)))
        self.assertEqual(sent, [("1 photo file changed on the disk by themselves", "failure")])

    def test_unstable_reads_are_not_called_rot(self):
        row = self.connection.execute("SELECT * FROM files WHERE path = 's/a.jpg'").fetchone()
        reads = iter(["aaa", "bbb"])
        counts, found = scrub.scrub(
            self.connection, self.root, 10**9,
            read=lambda p, drop_cache=False: next(reads) if p.endswith("a.jpg") else hashing.blake3_of(p))
        self.assertEqual((counts["rotten"], counts["unstable"]), (0, 1))
        self.assertEqual(row["path"], found[0][1]["path"])

    def test_a_written_file_is_not_rot(self):
        write_tags(self.path("s/a.jpg"), "-Model=x")
        counts, found = scrub.scrub(self.connection, self.root, 10**9)
        self.assertEqual((counts["rotten"], counts["changed"], found), (0, 1, []))

    def test_budget_limits_the_night(self):
        size = self.files()["s/a.jpg"]["size"]
        counts, _ = scrub.scrub(self.connection, self.root, size)
        self.assertEqual(counts["checked"], 1)


class NoticesTest(Library):
    def test_refusal_is_sent_once_then_recovery(self):
        sent = []
        record = lambda title, fields, kind: sent.append(title)  # noqa: E731
        notices.refused(self.connection, "gone", record)
        notices.refused(self.connection, "gone", record)
        notices.recovered(self.connection, record)
        notices.recovered(self.connection, record)
        self.assertEqual(sent, ["Photo index did not scan the library", "Photo index scans the library again"])


class ThermalTest(unittest.TestCase):
    def test_waits_until_cool(self):
        readings = iter([85, 81, 75, 70])
        with tempfile.NamedTemporaryFile("w", delete=False) as file:
            path = file.name
        gate = thermal.Gate(path, 80, 72, sleep=lambda s: None)
        gate.temperature = lambda: next(readings)
        gate.wait()
        self.assertEqual(gate.paused_seconds, 90)
        os.unlink(path)


if __name__ == "__main__":
    unittest.main()


class BigMoveTest(Library):
    def test_moving_a_whole_theme_is_not_refused(self):
        for n in range(10):
            make_jpeg(self.path(f"12_PHOTOGRAPHY/CITIES/{n}.jpg"), (n * 20, 9, 9))
        scan.reconcile(self.connection, self.root)
        os.makedirs(self.path("06_TRIPS"))
        os.rename(self.path("12_PHOTOGRAPHY/CITIES"), self.path("06_TRIPS/CITIES"))
        counts = scan.reconcile(self.connection, self.root)
        self.assertEqual((counts["moved"], counts["gone"], counts["new"]), (10, 0, 0))


class RunTest(unittest.TestCase):
    def test_a_full_run_builds_once_and_backs_up(self):
        import dataclasses
        from photoindex import config, runner
        tmp = tempfile.mkdtemp()
        try:
            root = os.path.join(tmp, "library")
            for n in range(3):
                make_jpeg(os.path.join(root, f"a/{n}.jpg"), (n * 50, 0, 0))
            settings = dataclasses.replace(config.load(), library=root,
                                           database=os.path.join(tmp, "c/index.db"),
                                           backups=os.path.join(tmp, "c/backups"), lock=os.path.join(tmp, "c/run.lock"),
                                           temperature_file=os.path.join(tmp, "none"))
            sent = []
            record = lambda title, fields, kind: sent.append(title)  # noqa: E731
            first = runner.run(settings, notify=record)
            self.assertEqual((first["scan"]["new"], first["hash"]["hashed"]), (3, 3))
            self.assertTrue(os.path.exists(first["backup"]))
            second = runner.run(settings, notify=record)
            self.assertEqual((second["scan"].get("new", 0), second["hash"]["hashed"]), (0, 0))
            self.assertEqual(sent, ["Photo library index built"])
            connection = db.connect(settings.database)
            statuses = [row["status"] for row in connection.execute("SELECT status FROM runs ORDER BY id")]
            connection.close()
            self.assertEqual(statuses, ["done", "done"])
            connection = db.connect(settings.database)
            connection.execute("INSERT INTO runs (started, status, phase) VALUES ('2026-01-01', 'running', 'thumbs')")
            connection.close()
            runner.run(settings, notify=record)
            connection = db.connect(settings.database)
            statuses = [row["status"] for row in connection.execute("SELECT status FROM runs ORDER BY id")]
            connection.close()
            self.assertEqual(statuses, ["done", "done", "stopped", "done"])  # a killed run is marked stopped
        finally:
            shutil.rmtree(tmp)

    def test_a_run_stopped_after_the_files_is_stopped_not_built(self):
        """A restart during the thumbnails once recorded the run as done and sent "built"."""
        import dataclasses
        from unittest import mock

        from photoindex import config, runner
        tmp = tempfile.mkdtemp()
        try:
            root = os.path.join(tmp, "library")
            make_jpeg(os.path.join(root, "a/0.jpg"), (10, 0, 0))
            settings = dataclasses.replace(config.load(), library=root, database=os.path.join(tmp, "c/index.db"),
                                           backups=os.path.join(tmp, "c/backups"), lock=os.path.join(tmp, "c/run.lock"),
                                           temperature_file=os.path.join(tmp, "none"))
            stop = []

            def thumbs(*args, **kwargs):
                stop.append(True)
                return {"made": 0}

            sent = []
            with mock.patch.object(runner.faces, "prepare_thumbnails", thumbs):
                detail = runner.run(settings, should_stop=lambda: bool(stop),
                                    notify=lambda title, fields, kind: sent.append(title))
            self.assertNotIn("scrub", detail)
            self.assertEqual(sent, [])
            connection = db.connect(settings.database)
            self.assertEqual(connection.execute("SELECT status FROM runs").fetchone()[0], "stopped")
            self.assertIsNone(connection.execute("SELECT value FROM settings WHERE key = 'built'").fetchone())
            connection.close()
        finally:
            shutil.rmtree(tmp)


class MediaTest(unittest.TestCase):
    def test_photo_is_turned_as_people_see_it(self):
        from photoindex import media
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "a.jpg")
            make_jpeg(path, size=(400, 200))
            write_tags(path, "-Orientation#=6")
            self.assertEqual(media.photo(path).size, (200, 400))
            big = os.path.join(tmp, "big.jpg")
            make_jpeg(big, size=(4000, 3000))
            self.assertEqual(max(media.photo(big).size), 1280)
        finally:
            shutil.rmtree(tmp)

    def test_video_keyframes_are_spread_and_timed(self):
        from photoindex import media
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "v.mp4")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=30:size=640x360:rate=10",
                            "-g", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p", path], check=True)
            frames = media.keyframes(path)
            self.assertEqual(len(frames), 6, "one keyframe every 5 s of 30 s")
            self.assertEqual([round(t) for t, _ in frames], [0, 5, 10, 15, 20, 25])
            self.assertEqual(frames[0][1].size, (854, 480), "480 high, width kept even")
        finally:
            shutil.rmtree(tmp)


class FakeCopies:
    def describe(self, image):
        import numpy as np
        v = np.asarray(image.resize((8, 8)).convert("L"), np.float32).ravel() - 128
        return v / (np.linalg.norm(v) or 1)


class FakeFaces:
    def find(self, image):
        import numpy as np
        return [{"box": [0.1, 0.1, 0.5, 0.5], "landmarks": [[0.2, 0.2]] * 5, "score": 0.9, "size_px": 50,
                 "vector": np.ones(4, np.float32) / 2}]


class VisionTest(Library):
    def test_pictures_are_done_once_and_again_only_when_the_picture_changes(self):
        from photoindex import vision
        make_jpeg(self.path("v/a.jpg"), (10, 200, 10), size=(120, 80))
        self.full_run()
        counts = vision.process(self.connection, FakeCopies(), FakeFaces(), self.root)
        self.assertEqual((counts["pictures"], counts["faces"], counts["failed"]), (1, 1, 0))
        write_tags(self.path("v/a.jpg"), "-Model=x")
        self.full_run()
        self.assertEqual(vision.pending(self.connection), [], "a tag edit keeps the picture data")
        Image.new("RGB", (120, 80), (200, 10, 10)).save(self.path("v/a.jpg"), "JPEG")
        self.full_run()
        self.assertEqual(len(vision.pending(self.connection)), 1)
        vision.process(self.connection, FakeCopies(), FakeFaces(), self.root)
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM faces").fetchone()[0], 1)

    def test_a_broken_file_is_recorded_not_fatal(self):
        from photoindex import vision
        make_jpeg(self.path("v/a.jpg"))
        self.full_run()
        with open(self.path("v/a.jpg"), "r+b") as file:
            file.truncate(300)
        os.utime(self.path("v/a.jpg"))
        row = self.connection.execute("SELECT * FROM files").fetchone()
        counts = vision.process(self.connection, FakeCopies(), FakeFaces(), self.root)
        self.assertEqual(counts["failed"], 1)
        self.assertIsNotNone(self.connection.execute("SELECT error FROM pictures WHERE file_id = ?",
                                                     (row["id"],)).fetchone()["error"])


class FaceFramesTest(unittest.TestCase):
    def test_faces_on_every_photo_and_on_eight_frames_spread_over_a_video(self):
        from photoindex import vision
        self.assertEqual(vision.face_frames(1), {0})
        self.assertEqual(vision.face_frames(5), {0, 1, 2, 3, 4})
        frames = vision.face_frames(60)
        self.assertEqual(len(frames), 8)
        self.assertEqual((min(frames), max(frames)), (0, 59))


class SimilarTest(Library):
    def add(self, path, vector, taken=None, t=-1.0, kind="photo"):
        import numpy as np
        cursor = self.connection.execute(
            "INSERT INTO files (path, kind, ext, size, mtime_ns, ctime_ns, inode, dev, first_seen, last_seen) "
            "VALUES (?, ?, 'jpg', 1, 1, 1, ?, 1, 'x', 'x')", (path, kind, hash(path) % 10**9))
        fid = cursor.lastrowid
        self.connection.execute("INSERT INTO meta (file_id, date_taken) VALUES (?, ?)", (fid, taken))
        v = np.asarray(vector, np.float32); v /= np.linalg.norm(v)
        self.connection.execute("INSERT INTO fingerprints (file_id, t, sscd) VALUES (?, ?, ?)",
                                (fid, t, v.astype(np.float16).tobytes()))
        return fid

    def test_copies_need_the_same_second_bursts_and_look_alikes_are_apart(self):
        from photoindex import similar
        a = self.add("a.jpg", [1, 0, 0, 0.1], "2020:01:01 10:00:00")
        copy = self.add("copy.jpg", [1, 0, 0, 0.12], "2020:01:01 10:00:00")
        whatsapp = self.add("wa.jpg", [1, 0, 0, 0.09], None)
        burst = self.add("burst.jpg", [1, 0, 0, 0.11], "2020:01:01 10:00:04")
        later = self.add("later.jpg", [1, 0, 0, 0.13], "2021:05:01 10:00:00")
        other = self.add("other.jpg", [0, 1, 0, 0], "2020:01:01 10:00:00")
        similar.rebuild(self.connection)
        kinds = {(r["a"], r["b"]): r["kind"] for r in self.connection.execute("SELECT * FROM similar")}
        self.assertEqual(kinds[(a, copy)], "copy")
        self.assertEqual(kinds[(a, whatsapp)], "copy")
        self.assertEqual(kinds[(a, burst)], "similar-shot")
        self.assertEqual(kinds[(a, later)], "look-alike")
        self.assertFalse(any(other in pair for pair in kinds))

    def test_video_copies_and_overlaps(self):
        from photoindex import similar
        import numpy as np
        rng = np.random.default_rng(1)
        scenes = rng.normal(size=(10, 16))
        for i in range(10):
            self.add(f"v1#{i}", scenes[i], kind="video", t=float(i)) if i == 0 else None
        v1 = self.connection.execute("SELECT id FROM files WHERE path = 'v1#0'").fetchone()[0]
        for i in range(1, 10):
            self.connection.execute("INSERT INTO fingerprints (file_id, t, sscd) VALUES (?, ?, ?)",
                                    (v1, float(i), (scenes[i] / np.linalg.norm(scenes[i])).astype(np.float16).tobytes()))
        v2 = self.add("v2#0", scenes[2] + 0.01, kind="video", t=0.0)
        for i in range(3, 9):
            self.connection.execute("INSERT INTO fingerprints (file_id, t, sscd) VALUES (?, ?, ?)",
                                    (v2, float(i), (scenes[i] / np.linalg.norm(scenes[i])).astype(np.float16).tobytes()))
        v3 = self.add("v3#0", scenes[0], kind="video", t=0.0)
        for k, i in enumerate((1, 50, 51, 52, 53)):
            vec = scenes[1] if i == 1 else rng.normal(size=16)
            self.connection.execute("INSERT INTO fingerprints (file_id, t, sscd) VALUES (?, ?, ?)",
                                    (v3, float(k + 1), (vec / np.linalg.norm(vec)).astype(np.float16).tobytes()))
        similar.rebuild(self.connection)
        kinds = {(r["a"], r["b"]): r["kind"] for r in self.connection.execute("SELECT * FROM similar")}
        self.assertEqual(kinds[(v1, v2)], "video-copy", "all of the cut's frames are in the long one")
        self.assertEqual(kinds[(v1, v3)], "video-overlap")
