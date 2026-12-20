# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Slicer profiles of a calibration (one filament on one printer): files that PrusaSlicer, Cura and
OrcaSlicer import, with what the steps found. Settings that belong to a print or printer profile
instead of a filament profile are listed in the file (and in the result) to be set by hand."""

from __future__ import annotations

import datetime
import io
import json
import re
import urllib.parse
import zipfile

from . import __version__, slicer_guide
from . import steps as S

SLICERS = {
    "prusaslicer": {
        "program": "PrusaSlicer",
        "ext": ".ini",
        "import": "PrusaSlicer: File > Import > Import Config Bundle..., then pick the filament in the Filament list.",
    },
    "cura": {
        "program": "Cura",
        "ext": ".curaprofile",
        "import": "Cura: Preferences > Configure Cura > Profiles > Import, choose the file, then select the profile"
        " (your printer must be the active printer; set Material > Diameter in the material settings yourself).",
    },
    "orcaslicer": {
        "program": "OrcaSlicer",
        "ext": ".json",
        "import": "OrcaSlicer: File > Import > Import Configs..., then pick the filament in the filament list.",
    },
}

# keys each program keeps in a filament profile (the rest are print or printer settings)
PRUSA_FILAMENT = {
    "filament_diameter",
    "extrusion_multiplier",
    "temperature",
    "start_filament_gcode",
    "filament_max_volumetric_speed",
    "max_fan_speed",
    "filament_shrinkage_compensation_xy",
    "filament_shrinkage_compensation_z",
}
PRUSA_RENAME = {"retract_length": "filament_retract_length", "retract_speed": "filament_retract_speed"}
ORCA_FILAMENT = {
    "filament_diameter",
    "filament_flow_ratio",
    "nozzle_temperature",
    "filament_retraction_length",
    "filament_retraction_speed",
    "filament_max_volumetric_speed",
    "fan_max_speed",
    "pressure_advance",
    "filament_shrink",
    "filament_shrinkage_compensation_z",
}
# Cura: everything that can go into a quality profile (no material_diameter, no start G-code)
CURA_PROFILE = {
    "material_flow",
    "material_print_temperature",
    "retraction_amount",
    "retraction_speed",
    "cool_fan_speed",
    "support_angle",
    "material_shrinkage_percentage_xy",
    "material_shrinkage_percentage_z",
    "hole_xy_offset",
    "xy_offset",
}
CURA_SETTING_VERSION = 27  # Cura 5.x
# Cura's printer definitions where the name is not the app's printer id with _ (checked against the installed Cura 5)
CURA_DEFINITION = {
    "creality-cr-10": "creality_cr10",
    "creality-ender-3": "creality_ender3",
    "creality-ender-3-s1": "creality_ender3s1",
    "creality-ender-3-v2": "creality_ender3",  # Cura has no plain Ender-3 V2; the Ender-3 is the same size
    "creality-ender-5": "creality_ender5",
}
KEEP_PERCENT = {"filament_shrinkage_compensation_xy", "filament_shrinkage_compensation_z", "filament_shrink"}


def _number(text: str, keep_percent: bool = False) -> str | None:
    m = re.match(r"\s*(-?\d+(?:\.\d+)?)", str(text))
    if not m:
        return None
    return m.group(1) + ("%" if keep_percent else "")


def _values(settings: dict, printer, program: str) -> tuple[dict, list]:
    """(values for the profile, [(name, value) to set by hand])."""
    found = slicer_guide.slicer_values(settings, printer, program)
    vals, by_hand = {}, []
    for name, value in found.items():
        if program == "prusaslicer":
            name = PRUSA_RENAME.get(name, name)
            ok = name in PRUSA_FILAMENT or name in PRUSA_RENAME.values()
        elif program == "orcaslicer":
            ok = name in ORCA_FILAMENT
        else:
            ok = name in CURA_PROFILE
        if name in ("start_filament_gcode",):
            vals[name] = str(value)
            continue
        num = _number(value, name in KEEP_PERCENT) if ok else None
        if num is None:
            by_hand.append((name, str(value)))
        else:
            vals[name] = num
    return vals, by_hand


def build(project: dict, settings: dict, printer, program: str) -> tuple[str, bytes, dict]:
    """(file name, content, info) of the profile for this calibration in one program."""
    if program not in SLICERS:
        raise ValueError("unknown slicer %r; one of %s" % (program, ", ".join(SLICERS)))
    pre = S.preset({"project": project})
    ftype = str(project.get("type") or "PLA").upper()
    title = "%s on %s" % (project.get("name") or project["id"], getattr(printer, "name", "printer"))
    vals, by_hand = _values(settings, printer, program)
    nozzle = float(_number(settings.get("nozzle_temperature", pre["hotend"])) or pre["hotend"])
    defaults = (
        []
        if "nozzle_temperature" in settings
        else ["nozzle temperature %g °C (%s default)" % (nozzle, project.get("type") or "PLA")]
    )
    bed = int(settings.get("bed_temperature", pre["bed"]))
    stamp = "Made by Filament Calibration %s on %s from the calibration %r." % (
        __version__,
        datetime.date.today().isoformat(),
        project["id"],
    )
    base = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()
    if program == "prusaslicer":
        vals.setdefault("temperature", "%g" % nozzle)
        vals.update(
            filament_type=ftype,
            first_layer_temperature="%g" % (float(vals["temperature"]) + 5),
            bed_temperature=str(bed),
            first_layer_bed_temperature=str(bed),
        )
        lines = ["# " + stamp]
        lines += ["# Set by hand (not filament settings): %s = %s" % kv for kv in by_hand]
        lines.append("[filament:%s]" % title)
        for k, v in vals.items():
            if k == "start_filament_gcode":
                v = json.dumps("; filament start G-code\n" + v)  # PrusaSlicer stores G-code quoted with \n
            lines.append("%s = %s" % (k, v))
        content = ("\n".join(lines) + "\n").encode()
    elif program == "orcaslicer":
        vals.setdefault("nozzle_temperature", "%g" % nozzle)
        doc = {
            "type": "filament",
            "name": title,
            "from": "User",
            "inherits": "",
            "instantiation": "true",
            "filament_settings_id": [title],
            "filament_type": [ftype],
            "nozzle_temperature_initial_layer": ["%g" % (float(vals["nozzle_temperature"]) + 5)],
        }
        # the bed temperature for every plate type (OrcaSlicer uses the one of the plate chosen, Cool Plate at first)
        for plate in ("cool_plate", "eng_plate", "hot_plate", "textured_plate", "supertack_plate", "textured_cool_plate"):
            doc[plate + "_temp"] = [str(bed)]
            doc[plate + "_temp_initial_layer"] = [str(bed)]
        for k, v in vals.items():
            doc[k] = [v]
        if "pressure_advance" in vals:
            doc["enable_pressure_advance"] = ["1"]
        doc["filament_notes"] = [stamp + "".join(" Set by hand: %s = %s." % kv for kv in by_hand)]
        content = json.dumps(doc, indent=4, ensure_ascii=False).encode()
    else:
        vals.setdefault("material_print_temperature", "%g" % nozzle)
        vals.update(
            material_print_temperature_layer_0="%g" % (float(vals["material_print_temperature"]) + 5),
            material_bed_temperature=str(bed),
            material_bed_temperature_layer_0=str(bed),
        )
        definition = CURA_DEFINITION.get(printer.id, printer.id.replace("-", "_"))

        def cfg(position):
            meta = ["type = quality_changes", "quality_type = normal"]
            if position is not None:
                meta += ["intent_category = default", "position = %d" % position]
            meta.append("setting_version = %d" % CURA_SETTING_VERSION)
            body = [
                "[general]",
                "version = 4",
                "name = %s" % title,
                "definition = %s" % definition,
                "",
                "[metadata]",
                *meta,
                "",
                "[values]",
                *["%s = %s" % kv for kv in vals.items()],
                "",
            ]
            return "\n".join(body)

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            gid = urllib.parse.quote(title)
            z.writestr(gid, cfg(None))
            z.writestr(gid + "_extruder_0", cfg(0))
        content = buf.getvalue()
        by_hand = [kv for kv in by_hand] + [
            (k, slicer_guide.slicer_values(settings, printer, "cura")[k])
            for k in ("material_diameter",)
            if k in slicer_guide.slicer_values(settings, printer, "cura")
        ]
    name = "%s-%s%s" % (base, program, SLICERS[program]["ext"])
    info = {
        "slicer": SLICERS[program]["program"],
        "profile": title,
        "file": name,
        "values": vals,
        "set_by_hand": [{"name": k, "value": v} for k, v in dict(by_hand).items()],
        "from_defaults": defaults + ["bed temperature %d °C" % bed],
        "calibrated": sorted(settings),
        "how_to_import": SLICERS[program]["import"],
    }
    return name, content, info
