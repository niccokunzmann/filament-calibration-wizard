# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Slicer files per program, and starting the program with them."""

import configparser
import io
import os
import sys
import xml.etree.ElementTree as ET
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fcwizard import launch, printers, slicer_files  # noqa: E402

PR = printers.register_all()["anycubic-vyper"]
PROJECT = {"id": "black", "name": "Geeetech Black", "brand": "Geeetech", "type": "PLA", "color": "Black"}
SETTINGS = {
    "filament_diameter": 1.764,
    "extrusion_multiplier": 1.006,
    "cura_flow_percent": 100.6,
    "nozzle_temperature": 190.0,
    "retraction_mm": 2.0,
    "retraction_speed_mm_s": 60.0,
}


def parts(program):
    return {p["kind"]: p for p in slicer_files.parts(PROJECT, SETTINGS, PR, program)}


def test_each_program_gets_its_own_files():
    assert list(parts("cura")) == ["printer", "material", "print"]
    assert list(parts("prusaslicer")) == ["printer", "print", "filament"]
    assert list(parts("orcaslicer")) == ["printer", "process", "filament"]
    for prog in ("cura", "prusaslicer", "orcaslicer"):
        for p in parts(prog).values():
            assert p["label"] and p["import"] and p["contents"] and p["file"]


def test_prusaslicer_files_are_config_bundles():
    for kind, section in (("printer", "printer:"), ("print", "print:"), ("filament", "filament:")):
        c = configparser.ConfigParser(interpolation=None)
        c.read_string(parts("prusaslicer")[kind]["content"].decode())
        sec = [s for s in c.sections() if s.startswith(section)]
        assert len(sec) == 1, kind
    pr = configparser.ConfigParser(interpolation=None)
    pr.read_string(parts("prusaslicer")["printer"]["content"].decode())
    s = pr[pr.sections()[0]]
    assert s["bed_shape"] == "0x0,245x0,245x245,0x245" and s["gcode_flavor"] == "marlin2"
    assert not s["start_gcode"].startswith('"') and "\\n" in s["start_gcode"] and "[first_layer_temperature]" in s["start_gcode"]
    plain = slicer_files.plain_config(parts("prusaslicer")["printer"]).decode()
    assert "[printer:" not in plain and "bed_shape = 0x0,245x0" in plain  # what prusa-slicer --load reads
    fil = parts("prusaslicer")["filament"]
    assert ["temperature", "190 °C"] in fil["differs"] and parts("prusaslicer")["printer"]["differs"] == []


def test_cura_material_print_and_printer():
    m = parts("cura")["material"]
    root = ET.fromstring(m["content"])
    ns = {"m": "http://www.ultimaker.com/material"}
    sets = {e.get("key"): e.text for e in root.findall("m:settings/m:setting", ns)}
    assert sets["print temperature"] == "190" and sets["retraction amount"] == "2" and sets["retraction speed"] == "60"
    assert root.find("m:properties/m:diameter", ns).text == "1.764"
    z = zipfile.ZipFile(io.BytesIO(parts("cura")["print"]["content"]))
    ext = [n for n in z.namelist() if n.endswith("_extruder_0")][0]
    vals = z.read(ext).decode()
    assert "material_flow = 100.6" in vals and "material_print_temperature" not in vals  # temperature is in the material
    c = configparser.ConfigParser(interpolation=None)
    c.read_string(parts("cura")["printer"]["content"].decode())
    assert c["values"]["machine_width"] == "245" and "{material_print_temperature_layer_0}" in c["values"]["machine_start_gcode"]


def test_launch_arguments_without_a_shell():
    files = {"printer": "/d/p.ini", "print": "/d/q.ini", "filament": "/d/f.ini"}
    assert launch.argv("prusa-slicer", "prusaslicer", files) == [
        "prusa-slicer",
        "--load",
        "/d/p.ini",
        "--load",
        "/d/q.ini",
        "--load",
        "/d/f.ini",
    ]
    assert launch.argv("my-slicer --load {filament}", "prusaslicer", files) == ["my-slicer", "--load", "/d/f.ini"]
    assert launch.argv("flatpak run com.ultimaker.cura", "cura", {"material": "/d/m"}) == ["flatpak", "run", "com.ultimaker.cura"]
    assert launch.argv("x; rm -rf ~ {material}", "cura", {"material": "/d/m"}) == [
        "x;",
        "rm",
        "-rf",
        "~",
        "/d/m",
    ]  # words, no shell


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FCW_DATA", str(tmp_path))
    from fastapi.testclient import TestClient

    from fcwizard import app as A

    monkeypatch.setattr(A, "downloads_dir", lambda: tmp_path / "Downloads")
    return A, TestClient(A.app)


def test_files_api_open_and_settings(client, monkeypatch):
    A, c = client
    p = c.post("/api/projects", json={"name": "Black", "type": "PLA", "printer": "anycubic-vyper"}).json()
    started = []
    monkeypatch.setattr(launch, "available", lambda cmd: cmd.startswith("fake-prusa"))
    monkeypatch.setattr(launch, "detect", lambda s: "")
    monkeypatch.setattr(launch, "start", lambda argv: started.append(argv) or argv)
    d = c.get("/api/projects/%s/slicer-files/prusaslicer" % p["id"]).json()
    assert [f["kind"] for f in d["files"]] == ["printer", "print", "filament"] and d["launch"]["found"] is False
    assert c.post("/api/projects/%s/slicer-files/prusaslicer/open" % p["id"]).status_code == 409  # not found
    # an AI agent cannot set the command
    r = c.put("/api/settings", json={"slicer_commands": {"prusaslicer": "evil"}}, headers={"x-fcw-agent": "1"})
    assert r.status_code == 403
    assert c.put("/api/settings", json={"slicer_commands": {"prusaslicer": "fake-prusa"}}).status_code == 200
    assert c.put("/api/settings", json={"slicer_commands": {"nope": "x"}}).status_code == 400
    d = c.get("/api/projects/%s/slicer-files/prusaslicer" % p["id"]).json()
    assert d["launch"]["found"] and d["launch"]["configured"] and d["launch"]["argv"][0] == "fake-prusa"
    r = c.post("/api/projects/%s/slicer-files/prusaslicer/open" % p["id"]).json()
    assert started and started[0][0] == "fake-prusa" and started[0].count("--load") == 3
    loaded = [a for a in started[0] if a.endswith(".ini")]
    assert all("slicer-launch" in a and b"[printer:" not in open(a, "rb").read() for a in loaded)
    for path in r["saved"].values():
        assert os.path.exists(path)
    f = c.get("/api/projects/%s/slicer-files/cura/material" % p["id"])
    assert f.status_code == 200 and f.content.startswith(b"<?xml")


def test_orcaslicer_presets():
    import json

    o = parts("orcaslicer")
    m = json.loads(o["printer"]["content"])
    assert m["type"] == "machine" and m["printable_area"] == ["0x0", "245x0", "245x245", "0x245"]
    assert "[nozzle_temperature_initial_layer]" in m["machine_start_gcode"] and m["nozzle_diameter"] == ["0.4"]
    pr = json.loads(o["process"]["content"])
    assert pr["type"] == "process" and pr["layer_height"] == "0.2" and pr["sparse_infill_density"] == "15%"
    f = json.loads(o["filament"]["content"])
    assert f["type"] == "filament" and f["nozzle_temperature"] == ["190"]
    assert f["cool_plate_temp"] == f["hot_plate_temp_initial_layer"] == ["60"]  # the bed on every plate type
    for p in o.values():
        assert json.loads(p["content"])["from"] == "User"
