# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""End to end: every test print is generated with PrusaSlicer and passes the safety check.
Needs PrusaSlicer on the PATH; skipped without it (make flatpak-test runs test prints in the Flatpak)."""

import os
import shutil
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fcwizard import steps as S  # noqa: E402

HAVE_SLICER = any(shutil.which(n) for n in ("prusa-slicer", "PrusaSlicer", "prusa-slicer-console"))
PRINT_STEPS = [s.id for s in S.STEPS if s.kind == "print"]


@pytest.fixture(scope="module")
def c(tmp_path_factory):
    os.environ["FCW_DATA"] = str(tmp_path_factory.mktemp("data"))
    from fastapi.testclient import TestClient

    from fcwizard.app import app

    return TestClient(app)


@pytest.mark.skipif(not HAVE_SLICER, reason="PrusaSlicer is not installed")
@pytest.mark.parametrize("sid", PRINT_STEPS)
def test_generate(c, sid):
    p = c.post("/api/projects", json={"name": "e2e " + sid, "type": "PLA", "printer": "anycubic-vyper"}).json()
    job = c.post("/api/projects/%s/steps/%s/generate" % (p["id"], sid), json={}).json()
    for _ in range(900):
        job = c.get("/api/jobs/" + job["id"]).json()
        if job["status"] not in ("queued", "running"):
            break
        time.sleep(1)
    assert job["status"] == "done", (job.get("error"), (job.get("audit") or {}).get("errors"), job.get("log", "")[-3000:])
    assert job["files"]["gcode"].endswith("-anycubic-vyper.gcode")
    g = c.get("/api/jobs/%s/files/%s" % (job["id"], job["files"]["gcode"]))
    assert g.status_code == 200 and b"M109" in g.content
