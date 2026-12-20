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
        # the base only joins the feet: the block's outline, a strip to the pin and the pin's foot
        px, py = r + PIN_GAP + PIN_D / 2, r * 0.6
        base = (
            cq.Workplane("XY")
            .moveTo(r, 0)
            .lineTo(0, 0)
            .radiusArc((r, r), r)
            .close()
            .extrude(base_h)
            .union(cq.Workplane("XY").center((r * 0.5 + px) / 2, py).rect(px - r * 0.5, RT_STRIP).extrude(base_h))
            .union(cq.Workplane("XY").center(px, py).circle(PIN_FOOT_D / 2).extrude(base_h))
        )
        tower = base.union(body)
        # centre it on the plate like filament-calibrator's tower
        bb = tower.val().BoundingBox()
        return tower.translate((-(bb.xmin + bb.xmax) / 2, -(bb.ymin + bb.ymax) / 2, 0))

    tm.make_tower = make_tower


# Retraction tests: a D-shaped tower with the value of each level on its flat front, a thin pin behind it
# (travel over the gap makes the strings) and a narrow strip joining their feet. No infill (steps.py).
RT_W = 11.0  # width of the flat front: room for "0.4" or "12" at RT_DIGIT
RT_D = 7.0  # front to back
RT_DIGIT = 2.8
RT_GAP = 12.0
RT_STRIP = 4.0  # width of the strip that joins the two feet
ARGV: list[str] = []
OWN_OPTIONS = ("--overhang-angle",)  # steps' parameters that only the models here use


def _arg(name: str, default: float) -> float:
    if name in ARGV:
        return float(ARGV[ARGV.index(name) + 1])
    return default


def _label(v: float) -> str:
    return ("%.2f" % v).rstrip("0").rstrip(".")


def _simple_retraction_tower(start_arg: str, step_arg: str) -> None:
    rm = importlib.import_module("filament_calibrator.retraction_model")

    def make(config):
        cq = rm.cq
        n, h, base_h = config.num_levels, config.level_height, config.base_height
        top = n * h
        start, step = _arg(start_arg, 0.0), _arg(step_arg, 1.0)
        r = RT_W / 2
        # D shape: flat front at y = 0 (numbers), round back
        body = (
            cq.Workplane("XY")
            .moveTo(-r, 0)
            .lineTo(r, 0)
            .lineTo(r, RT_D - r)
            .threePointArc((0, RT_D), (-r, RT_D - r))
            .close()
            .extrude(top)
        )
        for i in range(n):
            text = _label(start + i * step)
            digit = (
                cq.Workplane("XZ")
                .text(text, fontsize=RT_DIGIT, distance=ENGRAVE + 1.0, halign="center", valign="center")
                .translate((0, ENGRAVE, i * h + h / 2))
            )
            body = body.cut(digit)
        py = RT_D + RT_GAP + PIN_D / 2
        pin = cq.Workplane("XY").center(0, py).circle(PIN_D / 2).extrude(top)
        foot = (
            cq.Workplane("XY")
            .center(0, py)
            .circle(PIN_FOOT_D / 2)
            .workplane(offset=(PIN_FOOT_D - PIN_D) / 2)
            .circle(PIN_D / 2)
            .loft()
        )
        body = body.union(pin).union(foot).translate((0, 0, base_h))
        # the base only joins the feet: the tower's outline plus a strip to the pin's foot
        base = (
            cq.Workplane("XY")
            .moveTo(-r, 0)
            .lineTo(r, 0)
            .lineTo(r, RT_D - r)
            .threePointArc((0, RT_D), (-r, RT_D - r))
            .close()
            .extrude(base_h)
            .union(cq.Workplane("XY").center(0, (RT_D + py) / 2).rect(RT_STRIP, py - RT_D + 1).extrude(base_h))
            .union(cq.Workplane("XY").center(0, py).circle(PIN_FOOT_D / 2).extrude(base_h))
        )
        model = base.union(body)
        bb = model.val().BoundingBox()
        return model.translate((-(bb.xmin + bb.xmax) / 2, -(bb.ymin + bb.ymax) / 2, 0))

    rm._make_retraction_towers = make


# Volumetric flow: a round vase (one line, no corners, so the printer keeps the set speed all the way round)
# with the flow of each level engraved on one side. Small: the speed only has to be reached once per layer.
FL_D = 40.0  # diameter: about 126 mm per layer, the printer reaches full speed in the first 15 mm
FL_DIGIT = 2.8
FL_PITCH = 2.2  # mm between the characters along the round side
FL_ENGRAVE = 0.8  # one-line wall: the dent is what you read


def _simple_flow_vase() -> None:
    fm = importlib.import_module("filament_calibrator.flow_model")

    def make(config, height):
        cq = fm.cq
        r, h = FL_D / 2, config.level_height
        start, step = _arg("--start-speed", 1.0), _arg("--step", 1.0)
        body = cq.Workplane("XY").circle(r).extrude(height)
        for i in range(config.num_levels):
            text = _label(start + i * step)
            pitch = math.degrees(FL_PITCH / r)
            for k, ch in enumerate(text):
                theta = -90.0 + (k - (len(text) - 1) / 2) * pitch  # front side (-Y), left to right
                t = math.radians(theta)
                digit = (
                    cq.Workplane("XZ")
                    .text(ch, fontsize=FL_DIGIT, distance=FL_ENGRAVE + 1.0, halign="center", valign="center")
                    .translate((0, FL_ENGRAVE, i * h + h / 2))
                    .rotate((0, 0, 0), (0, 0, 1), theta + 90.0)
                    .translate((r * math.cos(t), r * math.sin(t), 0))
                )
                body = body.cut(digit)
        return body

    fm._make_serpentine = make


# Every test print has the value of each level or part on it (engraved into walls, raised on flat tops).
LB_DIGIT = 2.8
LB_RAISE = 0.4  # raised text on a flat top: two 0.2 mm layers


def _engrave_front(cq, body, text: str, x: float, y_face: float, z: float, size: float = LB_DIGIT):
    """Cut text into a face that looks towards -Y (y_face is where the face is)."""
    t = (
        cq.Workplane("XZ")
        .text(text, fontsize=size, distance=ENGRAVE + 1.0, halign="center", valign="center")
        .translate((x, y_face + ENGRAVE, z))
    )
    return body.cut(t)


def _raised_top(cq, text: str, x: float, y: float, z: float, size: float = LB_DIGIT):
    """Text standing LB_RAISE on a flat top at height z, readable from the front (-Y)."""
    return (
        cq.Workplane("XY")
        .text(text, fontsize=size, distance=LB_RAISE + 0.2, halign="center", valign="center")
        .translate((x, y, z - 0.2))
    )


def _engrave_round(cq, body, text: str, r: float, z: float, cx: float = 0.0, cy: float = 0.0):
    """Cut text into the -Y side of a round column of radius r around (cx, cy)."""
    pitch = math.degrees(FL_PITCH / r)
    for k, ch in enumerate(text):
        theta = -90.0 + (k - (len(text) - 1) / 2) * pitch
        t = math.radians(theta)
        digit = (
            cq.Workplane("XZ")
            .text(ch, fontsize=LB_DIGIT, distance=ENGRAVE + 1.0, halign="center", valign="center")
            .translate((0, ENGRAVE, z))
            .rotate((0, 0, 0), (0, 0, 1), theta + 90.0)
            .translate((cx + r * math.cos(t), cy + r * math.sin(t), 0))
        )
        body = body.cut(digit)
    return body


# Cooling: a thin round column with the fan % of each level engraved, on a foot just wider than the column.
CO_D = 15.0


def _labelled_cooling() -> None:
    cm = importlib.import_module("filament_calibrator.cooling_model")

    def make(config):
        cq = cm.cq
        r, h, b = CO_D / 2, config.level_height, config.base_height
        start, step = _arg("--start-fan", 0.0), _arg("--fan-step", 10.0)
        body = cq.Workplane("XY").circle(r).extrude(config.num_levels * h).translate((0, 0, b))
        # the fan is judged on overhangs: on the back of each level a small ledge leans out at the steepest
        # angle the overhang test found clean (from straight up)
        ang = math.radians(max(0.0, min(80.0, _arg("--overhang-angle", 45.0))))
        p = min(2.0, h - 0.8)
        reach = min(4.0, p * math.tan(ang))
        for i in range(config.num_levels):
            body = _engrave_round(cq, body, _label(start + i * step), r, b + i * h + h / 2)
            z1 = b + i * h + h
            ledge = (
                cq.Workplane("YZ")
                .polyline([(r - 1.0, z1 - p), (r - 1.0, z1), (r + reach, z1), (r, z1 - p)])
                .close()
                .extrude(3.0, both=True)
            )
            body = body.union(ledge)
        return cq.Workplane("XY").circle(r + 2.0).extrude(b).union(body)

    cm._make_cooling_tower = make


# Linear advance tower: a smaller hollow box (the corners are what you judge) with each K value engraved on
# the front face; walls of two lines so the engraving does not go through.
PA_SIDE = 40.0
PA_WALL = 1.0


def _labelled_pa_tower() -> None:
    pm = importlib.import_module("filament_calibrator.pa_model")

    def make(config, height):
        cq = pm.cq
        s, h = PA_SIDE, config.level_height
        start, step = _arg("--start-pa", 0.0), _arg("--pa-step", 0.005)
        body = (
            cq.Workplane("XY")
            .rect(s, s)
            .extrude(height)
            .cut(cq.Workplane("XY").rect(s - 2 * PA_WALL, s - 2 * PA_WALL).extrude(height))
        )
        for i in range(config.num_levels):
            body = _engrave_front(cq, body, _label(start + i * step), 0.0, -s / 2, i * h + h / 2, size=min(LB_DIGIT, h - 0.4))
        return body

    pm._make_hollow_tower = make


def _labelled_overhang() -> None:
    """Overhang test built bottom-up: each slab grows from the base and leans out (+Y) as it rises, at its
    angle from straight up (0 = vertical, 90 = flat). Its underside is the overhang to judge. The angle is
    raised on the base in front of each slab; the base is only a strip under the feet and the labels."""
    om = importlib.import_module("filament_calibrator.overhang_model")

    def make(config):
        cq = om.cq
        w, t, L, b = config.surface_width, config.surface_thickness, config.surface_length, config.base_height
        n = len(config.angles)
        pitch = w + config.surface_spacing
        x0 = -(n - 1) * pitch / 2
        label_d = LB_DIGIT + 1.6
        body = (
            cq.Workplane("XY")
            .center(0, (t - label_d) / 2)
            .rect(n * pitch - config.surface_spacing + 2 * config.base_margin, t + label_d + 2 * config.base_margin)
            .extrude(b)
        )
        for i, angle in enumerate(config.angles):
            a = max(0.0, min(90.0, float(angle)))
            x = x0 + i * pitch
            slab = (
                cq.Workplane("XY")
                .box(w, t, L, centered=(True, False, False))
                .rotate((0, 0, 0), (1, 0, 0), -a)  # lean towards +Y as it goes up
                .translate((x, 0, b))
            )
            body = body.union(slab).union(_raised_top(cq, _label(a), x, -label_d / 2 - 0.3, b))
        # nothing below the plate
        return body.intersect(cq.Workplane("XY").box(1000, 1000, 1000, centered=(True, True, False)))

    om._make_overhang_test = make


def _labelled_bridges() -> None:
    """Bridges in one row that share their pillars: n spans need n + 1 pillars (not 2 n). The top is one
    bar over all pillars, so each gap is bridged; the base is a strip that joins the pillars, with a small
    tab in front of each gap that has its span on it."""
    bm = importlib.import_module("filament_calibrator.bridge_model")

    def width(config):
        return sum(config.spans) + (len(config.spans) + 1) * config.pillar_width

    def make(config):
        cq = bm.cq
        pw, pd, b = config.pillar_width, config.pillar_depth, config.base_height
        total = width(config)
        body = cq.Workplane("XY").box(total, pd, b, centered=(True, True, False))
        x = -total / 2
        body = body.union(bm._make_pillar(config, x + pw / 2))
        front = -pd / 2
        for span in config.spans:
            cx = x + pw + span / 2
            x += pw + span
            body = body.union(bm._make_pillar(config, x + pw / 2))
            tab = cq.Workplane("XY").center(cx, front - 2.2).rect(min(span + pw, 9.0), 4.6).extrude(b)
            body = body.union(tab).union(_raised_top(cq, _label(span), cx, front - 2.2, b))
        top = (
            cq.Workplane("XY")
            .box(total, pd, config.bridge_thickness, centered=(True, True, False))
            .translate((0, 0, b + config.pillar_height))
        )
        return body.union(top)

    bm._make_bridge_test = make
    bm._total_pairs_width = lambda config: width(config) - 2 * config.pillar_width


def _labelled_tolerance() -> None:
    tm = importlib.import_module("filament_calibrator.tolerance_model")
    orig = tm._make_tolerance_test

    def make(config):
        cq = tm.cq
        body = orig(config)
        max_d = max(config.diameters)
        size = min(LB_DIGIT, config.plate_margin * 2 - 0.6)
        hole_y = config.row_spacing / 2 + max_d / 2 + config.plate_margin / 2 + 0.3
        peg_y = -config.row_spacing / 2 - max_d / 2 - config.plate_margin / 2 - 0.3
        for x, d in zip(tm._hole_positions_x(config), config.diameters):
            body = body.union(_raised_top(cq, _label(d), x, hole_y, config.base_height + config.plate_thickness, size))
            body = body.union(_raised_top(cq, _label(d), x, peg_y, config.base_height + config.peg_base_height, size))
        return body

    tm._make_tolerance_test = make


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
    if spec.get("simple_retraction_tower"):
        _simple_retraction_tower(*spec["simple_retraction_tower"])
    if spec.get("simple_flow_vase"):
        _simple_flow_vase()
    for key, fn in (
        ("labelled_cooling", _labelled_cooling),
        ("labelled_pa_tower", _labelled_pa_tower),
        ("labelled_overhang", _labelled_overhang),
        ("labelled_bridges", _labelled_bridges),
        ("labelled_tolerance", _labelled_tolerance),
    ):
        if spec.get(key):
            fn()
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
    spec = json.loads(os.environ.get("FCW_MODEL") or "{}")
    extra = [str(a) for a in spec.get("args", [])]  # model options the step fixes (--level-height)
    cut = argv.index("--extra-slicer-args") if "--extra-slicer-args" in argv else len(argv)
    argv = argv[:cut] + extra + argv[cut:]
    ARGV[:] = argv
    for own in OWN_OPTIONS:  # this app's model options: not for the filament-calibrator tool
        if own in argv:
            i = argv.index(own)
            del argv[i : i + 2]
    if not tool.endswith("_cli") or not tool.replace("_", "").isalnum():
        print("unknown tool %r" % tool, file=sys.stderr)
        return 2
    printers.register_all()
    mod = importlib.import_module("filament_calibrator." + tool)
    _apply_model(mod, spec)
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
