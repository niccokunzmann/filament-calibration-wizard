# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Slicer profiles: files for PrusaSlicer, Cura and OrcaSlicer from a calibration."""

import io
import json
import os
import zipfile

from fastapi.testclient import TestClient


def _client(tmp_path):
    os.environ["FCW_DATA"] = str(tmp_path)
    from fcwizard.app import app

    return TestClient(app)


def test_profiles_for_each_slicer(tmp_path):
    c = _client(tmp_path)
    p = c.post("/api/projects", json={"name": "Black", "type": "PLA", "printer": "anycubic-vyper"}).json()
    assert [s["id"] for s in c.get("/api/slicers").json()] == ["prusaslicer", "cura", "orcaslicer"]
    ini = c.get("/api/projects/%s/profile/prusaslicer" % p["id"])
    assert ini.status_code == 200 and "[filament:Black on Anycubic Vyper]" in ini.text and "temperature = " in ini.text
    cura = c.get("/api/projects/%s/profile/cura" % p["id"])
    z = zipfile.ZipFile(io.BytesIO(cura.content))
    ext = [n for n in z.namelist() if n.endswith("_extruder_0")]
    assert len(z.namelist()) == 2 and ext
    text = z.read(ext[0]).decode()
    assert "definition = anycubic_vyper" in text and "type = quality_changes" in text and "position = 0" in text
    orca = json.loads(c.get("/api/projects/%s/profile/orcaslicer" % p["id"]).content)
    assert orca["type"] == "filament" and orca["filament_type"] == ["PLA"]
    info = c.get("/api/projects/%s/profile/cura/info" % p["id"]).json()
    assert info["from_defaults"] and "Import" in info["how_to_import"]
    assert c.get("/api/projects/%s/profile/simplify3d" % p["id"]).status_code == 404
