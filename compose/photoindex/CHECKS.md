# photoindex: checks before deploying

The commands the request-safety, design-review and web-ui-quality skills ask for, for this project.

## SQL (request-safety)

- Capture the statements and the possible N+1 list, from `compose/photoindex/app`:
  `PYTHONPATH=.:tests:../../../lib/batlab-common PHOTOINDEX_NOTIFY=0 python ~/.claude/skills/request-safety/tools/sql_capture.py /tmp/.../sql.json tests`
  Known repeats that are fine: `UPDATE runs SET phase` (progress of one run), `SELECT id, parent_id FROM circles`
  (a few rows, re-read by tests in a loop), `SELECT grp FROM face_groups WHERE face_id` (once per click),
  `SELECT value FROM settings` (per setting read in a run).
- Audit on the real index, on lab2 (read-only; check the temperature first):
  `ssh lab2 'docker exec -i photoindex sh -c "cat > /tmp/audit.py"' < ~/.claude/skills/request-safety/tools/sql_plan_audit.py`,
  the same for the JSON, then
  `ssh lab2 'docker exec photoindex nice -n 15 python /tmp/audit.py /config/index.db /tmp/sql.json'`; delete both after.
  To try an index or ANALYZE: back up the index into the container's /tmp (sqlite3 backup API), change the copy,
  audit the copy's path, delete it. Known flags that are fine: the nightly run's and the Snapshot's full reads.
- In the code: `photoindex/guard.py` (budget, Once, later) and `tests/test_guard.py` (the scale test, 25,000
  files). New pages and changes add their functions to `AtTheRealSize`.

## Pages (design-review)

- States are in `app/frontend/design-check.json`; run against a local test server with made-up data, never
  the real index.
- iPhone: the user's phone runs WebKit (Safari and Chrome on iOS). Headless Chromium doesn't show its
  differences; say when a change was not seen on the phone.

## Many people at once (load)

On the laptop, never against lab2: a copy of photoindex on a made-up library of the real size.

1. From `app`: `PYTHONPATH=.:tests:../../../lib/batlab-common python ../load/make_library.py DIR` (25,000 files,
   real small JPEGs, GPS, 22,000 faces, 200 people; about 1.5 min, 0.5 GB). Copy `config/accounts.db` from a
   test server with the account `test`.
2. Start a copy on it (`PHOTOINDEX_CONFIG_DIR=DIR/config PHOTOINDEX_LIBRARY=DIR/lib`, port 8792, `schedule=False`),
   ask once for every picture so they are made, as on lab2.
3. `PASSWORD=... load/run.sh 1`, then 10, 100, 1000. `load/browse.js` is a person's visit as the browser makes
   it (calls recorded in Chromium): Home, the grid and 40 pictures, a scroll, three photos opened, People and
   60 faces, a search, the map, pauses between. k6 keeps no pictures between visits: harder than a browser.
4. Right after each level: a page answers in milliseconds (no queue left), `GET /api/v1/lanes` says how many
   were refused (busy) and dropped (left before their turn).

Measured 2026-12-31 (laptop, 12 threads, one process):

| people at once | before (requests/s, page p95, failed) | after the line, kept answers, pictures off the threads |
|---|---|---|
| 10 | 37/s, 143 ms, 0 | 38/s, 42 ms, 0 |
| 100 | 98/s, 21.5 s, 0 | 350/s, 1.2 s, 0.7 % told busy |
| 1000 | 68/s, 60 s, 85 % timed out; **5 min** to answer again | 933/s, 75 % told busy at once; answers **at once** after |

At 1000 one process is the limit (its loop: the health check took up to 5 s): more processes are the next step.
