# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""How to put each calibrated setting into Cura, PrusaSlicer, OrcaSlicer, the printer or your own models.

Every guide gets the value that was found and returns, per program, where the setting is, its name there and
the value to enter (converted: PrusaSlicer and OrcaSlicer measure the support angle from the bed, Cura from
the vertical; the hole/peg measurements are errors that the slicers' compensation has to undo, and so on).
Menu paths are for Cura 5, PrusaSlicer 2.8+ and OrcaSlicer 2.x.
"""

from __future__ import annotations

SOFTWARE = [
    ("cura", "Cura"),
    ("prusaslicer", "PrusaSlicer"),
    ("orcaslicer", "OrcaSlicer"),
    ("printer", "Printer"),
    ("model", "Your models"),
]

CURA_CUSTOM = "In the print settings panel (top right) choose Custom, then type the name into the search box"
NOT_SLICER = "This is not a slicer setting."


def _g(v, digits=3):
    t = "%%.%df" % digits % float(v)
    return t.rstrip("0").rstrip(".") if "." in t else t


def _do(where, name, value, note=""):
    return {"where": where, "name": name, "value": value, "note": note}


def _no(text):
    return {"none": text}


def diameter(v, s, pr):
    return {
        "cura": _do(
            [
                "Preferences > Configure Cura > Materials",
                "Select your material (a built-in one: Duplicate it first, then select the copy)",
                "Information tab > Filament Diameter",
            ],
            "material_diameter",
            _g(v, 3) + " mm",
            "The printer's Machine Settings > Extruder 1 > Compatible material diameter must stay 1.75 mm.",
        ),
        "prusaslicer": _do(
            ["Filament Settings tab > Filament > Filament > Diameter"],
            "filament_diameter",
            _g(v, 3) + " mm",
            "Save the filament preset (disk icon) under the filament's name.",
        ),
        "orcaslicer": _do(
            ["Filament settings (edit icon next to the filament) > Filament > Basic information > Diameter"],
            "filament_diameter",
            _g(v, 3) + " mm",
            "Save it as your own filament preset.",
        ),
        "printer": _no(NOT_SLICER + " The printer only follows the slicer's amounts."),
        "model": _no("Nothing to change in your models."),
    }


def e_steps(v, s, pr):
    return {
        "cura": _no("Not a slicer setting: it is stored in the printer (see the Printer tab)."),
        "prusaslicer": _no("Not a slicer setting: it is stored in the printer (see the Printer tab)."),
        "orcaslicer": _no("Not a slicer setting: it is stored in the printer (see the Printer tab)."),
        "printer": _do(
            [
                "Connect the printer on USB in this app (the printer chip at the top)",
                "On the E-steps step press the button that sends the value, or send these lines from any terminal program",
            ],
            "M92 E" + _g(v, 2) + " then M500",
            "M92 E" + _g(v, 2),
            "M500 stores it permanently; M503 shows the stored values. It applies to every print and every slicer.",
        ),
        "model": _no("Nothing to change in your models."),
    }


def linear_advance(v, s, pr):
    k = _g(v, 3)
    return {
        "cura": _do(
            [
                "Preferences > Configure Cura > Printers > Machine Settings > Printer tab > Start G-code",
                "Add a new line after the heating lines (M109 ...)",
            ],
            "Start G-code",
            "M900 K" + k,
            "Cura has no Linear Advance setting. The line in the start G-code is used for every filament on this printer.",
        ),
        "prusaslicer": _do(
            ["Filament Settings tab > Custom G-code > Start G-code"],
            "start_filament_gcode",
            "M900 K" + k,
            "Per filament: put it in this filament's preset only.",
        ),
        "orcaslicer": _do(
            ["Filament settings > Filament > Basic information", "Tick Pressure advance and enter the value"],
            "pressure_advance",
            k,
            "OrcaSlicer sends it as M900 to Marlin printers.",
        ),
        "printer": _do(
            ["Send over USB: M900 K" + k + ", then M500 to keep it"],
            "M900",
            "M900 K" + k,
            "Only firmware built with Linear Advance knows M900: it answers with 'Advance K=...'. Without it the line does nothing.",
        ),
        "model": _no("Nothing to change in your models."),
    }


def flow(v, s, pr):
    pct = _g(float(s.get("cura_flow_percent") or float(v) * 100), 1)
    return {
        "cura": _do(
            [CURA_CUSTOM, "Material > Flow"],
            "material_flow",
            pct + " %",
            "Save it in a profile for this filament: Profile > Create profile from current settings.",
        ),
        "prusaslicer": _do(
            ["Filament Settings tab > Filament > Filament > Extrusion multiplier"], "extrusion_multiplier", _g(v, 3)
        ),
        "orcaslicer": _do(["Filament settings > Filament > Basic information > Flow ratio"], "filament_flow_ratio", _g(v, 3)),
        "printer": _no("Not stored in the printer. (M221 would change it until the next restart: use the slicer instead.)"),
        "model": _no("Nothing to change in your models."),
    }


def temperature(v, s, pr):
    t = _g(v, 0)
    return {
        "cura": _do(
            [
                CURA_CUSTOM,
                "Material > Printing Temperature",
                "Printing Temperature Initial Layer: about 5 degrees more helps the first layer stick",
            ],
            "material_print_temperature",
            t + " °C",
        ),
        "prusaslicer": _do(
            ["Filament Settings tab > Filament > Temperature > Nozzle: Other layers", "First layer: about 5 degrees more"],
            "temperature",
            t + " °C",
        ),
        "orcaslicer": _do(
            ["Filament settings > Filament > Print temperature > Nozzle: Other layers", "Initial layer: about 5 degrees more"],
            "nozzle_temperature",
            t + " °C",
        ),
        "printer": _no(NOT_SLICER + " Every G-code sets its own temperature."),
        "model": _no("Nothing to change in your models."),
    }


def retraction(v, s, pr):
    mm = _g(v, 2)
    return {
        "cura": _do(
            [CURA_CUSTOM, "Travel > Enable Retraction (on)", "Travel > Retraction Distance"], "retraction_amount", mm + " mm"
        ),
        "prusaslicer": _do(
            [
                "Printer Settings tab > Extruder 1 > Retraction > Length",
                "Only for this filament instead: Filament Settings > Filament Overrides > Retraction length",
            ],
            "retract_length",
            mm + " mm",
        ),
        "orcaslicer": _do(
            [
                "Filament settings > Setting Overrides > Retraction length (only this filament)",
                "or for every filament: Printer settings > Extruder > Retraction > Length (retraction_length)",
            ],
            "filament_retraction_length",
            mm + " mm",
        ),
        "printer": _no(NOT_SLICER),
        "model": _no("Nothing to change in your models."),
    }


def retraction_speed(v, s, pr):
    sp = _g(v, 0)
    return {
        "cura": _do(
            [CURA_CUSTOM, "Travel > Retraction Speed"],
            "retraction_speed",
            sp + " mm/s",
            "Sets both Retraction Retract Speed and Retraction Prime Speed.",
        ),
        "prusaslicer": _do(
            [
                "Printer Settings tab > Extruder 1 > Retraction > Retraction speed",
                "Only for this filament instead: Filament Settings > Filament Overrides > Retraction speed",
            ],
            "retract_speed",
            sp + " mm/s",
        ),
        "orcaslicer": _do(
            [
                "Filament settings > Setting Overrides > Retraction speed (only this filament)",
                "or for every filament: Printer settings > Extruder > Retraction > Retraction speed (retraction_speed)",
            ],
            "filament_retraction_speed",
            sp + " mm/s",
        ),
        "printer": _no(NOT_SLICER),
        "model": _no("Nothing to change in your models."),
    }


def volumetric(v, s, pr):
    nozzle = float(getattr(pr, "nozzle", 0.4) or 0.4)
    lw = round(nozzle * 1.125, 2)
    speeds = ", ".join("%g mm layers: %d mm/s" % (lh, int(float(v) / (lh * lw))) for lh in (0.1, 0.2, 0.3))
    return {
        "cura": _do(
            [
                CURA_CUSTOM,
                "Speed > Print Speed (and Infill / Wall Speed)",
                "Keep each speed below: maximum flow / (layer height x line width)",
            ],
            "speed_print",
            speeds,
            "Cura has no maximum-flow setting, so the limit goes into the speeds (line width %g mm)." % lw,
        ),
        "prusaslicer": _do(
            ["Filament Settings tab > Advanced > Print speed override > Max volumetric speed"],
            "filament_max_volumetric_speed",
            _g(v, 1) + " mm³/s",
            "PrusaSlicer slows down any move that would need more.",
        ),
        "orcaslicer": _do(
            ["Filament settings > Filament > Basic information > Max volumetric speed"],
            "filament_max_volumetric_speed",
            _g(v, 1) + " mm³/s",
            "OrcaSlicer slows down any move that would need more.",
        ),
        "printer": _no(NOT_SLICER),
        "model": _no("Nothing to change in your models."),
    }


def fan(v, s, pr):
    f = _g(v, 0)
    return {
        "cura": _do(
            [CURA_CUSTOM, "Cooling > Enable Print Cooling (on)", "Cooling > Fan Speed and Maximum Fan Speed"],
            "cool_fan_speed",
            f + " %",
        ),
        "prusaslicer": _do(
            ["Filament Settings tab > Cooling > Fan settings > Fan speed: Max (and Min)"], "max_fan_speed", f + " %"
        ),
        "orcaslicer": _do(
            ["Filament settings > Cooling > Part cooling fan > Fan speed: Max (and Min)"], "fan_max_speed", f + " %"
        ),
        "printer": _no(NOT_SLICER),
        "model": _no("Nothing to change in your models."),
    }


def support_angle(v, s, pr):
    a = float(v)
    from_bed = _g(90 - a, 0)
    return {
        "cura": _do(
            [CURA_CUSTOM, "Support > Generate Support (on, only if the model needs it)", "Support > Support Overhang Angle"],
            "support_angle",
            _g(a, 0) + "°",
            "Cura measures the angle from the vertical: overhangs flatter than this get supports.",
        ),
        "prusaslicer": _do(
            ["Print Settings tab > Support material > Overhang threshold"],
            "support_material_threshold",
            from_bed + "°",
            "PrusaSlicer measures from the bed (90° = a vertical wall), so this is 90 - %s." % _g(a, 0),
        ),
        "orcaslicer": _do(
            ["Process > Support > Threshold angle"],
            "support_threshold_angle",
            from_bed + "°",
            "OrcaSlicer measures from the bed (90° = a vertical wall), so this is 90 - %s." % _g(a, 0),
        ),
        "printer": _no(NOT_SLICER),
        "model": _do(
            ["Design overhangs no flatter than this angle from the vertical", "Steeper parts print without support"],
            "",
            _g(a, 0) + "° from the vertical",
        ),
    }


def bridge(v, s, pr):
    b = _g(v, 0)
    return {
        "cura": _no(
            "No slicer setting for the length. Bridges longer than %s mm need support: turn on Support > Generate Support for such models."
            % b
        ),
        "prusaslicer": _no("No slicer setting for the length. Bridges longer than %s mm need support material." % b),
        "orcaslicer": _no("No slicer setting for the length. Bridges longer than %s mm need support." % b),
        "printer": _no(NOT_SLICER),
        "model": _do(
            [
                "Keep spans between two supports at most this long",
                "Longer: add a pillar, an arch or a 45° chamfer under the span",
            ],
            "",
            b + " mm",
        ),
    }


def _avg(*vals):
    vals = [float(x) for x in vals if x not in (None, "")]
    return sum(vals) / len(vals) if vals else None


def shrink(axis):
    def f(v, s, pr):
        xy = _avg(s.get("scale_x_percent"), s.get("scale_y_percent"))
        z = s.get("scale_z_percent")
        pct = float(v)
        is_z = axis == "z"
        use = float(z) if is_z else (xy if xy is not None else pct)
        prusa = (1 - 100 / use) * 100
        orca = 10000 / use
        cura_name = "material_shrinkage_percentage_z" if is_z else "material_shrinkage_percentage_xy"
        label = "Z" if is_z else "XY"
        both = "" if is_z else " (the average of X and Y)"
        return {
            "cura": _do(
                [CURA_CUSTOM, "Material > Scaling Factor Shrinkage Compensation " + label], cura_name, _g(use, 2) + " %" + both
            ),
            "prusaslicer": _do(
                ["Filament Settings tab > Advanced > Shrinkage compensation > " + label],
                "filament_shrinkage_compensation_" + ("z" if is_z else "xy"),
                _g(prusa, 2) + " %" + both,
                "PrusaSlicer asks how much the plastic shrinks, not the scale: (1 - 100 / %s) x 100." % _g(use, 2),
            ),
            "orcaslicer": _do(
                ["Filament settings > Advanced > Shrinkage" + (" (Z)" if is_z else "")],
                "filament_shrinkage_compensation_z" if is_z else "filament_shrink",
                _g(orca, 2) + " %" + both,
                "OrcaSlicer asks for the size that comes out in percent (100 / %s x 100)." % _g(use, 2)
                + (" Older versions only have the XY value." if is_z else ""),
            ),
            "printer": _no(NOT_SLICER),
            "model": _do(
                ["Or scale the model itself before slicing (any slicer: select it > Scale)"],
                "",
                _g(pct, 2) + " % in " + axis.upper(),
            ),
        }

    return f


def holes(v, s, pr):
    d = float(v)
    fix = -d / 2
    return {
        "cura": _do(
            [CURA_CUSTOM, "Walls > Hole Horizontal Expansion"],
            "hole_xy_offset",
            _g(fix, 3) + " mm",
            "Holes came out %s mm %s in diameter; each side moves by half of that."
            % (_g(abs(d), 3), "smaller" if d < 0 else "larger"),
        ),
        "prusaslicer": _no(
            "PrusaSlicer has no setting for holes alone: use XY Size Compensation (page 'xy compensation'), or draw holes bigger in the model."
        ),
        "orcaslicer": _do(
            ["Process > Quality > Precision > X-Y hole compensation"],
            "xy_hole_compensation",
            _g(fix, 3) + " mm",
            "Positive makes holes bigger.",
        ),
        "printer": _no(NOT_SLICER),
        "model": _do(["Draw holes this much bigger in diameter than the part that goes in"], "", _g(-d, 3) + " mm"),
    }


def pegs(v, s, pr):
    d = float(v)
    fix = -d / 2
    return {
        "cura": _do(
            [CURA_CUSTOM, "Walls > Horizontal Expansion"],
            "xy_offset",
            _g(fix, 3) + " mm",
            "Outer sizes came out %s mm %s; each side moves by half of that." % (_g(abs(d), 3), "larger" if d > 0 else "smaller"),
        ),
        "prusaslicer": _no(
            "PrusaSlicer has no setting for outer sizes alone: use XY Size Compensation (page 'xy compensation')."
        ),
        "orcaslicer": _do(
            ["Process > Quality > Precision > X-Y contour compensation"],
            "xy_contour_compensation",
            _g(fix, 3) + " mm",
            "Negative makes outer sizes smaller.",
        ),
        "printer": _no(NOT_SLICER),
        "model": _do(["Draw pegs and outer sizes this much smaller"], "", _g(d, 3) + " mm"),
    }


def xy_comp(v, s, pr):
    fix = -float(v)
    return {
        "cura": _do(
            [CURA_CUSTOM, "Walls > Horizontal Expansion"],
            "xy_offset",
            _g(fix, 3) + " mm",
            "One value for holes and outer sizes. The separate values (holes, pegs) are more exact.",
        ),
        "prusaslicer": _do(
            ["Print Settings tab > Advanced > Slicing > XY Size Compensation"],
            "xy_size_compensation",
            _g(fix, 3) + " mm",
            "Negative shrinks the outside and opens holes.",
        ),
        "orcaslicer": _do(
            [
                "Process > Quality > Precision > X-Y contour compensation",
                "and X-Y hole compensation: %s mm (the opposite sign)" % _g(-fix, 3),
            ],
            "xy_contour_compensation",
            _g(fix, 3) + " mm",
            "The separate values on the holes and pegs pages are more exact.",
        ),
        "printer": _no(NOT_SLICER),
        "model": _no("Use the holes and pegs values when you design fitting parts."),
    }


def fit(kind):
    words = {"press": "press together (stays without glue)", "slide": "slide in and out by hand", "loose": "fit loosely"}[kind]

    def f(v, s, pr):
        g = _g(v, 2)
        return {
            "cura": _no("Not a slicer setting: it goes into your models (see Your models)."),
            "prusaslicer": _no("Not a slicer setting: it goes into your models (see Your models)."),
            "orcaslicer": _no("Not a slicer setting: it goes into your models (see Your models)."),
            "printer": _no(NOT_SLICER),
            "model": _do(
                [
                    "For two parts that should " + words + ":",
                    "make the opening wider than the part that goes in by this gap (both sides together)",
                    "Example: a 10 mm tongue gets a %s mm slot" % _g(10 + float(v), 2),
                ],
                "",
                g + " mm",
            ),
        }

    return f


GUIDES = {
    "filament_diameter": ("Filament diameter", diameter),
    "e_steps": ("E-steps", e_steps),
    "linear_advance_k": ("Linear Advance K", linear_advance),
    "extrusion_multiplier": ("Flow (extrusion multiplier)", flow),
    "cura_flow_percent": ("Flow (extrusion multiplier)", flow),
    "nozzle_temperature": ("Nozzle temperature", temperature),
    "retraction_mm": ("Retraction distance", retraction),
    "retraction_speed_mm_s": ("Retraction speed", retraction_speed),
    "max_volumetric_speed_mm3_s": ("Maximum flow (volumetric speed)", volumetric),
    "max_print_speed_mm_s_at_0.2mm": ("Maximum flow (volumetric speed)", volumetric),
    "fan_percent": ("Part cooling fan", fan),
    "max_bridge_mm": ("Longest bridge", bridge),
    "max_overhang_deg": ("Overhangs and supports", support_angle),
    "support_angle_deg": ("Overhangs and supports", support_angle),
    "scale_x_percent": ("Size: shrinkage XY", shrink("x")),
    "scale_y_percent": ("Size: shrinkage XY", shrink("y")),
    "scale_z_percent": ("Size: shrinkage Z", shrink("z")),
    "hole_offset_mm": ("Holes", holes),
    "peg_offset_mm": ("Pegs and outer sizes", pegs),
    "xy_compensation_mm": ("XY compensation", xy_comp),
    "press_fit_gap_mm": ("Press fit gap", fit("press")),
    "press_fit_gap_side_mm": ("Press fit gap, holes from the side", fit("press")),
    "slide_fit_gap_mm": ("Sliding fit gap", fit("slide")),
    "slide_fit_gap_side_mm": ("Sliding fit gap, holes from the side", fit("slide")),
    "loose_fit_gap_mm": ("Loose fit gap", fit("loose")),
}

# Settings that show the page of another one (the same thing in other units)
SAME_AS = {
    "cura_flow_percent": "extrusion_multiplier",
    "max_print_speed_mm_s_at_0.2mm": "max_volumetric_speed_mm3_s",
    "max_overhang_deg": "support_angle_deg",
    "scale_y_percent": "scale_x_percent",
}


def guide(key: str, settings: dict, printer) -> dict | None:
    key = SAME_AS.get(key, key)
    if key not in GUIDES or key not in settings:
        return None
    title, fn = GUIDES[key]
    tabs = fn(settings[key], settings, printer)
    return {
        "key": key,
        "title": title,
        "value": settings[key],
        "software": [{"id": sid, "program": program, **tabs[sid]} for sid, program in SOFTWARE],
    }


def slicer_values(settings: dict, printer, program: str) -> dict:
    """{setting name in the program: value} for the export, converted like on the pages."""
    out = {}
    for key in settings:
        if key in SAME_AS:
            continue
        g = guide(key, settings, printer)
        if not g:
            continue
        tab = next(t for t in g["software"] if t["id"] == program)
        if "none" in tab or not tab.get("name"):
            continue
        out.setdefault(tab["name"], tab["value"])  # holes/pegs come first and are more exact than xy compensation
    return out
