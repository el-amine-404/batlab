#!/usr/bin/env python3
"""Talk to the DVR (Hikvision ISAPI). Read SKILL.md beside this file first.

    dvr.py get PATH [PATH ...]        read
    dvr.py put PATH FILE              show what sending FILE (XML) would change
    dvr.py put PATH FILE --yes        send it; what was there is saved first

Runs from the laptop or lab2: the request itself is made in the camclips
container, which has the DVR's address and login. They are never printed.
Standard library here; httpx in the container."""

import base64
import datetime
import difflib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

SERVER = os.environ.get("DVR_SERVER", "lab2")
BACKUPS = pathlib.Path(os.environ.get("DVR_BACKUPS", "~/dvr-backups")).expanduser()
# Nothing here restarts, wipes, updates or locks the DVR: a person does that.
NEVER = re.compile(r"reboot|shutdown|factory|format|firmware|upgrade|configurationData|/Security/|/users", re.I)

INSIDE = r'''
import base64, json, sys, urllib.parse
import httpx
from camclips.config import load
job = json.loads(base64.b64decode(sys.argv[1]))
c = load()
hide = [w for w in (c.dvr_password, urllib.parse.quote(c.dvr_password, safe="")) if w]
try:
    r = httpx.request(job["method"], f"http://{c.dvr_host}{job['path']}", timeout=15,
                      auth=httpx.DigestAuth(c.dvr_user, c.dvr_password),
                      content=job["body"].encode() if job["body"] else None,
                      headers={"Content-Type": "application/xml"} if job["body"] else {})
    status, text = r.status_code, r.text
except httpx.HTTPError as e:
    status, text = 0, f"{type(e).__name__}: {e}"
for word in hide:
    text = text.replace(word, "***")
print(json.dumps([status, text]))
'''


def ask(method, path, body=""):
    job = base64.b64encode(json.dumps({"method": method, "path": path, "body": body}).encode()).decode()
    command = f"docker exec -i camclips /opt/camclips/.venv/bin/python - {job}"
    here = os.uname().nodename == SERVER and shutil.which("docker")
    done = subprocess.run(command.split() if here else ["ssh", SERVER, command], input=INSIDE, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"couldn't ask through camclips on {SERVER}: {done.stderr.strip()[-300:]}")
    return json.loads(done.stdout)


def main(args):
    yes = "--yes" in args
    args = [a for a in args if a != "--yes"]
    if len(args) < 2 or args[0] not in ("get", "put") or (args[0] == "put" and len(args) != 3):
        sys.exit(__doc__)
    paths = args[1:] if args[0] == "get" else args[1:2]
    if bad := [p for p in paths if not p.startswith("/ISAPI/")]:
        sys.exit(f"not an ISAPI path: {bad[0]}")
    if args[0] == "get":
        failed = False
        for path in paths:
            status, text = ask("GET", path)
            print(f"== {path} {status}\n{text.strip()}")
            failed |= status != 200
        return int(failed)
    path, new = paths[0], pathlib.Path(args[2]).read_text()
    if NEVER.search(path):
        sys.exit("this tool doesn't touch that: ask the user to do it")
    status, before = ask("GET", path)
    if status != 200:
        sys.exit(f"can't read {path} first ({status}), so it isn't changed")

    def diff(a, b):
        return "\n".join(difflib.unified_diff(a.splitlines(), b.splitlines(), "before", "after", lineterm="", n=1)) or "(no difference)"

    if not yes:
        print(diff(before, new), "\n\nNothing sent. --yes sends it.")
        return 0
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    saved = BACKUPS / f"{datetime.datetime.now():%Y%m%d-%H%M%S}{path.replace('/', '_')}.xml"
    saved.write_text(before)
    status, said = ask("PUT", path, new)
    print(f"PUT {status}: {' '.join(re.findall('<(?:statusString|subStatusCode)>(.*?)<', said)) or said[:300]}\nbefore, saved: {saved}")
    print(diff(before, ask("GET", path)[1]))
    print("\nThe DVR says OK to things it ignores: check the effect itself.")
    return int(status != 200)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
