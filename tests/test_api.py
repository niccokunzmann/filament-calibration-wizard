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


def test_printer_filament_split(tmp_path):
    """E-steps belong to the printer, the diameter to the filament, the rest to both together."""
    c = client(tmp_path)
    a = c.post("/api/projects", json={"name": "Walnut", "type": "PLA", "printer": "anycubic-vyper"}).json()
    c.put(
        "/api/projects/%s/steps/esteps" % a["id"],
        json={"current_esteps": "93", "mark_mm": "120", "remaining_mm": "23", "extruded_mm": "100"},
    )
    c.put(
        "/api/projects/%s/steps/diameter" % a["id"], json={"d1": "1.74", "d2": "1.74", "d3": "1.74", "d4": "1.74", "d5": "1.74"}
    )
    c.put("/api/projects/%s/steps/temperature" % a["id"], json={"best": "195"})
    # another filament on the same printer: E-steps done already, diameter and temperature not
    b = c.post("/api/projects", json={"name": "Black", "type": "PLA", "printer_id": a["printer_id"]}).json()
    status = {s["id"]: (s["status"], s["scope"]) for s in b["step_list"]}
    assert status["esteps"] == ("done", "printer")
    assert status["diameter"] == ("todo", "filament") and status["temperature"][0] == "todo"
    assert b["start_sources"]["nozzle_temperature"].startswith("Walnut")  # a starting value, not a result
    assert "nozzle_temperature" not in b["settings"]
    # the same filament on a second printer: diameter done, temperature starts from the first printer
    pr2 = c.post("/api/my-printers", json={"name": "Second Vyper", "model": "anycubic-vyper"}).json()
    d = c.post("/api/projects", json={"filament_id": a["filament_id"], "printer_id": pr2["id"]}).json()
    status = {s["id"]: s["status"] for s in d["step_list"]}
    assert status["diameter"] == "done" and status["esteps"] == "todo" and status["temperature"] == "todo"
    assert d["settings"]["filament_diameter"] == 1.74 and "nozzle_temperature" in d["start_sources"]
    assert c.post("/api/projects", json={"filament_id": a["filament_id"], "printer_id": pr2["id"]}).status_code == 400
    names = {p["name"]: p for p in c.get("/api/my-printers").json()}
    assert len(names["Second Vyper"]["calibrations"]) == 1 and names["Anycubic Vyper"]["settings"]
    fils = {f["name"]: f for f in c.get("/api/filaments").json()}
    assert len(fils["Walnut"]["calibrations"]) == 2


def test_old_projects_are_migrated(tmp_path):
    import yaml

    c = client(tmp_path)
    (tmp_path / "projects").mkdir(parents=True, exist_ok=True)
    old = {
        "id": "old",
        "created": "2026-01-01T00:00:00",
        "name": "Old",
        "type": "PLA",
        "printer": "anycubic-vyper",
        "steps": {
            "esteps": {"status": "done", "computed": {"settings": {"e_steps": 95.0}}},
            "temperature": {"status": "done", "computed": {"settings": {"nozzle_temperature": 200}}},
        },
    }
    (tmp_path / "projects" / "old.yaml").write_text(yaml.safe_dump(old))
    p = c.get("/api/projects/old").json()
    assert p["printer_id"] and p["filament_id"]
    assert {s["id"]: s["status"] for s in p["step_list"]}["esteps"] == "done"
    assert p["settings"] == {"e_steps": 95.0, "nozzle_temperature": 200}
    saved = yaml.safe_load((tmp_path / "projects" / "old.yaml").read_text())
    assert "esteps" not in saved["steps"] and "temperature" in saved["steps"]


def test_only_a_gcode_from_the_shown_model_is_printed_or_downloaded(tmp_path, monkeypatch):
    """A job made from another model (older app or other settings) is refused; the current one is fine."""
    import json as _json

    from fcwizard import runner

    os.environ["FCW_DATA"] = str(tmp_path)
    from fastapi.testclient import TestClient

    from fcwizard.app import app

    c = TestClient(app)
    p = c.post("/api/projects", json={"name": "Black", "type": "PLA", "printer": "anycubic-vyper"}).json()
    jid = "ab" * 16
    d = runner.job_dir(jid)
    d.mkdir(parents=True)
    (d / "t.gcode").write_text("G28\n")
    job = {
        "id": jid,
        "project": p["id"],
        "step": "temperature",
        "printer": "anycubic-vyper",
        "params": {},
        "status": "done",
        "files": {"gcode": "t.gcode"},
        "audit": {"ok": True},
        "model_key": "old",
    }
    (d / "job.json").write_text(_json.dumps(job))
    assert c.get("/api/jobs/%s" % jid).json()["current"] is False
    r = c.get("/api/jobs/%s/files/t.gcode" % jid)
    assert r.status_code == 409 and "generate" in r.json()["detail"]
    pr = runner._printer_of(job)
    st = runner.S.BY_ID["temperature"]
    ctx = runner.context(runner.store.get(p["id"]), pr)
    job["model_key"] = runner.model_key(runner.store.get(p["id"]), pr, st, runner.clean_params(st, {}, ctx))
    (d / "job.json").write_text(_json.dumps(job))
    assert c.get("/api/jobs/%s" % jid).json()["current"] is True
    assert c.get("/api/jobs/%s/files/t.gcode" % jid).status_code == 200


def test_the_last_open_page_is_kept_for_after_a_restart(tmp_path):
    c = client(tmp_path)
    assert c.get("/api/ui/last").json()["route"] == "#/"
    assert c.put("/api/ui/last", json={"route": "#/f/black/volumetric_flow"}).status_code == 200
    assert c.put("/api/ui/last", json={"route": "javascript:alert(1)"}).status_code == 400
    c2 = client(tmp_path)  # a new app on the same data
    assert c2.get("/api/ui/last").json()["route"] == "#/f/black/volumetric_flow"


def test_agents_can_close_or_restart_the_app_but_not_during_a_usb_print(tmp_path, monkeypatch):
    monkeypatch.setenv("FCW_DATA", str(tmp_path))
    from fastapi.testclient import TestClient

    from fcwizard import app as A

    c = TestClient(A.app)
    monkeypatch.setattr(A, "UI_QUIT", None)
    assert c.post("/api/app/close").status_code == 409  # no window
    calls = []
    monkeypatch.setattr(A, "UI_QUIT", lambda restart=False: calls.append(restart))

    class Busy:
        alive, state, job = True, "printing", {"name": "overhang"}

    monkeypatch.setattr(A.USB, "p", Busy())
    r = c.post("/api/app/restart")
    assert r.status_code == 409 and "USB print" in r.json()["detail"]
    Busy.state = "paused"
    assert c.post("/api/app/close").status_code == 409
    Busy.state = "idle"
    assert c.post("/api/app/restart").json()["app"] == "restarting"
    assert c.post("/api/app/close").json()["app"] == "closing"
    assert c.post("/api/app/shell").status_code == 404
    import time as _t

    _t.sleep(0.8)
    assert calls == [True, False]
    monkeypatch.setattr(A.USB, "p", None)
