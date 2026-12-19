# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Generate test prints through the API of a running app and check the safety result (make flatpak-test)."""

import json
import sys
import time
import urllib.request

base = sys.argv[1]


def call(path, data=None, method=None):
    req = urllib.request.Request(
        base + path,
        data=None if data is None else json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


p = call("api/projects", {"name": "flatpak test %d" % time.time(), "type": "PLA", "printer": "anycubic-vyper"})
ok = True
for sid in sys.argv[2:] or ("temperature", "retraction"):
    job = call("api/projects/%s/steps/%s/generate" % (p["id"], sid), {})
    while job["status"] in ("queued", "running"):
        time.sleep(1)
        job = call("api/jobs/" + job["id"])
    a = job.get("audit") or {}
    print(sid, job["status"], (job.get("files") or {}).get("gcode"), "errors:", a.get("errors"), job.get("error") or "")
    if job["status"] != "done":
        print(job.get("log", "")[-2000:])
        ok = False
call("api/projects/" + p["id"], method="DELETE")
print("OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
