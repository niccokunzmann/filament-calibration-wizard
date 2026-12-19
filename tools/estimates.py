# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Slice every test print with its suggested settings for each printer and write
src/fcwizard/estimates.json (time and filament shown before you generate a test).

Needs PrusaSlicer: run it in the test image, `make estimates`."""

import json
import os
import sys
import tempfile
import time

os.environ.setdefault("FCW_DATA", tempfile.mkdtemp())

from fcwizard import estimate, printers, runner, steps  # noqa: E402

out = {}
for pr in printers.register_all().values():
    project = {"id": "estimates", "name": "estimates", "type": "PLA", "printer": pr.id, "steps": {}}
    ctx = runner.context(project, pr)
    res = out.setdefault(pr.id, {})
    for st in steps.STEPS:
        if st.kind != "print":
            continue
        params = {p.name: p.suggest(ctx) for p in st.params if p.suggest}
        job = runner.start(project, pr, st, params)
        while runner.get_job(job["id"])["status"] in ("queued", "running"):
            time.sleep(0.5)
        j = runner.get_job(job["id"])
        g = runner.job_dir(j["id"]) / j["gcode_name"]
        e = estimate.from_gcode(g, "PLA") if g.exists() else None
        if e:
            res[st.id] = e
        print(pr.id, st.id, j["status"], estimate.text(e), file=sys.stderr, flush=True)
json.dump(out, sys.stdout, indent=1, sort_keys=True)
print()
