# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""The USB printer host against a pretend Marlin."""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest  # noqa: E402

from fcwizard import printers, usb  # noqa: E402
from fcwizard.fake_marlin import FakeMarlin  # noqa: E402

PR = printers.register_all()["anycubic-vyper"]


def connect(**kw):
    u = usb.Usb()
    fake = FakeMarlin(**kw)
    u.connect("fake", PR, transport=fake)
    return u, fake


def wait_result(p, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if p.status()["job"]["result"]:
            return p.status()["job"]
        time.sleep(0.05)
    raise AssertionError("the print did not end")


def test_checksum():
    assert usb.checksum("N3 T0") == 57  # the RepRap wiki example: N3 T0*57


def test_connect_and_settings():
    u, fake = connect()
    st = u.status()
    assert st["connected"] and "Marlin" in st["firmware"]
    assert usb.action(u.need(), "read_settings", {})["esteps"] == 93.0


def test_esteps_walkthrough():
    u, fake = connect()
    p = u.need()
    with pytest.raises(usb.UsbError):
        usb.action(p, "extrude", {"mm": 100, "temp": 150})  # never with a cold nozzle
    usb.action(p, "extrude", {"mm": 100, "temp": 200})
    assert fake.received[-4:] == ["M109 S200", "M83", "G1 E100.0 F100", "M400"]
    assert fake.e_total == 100
    out = usb.action(p, "set_esteps", {"value": 95.5, "save": True})
    assert out["esteps"] == 95.5 and fake.saved_esteps == 95.5
    with pytest.raises(usb.UsbError):
        usb.action(p, "preheat", {"nozzle": 300})  # above the printer's limit
    with pytest.raises(usb.UsbError):
        usb.action(p, "set_linear_advance", {"value": 0.1})  # the Vyper has none


def test_print_with_resend_and_stop(tmp_path):
    g = tmp_path / "t.gcode"
    g.write_text("; test\nG28\nM104 S215\nG1 Z0.3 F600\n" + "G1 X10 Y10 E0.1\n" * 200 + "M117 done\n")
    u, fake = connect(drop_line=10)
    p = u.need()
    p.print_file(g, "test")
    j = wait_result(p)
    assert j["result"] == "done" and j["percent"] == 100.0 and j["now"] == "done" and j["z"] == 0.3
    assert fake.received.count("G1 X10 Y10 E0.1") == 200  # the broken line was sent again, once
    g.write_text("G1 X1 E0.1\n" * 5000)
    fake.delay = 0.005  # now like a moving printer: the print takes about 25 s
    p.print_file(g, "long")
    time.sleep(0.3)
    p.pause()
    assert p.state == "paused"
    done = p.status()["job"]["done"]
    time.sleep(0.3)
    assert p.status()["job"]["done"] <= done + 1  # nothing is sent while paused
    p.stop()
    assert wait_result(p)["result"] == "stopped" and fake.temps["T"][1] == 0
    assert p.state == "idle"


def test_port_access(tmp_path):
    """Without opening the port: a device the user may not open is reported with its group."""
    import os

    dev = tmp_path / "ttyUSB9"
    dev.write_text("")
    assert usb.port_access(str(dev))["access"] is True
    os.chmod(dev, 0)
    if os.getuid() != 0:
        a = usb.port_access(str(dev))
        assert a["access"] is False and a["group"]


PRINT_STEPS = [s.id for s in __import__("fcwizard.steps", fromlist=["S"]).STEPS if s.kind == "print"]


@pytest.mark.parametrize("sid", PRINT_STEPS)
def test_every_test_print_can_be_printed_over_usb(sid, tmp_path, monkeypatch):
    """Each test print (and every one added later) goes through the app's USB print: current G-code,
    sent to the printer, progress to the end, filament logged for its calibration."""
    import json as _json

    monkeypatch.setenv("FCW_DATA", str(tmp_path))
    monkeypatch.setenv("FCW_USB", "1")
    from fastapi.testclient import TestClient

    from fcwizard import app as A
    from fcwizard import runner

    c = TestClient(A.app)
    p = c.post("/api/projects", json={"name": "USB " + sid, "type": "PLA", "printer": "anycubic-vyper"}).json()
    st = runner.S.BY_ID[sid]
    proj = runner.store.get(p["id"])
    ctx = runner.context(proj, PR)
    params = runner.clean_params(st, {}, ctx)
    jid = ("%032x" % abs(hash(sid)))[:32]
    d = runner.job_dir(jid)
    d.mkdir(parents=True)
    name = "%s-anycubic-vyper.gcode" % sid
    (d / name).write_text(
        ";FLAVOR:Marlin\nG28\nM140 S60\nM104 S210\nM190 S60\nM109 S210\nG1 Z0.2 F600\n"
        + "G1 X10 Y10 E0.1\nG1 Z0.4\n" * 30
        + "M104 S0\n"
    )
    job = {
        "id": jid,
        "project": p["id"],
        "step": sid,
        "printer": "anycubic-vyper",
        "params": params,
        "status": "done",
        "files": {"gcode": name},
        "gcode_name": name,
        "audit": {"ok": True},
        "estimate": {"minutes": 10, "grams": 2.0, "metres": 0.7},
        "model_key": runner.model_key(proj, PR, st, params),
    }
    (d / "job.json").write_text(_json.dumps(job))
    assert c.get("/api/jobs/%s" % jid).json()["current"] is True, "the app would not offer USB printing"
    fake = FakeMarlin()
    A.USB.connect("fake", PR, transport=fake)
    try:
        r = c.post("/api/usb/print", json={"job": jid})
        assert r.status_code == 200, r.text
        out = wait_result(A.USB.need())
        assert out["result"] == "done" and out["percent"] == 100.0
        assert "G1 X10 Y10 E0.1" in fake.received
        for _ in range(50):
            log = c.get("/api/usage").json()
            if log.get("entries"):
                break
            time.sleep(0.05)
        e = log["entries"][0]
        assert e["how"] == "usb" and e["project"] == p["id"] and e["result"] == "done"
    finally:
        A.USB.p.close()
