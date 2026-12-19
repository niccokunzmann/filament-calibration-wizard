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
        [sys.executable, "-m", "fcwizard.parts", "press_fit", str(stl), str(keep), "10"], check=True, capture_output=True
    )
    t = plate.read_stl(stl).reshape(-1, 3)
    k = json.loads(keep.read_text())
    assert t[:, 2].min() == pytest.approx(0, abs=1e-6) and t[:, 2].max() == pytest.approx(6.5, abs=0.01)
    assert k["z_min"] > 1.6 and len(k["polygon"]) == 4


def test_plates_reference_print_steps():
    for st in S.STEPS:
        for p in st.parts:
            assert S.BY_ID[p].kind == "print" and not S.BY_ID[p].parts
    assert S.BY_ID["press_fit"].compute({"reading": "0.15"}, {})["settings"]["slide_fit_gap_mm"] == pytest.approx(0.35)
