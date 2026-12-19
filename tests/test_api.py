# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""The web API without the slicer (generation is tested in test_print.py)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def client(tmp_path):
    os.environ["FCW_DATA"] = str(tmp_path)
    from fastapi.testclient import TestClient

    from fcwizard.app import app

    return TestClient(app)


def test_flow(tmp_path):
    c = client(tmp_path)
    assert c.get("/").status_code == 200
    assert c.get("/static/app.js").status_code == 200
    printers = c.get("/api/printers").json()
    assert printers[0]["id"] == "anycubic-vyper"
    assert c.post("/api/projects", json={"name": ""}).status_code == 400
    p = c.post("/api/projects", json={"name": "Wood PLA walnut", "type": "PLA", "printer": "anycubic-vyper"}).json()
    assert p["id"] == "wood-pla-walnut"
    s = c.get("/api/projects/%s/steps/temperature" % p["id"]).json()
    assert {f["name"]: f["value"] for f in s["step"]["params"]}["start_temp"] == 230
    r = c.put(
        "/api/projects/%s/steps/diameter" % p["id"], json={"d1": "1.75", "d2": "1.74", "d3": "1.76", "d4": "1.75", "d5": "1.75"}
    ).json()
    assert r["record"]["status"] == "done"
    r = c.put("/api/projects/%s/steps/temperature" % p["id"], json={"best": "200"}).json()
    s = c.get("/api/projects/%s/steps/retraction_speed" % p["id"]).json()
    assert c.get("/api/projects/%s" % p["id"]).json()["settings"]["nozzle_temperature"] == 200
    y = c.get("/api/projects/%s/export.yaml" % p["id"]).text
    assert "material_print_temperature: 200" in y and "filament_diameter: 1.75" in y
    assert c.get("/api/projects/..%2Fetc").status_code == 404
    assert c.get("/api/jobs/notajob").status_code == 404
    assert c.post("/api/projects/%s/steps/diameter/generate" % p["id"], json={}).status_code == 400
    assert c.post("/api/projects/%s/steps/retraction/generate" % p["id"], json={"end_retraction": 30}).status_code == 400
    assert c.delete("/api/projects/%s" % p["id"]).json()["ok"]


def test_preview_model(tmp_path):
    """The 3D preview of a test print: an STL, cached, and a 400 for bad parameters."""
    pytest.importorskip("cadquery")
    c = client(tmp_path)
    p = c.post("/api/projects", json={"name": "t", "type": "PLA", "printer": "anycubic-vyper"}).json()
    url = "/api/projects/%s/steps/tolerance/preview.stl" % p["id"]
    r = c.get(url, params={"params": '{"diameters": "3,5"}'})
    assert r.status_code == 200 and r.content[:5] != b"<!DOC" and len(r.content) > 1000
    assert c.get(url, params={"params": '{"diameters": "3,5"}'}).content == r.content
    assert c.get(url, params={"params": "[1]"}).status_code == 400
    assert c.get("/api/projects/%s/steps/diameter/preview.stl" % p["id"]).status_code == 400


def test_usb_api(tmp_path, monkeypatch):
    c = client(tmp_path)
    assert c.get("/api/usb").json() == {"enabled": False}
    assert c.post("/api/usb/connect", json={"device": "fake"}).status_code == 404
    monkeypatch.setenv("FCW_USB", "1")
    monkeypatch.setenv("FCW_FAKE_PRINTER", "only")
    assert [p["device"] for p in c.get("/api/usb").json()["ports"]] == ["fake"]  # real ports hidden
    assert c.post("/api/usb/connect", json={"device": "/dev/ttyUSB0"}).status_code == 400  # and never opened
    assert c.post("/api/usb/connect", json={"device": "/dev/nothere"}).status_code == 400
    st = c.post("/api/usb/connect", json={"device": "fake", "printer": "anycubic-vyper"}).json()
    assert st["connected"]
    assert c.post("/api/usb/action", json={"name": "read_settings"}).json()["esteps"] == 93.0
    assert c.post("/api/usb/action", json={"name": "preheat", "args": {"nozzle": 999}}).status_code == 400
    assert c.post("/api/usb/action", json={"name": "rm -rf"}).status_code == 400
    assert c.post("/api/usb/print", json={"job": "nojob"}).status_code == 404
    assert c.post("/api/usb/disconnect").json()["connected"] is False


def test_settings_cancel_ui(tmp_path):
    c = client(tmp_path)
    assert c.get("/api/settings").json()["agents"] is False
    assert c.put("/api/settings", json={"agents": True}).json()["agents"] is True
    # an agent cannot change the settings
    assert c.put("/api/settings", json={"agents": False}, headers={"x-fcw-agent": "1"}).status_code == 403
    assert c.post("/api/jobs/%s/cancel" % ("0" * 32)).status_code == 404
    assert c.post("/api/ui/open", json={"route": "#/f/x"}).status_code == 409  # no window here
    assert c.post("/api/ui/open", json={"route": "javascript:alert(1)"}).status_code == 400
    assert c.get("/static/licenses.json").json()["packages"]
    names = [p["id"] for p in c.get("/api/printers").json()]
    assert names[0] == "anycubic-vyper" and len(names) > 5  # tested first
