# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""The filament usage log: extrusion counting, USB prints logging themselves, SD card prints logged by hand."""

import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def test_extrusion_absolute_relative_and_retraction():
    from fcwizard import usage

    lines = ["M82", "G92 E0", "G1 X1 E5", "G1 E3", "G1 E5", "G1 X2 E10", "G92 E0", "M83", "G1 X3 E2", "G1 E-1", "G1 E1"]
    assert usage.extrusion(lines) == [0, 0, 5, 3, 5, 10, 10, 10, 12, 11, 12]
    assert round(usage.grams(1000, "PLA", 1.75), 2) == 2.98  # 1 m of 1.75 mm PLA is about 3 g


def test_log_api_and_summary(tmp_path):
    os.environ["FCW_DATA"] = str(tmp_path)
    from fastapi.testclient import TestClient

    from fcwizard import runner
    from fcwizard.app import app

    c = TestClient(app)
    p = c.post("/api/projects", json={"name": "Usage PLA", "type": "PLA", "printer": "anycubic-vyper"}).json()
    jid = "a" * 32
    d = runner.job_dir(jid)
    d.mkdir(parents=True)
    (d / "t.gcode").write_text("G1 E1\n")
    job = {
        "id": jid,
        "project": p["id"],
        "step": "extrusion_multiplier",
        "printer": "anycubic-vyper",
        "status": "done",
        "gcode_name": "t.gcode",
        "files": {"gcode": "t.gcode"},
        "estimate": {"minutes": 14, "grams": 4.0, "metres": 1.3},
    }
    (d / "job.json").write_text(json.dumps(job))
    assert c.get("/api/usage").json()["entries"] == []
    e = c.post("/api/jobs/%s/printed" % jid, json={"percent": 50}).json()
    assert e["how"] == "sd" and e["grams"] == 2.0 and e["result"] == "stopped" and e["project"] == p["id"]
    assert e["name"] == "Extrusion multiplier (flow)" and e["date"] == time.strftime("%Y-%m-%d")
    assert c.post("/api/jobs/%s/printed" % jid, json={"date": "2999-01-01"}).status_code == 400
    named = c.post("/api/jobs/%s/printed" % jid, json={"name": "  flow  cube ", "date": "2026-12-01"}).json()
    assert named["name"] == "flow cube" and named["date"] == "2026-12-01"
    c.delete("/api/usage/%s" % named["id"])
    assert c.post("/api/jobs/%s/printed" % jid, json={"percent": 0}).status_code == 400
    c.post("/api/jobs/%s/printed" % jid, json={})
    u = c.get("/api/usage?project=%s" % p["id"]).json()
    assert u["summary"]["total"] == {"prints": 2, "grams": 6.0, "metres": 1.95, "minutes": 21}
    assert u["summary"]["by_filament"][p["filament_id"]]["grams"] == 6.0
    assert c.get("/api/usage?project=other").json()["entries"] == []
    assert c.delete("/api/usage/%s" % e["id"]).json()["ok"] is True
    assert c.delete("/api/usage/%s" % e["id"]).status_code == 404
    assert c.get("/api/usage").json()["summary"]["total"]["prints"] == 1


def test_usb_print_logs_itself(tmp_path):
    os.environ["FCW_DATA"] = str(tmp_path)
    from fcwizard import printers, usb
    from fcwizard.fake_marlin import FakeMarlin

    u = usb.Usb()
    u.connect("fake", printers.register_all()["anycubic-vyper"], transport=FakeMarlin())
    g = tmp_path / "t.gcode"
    g.write_text("M83\n" + "G1 X10 E2\n" * 50)
    ended = []
    u.need().print_file(g, "t", on_end=ended.append)
    for _ in range(200):
        if ended:
            break
        time.sleep(0.05)
    assert ended and ended[0]["result"] == "done" and ended[0]["filament_mm"] == 100.0
    u.disconnect()


def test_log_other_print(tmp_path):
    os.environ["FCW_DATA"] = str(tmp_path)
    from fastapi.testclient import TestClient

    from fcwizard.app import app

    c = TestClient(app)
    p = c.post("/api/projects", json={"name": "Black PLA", "type": "PLA", "printer": "anycubic-vyper"}).json()
    body = {"filament_id": p["filament_id"], "printer": p["printer_id"], "name": "Phone holder", "date": "2026-12-20"}
    assert c.post("/api/usage", json=body).status_code == 400  # no grams or metres
    assert c.post("/api/usage", json=body | {"filament_id": "nope", "grams": 5}).status_code == 400
    assert c.post("/api/usage", json=body | {"grams": 5, "date": "2999-01-01"}).status_code == 400
    e = c.post("/api/usage", json=body | {"metres": 10, "minutes": 95}).json()
    assert e["project"] == p["id"] and e["name"] == "Phone holder" and round(e["grams"]) == 30
    assert c.get("/api/usage?project=%s" % p["id"]).json()["summary"]["total"]["prints"] == 1


def test_estimates_add_the_average_heating_time_after_three_usb_prints(tmp_path, monkeypatch):
    monkeypatch.setenv("FCW_DATA", str(tmp_path))
    from fcwizard import estimate, usage

    e = {"minutes": 15, "grams": 2.2}
    assert estimate.heating_minutes("anycubic-vyper") is None
    for s in (300, 360):
        usage.add({"how": "usb", "printer": "anycubic-vyper", "heating_s": s, "result": "done"})
    usage.add({"how": "usb", "printer": "other", "heating_s": 9999, "result": "done"})
    assert estimate.with_heating(e, estimate.heating_minutes("anycubic-vyper")) == e  # only 2 so far
    usage.add({"how": "usb", "printer": "anycubic-vyper", "heating_s": 420, "result": "done"})
    h = estimate.heating_minutes("anycubic-vyper")
    assert h == 6.0
    out = estimate.with_heating(e, h)
    assert out["minutes"] == 21 and out["print_minutes"] == 15 and out["heating_minutes"] == 6
    assert estimate.text(out) == "21 min · 2 g"  # heating is in the time, not spelled out
