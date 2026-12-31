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
