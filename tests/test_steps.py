# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Calculations and parameter checks (no slicer needed)."""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest  # noqa: E402

from fcwizard import printers, runner  # noqa: E402
from fcwizard import steps as S  # noqa: E402

PR = printers.register_all()["anycubic-vyper"]


def ctx(settings=None, type_="PLA"):
    return {
        "project": {"id": "t", "name": "Test PLA", "type": type_, "printer": "anycubic-vyper"},
        "printer": PR,
        "settings": settings or {},
    }


def test_diameter():
    c = S.BY_ID["diameter"].compute({"measurements": "1.74, 1.76, 1.75, 1.75, 1.75"}, ctx())
    assert c["settings"]["filament_diameter"] == 1.75
    assert "differ" not in c["summary"]
    c = S.BY_ID["diameter"].compute({"measurements": "1.70, 1.80, 1.75"}, ctx())
    assert "differ" in c["summary"]


def test_esteps():
    c = S.BY_ID["esteps"].compute({"current_esteps": 100, "mark_mm": 120, "extruded_mm": 100, "remaining_mm": 25}, ctx())
    assert c["settings"]["e_steps"] == pytest.approx(105.26, abs=0.01)
    assert c["commands"][0] == "M92 E105.26" and "M500" in c["commands"]


def test_extrusion_multiplier():
    c = S.BY_ID["extrusion_multiplier"].compute({"walls": "0.47,0.47", "expected": 0.45}, ctx())
    assert c["settings"]["extrusion_multiplier"] == pytest.approx(0.957, abs=0.001)


def test_best_level_and_suggestions():
    st = S.BY_ID["retraction_speed"]
    assert st.params[0].suggest(ctx({"retraction_mm": 6.0})) == 6.0
    assert S.BY_ID["temperature"].levels({"start_temp": 230, "end_temp": 190, "temp_step": 5}) == [
        230,
        225,
        220,
        215,
        210,
        205,
        200,
        195,
        190,
    ]
    c = S.BY_ID["temperature"].compute({"best": "195"}, ctx())
    assert c["settings"]["nozzle_temperature"] == 195


def test_params_are_checked():
    st = S.BY_ID["retraction"]
    with pytest.raises(ValueError):
        runner.clean_params(st, {"start_retraction": 2, "end_retraction": 14, "retraction_step": 1}, ctx())
    with pytest.raises(ValueError):
        runner.clean_params(S.BY_ID["temperature"], {"start_temp": 999}, ctx())
    p = runner.clean_params(S.BY_ID["temperature"], {"brand_bottom": "<script>x"}, ctx())
    assert "<" not in p["brand_bottom"]


def test_argv_uses_the_printer():
    st = S.BY_ID["temperature"]
    p = runner.clean_params(st, {}, ctx())
    argv = runner.build_argv(st, p, ctx({"filament_diameter": 1.74}), __import__("pathlib").Path("/tmp/x"))
    assert "VYPER" in argv and "--ascii-gcode" in argv and "--no-upload" in argv
    extra = argv[argv.index("--extra-slicer-args") + 1 :]
    assert any(a.startswith("--start-gcode=") and "[first_layer_temperature]" in a for a in extra)
    assert "--filament-diameter=1.74" in extra


def test_printer_registered():
    import gcode_lib as gl
    from filament_calibrator import pa_insert

    assert gl.resolve_printer("vyper") == "VYPER"
    assert pa_insert.pa_command(0.1, "VYPER").startswith("M900 K")
    assert pa_insert.pa_command(0.1, "COREONE").startswith("M572")
    start = gl.render_start_gcode(
        "VYPER", nozzle_dia=0.4, bed_temp=60, hotend_temp=200, bed_center="122,122", model_width=40, model_depth=40
    )
    assert "M109 S200" in start and "M190 S60" in start


def test_firmware_retraction_rewrite():
    g = "M83\nM207 S2.00 ; level\nG10 ; retract\nG1 X1 Y1\nG11 ; unretract\nM82\nM207 S3 F1800\nG10\n"
    out, n = runner.rewrite_firmware_retraction(g, 40)
    assert n == 3
    assert "G1 E-2.0000 F2400 ; retract" in out and "G1 E2.0000 F2400 ; unretract" in out
    assert "M83\nG1 E-3.0000 F1800 ; retract\nM82" in out  # absolute E: wrapped in M83/M82
    assert "\nG10" not in out and "\nM207" not in out


def test_numbered_fields_and_pictures():
    from fcwizard import printers

    pr = printers.register_all()["anycubic-vyper"]
    ctx = {"project": {"type": "PLA"}, "printer": pr, "settings": {}}
    d = S.BY_ID["diameter"]
    assert [f.mark for f in d.results] == ["1", "2", "3", "4", "5"]
    assert S.c_diameter({"d1": "1.74", "d2": "1.76", "d3": "1.75"}, ctx)["settings"]["filament_diameter"] == 1.75
    assert S.c_diameter({"measurements": "1.74,1.76,1.75"}, ctx)["settings"]["filament_diameter"] == 1.75  # older projects
    em = S.c_em({"wall_1": "0.5", "wall_2": "0.5", "expected": "0.45"}, ctx)
    assert em["settings"]["extrusion_multiplier"] == 0.9
    tol = S.c_tolerance({"holes": ["2.8", "", "7.8"], "pegs": "3.1,5.1"}, {**ctx, "job_params": {"diameters": "3,5,8"}})
    assert tol["settings"]["hole_offset_mm"] == -0.2 and tol["settings"]["peg_offset_mm"] == 0.1
    assert S.BY_ID["tolerance"].public(ctx)["default_levels"] == [3, 5, 8, 10]
    static = Path(S.__file__).parent / "static" / "guides"
    for st in S.STEPS:
        for p in st.pictures:
            assert (static / p.file).exists(), p.file


def test_estimates(tmp_path):
    from fcwizard import estimate

    g = tmp_path / "x.gcode"
    g.write_text("G1 X1\n; filament used [mm] = 1000.0\n; estimated printing time (normal mode) = 1h 2m 40s\n")
    e = estimate.from_gcode(g, "PLA", 1.75)
    assert e["minutes"] == 63 and e["metres"] == 1.0 and e["grams"] == 3.0  # 1 m of 1.75 mm PLA is about 3 g
    assert estimate.text(e) == "1 h 03 min · 3 g"
    assert estimate.from_gcode(g, "PETG")["grams"] > e["grams"]
    for st in S.STEPS:  # every test print has an estimate for the Vyper
        if st.kind == "print":
            assert S.ESTIMATES["anycubic-vyper"][st.id]["minutes"] > 0, st.id


def test_prefill_from_the_test_print(tmp_path, monkeypatch):
    """The line width a cube was sliced with and the arm length of a shrinkage print are filled in."""
    from fcwizard import runner
    from fcwizard import steps as S

    g = tmp_path / "cube.gcode"
    g.write_text("G1 X1\n; nozzle_diameter = 0.4\n; extrusion_width = 0.45\n; external_perimeter_extrusion_width = 0\n")
    assert S.gcode_line_width(g) == 0.45
    g.write_text("; nozzle_diameter = 0.6\n; external_perimeter_extrusion_width = 112.5%\n")
    assert S.gcode_line_width(g) == 0.675
    monkeypatch.setenv("FCW_DATA", str(tmp_path / "data"))
    jid = "1" * 32
    runner.job_dir(jid).mkdir(parents=True)
    (runner.job_dir(jid) / "c.gcode").write_text("; nozzle_diameter = 0.4\n; extrusion_width = 0.45\n")
    job = {"id": jid, "status": "done", "step": "extrusion_multiplier", "params": {}, "files": {"gcode": "c.gcode"}}
    assert runner.prefill(job, "extrusion_multiplier") == {"expected": 0.45}
    assert runner.prefill(dict(job, status="running"), "extrusion_multiplier") == {}
    shrink = {"id": jid, "status": "done", "step": "shrinkage", "params": {"arm_length": 60}, "files": {}}
    assert runner.prefill(shrink, "shrinkage") == {"arm_mm": 60.0}


def test_credits_name_author_and_license():
    from fcwizard import steps as S

    temp = S.credits_for(S.BY_ID["temperature"])
    assert any(c["author"] == "gaaZolee" and c["license"] == "CC BY-SA 3.0" for c in temp)
    assert S.CREDIT_GENERATOR in temp and S.CREDIT_GENERATOR not in S.credits_for(S.BY_ID["diameter"])
    for c in S.all_credits():
        assert c["url"].startswith("https://") and c["license_url"].startswith("https://") and c["author"]
