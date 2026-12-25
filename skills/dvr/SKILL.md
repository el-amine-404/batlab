---
name: dvr
description: Read or change the Hikvision DVR (DS-7204HTHI-K1, cameras Rooftop and Street) through its ISAPI web interface, or debug its clock, recordings, streams, printed text or disk. Use for anything about the DVR's settings or state, or camera footage that isn't found.
---

# The DVR

Hikvision DS-7204HTHI-K1, firmware V4.25.001 build 201107, `dvr.lan`. Input 1 is
Rooftop, 2 is Street, 3 and 4 are empty. `docs/cameras.md` has the whole story:
read its camclips part before a change. All below was tried on this DVR on
2026-12-25, not taken from a manual.

## Login

`FRIGATE_DVR_HOST`, `FRIGATE_RTSP_USER` and `FRIGATE_RTSP_PASSWORD` in
`~/batlab/compose/.env` on lab2 (not in git; the password is URL-encoded there).
You don't need to read them: the tool asks from inside the camclips container,
which has them. Never print them, nor an `rtsp://` address (the password is in
it); this repository is public.

## Tool

    skills/dvr/dvr.py get /ISAPI/System/time
    skills/dvr/dvr.py put /ISAPI/... new.xml          # shows the difference, sends nothing
    skills/dvr/dvr.py put /ISAPI/... new.xml --yes    # saves what was there, sends

To undo, `put` the saved file (`~/dvr-backups`) back.

## Rules

- Reading is free. **Ask the user before any change**: Frigate, camclips and the
  recordings all depend on this DVR.
- Send the whole document you read, with only your change in it.
- **"OK" proves nothing.** Check the effect: a picture, a recording that grows or
  stops. Then check that inputs 1 and 2 still record.
- No reboot, format, firmware or user changes: the user does those.
- Don't load it. It refuses streams when asked for too many (RTSP 453 or 5xx),
  and the photo job may be downloading. Small GETs are fine (6 to 90 ms).
- Its detections (line crossing, tampering) are off on purpose.

## What is where

| Path under `/ISAPI` | What |
|---|---|
| `/System/deviceInfo`, `/System/status` | model, firmware; processor, memory |
| `/System/capabilities` | what it says it supports |
| `/System/time` | time zone and mode |
| `/System/time/ntpServers` | time server, sync interval |
| `/System/Video/inputs/channels` | inputs; `resDesc` is `NO VIDEO` without a camera |
| `/System/Video/inputs/channels/N/overlays` | printed time, camera name, texts |
| `/Streaming/channels/N01`, `N02` | main and sub stream of input N |
| `/ContentMgmt/Storage` | disk size and status |
| `/ContentMgmt/Storage/hdd/1/SMARTTest/status` | disk health, read only |
| `/ContentMgmt/record/tracks/N01` | recording and its weekly schedule |
| `/ContentMgmt/search`, `/download` | recordings (POST): use `camclips/dvr.py` |

## Traps

- **Time zone**: `CST-1:00:00` means UTC+1 (the sign is reversed). A new zone
  changes only what the DVR reports, until its next time sync. To sync now,
  change `synchronizeInterval`, then put it back; the same value does nothing.
  camclips does all this by itself (`keeper.py`): don't do it by hand.
- **Its times say `Z` but are its own clock**, not UTC. camclips keeps the history
  of its offsets (`times.py`).
- **Its clock is up to about a second slow**, whatever the time server.
- **Printed text**: write `/overlays` whole. `/overlays/text` alone makes everything
  printed half as big.
- **Stopping a recording**: `Enable` false and `Record` false do nothing. Taking the
  `ScheduleAction`s out does, within about 20 seconds.
- **Inputs 3 and 4 aren't recorded**: a camera added there needs its schedule back.
- **An input without a camera still sends pictures**, so a stream isn't proof of a camera.
- The search's newest block lags by up to a minute.

Code to reuse: `compose/camclips/app/backend/camclips/dvr.py`.

## Hikvision's documents

The ISAPI guide needs a partner account and an accepted licence
(<https://tpp.hikvision.com>): the user has to get it. Keep it out of this
repository. Newer guides describe paths this firmware doesn't have: a GET tells.
When you learn something here that is proven, add it to this file.
