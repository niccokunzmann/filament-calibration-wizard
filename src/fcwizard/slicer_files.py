# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""The slicer files of a calibration (one filament on one printer), split the way each program keeps them:
Cura: printer, material, print settings; PrusaSlicer: printer, print settings, filament; OrcaSlicer: filament.
Each part says how to import it, what is in it and which of its values the calibration changed."""

from __future__ import annotations

import io
import json
import re
import urllib.parse
import uuid
import zipfile
from xml.sax.saxutils import escape

from . import profiles, slicer_guide
from . import steps as S

PARTS = {
    "cura": ["printer", "material", "print"],
    "prusaslicer": ["printer", "print", "filament"],
    "orcaslicer": ["printer", "process", "filament"],
}
LABEL = {
    ("cura", "printer"): "Cura printer settings",
    ("cura", "material"): "Cura custom material",
    ("cura", "print"): "Cura print settings",
    ("prusaslicer", "printer"): "PrusaSlicer printer",
    ("prusaslicer", "print"): "PrusaSlicer print settings",
    ("prusaslicer", "filament"): "PrusaSlicer filament",
    ("orcaslicer", "printer"): "OrcaSlicer printer",
    ("orcaslicer", "process"): "OrcaSlicer process settings",
    ("orcaslicer", "filament"): "OrcaSlicer filament",
}
IMPORT = {
    ("cura", "printer"): "Cura cannot import printer settings from a file: open Preferences > Configure Cura > Printers,"
    " select your printer, Machine Settings, and copy the start and end G-code (and the sizes) from this file.",
    ("cura", "material"): "Cura: Preferences > Configure Cura > Materials > Import, choose this file; then select the"
    " material in the print settings (Material). Your printer must be the active printer.",
    ("cura", "print"): "Cura: Preferences > Configure Cura > Profiles > Import, choose this file, then select the profile"
    " in the print settings (your printer must be the active printer).",
    ("prusaslicer", "printer"): "PrusaSlicer: File > Import > Import Config Bundle..., choose this file, then pick the"
    " printer in the Printer list.",
    ("prusaslicer", "print"): "PrusaSlicer: File > Import > Import Config Bundle..., choose this file, then pick it in the"
    " Print settings list.",
    ("prusaslicer", "filament"): "PrusaSlicer: File > Import > Import Config Bundle..., choose this file, then pick the"
    " filament in the Filament list.",
    ("orcaslicer", "printer"): "OrcaSlicer: File > Import > Import Configs..., choose this file; then pick the printer"
    " in the printer list (it is under the user presets).",
    ("orcaslicer", "process"): "OrcaSlicer: File > Import > Import Configs..., choose this file; then pick it in the"
    " process list (user presets).",
    ("orcaslicer", "filament"): "OrcaSlicer: File > Import > Import Configs..., choose this file; then pick the filament"
    " in the filament list (user presets).",
}
# OrcaSlicer: a plain 0.2 mm process; the calibrated values that belong to a process, not a filament
ORCA_PROCESS_BASE = {
    "layer_height": "0.2",
    "initial_layer_print_height": "0.2",
    "wall_loops": "2",
    "top_shell_layers": "4",
    "bottom_shell_layers": "3",
    "sparse_infill_density": "15%",
    "enable_support": "0",
}
ORCA_PROCESS_KEYS = {
    "xy_hole_compensation",
    "xy_contour_compensation",
    "support_threshold_angle",
    "bridge_flow",
    "bridge_speed",
}
# PrusaSlicer: what a print profile of this app sets besides calibrated values (a plain 0.2 mm profile)
PRUSA_PRINT_BASE = {
    "layer_height": "0.2",
    "first_layer_height": "0.2",
    "perimeters": "2",
    "top_solid_layers": "4",
    "bottom_solid_layers": "3",
    "fill_density": "15%",
    "support_material": "0",
}
PRUSA_PRINT_KEYS = {"support_material_threshold", "xy_size_compensation", "bridge_flow_ratio", "bridge_speed"}
CURA_MATERIAL_KEYS = {
    "material_print_temperature": "print temperature",
    "material_bed_temperature": "heated bed temperature",
    "retraction_amount": "retraction amount",
    "retraction_speed": "retraction speed",
    "cool_fan_speed": "print cooling",
}
COLOURS = {
    "black": "#1a1a1a",
    "white": "#f4f4f4",
    "grey": "#888888",
    "gray": "#888888",
    "red": "#c0392b",
    "blue": "#2e6db4",
    "green": "#2e8b57",
    "yellow": "#e6c229",
    "orange": "#e67e22",
    "walnut": "#5a3a22",
    "wood": "#a0703c",
    "poplar": "#c9a26b",
}


def _num(v) -> str | None:
    return profiles._number(v)


def _title(project, printer) -> str:
    return "%s on %s" % (project.get("name") or project["id"], getattr(printer, "name", "printer"))


def _base(project, printer) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", _title(project, printer)).strip("-").lower()


def _calibrated(settings, printer, program) -> dict:
    """{name in the program: value as shown} of everything the steps found."""
    return slicer_guide.slicer_values(settings, printer, program)


def _part(program, kind, filename, content, contents, changed, note=""):
    return {
        "slicer": program,
        "kind": kind,
        "label": LABEL[(program, kind)],
        "file": filename,
        "content": content,
        "contents": [[k, str(v)] for k, v in contents],
        "differs": [[k, str(v)] for k, v in changed],
        "import": IMPORT[(program, kind)],
        "note": note,
    }


def _cura_gcode(text: str) -> str:
    return text.replace("{bed_temp}", "{material_bed_temperature_layer_0}").replace(
        "{hotend_temp}", "{material_print_temperature_layer_0}"
    )


def _cfg_value(v: str) -> str:
    return str(v).replace("\n", "\n\t")  # configparser: continuation lines are indented


def cura(project, settings, printer) -> list[dict]:
    cal = _calibrated(settings, printer, "cura")
    pre = S.preset({"project": project})
    title = _title(project, printer)
    base = _base(project, printer)
    definition = profiles.CURA_DEFINITION.get(printer.id, printer.id.replace("-", "_"))
    # printer
    pvals = [
        ("machine_width", "%g" % printer.bed_x),
        ("machine_depth", "%g" % printer.bed_y),
        ("machine_height", "%g" % printer.max_z),
        ("machine_nozzle_size", "%g" % printer.nozzle),
        ("machine_start_gcode", _cura_gcode(printer.start_gcode)),
        ("machine_end_gcode", printer.end_gcode),
    ]
    body = [
        "[general]",
        "version = 4",
        "name = %s settings" % printer.name,
        "definition = %s" % definition,
        "",
        "[metadata]",
        "type = definition_changes",
        "setting_version = %d" % profiles.CURA_SETTING_VERSION,
        "",
        "[values]",
        *["%s = %s" % (k, _cfg_value(v)) for k, v in pvals],
        "",
    ]
    parts = [
        _part(
            "cura",
            "printer",
            "%s-cura-printer.inst.cfg" % base,
            "\n".join(body).encode(),
            [(k, v if "gcode" not in k else "%d lines" % len(v.splitlines())) for k, v in pvals],
            [],
            "The printer's sizes and start and end G-code as this app prints its tests.",
        )
    ]
    # material
    temp = _num(cal.get("material_print_temperature", "")) or "%g" % pre["hotend"]
    bed = str(int(settings.get("bed_temperature", pre["bed"])))
    mset = [("print temperature", temp), ("heated bed temperature", bed)]
    for k in ("retraction_amount", "retraction_speed", "cool_fan_speed"):
        if k in cal and _num(cal[k]) is not None:
            mset.append((CURA_MATERIAL_KEYS[k], _num(cal[k])))
    diameter = _num(cal.get("material_diameter", "")) or "1.75"
    colour = str(project.get("color") or "")
    code = next((c for w, c in COLOURS.items() if w in colour.lower()), "#888888")
    guid = str(uuid.uuid5(uuid.NAMESPACE_URL, "fcwizard:%s:%s" % (project["id"], printer.id)))
    xml = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<fdmmaterial xmlns="http://www.ultimaker.com/material" version="1.3">',
        "  <metadata>",
        "    <name>",
        "      <brand>%s</brand>" % escape(str(project.get("brand") or "Generic")),
        "      <material>%s</material>" % escape(str(project.get("type") or "PLA").upper()),
        "      <color>%s</color>" % escape(colour or "Generic"),
        "      <label>%s</label>" % escape(title),
        "    </name>",
        "    <GUID>%s</GUID>" % guid,
        "    <version>1</version>",
        "    <color_code>%s</color_code>" % code,
        "    <description>Calibrated with Filament Calibration (calibration %s).</description>" % escape(project["id"]),
        "  </metadata>",
        "  <properties>",
        "    <density>1.24</density>",
        "    <diameter>%s</diameter>" % diameter,
        "  </properties>",
        "  <settings>",
        *['    <setting key="%s">%s</setting>' % (k, v) for k, v in mset],
        "  </settings>",
        "</fdmmaterial>",
        "",
    ]
    m_changed = [(n, cal[k]) for k, n in CURA_MATERIAL_KEYS.items() if k in cal]
    if "material_diameter" in cal:
        m_changed.insert(0, ("diameter", cal["material_diameter"]))
    parts.append(
        _part(
            "cura",
            "material",
            "%s-cura-material.xml.fdm_material" % base,
            "\n".join(xml).encode(),
            [("diameter", diameter + " mm"), *[(k, v) for k, v in mset]],
            m_changed,
        )
    )
    # print settings: what is not a material setting
    vals = {k: _num(v) for k, v in cal.items() if k in profiles.CURA_PROFILE and k not in CURA_MATERIAL_KEYS}
    vals = {k: v for k, v in vals.items() if v is not None}

    def cfg(position):
        meta = ["type = quality_changes", "quality_type = normal"]
        if position is not None:
            meta += ["intent_category = default", "position = %d" % position]
        meta.append("setting_version = %d" % profiles.CURA_SETTING_VERSION)
        return "\n".join(
            [
                "[general]",
                "version = 4",
                "name = %s" % title,
                "definition = %s" % definition,
                "",
                "[metadata]",
                *meta,
                "",
                "[values]",
                *(["%s = %s" % kv for kv in vals.items()] if position is not None else []),
                "",
            ]
        )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        gid = urllib.parse.quote(title)
        z.writestr(gid, cfg(None))
        z.writestr(gid + "_extruder_0", cfg(0))
    by_hand = [(k, v) for k, v in cal.items() if k not in CURA_MATERIAL_KEYS and k not in vals and k != "material_diameter"]
    parts.append(
        _part(
            "cura",
            "print",
            "%s-cura-print.curaprofile" % base,
            buf.getvalue(),
            list(vals.items()) or [("nothing calibrated for the print settings yet", "")],
            [(k, cal[k]) for k in vals],
            ("Set by hand: " + "; ".join("%s = %s" % kv for kv in by_hand)) if by_hand else "",
        )
    )
    return parts


def prusa_escape(text: str) -> str:
    """A text value as PrusaSlicer writes it in an .ini: one line, backslash and new lines escaped, no quotes."""
    return str(text).replace("\\", "\\\\").replace("\n", "\\n")


def plain_config(part: dict) -> bytes:
    """A PrusaSlicer file without its bundle section: what prusa-slicer --load reads (bundles are for
    File > Import > Import Config Bundle). Other programs' files stay as they are."""
    if part["slicer"] != "prusaslicer":
        return part["content"]
    lines = part["content"].decode().splitlines()
    return ("\n".join(line for line in lines if not line.startswith("[")) + "\n").encode()


def _ini(section: str, vals: list) -> bytes:
    lines = ["# Made by Filament Calibration", "[%s]" % section]
    for k, v in vals:
        if k.endswith("_gcode"):
            v = prusa_escape(v)
        lines.append("%s = %s" % (k, v))
    return ("\n".join(lines) + "\n").encode()


def prusaslicer(project, settings, printer) -> list[dict]:
    cal = _calibrated(settings, printer, "prusaslicer")
    title = _title(project, printer)
    base = _base(project, printer)
    sug = printer.suggest or {}
    pvals = [
        ("printer_technology", "FFF"),
        ("bed_shape", "0x0,%gx0,%gx%g,0x%g" % (printer.bed_x, printer.bed_x, printer.bed_y, printer.bed_y)),
        ("max_print_height", "%g" % printer.max_z),
        ("nozzle_diameter", "%g" % printer.nozzle),
        ("gcode_flavor", printer.gcode_flavor),
        ("retract_length", "%g" % float(sug.get("retraction_length", 0.8))),
        ("retract_speed", "%g" % float(sug.get("retraction_speed", 35))),
        ("start_gcode", printer.start_prusaslicer()),
        ("end_gcode", printer.end_prusaslicer()),
    ]
    pname = "%s (Filament Calibration)" % printer.name
    parts = [
        _part(
            "prusaslicer",
            "printer",
            "%s-prusaslicer-printer.ini" % re.sub(r"[^a-z0-9]+", "-", printer.name.lower()),
            _ini("printer:%s" % pname, pvals),
            [(k, v if not k.endswith("_gcode") else "%d lines" % len(v.splitlines())) for k, v in pvals],
            [],
            "The printer's bed, height, nozzle and start and end G-code as this app prints its tests; the"
            " calibrated retraction is in the filament (it overrides these).",
        )
    ]
    pr_vals = dict(PRUSA_PRINT_BASE)
    changed = []
    for k, v in cal.items():
        if k in PRUSA_PRINT_KEYS and _num(v) is not None:
            pr_vals[k] = _num(v)
            changed.append((k, v))
    parts.append(
        _part(
            "prusaslicer",
            "print",
            "%s-prusaslicer-print.ini" % base,
            _ini("print:%s" % title, list(pr_vals.items())),
            list(pr_vals.items()),
            changed,
            "A plain 0.2 mm profile; other print settings keep PrusaSlicer's defaults.",
        )
    )
    name, content, info = profiles.build(project, settings, printer, "prusaslicer")
    parts.append(
        _part(
            "prusaslicer",
            "filament",
            name.replace("-prusaslicer.ini", "-prusaslicer-filament.ini"),
            content,
            list(info["values"].items()),
            [(k, v) for k, v in cal.items() if k not in PRUSA_PRINT_KEYS],
            ("Set by hand: " + "; ".join("%s = %s" % (s["name"], s["value"]) for s in info["set_by_hand"]))
            if info["set_by_hand"]
            else "",
        )
    )
    return parts


def _orca_json(kind: str, name: str, values: dict) -> bytes:
    head = {"type": kind, "name": name, "from": "User", "inherits": "", "instantiation": "true"}
    return (json.dumps({**head, **values}, indent=4, ensure_ascii=False) + "\n").encode()


def orcaslicer(project, settings, printer) -> list[dict]:
    cal = _calibrated(settings, printer, "orcaslicer")
    title = _title(project, printer)
    base = _base(project, printer)
    sug = printer.suggest or {}
    pname = "%s (Filament Calibration)" % printer.name
    start = printer.start_gcode.replace("{bed_temp}", "[bed_temperature_initial_layer_single]").replace(
        "{hotend_temp}", "[nozzle_temperature_initial_layer]"
    )
    shown = [
        ("printable_area", "0x0,%gx0,%gx%g,0x%g" % (printer.bed_x, printer.bed_x, printer.bed_y, printer.bed_y)),
        ("printable_height", "%g" % printer.max_z),
        ("nozzle_diameter", "%g" % printer.nozzle),
        ("gcode_flavor", printer.gcode_flavor),
        ("retraction_length", "%g" % float(sug.get("retraction_length", 0.8))),
        ("retraction_speed", "%g" % float(sug.get("retraction_speed", 35))),
        ("machine_start_gcode", start),
        ("machine_end_gcode", printer.end_gcode),
    ]
    values = {
        "printer_settings_id": pname,
        "printer_technology": "FFF",
        "printable_area": shown[0][1].split(","),
        "printable_height": shown[1][1],
        "nozzle_diameter": [shown[2][1]],
        "gcode_flavor": printer.gcode_flavor,
        "retraction_length": [shown[4][1]],
        "retraction_speed": [shown[5][1]],
        "deretraction_speed": [shown[5][1]],
        "machine_start_gcode": start,
        "machine_end_gcode": printer.end_gcode,
    }
    # extrusion as the start G-code sets it (OrcaSlicer's default is relative, which needs a reset per layer)
    relative = "M83" in start and "M82" not in start.split("M83")[-1]
    values["use_relative_e_distances"] = "1" if relative else "0"
    if relative:
        values["layer_change_gcode"] = "G92 E0"
    shown.append(("use_relative_e_distances", values["use_relative_e_distances"]))
    parts = [
        _part(
            "orcaslicer",
            "printer",
            "%s-orcaslicer-printer.json" % re.sub(r"[^a-z0-9]+", "-", printer.name.lower()),
            _orca_json("machine", pname, values),
            [(k, v if not k.endswith("_gcode") else "%d lines" % len(v.splitlines())) for k, v in shown],
            [],
            "The printer's bed, height, nozzle and start and end G-code as this app prints its tests; the"
            " calibrated retraction is in the filament (it overrides these).",
        )
    ]
    pr_vals = dict(ORCA_PROCESS_BASE)
    changed = []
    for k, v in cal.items():
        if k in ORCA_PROCESS_KEYS and _num(v) is not None:
            pr_vals[k] = _num(v)
            changed.append((k, v))
    parts.append(
        _part(
            "orcaslicer",
            "process",
            "%s-orcaslicer-process.json" % base,
            _orca_json("process", "0.20mm %s" % title, {"print_settings_id": "0.20mm %s" % title, **pr_vals}),
            list(pr_vals.items()),
            changed,
            "A plain 0.2 mm process; other settings keep OrcaSlicer's defaults.",
        )
    )
    name, content, info = profiles.build(project, settings, printer, "orcaslicer")
    by_hand = [s for s in info["set_by_hand"] if s["name"] not in ORCA_PROCESS_KEYS]
    parts.append(
        _part(
            "orcaslicer",
            "filament",
            name.replace("-orcaslicer.json", "-orcaslicer-filament.json"),
            content,
            list(info["values"].items()),
            [(k, v) for k, v in cal.items() if k not in ORCA_PROCESS_KEYS],
            ("Set by hand: " + "; ".join("%s = %s" % (s["name"], s["value"]) for s in by_hand)) if by_hand else "",
        )
    )
    return parts


def parts(project, settings, printer, program) -> list[dict]:
    if program not in PARTS:
        raise ValueError("unknown slicer %r; one of %s" % (program, ", ".join(PARTS)))
    return {"cura": cura, "prusaslicer": prusaslicer, "orcaslicer": orcaslicer}[program](project, settings, printer)
