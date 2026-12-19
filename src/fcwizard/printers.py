# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Printer profiles (YAML) and their registration in filament-calibrator / gcode-lib.

filament-calibrator knows Prusa printers only. A profile adds a printer to gcode-lib's presets
(bed size, temperature limits, start and end G-code) under its fc_name, so every calibration tool
can slice for it, and makes the pressure-advance tools write Marlin's M900 (Linear Advance)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

HERE = Path(__file__).parent
PROFILE_DIR = HERE / "printers"


@dataclass
class Printer:
    id: str
    name: str
    fc_name: str
    audit_printer: str
    bed_x: float
    bed_y: float
    max_z: float
    max_nozzle_temp: float
    max_bed_temp: float
    nozzle: float = 0.4
    extruder: str = "bowden"
    gcode_flavor: str = "marlin2"
    linear_advance: bool | str = "unknown"  # True, False or "unknown"
    firmware_retraction: bool = False  # G10/G11 + M207; False: the wizard rewrites them into G1 E moves
    max_retraction_mm: float = 10.0
    tested: bool = False  # test prints printed and checked on this printer
    firmware: str = "Marlin"
    max_speed: float = 200.0  # mm/s, for the safety check
    max_volumetric: float = 15.0  # mm³/s, for the safety check
    suggest: dict = field(default_factory=dict)
    notes: str = ""
    start_gcode: str = ""
    end_gcode: str = ""

    @property
    def bed_center(self) -> str:
        return "%d,%d" % (self.bed_x // 2, self.bed_y // 2)

    def start_python(self) -> str:
        """Start G-code as a gcode-lib template (str.format placeholders)."""
        return _escape_braces(self.start_gcode, ("bed_temp", "hotend_temp"))

    def end_python(self) -> str:
        return _escape_braces(self.end_gcode, ())

    def start_prusaslicer(self) -> str:
        """Start G-code with PrusaSlicer placeholders."""
        return self.start_gcode.replace("{bed_temp}", "[first_layer_bed_temperature]").replace(
            "{hotend_temp}", "[first_layer_temperature]"
        )

    def end_prusaslicer(self) -> str:
        return self.end_gcode

    def public(self) -> dict:
        d = {
            k: getattr(self, k)
            for k in (
                "id",
                "name",
                "bed_x",
                "bed_y",
                "max_z",
                "max_nozzle_temp",
                "max_bed_temp",
                "nozzle",
                "extruder",
                "linear_advance",
                "max_retraction_mm",
                "tested",
                "firmware",
                "suggest",
                "notes",
            )
        }
        return d


def _escape_braces(text: str, keep: tuple) -> str:
    """Escape { } for str.format, except the given placeholders."""
    out = text.replace("{", "{{").replace("}", "}}")
    for k in keep:
        out = out.replace("{{%s}}" % k, "{%s}" % k)
    return out


def profile_dirs() -> list[Path]:
    dirs = [PROFILE_DIR]
    data = os.environ.get("FCW_DATA")
    if data and (Path(data) / "printers").is_dir():
        dirs.append(Path(data) / "printers")
    return dirs


def load_printers() -> dict[str, Printer]:
    printers = {}
    for d in profile_dirs():
        for f in sorted(d.glob("*.yaml")):
            raw = yaml.safe_load(f.read_text()) or {}
            p = Printer(**raw)
            printers[p.id] = p
    return printers


_registered: set[str] = set()


def register(printer: Printer) -> None:
    """Make the printer known to gcode-lib and filament-calibrator (idempotent)."""
    import gcode_lib as gl
    from gcode_lib import _presets

    if printer.fc_name in _registered:
        return
    preset = {
        "bed_x": float(printer.bed_x),
        "bed_y": float(printer.bed_y),
        "max_z": float(printer.max_z),
        "max_nozzle_temp": float(printer.max_nozzle_temp),
        "max_bed_temp": float(printer.max_bed_temp),
    }
    _presets.PRINTER_PRESETS[printer.fc_name] = preset
    gl.PRINTER_PRESETS[printer.fc_name] = preset
    _presets._PRINTER_GCODE_TEMPLATES[printer.fc_name] = _presets.PrinterGCode(
        start=printer.start_python(), end=printer.end_python()
    )
    if printer.fc_name not in _presets.KNOWN_PRINTERS:
        _presets.KNOWN_PRINTERS = tuple(_presets.KNOWN_PRINTERS) + (printer.fc_name,)
        gl.KNOWN_PRINTERS = _presets.KNOWN_PRINTERS
    _patch_pressure_advance()
    _register_audit(printer)
    _registered.add(printer.fc_name)


def _register_audit(printer: Printer) -> None:
    """The safety check (gcode-audit) needs the printer's build volume and limits, from this profile."""
    from gcode_audit import lint

    lint.PRINTERS.setdefault(
        printer.audit_printer,
        dict(
            name=printer.name,
            x=float(printer.bed_x),
            y=float(printer.bed_y),
            z=float(printer.max_z),
            nozzle=float(printer.nozzle),
            nozzle_max=float(printer.max_nozzle_temp),
            bed_max=float(printer.max_bed_temp),
            max_speed=float(printer.max_speed),
            max_volumetric=float(printer.max_volumetric),
        ),
    )


_MARLIN = set()


def _patch_pressure_advance() -> None:
    """Marlin printers set Linear Advance with M900 K (Prusa uses M572 S)."""
    from filament_calibrator import pa_insert

    for p in load_printers().values():
        if p.gcode_flavor.startswith("marlin"):
            _MARLIN.add(p.fc_name.upper())
    if getattr(pa_insert.pa_command, "_fcw", False):
        return
    original = pa_insert.pa_command

    def pa_command(pa_value: float, printer: str = "COREONE") -> str:
        if printer.upper() in _MARLIN:
            return "M900 K%.4f ; linear advance calibration level" % pa_value
        return original(pa_value, printer)

    pa_command._fcw = True
    pa_insert.pa_command = pa_command


def register_all() -> dict[str, Printer]:
    printers = load_printers()
    for p in printers.values():
        register(p)
    return printers
