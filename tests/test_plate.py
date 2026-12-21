# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Plates and own test parts: layout, STL round trip, the press-fit model and its keep-out area."""

import json
import subprocess
import sys

import numpy as np
import pytest

from fcwizard import plate
from fcwizard import steps as S


def cube(size, at=(0.0, 0.0, 0.0)):
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], float)
    v = v * np.array(size) + np.array(at)
    f = [
        (0, 2, 1),
        (0, 3, 2),
        (4, 5, 6),
        (4, 6, 7),
        (0, 1, 5),
        (0, 5, 4),
        (1, 2, 6),
        (1, 6, 5),
        (2, 3, 7),
        (2, 7, 6),
        (3, 0, 4),
        (3, 4, 7),
    ]
    return v[np.array(f)]


def test_stl_round_trip(tmp_path):
    t = cube((10, 20, 5), (3, 4, 0))
    plate.write_stl(tmp_path / "c.stl", t)
    assert np.allclose(plate.read_stl(tmp_path / "c.stl"), t, atol=1e-5)
    (tmp_path / "a.stl").write_text(
        "solid x\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid x\n"
    )
    assert plate.read_stl(tmp_path / "a.stl").shape == (1, 3, 3)


def test_layout_no_overlap_and_centered():
    parts = [
        {"name": "a", "tris": cube((80, 80, 10))},
        {"name": "b", "tris": cube((60, 30, 5), (-50, -50, 0))},
        {"name": "c", "tris": cube((70, 20, 5)), "keepout": {"z_min": 1, "polygon": [[1, 1], [5, 1], [5, 5], [1, 5]]}},
    ]
    tris, keeps = plate.layout(parts, 245, 245, (122, 122))
    pts = tris.reshape(-1, 3)
    lo, hi = pts.min(0), pts.max(0)
    assert abs((lo[0] + hi[0]) / 2 - 122) < 1e-6 and abs((lo[1] + hi[1]) / 2 - 122) < 1e-6
    boxes = [
        (t.reshape(-1, 3).min(0), t.reshape(-1, 3).max(0))
        for t in np.split(tris, np.cumsum([len(p["tris"]) for p in parts])[:-1])
    ]
    for i in range(3):
        for j in range(i + 1, 3):
            (a0, a1), (b0, b1) = boxes[i], boxes[j]
            assert a1[0] <= b0[0] or b1[0] <= a0[0] or a1[1] <= b0[1] or b1[1] <= a0[1]
    poly = np.array(keeps[0]["polygon"])  # turned with its part (opening to the right) and inside it on the bed
    assert len(keeps) == 1 and (poly >= lo[:2]).all() and (poly <= hi[:2]).all()


def test_layout_too_big():
    with pytest.raises(ValueError):
        plate.layout([{"name": "x", "tris": cube((300, 10, 10))}], 245, 245, (122, 122))


def test_press_fit_model(tmp_path):
    pytest.importorskip("cadquery")
    stl, keep = tmp_path / "p.stl", tmp_path / "k.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "fcwizard.parts",
            "press_fit",
            str(stl),
            str(keep),
            '{"slot_width": 10, "low": -0.3, "high": 0.7}',
        ],
        check=True,
        capture_output=True,
    )
    t = plate.read_stl(stl).reshape(-1, 3)
    k = json.loads(keep.read_text())
    assert t[:, 2].min() == pytest.approx(0, abs=1e-6) and t[:, 2].max() == pytest.approx(
        7.6, abs=0.01
    )  # the block; the wedge is 5 mm
    assert k["z_min"] > 1.6 and len(k["polygon"]) == 4


def test_plates_reference_print_steps():
    for st in S.STEPS:
        for p in st.parts:
            assert S.BY_ID[p].kind == "print" and not S.BY_ID[p].parts
    assert S.BY_ID["press_fit"].compute({"reading": "0.15"}, {})["settings"]["slide_fit_gap_mm"] == pytest.approx(0.35)


def test_peg_fit_model(tmp_path):
    pytest.importorskip("cadquery")
    stl, keep = tmp_path / "p.stl", tmp_path / "k.json"
    out = subprocess.run(
        [sys.executable, "-m", "fcwizard.parts", "peg_fit", str(stl), str(keep), '{"hole": 8, "gaps": [0.1, 0.2, 0.3]}'],
        check=True,
        capture_output=True,
        text=True,
    )
    t = plate.read_stl(stl).reshape(-1, 3)
    assert t[:, 2].min() == pytest.approx(0, abs=1e-6) and t[:, 2].max() == pytest.approx(14, abs=0.01)  # the block
    rep = json.loads(out.stdout.split("REPORT", 1)[1])
    assert rep["peg_diameters_mm"] == [7.9, 7.8, 7.7]
    assert json.loads(keep.read_text()) is None


def test_peg_fit_numbers_are_at_least_twice_the_first_size_and_fit_their_tabs():
    from fcwizard import parts

    assert parts.LABEL["h"] >= 2 * 2.6 and parts.LABEL["w"] >= 2 * 1.6  # the first version's numbers
    for d in (4.0, 8.0, 12.0):
        gaps = [-0.25, 0.1, 0.25, 1.25]
        lay = parts.peg_fit_layout(d, gaps)
        tw, td = lay["tab"]
        for g in gaps:
            w = parts.text_width(parts.gap_text(g), parts.LABEL["w"], parts.LABEL["gap"], parts.LABEL["st"])
            assert w + 2.0 <= tw + 1e-9
        # the number, in front of the peg, does not run into it
        peg_front = td / 2 - lay["peg_y_from_tab_back"] - d
        assert -td / 2 + 1.0 + parts.LABEL["h"] + 1.0 <= peg_front + 1e-9


def test_press_fit_scale_is_centred_on_the_holes_and_pegs_result():
    ctx = {"settings": {"peg_offset_mm": 0.12, "hole_offset_mm": -0.18}}
    assert S.expected_gap(ctx)[0] == pytest.approx(0.3)
    p = {q.name: q.suggest(ctx) for q in S.BY_ID["press_fit"].params}
    assert (p["scale_min"], p["scale_max"]) == (pytest.approx(-0.2), pytest.approx(0.8))
    assert S.expected_gap({"settings": {}})[0] == 0.2  # not measured: a usual value
    assert any("cos" in x for x in S.BY_ID["press_fit"].explain(ctx))  # the slant is explained


def test_peg_fit_centres_the_pegs_on_the_wedge_reading():
    st = S.BY_ID["peg_fit"]
    ctx = {"settings": {"press_fit_gap_mm": 0.25, "peg_offset_mm": 0.1, "hole_offset_mm": -0.1}}
    p = {q.name: q.suggest(ctx) for q in st.params}
    # user: 0.35 still went in hard from the top: up to 0.45; the smallest is the wedge's own value
    assert st.levels(p) == [0.25, 0.3, 0.35, 0.4, 0.45]
    assert st.levels({"center": 0.25, "gap_step": 0.05, "count": 5}) == [0.15, 0.2, 0.25, 0.3, 0.35]  # older prints
    out = st.compute({"best_top": "0.2", "best_side": "0.3"}, ctx)
    assert out["settings"]["press_fit_gap_mm"] == pytest.approx(0.2)
    assert out["settings"]["press_fit_gap_side_mm"] == pytest.approx(0.3)
    assert out["summary"].startswith("A peg must be 0.20 mm smaller than the hole from the top in order to stick")
    # user: one value to stick and one to rotate, for each hole
    out = st.compute({"best_top": "0.3", "turn_top": "0.4", "best_side": "0.25", "turn_side": "0.35", "x": ""}, ctx)
    assert out["settings"]["slide_fit_gap_mm"] == pytest.approx(0.4)
    assert out["settings"]["slide_fit_gap_side_mm"] == pytest.approx(0.35)
    assert "0.25 mm smaller than the hole from the side (a hole lying on its side) in order to stick" in out["summary"]
    assert "0.35 mm smaller than the hole from the side in order to turn" in out["summary"]
    assert st.compute({"best_top": "", "turn_top": ""}, ctx) == {}  # emptied again
    assert S.BY_ID["press_fit"].stages == st.stages == ["press_fit", "peg_fit"]


def test_press_fit_wedge_sits_1_mm_below_the_top_and_its_marks_are_1_mm_deep():
    """User: the marks at least 1 mm deep; the wedge in the slot 1 mm lower than the block's top."""
    from fcwizard import parts

    assert parts.FLOOR + parts.WEDGE_HEIGHT == pytest.approx(parts.TOP - 1.0)
    assert parts.GROOVE >= 1.0
    assert parts.WEDGE_HEIGHT - parts.GROOVE >= 3.0  # enough wedge left under the grooves
