# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Run one filament-calibrator tool with this app's printers registered.

python -m fcwizard.run_tool temp_cli --start-temp 230 ...   (the tool's own options)
python -m fcwizard.run_tool --preview temp_cli ...          only the 3D model (STL), no slicing"""

import dataclasses
import importlib
import json
import math
import os
import sys
from pathlib import Path

from fcwizard import printers


class _ModelDone(Exception):
    """Raised instead of slicing in preview mode: the STL has been written by then."""


def _stop(*_a, **_k):
    raise _ModelDone


def _set_constant(old, const: str, value) -> None:
    """Set a model constant everywhere filament-calibrator copied it: the module that defines it,
    modules that did `from x import CONST`, and default arguments named like it
    (temp_insert.compute_temp_tiers(tier_height=TIER_HEIGHT) is bound when the module loads)."""
    param = const.lower()
    for mname, m in list(sys.modules.items()):
        if not mname.startswith("filament_calibrator") or m is None:
            continue
        if getattr(m, const, None) is old:
            setattr(m, const, value)
        for obj in list(vars(m).values()):
            f = getattr(obj, "__func__", obj)
            code = getattr(f, "__code__", None)
            if code is None or getattr(f, "__module__", "") != mname:
                continue
            names = code.co_varnames[: code.co_argcount]
            if f.__defaults__ and param in names:
                i = names.index(param) - (len(names) - len(f.__defaults__))
                if i >= 0 and f.__defaults__[i] is old:
                    d = list(f.__defaults__)
                    d[i] = value
                    f.__defaults__ = tuple(d)


# The small temperature tower (seen from above): a quarter-round block per level with its temperature on
# the round side and a small 45° overhang on a flat side, and a round pin next to it for strings.
QUARTER_R = 8.0  # radius: the three digits of the temperature fit on the round side
PIN_D = 4.0  # thin, with a wider foot so it stands
PIN_FOOT_D = 7.0
PIN_GAP = 8.0  # travel over this gap makes the strings
DIGIT = 3.5  # font size of the temperature
DIGIT_PITCH = 2.7  # mm along the round side
ENGRAVE = 0.6


def _simple_temp_tower() -> None:
    tm = importlib.import_module("filament_calibrator.temp_model")

    def make_tower(config):
        cq = tm.cq
        h, base_h, n = tm.TIER_HEIGHT, tm.BASE_HEIGHT, config.num_tiers
        r, top = QUARTER_R, base_h + n * h
        # quarter of a round column: centre (r, 0), round side from (0, 0) to (r, r)
        body = cq.Workplane("XY").moveTo(r, 0).lineTo(0, 0).radiusArc((r, r), r).close().extrude(top - base_h)
        body = body.translate((0, 0, base_h))
        p = h / 2  # overhang: the upper half of each level leans out at 45° on the flat side
        for i in range(n):
            z0 = base_h + i * h
            wedge = (
                cq.Workplane("YZ")
                .polyline([(0, z0 + h - p), (0, z0 + h), (-p, z0 + h)])
                .close()
                .extrude(r - 1.0)
                .translate((1.0, 0, 0))
            )
            body = body.union(wedge)
            text = str(tm.tier_temperature(config, i))
            step = math.degrees(DIGIT_PITCH / r)
            for k, ch in enumerate(text):
                theta = 135.0 + (k - (len(text) - 1) / 2) * step
                t = math.radians(theta)
                digit = (
                    cq.Workplane("XZ")
                    .text(ch, fontsize=DIGIT, distance=ENGRAVE + 1.0, halign="center", valign="center")
                    .translate((0, ENGRAVE, z0 + h / 2))  # from 1 mm outside to ENGRAVE inside the surface
                    .rotate((0, 0, 0), (0, 0, 1), theta + 90.0)
                    .translate((r + r * math.cos(t), r * math.sin(t), 0))
                )
                body = body.cut(digit)
        pin = cq.Workplane("XY").center(r + PIN_GAP + PIN_D / 2, r * 0.6).circle(PIN_D / 2).extrude(top - base_h)
        body = body.union(pin.translate((0, 0, base_h)))
        foot = (
            cq.Workplane("XY")
            .center(r + PIN_GAP + PIN_D / 2, r * 0.6)
            .circle(PIN_FOOT_D / 2)
            .workplane(offset=(PIN_FOOT_D - PIN_D) / 2)  # 45° up to the pin
            .circle(PIN_D / 2)
            .loft()
        )
        body = body.union(foot.translate((0, 0, base_h)))
        x1, y0, y1 = r + PIN_GAP + (PIN_D + PIN_FOOT_D) / 2 + 1.5, -p - 1.5, r + 1.5
        base = (
            cq.Workplane("XY")
            .center((x1 - 1.5) / 2, (y0 + y1) / 2)
            .rect(x1 + 1.5, y1 - y0)
            .extrude(base_h)
            .edges("|Z")
            .fillet(2.0)
        )
        tower = base.union(body)
        # centre it on the plate like filament-calibrator's tower
        bb = tower.val().BoundingBox()
        return tower.translate((-(bb.xmin + bb.xmax) / 2, -(bb.ymin + bb.ymax) / 2, 0))

    tm.make_tower = make_tower


def _apply_model(mod, spec: dict) -> None:
    """Smaller test models: change fields of the model config and constants of the model module."""
    for name, value in (spec.get("constants") or {}).items():
        module, const = name.rsplit(".", 1)
        m = importlib.import_module("filament_calibrator." + module)
        if not hasattr(m, const):
            raise SystemExit("unknown model constant %s" % name)
        _set_constant(getattr(m, const), const, value)
    if spec.get("simple_temp_tower"):
        _simple_temp_tower()
    cfg = spec.get("config") or {}
    if not cfg:
        return
    for name in dir(mod):
        if name.startswith("generate_") and name.endswith("_stl"):
            orig = getattr(mod, name)

            def wrapped(config, *a, _orig=orig, **k):
                fields = {f.name for f in dataclasses.fields(config)}
                unknown = set(cfg) - fields
                if unknown:
                    raise SystemExit("unknown model settings %s" % sorted(unknown))
                return _orig(dataclasses.replace(config, **cfg), *a, **k)

            setattr(mod, name, wrapped)


def _expect_model(mod, expected: str) -> None:
    """The tool must build exactly the model the app showed (runner.preview): compare the bytes after it
    wrote its STL, and stop before slicing if they differ."""
    want = Path(expected).read_bytes()
    for name in dir(mod):
        if name.startswith("generate_") and name.endswith("_stl"):
            orig = getattr(mod, name)

            def checked(config, path, *a, _orig=orig, **k):
                out = _orig(config, path, *a, **k)
                if Path(path).read_bytes() != want:
                    raise SystemExit(
                        "the model built for slicing differs from the one shown (%s): nothing was sliced" % Path(path).name
                    )
                return out

            setattr(mod, name, checked)


def main() -> int:
    args = sys.argv[1:]
    preview = args[:1] == ["--preview"]
    if preview:
        args = args[1:]
    tool, argv = args[0], args[1:]
    if not tool.endswith("_cli") or not tool.replace("_", "").isalnum():
        print("unknown tool %r" % tool, file=sys.stderr)
        return 2
    printers.register_all()
    mod = importlib.import_module("filament_calibrator." + tool)
    _apply_model(mod, json.loads(os.environ.get("FCW_MODEL") or "{}"))
    if os.environ.get("FCW_EXPECT_STL") and not preview:
        _expect_model(mod, os.environ["FCW_EXPECT_STL"])
    if hasattr(mod, "_render_gcode_templates"):
        # filament-calibrator passes rendered templates with escaped newlines ("\\n"), which
        # PrusaSlicer 2.9.2 (Debian) keeps as one comment line, so the start G-code is lost.
        # The runner passes the printer's start/end G-code itself (--extra-slicer-args).
        mod._render_gcode_templates = lambda *a, **k: (None, None)
    if preview:
        for name in dir(mod):
            if name.startswith("slice_"):
                setattr(mod, name, _stop)
        try:
            mod.main(argv)
        except _ModelDone:
            return 0
        print("the tool ended without building a model", file=sys.stderr)
        return 3
    mod.main(argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
