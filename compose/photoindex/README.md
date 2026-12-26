# photoindex

The photo library's index: every file under `/mnt/storage/data/photos/library`
with its hashes, its main tags and its history, in one SQLite file
(`${VOLUMES_ROOT}/photoindex/index.db`). It only reads the library. Later
steps build on it: the dashboard, the offline tagging journal, duplicates and
people (the plan: `photos/README.md`).

## Each night (03:00)

1. **Scan**: list every file and its stat, in seconds. Compared with the index,
   a file is new, changed (size, mtime, ctime or inode moved), moved (same
   inode at a new path), or gone. Nothing is read yet.
2. **Tags**: exiftool reads the tags of new and changed files: date and time
   zone, GPS and its precision, orientation and rotation, size, length, camera,
   Live Photo id, people (XMP PersonInImage and face regions). Sidecars
   (`.xmp`, `.aae`) are read too and linked to their photo, in any case
   (`a.jpg.xmp`, `a.JPG.XMP`, `a.xmp` when only one photo is called `a`).
3. **Hash**: two hashes of each new or changed file.
   - `blake3`, the whole file: exact copies and bit rot.
   - `data_md5`, exiftool's ImageDataHash of the picture or video data only,
     the hash photo-tools checks after every write: it stays the same when tags
     change, so it follows a photo through edits and moves.
4. **Scrub**: 15 GB of files not written since they were hashed are read again
   straight from the disk, the longest unchecked first (the whole library in
   about a month). See *Bit rot*.
5. **Backup**: a consistent copy of the index in `backups/` (3 kept), which
   restic saves with the other volumes.

The first run starts as soon as the container starts and goes on until every
file is hashed (about 1.5 to 3 hours of reading 450 GB); then a card says
"Photo library index built". Runs stop between two files, so a restart only
loses the file being read.

## Safety

- The library is mounted read-only.
- A scan that would mark more than 20 % of the files as gone at once, or finds
  the library empty or unreadable, records nothing and sends one card (an
  unmounted disk must not look like a deleted library). Moves are matched
  first, so moving a whole theme is fine.
- Files are never forgotten: a deleted file keeps its row and hashes, so a
  copy of it that comes back is recognised.
- lab2 stays cool: at most 6 CPU threads, the lowest normal disk priority, and work waits
  while lab2 is above 85 °C and goes on at 82 °C (the user's limit, 2026-12-25; the
  i5-8350U throttles itself near 100 °C).

## Bit rot

A file counts as rotten only on two pieces of evidence: two reads from the
disk (page cache dropped) that agree with each other and not with the stored
hash, while its stamp (size, mtime, ctime, inode) shows it was never written.
ctime moves on every write and cannot be set back, so a tool that keeps the
modification time cannot fool it. Two reads that disagree are reported as
unstable reads. Both go to `#alerts` with the files and what to check.

## Commands

    docker exec photoindex photoindex status    # the numbers, as JSON
    docker exec photoindex photoindex run       # one run now (waits for none: refused while one runs)
    docker logs photoindex

From the home_server network: `http://photoindex:8080/api/status`. The
dashboard, with sign-in and a Caddy site, is the next step.

## Tables

- `files`: one row per file ever seen; `present = 0` once gone.
- `meta`: the main tags in columns, and every tag read in `tags` (JSON).
- `events`: new, changed, moved, gone, data-changed, rot, unstable, unreadable.
- `runs`: each run's phase, progress and counts.
