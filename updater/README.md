# Automatic image updates

Image versions are pinned in `compose/versions.env`, which is tracked in Git.
Two pieces keep those pins current without hand-editing:

- **Renovate** (GitHub app, `renovate.json`) watches every `IMAGE_`/`TAG_` pair
  for tags public for three days. For the low-risk, security-relevant apps in
  its automerge rule it commits minor and patch bumps straight to `main`, with
  no pull request. Every other image's minor and patch bumps arrive as one
  grouped pull request on Mondays, and each major as its own.
- **The updater** (`scripts/update.sh`, nightly on the server) fast-forwards the
  checkout, compares each running container's image with what the checkout now
  says, and recreates the services listed in `conf/auto-services.txt`. It waits
  for the healthcheck, rolls back to the previous image if the new one does not
  come up, and keeps the old image to roll back to: docker prune
  (`dockerprune/`) removes versions older than that one. A container with a
  file or directory of the checkout bind-mounted is restarted when the pull
  changes it: git replaces a changed file, and a container goes on reading the
  old one until it restarts (Netdata sent its old cards for three days that
  way, 2026-10-20). A service built locally (songdrop, clipseerr, subfeed,
  videodrop, musicguard, tv-remote) is rebuilt instead of pulled whenever its *build fingerprint* changes: its build
  settings, with the pins from `compose/versions.env` they pass as build args,
  and the git trees of its build contexts. A new base image digest (Debian's
  security fixes, ffmpeg's among them), a new yt-dlp, spotDL, ytmusicapi or
  SongRec, or a commit to the app's code is a new build, even when the image's
  name stays the same. The fingerprint each was last built from is kept in
  the state directory (`built/<service>`); the first night after
  installation records what runs. A rebuild is always recreated, the previous
  build kept as `local/batlab-rollback:<service>`, moved to the next build's
predecessor at each rebuild.

```
Renovate ─── automerge? ──▶ main ── nightly git pull ──▶ running image differs?
                  │                                        │
                  └─ no: a PR you review and merge          ├─ listed: pull, recreate, wait healthy
                                                            │          ok: #updates, else roll back + #alerts
                                                            └─ not listed: one #updates note, you run make up
```

Third-party images automerge without CI (`ignoreTests`); the updater's health
check and rollback are their test.

**Apps built here** (clipseerr, subfeed, videodrop, songdrop, stanzarr, scanloom,
the PDF gateway, musicguard, tv-remote, nodecast) take every update on their own,
majors included: pip, npm, Maven, base images, and a weekly lock file refresh for
indirect dependencies. Each Renovate branch must pass `deps-gate`
(`.github/workflows/deps-gate.yml`, `scripts/ci_build.py`), which builds the app
on GitHub's machines; its Dockerfile runs its tests and typecheck. A pass merges
to `main`, and that night the updater deploys it and posts it in `#updates`. Renovate leaves some apps' `package-lock.json` behind, so the gate first updates
those (`scripts/sync_locks.py`, without running package scripts); if the build then
passes, the gate merges that branch itself, as Renovate would not merge a commit it
did not make. A
failure stays on its branch and the updater posts "Update not merged" once per
commit, with a link to the failed run. A database major (postgres, RabbitMQ)
never merges alone: it can't start on the old major's data.
Pull-request automerge left eligible PRs open for two weeks here (2026-09).

Stopped containers are never started, so services the data disk guard or you
stopped stay stopped. A tag that failed to start or to become healthy is not
retried until a newer one lands. A download that fails (a registry's rate limit,
an outage) is not a failed tag: it is tried 3 times, 2 minutes apart, then
again each night, with one `#alerts` message after 3 nights in a row; the old
version keeps running meanwhile. The updater refuses to pull over local changes and says so in `#alerts`.

The PDF gateway is built as one unit (`update_pdf_gateway`): when its code, pins
or the provider's files change, the updater runs its `install.sh` and
`make up STACK=pdf-gateway`, waits for every container to be healthy, and otherwise
restores the previous images. Scanloom is a unit in the same way
(`update_scanloom`): api, worker and notifier share one image, whose name carries
the version.

## Choosing what updates itself

A service updates itself only when it appears in **both** places:

1. an automerge `packageRules` entry in `renovate.json` (by image name; for an
   app built here, the pins it is built from), and
2. `conf/auto-services.txt` (by compose service name).

Leave DNS, the reverse proxy, the VPN, databases, and anything with schema
migrations out of both. A third-party major never automerges, whatever the list
says; Homebox is the one exception, by choice (its own rule in `renovate.json`).

## One-time installation on the server

Renovate needs its GitHub app installed on the repository in interactive mode,
with "Allow auto-merge" enabled under the repository's pull request settings.

The updater runs as `potato`, posts through Apprise (`compose/apprise`, the
updates and alerts channels) and straight to the Discord webhooks in
`compose/.env` while Apprise is down (it restarts Apprise too), and
keeps state in `~/.local/state/batlab-updater`. Only the units need root:

```bash
sudo install -m 644 updater/systemd/batlab-updater.service updater/systemd/batlab-updater.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now batlab-updater.timer
```

## Running by hand

```bash
UPDATER_DRY_RUN=1 updater/scripts/update.sh    # report differences, change nothing
updater/scripts/update.sh                       # what the timer runs
journalctl -u batlab-updater.service -n 50 --no-pager
```

To retry a tag that failed, remove its line from
`~/.local/state/batlab-updater/failed`.
