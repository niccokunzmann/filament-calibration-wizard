# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""The test models are built as their pictures say: checked on the generated STL (needs cadquery)."""

import math
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

pytest.importorskip("cadquery")

from fcwizard import printers, runner  # noqa: E402
from fcwizard import steps as S  # noqa: E402

PROJECT = {"type": "PLA", "name": "Model test", "steps": {}}


def stl_points(path):
    data = open(path, "rb").read()
    if data[:5] == b"solid" and b"facet" in data[:400]:
        pts = [tuple(map(float, ln.split()[1:4])) for ln in data.decode().splitlines() if ln.strip().startswith("vertex")]
    else:
        n = struct.unpack("<I", data[80:84])[0]
        pts = []
        for i in range(n):
            f = struct.unpack("<12f", data[84 + 50 * i : 84 + 50 * i + 48])
            pts += [f[3:6], f[6:9], f[9:12]]
    return pts


def build(sid, **params):
    pr = printers.register_all()["anycubic-vyper"]
    st = S.BY_ID[sid]
    ctx = runner.context(PROJECT, pr)
    p = {q.name: q.suggest(ctx) for q in st.params if q.suggest}
    p.update(params)
    return st, p, stl_points(runner.preview(PROJECT, pr, st, p))


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("FCW_DATA", str(tmp_path))


def test_overhang_slabs_grow_from_the_base_and_lean_out_at_their_angle():
    st, p, pts = build("overhang", angles="0,30,60,80")
    cfg = st.model["config"]
    w, t, L = cfg["surface_width"], cfg["surface_thickness"], cfg["surface_length"]
    pitch = w + cfg["surface_spacing"]
    angles = [0, 30, 60, 80]
    assert min(z for _, _, z in pts) == pytest.approx(0, abs=0.01)  # on the bed
    base = max(z for x, y, z in pts if y < -2)  # top of the base strip in front (labels included)
    for i, a in enumerate(angles):
        x0 = -(len(angles) - 1) * pitch / 2 + i * pitch
        slab = [(x, y, z) for x, y, z in pts if abs(x - x0) <= w / 2 + 0.01 and y > -0.01 and z > 0.2]
        b = min(z for _, _, z in slab)
        assert b <= base + 0.01, "slab %g starts in the air" % a
        r = math.radians(a)
        # tilted about its foot: the top reaches out L*sin(a) + t*cos(a) and up L*cos(a) (0 = straight up)
        assert max(y for _, y, _ in slab) == pytest.approx(L * math.sin(r) + t * math.cos(r), abs=0.3), a
        assert max(z for *_, z in slab) - b == pytest.approx(L * math.cos(r), abs=0.4), a


def test_overhang_test_uses_the_fan_setting_once():
    pr = printers.register_all()["anycubic-vyper"]
    st = S.BY_ID["overhang"]
    ctx = runner.context(PROJECT, pr)
    assert next(q for q in st.params if q.name == "fan_speed").suggest(ctx) == 100
    argv = runner.build_argv(st, {"angles": "30,40", "fan_speed": 60}, ctx, runner.Path("/tmp/x"))
    assert argv.count("--fan-speed") == 1 and argv[argv.index("--fan-speed") + 1] == "60"
    ctx["settings"]["fan_percent"] = 70  # after the fan test
    assert next(q for q in st.params if q.name == "fan_speed").suggest(ctx) == 70


def test_fan_test_has_an_overhang_on_every_level_at_the_overhang_tests_angle():
    pr = printers.register_all()["anycubic-vyper"]
    ctx = runner.context(PROJECT, pr)
    st = S.BY_ID["cooling"]
    assert next(q for q in st.params if q.name == "overhang_angle").suggest(ctx) == 45
    ctx["settings"]["max_overhang_deg"] = 55
    assert next(q for q in st.params if q.name == "overhang_angle").suggest(ctx) == 55
    _, p, pts = build("cooling", overhang_angle=45)
    r = max(math.hypot(x, y) for x, y, z in pts if 5 < z < 8 and y < 0)  # front: the plain column (numbers)
    top = max(z for *_, z in pts)
    ledge = [(x, y, z) for x, y, z in pts if y > r + 0.5 and z > 1.0]  # back: what sticks out above the foot
    assert ledge, "no overhangs on the back"
    assert all(abs(x) <= 3.01 for x, _, _ in ledge)
    tops = sorted({round(z, 1) for x, y, z in ledge if y > r + 1.5})  # the outer edge of each ledge
    assert len(tops) >= int(top // 3) - 1, tops  # one on (nearly) every 3 mm level
    reach = max(y for _, y, _ in ledge) - r
    assert reach == pytest.approx(2.0, abs=0.3)  # 45 deg from straight up: out as far as it goes up


def test_bridges_share_their_pillars_and_start_at_5_mm():
    st, p, pts = build("bridging")
    spans = [float(x) for x in p["spans"].split(",")]
    assert spans[0] == 5
    cfg = S.BY_ID["bridging"].model["config"]
    xs = [x for x, y, z in pts]
    # n spans, n + 1 pillars side by side (no pillar pairs with gaps between them)
    assert max(xs) - min(xs) == pytest.approx(sum(spans) + (len(spans) + 1) * cfg["pillar_width"], abs=0.05)
