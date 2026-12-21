# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""The calibration steps, in the order of the guide "Perfect Prints: the Ultimate Guide to
Filament Calibration" (Caelestis Workshop, instructables.com), plus the extra tests of
filament-calibrator. The texts here are our own words.

A step is either a measurement (no print) or a test print made by one filament-calibrator tool.
Each step has parameters (with suggestions that use earlier results), results the user enters,
and a function that turns the results into slicer settings."""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Callable
from dataclasses import dataclass, field

import gcode_lib as gl

from . import estimate as _estimate


@dataclass
class Param:
    name: str  # key; the tool's command line option is --name with - for _
    label: str
    type: str = "float"  # float, int, text, select, floats (comma separated numbers)
    unit: str = ""
    help: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    choices: list | None = None
    suggest: Callable | None = None  # suggest(ctx) -> value

    def public(self, ctx) -> dict:
        d = {k: getattr(self, k) for k in ("name", "label", "type", "unit", "help", "min", "max", "step", "choices")}
        d["value"] = self.suggest(ctx) if self.suggest else None
        return d


@dataclass
class Field:
    name: str
    label: str
    type: str = "float"  # float, floats, text, level (pick one of the printed values), per_level (one value per level)
    unit: str = ""
    help: str = ""
    mark: str = ""  # the number or letter of this place in the step's pictures
    prefill: Callable | None = None  # prefill(job, gcode_path or None) -> value the test print already fixes

    def public(self) -> dict:
        return {k: getattr(self, k) for k in ("name", "label", "type", "unit", "help", "mark")}


def gcode_line_width(path) -> float | None:
    """The width PrusaSlicer gave the outer wall, from the settings it writes at the end of the G-code."""
    if path is None:
        return None
    with open(path, "rb") as fh:
        fh.seek(0, 2)
        fh.seek(max(0, fh.tell() - 400_000))
        tail = fh.read().decode("utf-8", "replace")
    cfg = dict(re.findall(r"^; (\w+) = (.*)$", tail, re.M))
    try:
        nozzle = float(cfg.get("nozzle_diameter", "0.4").split(",")[0])
    except ValueError:
        nozzle = 0.4

    def width(key):
        v = cfg.get(key, "").strip()
        if not v or v in ("0", "0%"):
            return None
        try:
            return nozzle * float(v[:-1]) / 100 if v.endswith("%") else float(v)
        except ValueError:
            return None

    w = width("external_perimeter_extrusion_width") or width("perimeter_extrusion_width") or width("extrusion_width")
    return round(w if w else nozzle * 1.125, 3)


def _param(name):
    def f(job, gcode):
        v = (job.get("params") or {}).get(name)
        return float(v) if v not in (None, "") else None

    return f


def _load_estimates() -> dict:
    import json
    from pathlib import Path

    f = Path(__file__).with_name("estimates.json")
    return json.loads(f.read_text()) if f.exists() else {}


ESTIMATES = _load_estimates()  # printer -> step -> {"minutes", "grams"} at the suggested settings (make estimates)


@dataclass
class Tunes:
    """What a step optimizes and what the right value does for the print."""

    setting: str  # the setting that is found, with its slicer name
    gains: list[str]  # short tags: cleaner, stronger, faster, more accurate, fits, ...
    right: str  # what the print is like with the right value
    too_low: str = ""
    too_high: str = ""

    def public(self) -> dict:
        return {k: getattr(self, k) for k in ("setting", "gains", "right", "too_low", "too_high")}


TUNES = {
    "diameter": Tunes(
        "Filament diameter (PrusaSlicer filament_diameter, Cura material_diameter)",
        ["more accurate", "base for every later step"],
        "The slicer pushes exactly the plastic each line needs, so every later test starts from a correct amount.",
        "Set too small: every line gets too much plastic (blobs, parts too big).",
        "Set too big: every line gets too little (gaps, weak walls).",
    ),
    "esteps": Tunes(
        "Extruder steps per mm (firmware M92 E…, saved with M500)",
        ["more accurate", "base for every later step"],
        "When the slicer asks for 100 mm of filament, exactly 100 mm goes in.",
        "Too few steps: under-extrusion everywhere: gaps, thin walls, weak parts.",
        "Too many steps: over-extrusion: blobs, rough walls, parts too big.",
    ),
    "linear_advance": Tunes(
        "Linear Advance K factor (firmware M900 K…)",
        ["cleaner corners", "more accurate", "allows faster printing"],
        "Corners stay sharp and lines keep the same width when the head speeds up or slows down.",
        "Too low: bulging corners and blobs where the head slows down.",
        "Too high: gaps and thin lines after corners and at line starts.",
    ),
    "extrusion_multiplier": Tunes(
        "Extrusion multiplier / flow (PrusaSlicer extrusion_multiplier, Cura material_flow)",
        ["more accurate", "smoother surfaces", "stronger"],
        "Walls are exactly as wide as the slicer planned: smooth top surfaces, correct sizes, well fused layers.",
        "Too low: gaps between lines, holes in top surfaces, weak layers.",
        "Too high: rough, bulging walls, parts too big, blobs.",
    ),
    "temperature": Tunes(
        "Nozzle temperature (PrusaSlicer temperature, Cura material_print_temperature)",
        ["stronger", "cleaner", "better overhangs"],
        "Layers fuse well without strings or sagging: strong, clean parts.",
        "Too cold: weak layers that split, rough surface, under-extrusion.",
        "Too hot: strings, blobs, drooping overhangs and bridges.",
    ),
    "retraction": Tunes(
        "Retraction length (PrusaSlicer retract_length, Cura retraction_amount)",
        ["cleaner", "no strings"],
        "No strings or blobs where the head jumps between parts.",
        "Too short: strings and hairs between parts.",
        "Too long: gaps after each jump, clogs (on the Vyper above 8 mm: holes).",
    ),
    "retraction_speed": Tunes(
        "Retraction speed (PrusaSlicer retract_speed, Cura retraction_speed)",
        ["cleaner", "no strings", "slightly faster"],
        "Filament is pulled back quickly enough to stop strings without grinding it.",
        "Too slow: strings and oozing while it pulls back.",
        "Too fast: the extruder grinds or skips, gaps after jumps.",
    ),
    "volumetric_flow": Tunes(
        "Maximum volumetric speed in mm³/s (PrusaSlicer filament_max_volumetric_speed; in Cura: keep print speed × line width × layer height below it)",
        ["faster", "stronger at speed"],
        "The fastest the hot end can melt this filament: the slicer never prints faster than that, so you get the shortest print time without weak, under-extruded parts.",
        "Set too low: prints take longer than needed (quality is fine).",
        "Set too high: at speed the nozzle cannot melt enough: gaps, thin weak walls, clicking extruder.",
    ),
    "overhang": Tunes(
        "Steepest overhang angle without support (PrusaSlicer support_material_threshold, Cura support_angle)",
        ["fewer supports", "faster", "cleaner"],
        "Supports only where they are really needed: less filament, less time, less cleanup.",
        "Set too low (too careful): supports everywhere, longer prints, more marks to clean.",
        "Set too high: droopy, curled undersides where supports were left out.",
    ),
    "real_print": Tunes(
        "Nothing new: checks all settings together",
        ["confidence"],
        "A real model printed with every setting found so far shows whether they work together.",
    ),
    "cooling": Tunes(
        "Part cooling fan speed (PrusaSlicer max_fan_speed, Cura cool_fan_speed)",
        ["cleaner overhangs", "stronger"],
        "Overhangs and small details set quickly, while layers still bond well.",
        "Too little fan: drooping overhangs, soft blobby details.",
        "Too much fan: weak layers that split, warping.",
    ),
    "shrinkage": Tunes(
        "Scale per axis (PrusaSlicer/Cura scaling, or the size correction in the model)",
        ["more accurate", "parts fit"],
        "A 100 mm part comes out 100 mm long, in X, Y and Z.",
        "Prints shrink: parts too small, long parts do not fit their partners.",
        "",
    ),
    "tolerance": Tunes(
        "Hole and peg size correction (PrusaSlicer xy_size_compensation / hole correction, Cura horizontal_expansion, hole_xy_offset)",
        ["parts fit", "more accurate"],
        "Holes and pegs come out at the drawn size, so screws, pins and parts fit as designed.",
        "Without correction: holes print smaller and pegs bigger than drawn.",
        "",
    ),
    "press_fit": Tunes(
        "Gap between parts that slide or press together (your CAD models: clearance per fit)",
        ["parts fit", "stronger joints"],
        "Parts you design to slide together slide, and parts meant to press together hold firmly without cracking.",
        "Gap too small: parts do not go together, or crack when you press them.",
        "Gap too big: parts wobble and fall apart.",
    ),
    "peg_fit": Tunes(
        "Gap between a peg and its hole, checked with real pegs (your CAD models: peg = hole - gap)",
        ["parts fit", "stronger joints"],
        "Pegs you design go into their holes firmly by hand, from the top and from the side.",
        "Gap too small: the peg does not go in, or the part cracks.",
        "Gap too big: the peg wobbles and falls out.",
    ),
    "bridging": Tunes(
        "Longest bridge without support (and bridge speed/fan)",
        ["fewer supports", "faster", "cleaner"],
        "Gaps up to this length print in the air, so they need no supports.",
        "Set too short: unneeded supports under bridges.",
        "Set too long: sagging, broken bridge lines.",
    ),
}


@dataclass
class Picture:
    file: str  # in static/guides/ (made by `make guides`)
    caption: str


@dataclass
class Step:
    id: str
    title: str
    kind: str  # measure, print
    why: str
    how: list[str]
    tool: str | None = None  # filament_calibrator module, e.g. temp_cli
    short: str = ""  # used in file names and labels
    params: list[Param] = field(default_factory=list)
    results: list[Field] = field(default_factory=list)
    compute: Callable | None = None  # compute(results, ctx) -> {"settings": {...}, "summary": str}
    levels: Callable | None = None  # levels(params) -> list of tested values
    optional: bool = False
    extra: bool = False  # not in the guide: extra filament-calibrator test
    audit: dict = field(default_factory=dict)  # gcode-audit options for this test
    file_params: Callable | None = None  # params -> text for the file name, e.g. 230-190C
    pictures: list[Picture] = field(default_factory=list)  # how to measure or what to look for
    # Smaller, faster test models: fields of the tool's model config ("config") and module constants
    # ("constants", "module.NAME"), and extra PrusaSlicer options (lighter walls and infill).
    model: dict = field(default_factory=dict)
    slicer: list[str] = field(default_factory=list)
    # A test part of this app (fcwizard.parts) instead of a filament-calibrator tool, e.g. "press_fit"
    own: str | None = None
    # A plate: these steps' test parts printed together; each is measured in its own step
    parts: list[str] = field(default_factory=list)
    # How the result is worked out, for this calibration: explain(ctx, params) -> list of sentences
    explain: Callable | None = None
    # Steps that belong together, e.g. ["press_fit", "peg_fit"]: shown as stage tabs on each page
    stages: list[str] = field(default_factory=list)

    def public(self, ctx) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "kind": self.kind,
            "why": self.why,
            "how": self.how,
            "tunes": TUNES[self.id].public() if self.id in TUNES else None,
            "estimate": _estimate.with_heating(
                ESTIMATES.get(getattr(ctx.get("printer"), "id", ""), {}).get(self.id),
                _estimate.heating_minutes(getattr(ctx.get("printer"), "id", "")),
            ),
            "tool": self.tool,
            "own": self.own,
            "parts": [{"id": p, "title": BY_ID[p].title} for p in self.parts],
            "plates": [{"id": s.id, "title": s.title} for s in STEPS if self.id in s.parts],
            "optional": self.optional,
            "extra": self.extra,
            "params": [p.public(ctx) for p in self.params],
            "results": [f.public() for f in self.results],
            "pictures": [{"src": "/static/guides/" + p.file, "caption": p.caption} for p in self.pictures],
            "default_levels": self.default_levels(ctx),
            "credits": credits_for(self),
            "explain": self.explain(ctx) if self.explain else [],
            "stages": [{"id": s, "title": BY_ID[s].title} for s in self.stages],
        }

    def default_levels(self, ctx):
        """The levels with the suggested parameters (before a test print was generated)."""
        if not self.levels:
            return None
        try:
            return self.levels({p.name: p.suggest(ctx) if p.suggest else None for p in self.params})
        except (TypeError, ValueError, KeyError):
            return None


# ------------------------------------------------------------------ context helpers
def preset(ctx) -> dict:
    return gl.FILAMENT_PRESETS.get(str(ctx["project"].get("type", "PLA")).upper(), gl.FILAMENT_PRESETS["PLA"])


def setting(ctx, key, default=None):
    """A setting found by an earlier step (or the filament preset)."""
    return ctx.get("settings", {}).get(key, default)


def nozzle_temp(ctx) -> int:
    return int(setting(ctx, "nozzle_temperature", preset(ctx)["hotend"]))


def sug(ctx, key, default):
    return ctx["printer"].suggest.get(key, default)


def frange(a, b, s):
    n = int(round((b - a) / s)) + 1
    return [round(a + i * s, 4) for i in range(max(n, 0))]


def nums(v) -> list[float]:
    if v is None or v == "":
        return []
    if isinstance(v, (int, float)):
        return [float(v)]
    if isinstance(v, str):
        v = v.replace(";", ",").split(",")
    return [float(x) for x in v if str(x).strip() != ""]


def numbered(res, names) -> list[float]:
    """The values of the numbered fields that were filled in."""
    return [float(res[n]) for n in names if res.get(n) not in (None, "")]


def per_level(v) -> list:
    """A per_level value: a list (or comma separated text) with one entry per level, "" when empty."""
    if isinstance(v, str):
        v = v.split(",")
    return [None if x in (None, "") else float(x) for x in (v or [])]


def r(x, n=3):
    return None if x is None else round(float(x), n)


# ------------------------------------------------------------------ computations
DIAMETER_PLACES = ["d%d" % i for i in range(1, 6)]
EM_SIDES = ["wall_%d" % i for i in range(1, 5)]


def c_diameter(res, ctx):
    m = numbered(res, DIAMETER_PLACES) or nums(res.get("measurements"))
    if len(m) < 3:
        return {"summary": "Enter at least 3 (better 5 or more) measurements."}
    avg = statistics.mean(m)
    spread = max(m) - min(m)
    warn = " The values differ by %.2f mm (more than 0.05): check the filament." % spread if spread > 0.05 else ""
    return {
        "settings": {"filament_diameter": r(avg)},
        "summary": "Average %.3f mm from %d measurements (%.3f to %.3f).%s" % (avg, len(m), min(m), max(m), warn),
    }


def c_esteps(res, ctx):
    cur, mark, rest, cmd = (res.get(k) for k in ("current_esteps", "mark_mm", "remaining_mm", "extruded_mm"))
    mark = float(mark or 120)
    cmd = float(cmd or 100)
    if cur in (None, "") or rest in (None, ""):
        return {"summary": "Enter the current E-steps and the distance from the extruder to the mark after extruding."}
    actual = mark - float(rest)
    if actual <= 0:
        return {"summary": "The remaining distance must be smaller than the mark distance."}
    new = float(cur) * cmd / actual
    return {
        "settings": {"e_steps": r(new, 2)},
        "commands": ["M92 E%.2f" % new, "M500", "M503"],
        "summary": "%.1f mm came out instead of %g: new E-steps %.2f (was %g)." % (actual, cmd, new, float(cur)),
    }


def c_la(res, ctx):
    k = res.get("best")
    if k in (None, ""):
        return {"summary": "Pick the K value with the sharpest corners and even lines."}
    return {
        "settings": {"linear_advance_k": float(k)},
        "commands": ["M900 K%g" % float(k)],
        "summary": "Linear Advance K %g: add M900 K%g to the start G-code of this filament." % (float(k), float(k)),
    }


def c_em(res, ctx):
    m = numbered(res, EM_SIDES) or nums(res.get("walls"))
    if not m:
        return {"summary": "Measure the single wall at 4 or more places."}
    expected = float(res.get("expected") or round(ctx["printer"].nozzle * 1.125, 2))
    avg = statistics.mean(m)
    em = expected / avg
    return {
        "settings": {"extrusion_multiplier": r(em), "cura_flow_percent": r(em * 100, 1)},
        "summary": "Wall %.3f mm, expected %.2f mm: extrusion multiplier %.3f (Cura: Flow %.1f %%)."
        % (avg, expected, em, em * 100),
    }


def c_best(key, unit, extra=None):
    def f(res, ctx):
        b = res.get("best")
        if b in (None, ""):
            return {"summary": "Pick the best level."}
        s = {key: float(b)}
        if extra:
            s.update(extra(float(b), ctx))
        return {"settings": s, "summary": "Best: %g %s." % (float(b), unit)}

    return f


def flow_extra(v, ctx):
    lh, lw = 0.2, round(ctx["printer"].nozzle * 1.125, 2)
    return {"max_print_speed_mm_s_at_0.2mm": round(v / (lh * lw))}


def c_overhang(res, ctx):
    b = res.get("best")
    if b in (None, ""):
        return {"summary": "Pick the steepest angle that still looks clean."}
    return {
        "settings": {"max_overhang_deg": float(b), "support_angle_deg": float(b)},
        "summary": "Clean up to %g degrees: let the slicer add supports from there (Cura: Support Overhang Angle %g)."
        % (float(b), float(b)),
    }


def c_shrink(res, ctx):
    arm = float(res.get("arm_mm") or ctx.get("job_params", {}).get("arm_length") or 80)
    out, s = [], {}
    for ax in ("x", "y", "z"):
        v = res.get(ax + "_mm")
        if v not in (None, ""):
            pct = arm / float(v) * 100
            s["scale_%s_percent" % ax] = r(pct, 2)
            out.append("%s %.2f mm -> scale %.2f %%" % (ax.upper(), float(v), pct))
    return {"settings": s, "summary": "; ".join(out) or "Measure the arms."}


TAPER_DEG = math.degrees(math.atan(0.05))  # the press-fit wedge: 1:20 per side


def expected_gap(ctx) -> tuple[float, str]:
    """How much smaller a peg must be drawn than its hole, predicted by the holes-and-pegs test:
    pegs print bigger by peg_offset, holes smaller by -hole_offset, so the gap = peg_offset - hole_offset."""
    s = ctx.get("settings", {})
    po, ho = s.get("peg_offset_mm"), s.get("hole_offset_mm")
    if po is None or ho is None:
        return 0.2, "Holes and pegs is not measured yet, so the middle of the scale is 0.2 mm, a usual value."
    po, ho = float(po), float(ho)
    g = po - ho
    return round(g, 2), (
        "From Holes and pegs: pegs print %+.2f mm, holes %+.2f mm (diameter). A peg drawn as big as its hole "
        "comes out %.2f mm too big for it, so the middle of the scale is %.2f mm." % (po, ho, g, g)
    )


def fit_settings(g):
    return {"press_fit_gap_mm": r(g), "slide_fit_gap_mm": r(g + 0.2), "loose_fit_gap_mm": r(g + 0.4)}


def fit_sentence(g, where="", to=""):
    return "A peg must be %.2f mm smaller than the hole%s%s (negative values mean bigger, which is unlikely)." % (
        g,
        where,
        " in order to " + to if to else "",
    )


def c_press_fit(res, ctx):
    reading = res.get("reading")
    if reading in (None, ""):
        return {}
    g = float(reading)
    return {
        "settings": fit_settings(g),
        "summary": fit_sentence(g) + " Measured with the wedge; check it with real pegs in stage 2.",
    }


def c_peg_fit(res, ctx):
    """Two results per hole: the peg that sticks (a press fit) and the peg that turns (a sliding fit)."""

    def val(k):
        v = res.get(k)
        return None if v in (None, "") else float(v)

    top, turn_top, side, turn_side = val("best_top"), val("turn_top"), val("best_side"), val("turn_side")
    s, out = {}, []
    if top is not None:
        s.update(fit_settings(top))
        out.append(fit_sentence(top, " from the top", "stick"))
    if turn_top is not None:
        s["slide_fit_gap_mm"] = r(turn_top)
        s["loose_fit_gap_mm"] = r(turn_top + 0.2)
        out.append(fit_sentence(turn_top, " from the top", "turn"))
    if side is not None:
        s["press_fit_gap_side_mm"] = r(side)
        out.append(fit_sentence(side, " from the side (a hole lying on its side)", "stick"))
    if turn_side is not None:
        s["slide_fit_gap_side_mm"] = r(turn_side)
        out.append(fit_sentence(turn_side, " from the side", "turn"))
    if not out:
        return {}
    return {"settings": s, "summary": " ".join(out)}


def stage1_gap(ctx):
    """The gap stage 1 (the wedge) found, or the predicted one."""
    g = ctx.get("settings", {}).get("press_fit_gap_mm")
    return float(g) if g is not None else expected_gap(ctx)[0]


def explain_press_fit(ctx):
    g, why = expected_gap(ctx)
    return [
        "What you read: how much smaller a peg must be drawn than its hole (the diameter, both sides together) "
        "so that the printed peg goes in firmly by hand.",
        why,
        "The wedge narrows 1:20 on each side (%.2f°). Pushed in 1 mm further, it is 0.1 mm wider where it meets "
        "the block, so each small mark is 1 mm of travel = 0.1 mm of gap. The scale already has this in it: "
        "read the number, do not convert it." % TAPER_DEG,
        "Across the slanted wall the gap is cos %.2f° = 0.9988 of the reading: 0.001 mm less for 1 mm, far below "
        "what a printer makes. Read to the nearest mark: ±0.05 mm. Stage 2 checks the value with real pegs." % TAPER_DEG,
    ]


# Stage 2's pegs around the wedge's gap g: from g - 0.05 to g + 0.2. The wedge's value was too tight for
# a peg pushed in from the top (0.35 mm still went in hard where the wedge read 0.25), so the range
# reaches further up than down.
PEG_RANGE = (-0.05, 0.2)
MAX_PEGS = 9


def peg_gaps(p):
    st = float(p["gap_step"])
    if "gap_min" not in p:  # test prints made before the range (a middle gap and a count)
        c, n = float(p["center"]), int(p["count"])
        return [round(c + (i - (n - 1) / 2) * st, 3) for i in range(n)]
    lo, hi = sorted((float(p["gap_min"]), float(p["gap_max"])))
    if st <= 0:
        raise ValueError("the step between pegs must be more than 0")
    n = int(round((hi - lo) / st)) + 1
    if n > MAX_PEGS:
        raise ValueError("at most %d pegs: make the step bigger or the range smaller" % MAX_PEGS)
    return [round(lo + i * st, 3) for i in range(n)]


def explain_peg_fit(ctx):
    g = stage1_gap(ctx)
    src = "the wedge (stage 1)" if ctx.get("settings", {}).get("press_fit_gap_mm") is not None else "Holes and pegs"
    return [
        "The pegs are drawn smaller than the hole by the gap on their tab: peg diameter = hole - gap. "
        "The gap from %s is %.2f mm; the pegs go from one step below it to a few steps above, because a peg "
        "pushed in from the top usually needs a little more room than the wedge shows." % (src, g),
        "Push each peg into the hole from the top and into the hole from the side, by hand. The right one goes in "
        "firmly and stays; the next smaller one is loose, the next bigger one does not go in.",
        "Holes from the side are less round (their top is a bridge), so they get their own value.",
    ]


def c_tolerance(res, ctx):
    nominal = nums(ctx.get("job_params", {}).get("diameters", "3,5,8,10,12,15"))
    holes, pegs = per_level(res.get("holes")), per_level(res.get("pegs"))
    s, out = {}, []
    hd = [h - n for h, n in zip(holes, nominal) if h is not None]
    pd = [p - n for p, n in zip(pegs, nominal) if p is not None]
    holes, pegs = hd, pd
    if hd:
        d = statistics.mean(hd)
        s["hole_offset_mm"] = r(d)
        out.append("holes %+.3f mm" % d)
    if pd:
        d = statistics.mean(pd)
        s["peg_offset_mm"] = r(d)
        out.append("pegs %+.3f mm" % d)
    if holes and pegs:
        s["xy_compensation_mm"] = r((s["peg_offset_mm"] - s["hole_offset_mm"]) / 4)
    return {"settings": s, "summary": ", ".join(out) or "Measure the holes and pegs."}


def c_notes(res, ctx):
    return {"summary": res.get("notes") or "Print a real model with all settings and note what to improve."}


# ------------------------------------------------------------------ the steps
LEVEL = Field("best", "Best level", "level", help="The level that looks best.")


def pa_levels(p):
    return frange(float(p["start_pa"]), float(p["end_pa"]), float(p["pa_step"]))


# The temperature tower of filament-calibrator, scaled down: same features (overhangs, bridge, cones,
# holes), a fraction of the printing time. The lengths of temp_model.py, scaled together.
TEMP_TOWER_SCALE = 0.6
_TEMP_ORIGINAL = {
    "BASE_LENGTH": 89.3,
    "BASE_WIDTH": 20.0,
    "BASE_FILLET": 4.0,
    "TIER_LENGTH": 79.0,
    "TIER_WIDTH": 10.0,
    "TIER_HEIGHT": 10.0,
    "OVERHANG_45_X": 10.0,
    "OVERHANG_35_X": 14.281,
    "CUTOUT_LENGTH": 30.0,
    "CUTOUT_HEIGHT": 9.0,
    "CUTOUT_OFFSET": 15.0,
    "CONE_HEIGHT": 5.0,
    "SM_CONE_DIAM": 3.0,
    "SM_CONE_OFFSET": 5.0,
    "LG_CONE_DIAM": 5.0,
    "LG_CONE_OFFSET": 25.0,
    "HOLE_DIAM": 3.0,
    "HOLE_45_OFFSET": 3.671,
    "HOLE_35_OFFSET": 75.0,
    "HORIZ_HOLE_LEN": 5.0,
    "TEST_CUTOUT_H_OFFSET": 47.0,
    "TEST_CUTOUT_DEPTH": 8.0,
    "PROTRUSION_LENGTH": 16.0,
    "TEMP_LABEL_V_OFFSET": 6.0,
    "TEMP_LABEL_H_OFFSET": 25.0,
}
# Retraction tests: one D-shaped tower with the value of each level on its flat front, a pin behind it,
# a narrow strip as base (run_tool.py). 3 mm per level leaves room for the numbers.
RETRACTION_MODEL = {"simple_retraction_tower": ["--start-retraction", "--retraction-step"], "args": ["--level-height", "3"]}
FLOW_MODEL = {"simple_flow_vase": True, "args": ["--level-height", "3", "--brim-width", "3"]}
RETRACTION_SPEED_MODEL = {"simple_retraction_tower": ["--start-speed", "--speed-step"], "args": ["--level-height", "3"]}
# hollow walls are enough: strings form on travels, not over infill
NO_INFILL = ["--perimeters=2", "--fill-density=0%", "--solid-infill-below-area=0"]
# parts measured with a caliper: hollow too, with 3 solid layers on top and bottom for flat faces
MEASURE_NO_INFILL = NO_INFILL + ["--top-solid-layers=3", "--bottom-solid-layers=3"]

TEMP_TOWER_MODEL = {
    # Seen from above: a quarter-round block per level with the temperature on its round side and a small
    # 45° overhang on a flat side, and a round pin beside it for strings (run_tool.py).
    "simple_temp_tower": True,
    "constants": {"temp_model.TIER_HEIGHT": 4.0, "temp_model.BASE_HEIGHT": 1.0},
}


# Credits: designs, code and guides this app builds on, shown on each step and in About > Licenses.
_GPL3 = "https://www.gnu.org/licenses/gpl-3.0.html"
CREDIT_GENERATOR = {
    "what": "3D model and G-code made with filament-calibrator",
    "author": "Hyiger",
    "url": "https://pypi.org/project/filament-calibrator/",
    "license": "GPL-3.0-only",
    "license_url": _GPL3,
}
CREDIT_GUIDE = {
    "what": "The order of the steps follows the guide Perfect Prints: the Ultimate Guide to Filament Calibration"
    " (no text or pictures of it are used here)",
    "author": "Caelestis Workshop",
    "url": "https://www.instructables.com/Perfect-Prints-the-Ultimate-Guide-to-Filament-Cali/",
    "license": "CC BY-NC-SA 4.0",
    "license_url": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
}
CREDITS = {
    "temperature": [
        {
            "what": "Inspired by the Smart compact temperature calibration tower (Thingiverse thing:2729076), which"
            " filament-calibrator rebuilds. Since version 0.3 this app prints a simpler tower of its own: a block,"
            " a 45° overhang and the temperature per level. Up to 0.2.0 it printed a smaller copy of that tower,"
            " which is shared under the same license",
            "author": "gaaZolee",
            "url": "https://www.thingiverse.com/thing:2729076",
            "license": "CC BY-SA 3.0",
            "license_url": "https://creativecommons.org/licenses/by-sa/3.0/",
        }
    ],
    "linear_advance": [
        {
            "what": "The pattern method follows Ellis' Pressure Advance / Linear Advance Calibration Tool, itself based on"
            " Sineos' K-factor calibration pattern for Marlin",
            "author": "Andrew Ellis",
            "url": "https://ellis3dp.com/Pressure_Linear_Advance_Tool/",
            "license": "GPL-3.0",
            "license_url": _GPL3,
        }
    ],
}


def credits_for(step) -> list[dict]:
    out = list(CREDITS.get(step.id, []))
    for p in [BY_ID[x] for x in step.parts] if step.parts else []:
        out += [c for c in CREDITS.get(p.id, []) if c not in out]
    if step.tool or any(BY_ID[x].tool for x in step.parts):
        out.append(CREDIT_GENERATOR)
    return out


def all_credits() -> list[dict]:
    seen = [CREDIT_GUIDE, CREDIT_GENERATOR]
    for cs in CREDITS.values():
        seen += [c for c in cs if c not in seen]
    return seen


STEPS: list[Step] = [
    Step(
        "diameter",
        "Measure the filament diameter",
        "measure",
        why="The slicer turns line volume into filament length using the diameter. A wrong diameter changes every line.",
        how=[
            "Unroll about 1 m of filament and straighten it.",
            "Measure with calipers at 5 or more places, turning the filament a little each time (it can be oval).",
            "Do not squeeze the filament with the calipers.",
        ],
        results=[
            Field(n, "Place %d" % (i + 1), "float", "mm", "for example 1.75" if i == 0 else "", mark=str(i + 1))
            for i, n in enumerate(DIAMETER_PLACES)
        ],
        compute=c_diameter,
        pictures=[
            Picture(
                "diameter-places.jpg",
                "Measure at 5 places ① to ⑤, about 20 cm apart. Turn the filament a quarter turn each time: it can be oval.",
            ),
            Picture("diameter.jpg", "Close the jaws gently around the filament (do not squeeze) and read the display."),
        ],
    ),
    Step(
        "esteps",
        "Calibrate the extruder (E-steps)",
        "measure",
        why="E-steps tell the printer how far to turn the extruder for 1 mm of filament. If they are off, every print is over- or under-extruded.",
        how=[
            "Heat the nozzle to the filament's print temperature.",
            "Mark the filament 120 mm above where it enters the extruder.",
            "Read the current E-steps: send M503 over USB and look for M92 ... E, or use the printer's menu.",
            "Extrude 100 mm slowly (printer menu, or G1 E100 F100 after M83 over USB).",
            "Measure the distance from the extruder entry to the mark.",
        ],
        results=[
            Field("current_esteps", "Current E-steps", "float", "steps/mm", "M503 shows it in the line M92 ... E93.00"),
            Field(
                "mark_mm",
                "Mark above the extruder entry",
                "float",
                "mm",
                "before extruding; 120 if you marked at 120 mm",
                mark="A",
            ),
            Field("extruded_mm", "Extruded", "float", "mm", "100"),
            Field(
                "remaining_mm",
                "Extruder entry to the mark, afterwards",
                "float",
                "mm",
                "20 when exactly 100 mm went in",
                mark="B",
            ),
        ],
        compute=c_esteps,
        pictures=[
            Picture("esteps-mark.jpg", "A: before extruding, mark the filament 120 mm above the extruder entry."),
            Picture("esteps-measure.jpg", "B: after extruding 100 mm, measure from the extruder entry to the mark."),
        ],
    ),
    Step(
        "linear_advance",
        "Linear Advance (pressure advance)",
        "print",
        tool="pa_cli",
        short="linear-advance",
        optional=True,
        model={"labelled_pa_tower": True, "args": ["--level-height", "2.5"]},
        why="Pressure in the nozzle builds up and lags behind speed changes: corners bulge and line starts are thin. Linear Advance compensates. Only if your firmware supports M900.",
        how=[
            "Only do this step if your printer's firmware has Linear Advance (M900 K... changes nothing otherwise). "
            "The stock firmware of some printers (the Anycubic Vyper, for one) has it switched off.",
            "Print the tower; each level uses a different K value.",
            "Pick the level with the sharpest corners and no bulges or gaps.",
        ],
        params=[
            Param("method", "Pattern", "select", choices=["tower", "pattern"], suggest=lambda c: "tower"),
            Param("start_pa", "First K", "float", min=0, max=2, step=0.01, suggest=lambda c: 0.0),
            Param(
                "end_pa",
                "Last K",
                "float",
                min=0,
                max=2,
                step=0.01,
                suggest=lambda c: 1.0 if c["printer"].extruder == "bowden" else 0.1,
            ),
            Param(
                "pa_step",
                "Step",
                "float",
                min=0.001,
                max=0.5,
                step=0.001,
                suggest=lambda c: 0.1 if c["printer"].extruder == "bowden" else 0.01,
            ),
        ],
        results=[LEVEL],
        levels=pa_levels,
        compute=c_la,
        pictures=[
            Picture("linear_advance-best.jpg", "Pick the level with the sharpest corners and no bulges or gaps after them.")
        ],
        file_params=lambda p: "%g-%gK" % (float(p["start_pa"]), float(p["end_pa"])),
    ),
    Step(
        "extrusion_multiplier",
        "Extrusion multiplier (flow)",
        "print",
        tool="em_cli",
        short="extrusion-multiplier",
        why="Even with correct E-steps every filament flows a little differently. A single-wall cube shows how wide the line really is.",
        how=[
            "Print the cube (vase mode, one wall).",
            "Measure the wall in the middle of each side, away from corners and the seam.",
            "Enter the values: the multiplier is expected width / measured width.",
        ],
        params=[Param("cube_size", "Cube size", "float", "mm", min=20, max=60, suggest=lambda c: 30.0)],
        results=[
            *[
                Field(n, "Side %d" % (i + 1), "float", "mm", "for example 0.47" if i == 0 else "", mark=str(i + 1))
                for i, n in enumerate(EM_SIDES)
            ],
            Field(
                "expected",
                "Expected width",
                "float",
                "mm",
                "the line width the cube was sliced with: filled in from the test print",
                prefill=lambda job, gcode: gcode_line_width(gcode),
            ),
        ],
        compute=c_em,
        file_params=lambda p: "%gmm" % float(p["cube_size"]),
        pictures=[
            Picture(
                "em-walls.jpg",
                "Measure the single wall in the middle of each side ① to ④, at the top edge, away from the corners and the seam.",
            )
        ],
    ),
    Step(
        "temperature",
        "Temperature tower",
        "print",
        tool="temp_cli",
        short="temperature-tower",
        model=TEMP_TOWER_MODEL,
        # the tower's cross-section is under PrusaSlicer's 70 mm² "solid infill below area": without 0
        # every layer was filled solid (about 37 instead of 22 minutes)
        slicer=NO_INFILL,
        why="Each filament has its own best temperature: strong layers, clean overhangs, little stringing.",
        how=[
            "Print the tower: the temperature drops level by level from the bottom.",
            "Look for the level with a smooth round side, a clean overhang under the flat side and the fewest strings between the block and the pin.",
            "Try to break levels apart: weak layer bonding means too cold.",
        ],
        params=[
            Param(
                "start_temp",
                "Hottest (bottom)",
                "int",
                "C",
                min=150,
                max=350,
                step=5,
                suggest=lambda c: int(preset(c)["temp_max"]),
            ),
            Param(
                "end_temp", "Coolest (top)", "int", "C", min=150, max=350, step=5, suggest=lambda c: int(preset(c)["temp_min"])
            ),
            Param("temp_step", "Step", "int", "C", min=1, max=20, suggest=lambda c: 5),
            Param(
                "brand_bottom",
                "Label under the base",
                "text",
                help="up to about 12 characters",
                suggest=lambda c: (c["project"].get("name") or "")[:12],
            ),
        ],
        results=[Field("best", "Best temperature", "level", "C")],
        levels=lambda p: frange(float(p["start_temp"]), float(p["end_temp"]), -float(p["temp_step"])),
        compute=c_best("nozzle_temperature", "C"),
        pictures=[
            Picture(
                "temperature-best.jpg",
                "The bottom is hottest. Pick the level with a smooth surface, sharp overhangs and no strings.",
            )
        ],
        file_params=lambda p: "%s-%sC" % (p["start_temp"], p["end_temp"]),
    ),
    Step(
        "retraction",
        "Retraction distance",
        "print",
        tool="retraction_cli",
        short="retraction-test",
        model=RETRACTION_MODEL,
        slicer=NO_INFILL,
        why="Pulling the filament back before a travel stops oozing and strings. Too little strings, too much leaves gaps or clogs.",
        how=[
            "Print the tower and pin: the retraction distance grows level by level; the front shows each level's value.",
            "Find the lowest level without strings between the tower and the pin.",
            "If even the highest level strings, try a higher temperature step down first, or a longer range.",
        ],
        params=[
            Param(
                "start_retraction",
                "Shortest",
                "float",
                "mm",
                min=0,
                max=15,
                step=0.1,
                suggest=lambda c: float(sug(c, "retraction_start", 0.0)),
            ),
            Param(
                "end_retraction",
                "Longest",
                "float",
                "mm",
                min=0.1,
                max=15,
                step=0.1,
                suggest=lambda c: float(sug(c, "retraction_end", 2.0)),
            ),
            Param(
                "retraction_step",
                "Step",
                "float",
                "mm",
                min=0.05,
                max=5,
                step=0.05,
                suggest=lambda c: float(sug(c, "retraction_step", 0.2)),
            ),
        ],
        results=[Field("best", "Best retraction", "level", "mm")],
        levels=lambda p: frange(float(p["start_retraction"]), float(p["end_retraction"]), float(p["retraction_step"])),
        compute=c_best("retraction_mm", "mm"),
        pictures=[
            Picture(
                "retraction-best.jpg",
                "Strings between the tower and the pin get fewer level by level. Take the first level without any.",
            )
        ],
        file_params=lambda p: "%g-%gmm" % (float(p["start_retraction"]), float(p["end_retraction"])),
    ),
    Step(
        "retraction_speed",
        "Retraction speed",
        "print",
        tool="retraction_speed_cli",
        short="retraction-speed",
        model=RETRACTION_SPEED_MODEL,
        slicer=NO_INFILL,
        why="With the distance fixed, the speed decides whether the filament snaps back cleanly or oozes.",
        how=[
            "Print the towers at your best retraction distance; the speed grows level by level.",
            "Pick the slowest speed without strings or blobs (fast retraction can grind soft filament).",
        ],
        params=[
            Param(
                "retraction_length",
                "Retraction distance",
                "float",
                "mm",
                min=0.1,
                max=15,
                step=0.1,
                suggest=lambda c: float(setting(c, "retraction_mm", sug(c, "retraction_length", 0.8))),
            ),
            Param("start_speed", "Slowest", "float", "mm/s", min=5, max=120, step=5, suggest=lambda c: 20.0),
            Param("end_speed", "Fastest", "float", "mm/s", min=10, max=120, step=5, suggest=lambda c: 60.0),
            Param("speed_step", "Step", "float", "mm/s", min=1, max=20, step=1, suggest=lambda c: 5.0),
        ],
        results=[Field("best", "Best speed", "level", "mm/s")],
        levels=lambda p: frange(float(p["start_speed"]), float(p["end_speed"]), float(p["speed_step"])),
        compute=c_best("retraction_speed_mm_s", "mm/s"),
        pictures=[Picture("retraction_speed-best.jpg", "Take the slowest speed without strings or blobs.")],
        file_params=lambda p: "%gmm-%g-%gmms" % (float(p["retraction_length"]), float(p["start_speed"]), float(p["end_speed"])),
    ),
    Step(
        "volumetric_flow",
        "Maximum volumetric speed",
        "print",
        tool="flow_cli",
        short="volumetric-flow",
        why="The hot end can only melt so much plastic per second. Above that the extruder skips and lines get thin.",
        how=[
            "Print the round vase: the flow (mm³/s) rises level by level; each level has its flow engraved on the front.",
            "Look at the smooth back: find the first level with gaps, thin lines or clicking from the extruder; take the level below it.",
        ],
        model=FLOW_MODEL,
        params=[
            Param("start_speed", "Lowest flow", "float", "mm³/s", min=1, max=50, step=0.5, suggest=lambda c: 5.0),
            Param("end_speed", "Highest flow", "float", "mm³/s", min=2, max=60, step=0.5, suggest=lambda c: 15.0),
            Param("step", "Step", "float", "mm³/s", min=0.5, max=10, step=0.5, suggest=lambda c: 1.0),
        ],
        results=[Field("best", "Highest good flow", "level", "mm³/s")],
        levels=lambda p: frange(float(p["start_speed"]), float(p["end_speed"]), float(p["step"])),
        compute=c_best("max_volumetric_speed_mm3_s", "mm³/s", flow_extra),
        pictures=[
            Picture("volumetric_flow-best.jpg", "Find the first level with gaps or thin lines and take the level below it.")
        ],
        file_params=lambda p: "%g-%gmm3s" % (float(p["start_speed"]), float(p["end_speed"])),
        audit={"no_air": True},
    ),
    Step(
        "overhang",
        "Overhangs",
        "print",
        tool="overhang_cli",
        short="overhang-test",
        why="How steep can a wall lean out before it needs support? Fan and temperature decide.",
        how=[
            "Print without supports: each slab grows from the base and leans out more the higher its angle "
            "(measured from straight up: 0° is a vertical wall, 90° would be flat). The angle is on the base in front of it.",
            "Look under the slabs: pick the steepest angle whose underside is still clean.",
            "If overhangs droop early, raise the fan or lower the temperature and print again.",
        ],
        params=[
            Param(
                "angles", "Angles", "floats", "degrees from straight up (0-90)", suggest=lambda c: "30,35,40,45,50,55,60,65,70"
            ),
            Param("fan_speed", "Fan", "int", "%", min=0, max=100, suggest=lambda c: int(c["settings"].get("fan_percent", 100))),
        ],
        model={
            "labelled_overhang": True,
            "config": {
                "wall_thickness": 2.0,
                "wall_height": 12.0,
                "surface_length": 12.0,
                "surface_width": 8.0,
                "surface_thickness": 1.2,
                "surface_spacing": 2.0,
                "base_margin": 1.0,
            },
        },
        slicer=NO_INFILL,
        results=[Field("best", "Steepest clean angle", "level", "deg")],
        levels=lambda p: nums(p["angles"]),
        compute=c_overhang,
        pictures=[
            Picture(
                "overhang-best.jpg",
                "Look underneath: pick the steepest surface that is still smooth, without droops or loose lines.",
            )
        ],
        file_params=lambda p: "%g-%gdeg-fan%s" % (min(nums(p["angles"])), max(nums(p["angles"])), p.get("fan_speed", 100)),
        audit={"no_air": True},
    ),
    Step(
        "real_print",
        "A real print",
        "measure",
        why="All settings together on a real model show what still needs work.",
        how=[
            "Slice a detailed model of your own with all the settings found here.",
            "Look for strings, gaps, rough overhangs or weak spots and go back to that step.",
        ],
        results=[Field("notes", "Notes", "text")],
        compute=c_notes,
    ),
    # ---- extra tests of filament-calibrator (not in the guide)
    Step(
        "cooling",
        "Cooling (fan speed)",
        "print",
        tool="cooling_cli",
        short="cooling-test",
        extra=True,
        model={"labelled_cooling": True, "args": ["--level-height", "3"]},
        slicer=NO_INFILL,
        why="More fan gives cleaner overhangs and bridges but weaker layers.",
        how=[
            "Do the overhang test first: every level here has a small overhang at the steepest angle it found clean "
            "(45° until then).",
            "The fan speed changes level by level; its % is on the front of each level.",
            "Pick the lowest fan speed whose overhangs on the back are still clean.",
        ],
        params=[
            Param(
                "overhang_angle",
                "Overhang angle",
                "float",
                "degrees from straight up",
                min=0,
                max=80,
                step=5,
                suggest=lambda c: float(c["settings"].get("max_overhang_deg", 45)),
            ),
            Param("start_fan", "Lowest fan", "int", "%", min=0, max=100, suggest=lambda c: 0),
            Param("end_fan", "Highest fan", "int", "%", min=0, max=100, suggest=lambda c: 100),
            Param("fan_step", "Step", "int", "%", min=5, max=50, suggest=lambda c: 10),
        ],
        results=[Field("best", "Best fan speed", "level", "%")],
        levels=lambda p: frange(float(p["start_fan"]), float(p["end_fan"]), float(p["fan_step"])),
        compute=c_best("fan_percent", "%"),
        pictures=[Picture("cooling-best.jpg", "Pick the lowest fan speed whose overhangs are still clean.")],
        file_params=lambda p: "%s-%spct" % (p["start_fan"], p["end_fan"]),
    ),
    Step(
        "shrinkage",
        "Shrinkage (size per axis)",
        "print",
        tool="shrinkage_cli",
        short="shrinkage-test",
        extra=True,
        why="Plastic shrinks as it cools. Measuring long arms shows the scale to apply per axis.",
        how=["Print the cross.", "Measure the X, Y and Z arms end to end."],
        params=[Param("arm_length", "Arm length", "float", "mm", min=50, max=200, suggest=lambda c: 80.0)],
        model={"config": {"arm_size": 6.0}, "constants": {"shrinkage_model.WINDOW_SIZE": 3.0}},
        slicer=MEASURE_NO_INFILL,
        results=[
            Field(
                "arm_mm", "Arm length in the model", "float", "mm", "filled in from the test print", prefill=_param("arm_length")
            ),
            Field("x_mm", "X arm", "float", "mm", "end to end", mark="X"),
            Field("y_mm", "Y arm", "float", "mm", "end to end", mark="Y"),
            Field("z_mm", "Z arm (height)", "float", "mm", "bed to top", mark="Z"),
        ],
        compute=c_shrink,
        pictures=[Picture("shrinkage.jpg", "Measure each arm from end to end: X, Y and the height Z.")],
        file_params=lambda p: "%gmm" % float(p["arm_length"]),
    ),
    Step(
        "tolerance",
        "Holes and pegs",
        "print",
        tool="tolerance_cli",
        short="tolerance-test",
        extra=True,
        why="Holes print smaller and pegs bigger than drawn. The offset tells you how much to add.",
        how=["Print the plate with holes and pegs.", "Measure every hole and peg in the order of the nominal sizes."],
        params=[Param("diameters", "Diameters", "floats", "mm", suggest=lambda c: "3,5,8,10")],
        model={
            "labelled_tolerance": True,
            "config": {
                "plate_thickness": 2.5,
                "peg_height": 5.0,
                "peg_base_height": 1.0,
                "column_spacing": 15.0,
                "row_spacing": 17.4,
                "plate_margin": 3.4,  # room for the diameter next to each hole and peg
            },
        },
        slicer=MEASURE_NO_INFILL,
        results=[
            Field("holes", "Holes", "per_level", "mm", "the small upper jaws inside each hole"),
            Field("pegs", "Pegs", "per_level", "mm", "the big lower jaws around each peg"),
        ],
        levels=lambda p: nums(p["diameters"]),
        compute=c_tolerance,
        pictures=[
            Picture(
                "tolerance-holes.jpg", "Holes ① to ④ from the smallest: the upper jaws inside the hole, opened until they touch."
            ),
            Picture("tolerance-pegs.jpg", "Pegs ① to ④ from the smallest: the lower jaws around the peg."),
        ],
        file_params=lambda p: "%g-%gmm" % (min(nums(p["diameters"])), max(nums(p["diameters"]))),
    ),
    Step(
        "bridging",
        "Bridges",
        "print",
        tool="bridge_cli",
        short="bridging-test",
        extra=True,
        why="How far can a line span between two supports before it sags?",
        how=["Print the pillars with bridges.", "Pick the longest bridge that is still flat underneath."],
        params=[
            Param(
                "spans",
                "Spans",
                "floats",
                "mm",
                help="in one row, neighbours share a pillar; all must fit on the bed",
                suggest=lambda c: "5,10,20,30,40",
            ),
        ],
        model={
            "labelled_bridges": True,
            "config": {
                "pillar_width": 3.0,
                "pillar_depth": 6.0,
                "pillar_height": 6.0,
                "bridge_thickness": 1.0,
                "base_margin": 1.0,
            },
        },
        slicer=NO_INFILL,
        results=[Field("best", "Longest good bridge", "level", "mm")],
        levels=lambda p: nums(p["spans"]),
        compute=c_best("max_bridge_mm", "mm"),
        pictures=[Picture("bridging-best.jpg", "Look underneath: pick the longest bridge that is still flat.")],
        file_params=lambda p: "%g-%gmm" % (min(nums(p["spans"])), max(nums(p["spans"]))),
        audit={"bridge_max": 200.0, "no_air": True},
    ),
    Step(
        "press_fit",
        "Press fit, stage 1: the wedge",
        "print",
        own="press_fit",
        short="press-fit-test",
        extra=True,
        optional=True,
        why="How much gap do two printed parts need to press or slide together? A wedge in a tapered slot shows it to 0.05 mm.",
        how=[
            "Print the block and the wedge.",
            "Push the wedge into the slot by hand until it is firm. Do not hammer it.",
            "Read the scale on the wedge where it meets the block's front edge.",
            "Push the wedge out from below through the hole in the floor.",
        ],
        params=[
            Param("slot_width", "Slot width at the entry", "float", "mm", min=6, max=14, suggest=lambda c: 10.0),
            Param(
                "scale_min",
                "Scale from",
                "float",
                "mm",
                help="the smallest gap on the wedge",
                min=-1.0,
                max=1.5,
                step=0.1,
                suggest=lambda c: round(expected_gap(c)[0] - 0.5, 1),
            ),
            Param(
                "scale_max",
                "Scale to",
                "float",
                "mm",
                help="the biggest gap on the wedge (0.3 to 1.6 mm more than 'from')",
                min=-0.5,
                max=2.0,
                step=0.1,
                suggest=lambda c: round(expected_gap(c)[0] + 0.5, 1),
            ),
        ],
        results=[
            Field(
                "reading",
                "Reading on the scale",
                "float",
                "mm",
                "where the wedge meets the block's front edge: how much smaller a peg must be than its hole "
                "(each small mark is 0.1 mm)",
                mark="1",
            )
        ],
        explain=explain_press_fit,
        stages=["press_fit", "peg_fit"],
        pictures=[Picture("press-fit.jpg", "Read the scale on the wedge where it meets the block's front edge.")],
        compute=c_press_fit,
        file_params=lambda p: "%g-%gmm" % (float(p["scale_min"]), float(p["scale_max"])),
        slicer=["--perimeters=2", "--fill-density=15%", "--top-solid-layers=3", "--bottom-solid-layers=3"],
    ),
    Step(
        "peg_fit",
        "Press fit, stage 2: pegs in holes",
        "print",
        own="peg_fit",
        short="peg-fit-test",
        extra=True,
        optional=True,
        why="Checks the wedge's value with real pegs: one of a few pegs, each a little different, goes in firmly.",
        how=[
            "Print the block with the two holes and the pegs. Each peg stands on a tab with its gap on it.",
            "Push the pegs into the hole from the top by hand, from the smallest gap to the biggest.",
            "For each hole note two pegs: the one that goes in firmly and stays (sticks), and the tightest one that "
            "still turns by hand (turns).",
        ],
        params=[
            Param("hole", "Hole", "float", "mm", min=4, max=12, step=0.5, suggest=lambda c: 8.0),
            Param(
                "gap_min",
                "Smallest gap",
                "float",
                "mm",
                help="one step below the gap from stage 1 (the wedge)",
                min=-0.5,
                max=1.5,
                step=0.05,
                suggest=lambda c: round(stage1_gap(c) + PEG_RANGE[0], 2),
            ),
            Param(
                "gap_max",
                "Biggest gap",
                "float",
                "mm",
                help="four steps above it: a peg pushed in from the top often needs more than the wedge shows",
                min=-0.5,
                max=1.5,
                step=0.05,
                suggest=lambda c: round(stage1_gap(c) + PEG_RANGE[1], 2),
            ),
            Param("gap_step", "Step between pegs", "float", "mm", min=0.02, max=0.2, step=0.01, suggest=lambda c: 0.05),
        ],
        results=[
            Field(
                "best_top",
                "Hole from the top: the peg that sticks",
                "level",
                "mm",
                "goes in firmly and stays: the gap on its tab",
                mark="1",
            ),
            Field(
                "turn_top",
                "Hole from the top: the peg that turns",
                "level",
                "mm",
                "the tightest one that still turns by hand",
                mark="1",
            ),
            Field("best_side", "Hole from the side: the peg that sticks", "level", "mm", "goes in firmly and stays", mark="2"),
            Field(
                "turn_side",
                "Hole from the side: the peg that turns",
                "level",
                "mm",
                "the tightest one that still turns by hand",
                mark="2",
            ),
        ],
        levels=peg_gaps,
        compute=c_peg_fit,
        pictures=[
            Picture(
                "peg-fit.jpg",
                "A peg turned over in the hole from the top, and one in the hole from the side. The gap is on each tab.",
            )
        ],
        explain=explain_peg_fit,
        stages=["press_fit", "peg_fit"],
        file_params=lambda p: "%g-%gmm" % (min(peg_gaps(p)), max(peg_gaps(p))),
        slicer=["--perimeters=3", "--fill-density=15%", "--top-solid-layers=3", "--bottom-solid-layers=3"],
    ),
    Step(
        "plate_size_fit",
        "Plate: size and fit (shrinkage, holes and pegs)",
        "print",
        short="size-fit-plate",
        extra=True,
        optional=True,
        # Not the press fit: with other parts on the plate PrusaSlicer travels across its slot (gcode-audit keep-out)
        parts=["shrinkage", "tolerance"],
        why="Two tests that are measured with the caliper, printed together: one print to start and watch instead of two.",
        how=[
            "Print the plate. Every part has the settings it has on its own.",
            "Measure each part on its own page: Shrinkage, and Holes and pegs.",
        ],
        slicer=MEASURE_NO_INFILL,
    ),
    Step(
        "plate_overhang_bridge",
        "Plate: overhangs and bridges",
        "print",
        short="overhang-bridge-plate",
        extra=True,
        optional=True,
        parts=["overhang", "bridging"],
        why="Two tests that are judged by eye and depend on the same fan setting, printed together.",
        how=["Print the plate without supports.", "Judge each part on its own page: Overhangs and Bridges."],
        slicer=NO_INFILL,
        audit={"bridge_max": 200.0, "no_air": True},
    ),
]
# What a step's result belongs to. The printer: the same for every filament on it (E-steps).
# The filament: the same on every printer (diameter, strictly per spool). Everything else depends on
# both (a printer's thermometer, Bowden or direct drive, hot end and fan duct meet the filament).
SCOPE = {"esteps": "printer", "diameter": "filament"}


def scope(sid: str) -> str:
    return SCOPE.get(sid, "both")


BY_ID = {s.id: s for s in STEPS}
