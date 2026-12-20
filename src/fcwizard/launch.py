# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Start a slicer with the calibration's files. Commands come from the app's settings (changed only by the
person, never by an AI agent) or are found on the computer; they run without a shell (no pipes, no
substitution), with the saved files as arguments. In the Flatpak a program of the computer is started
through flatpak-spawn --host (the person's own programs, like the desktop's app menu does)."""

from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

PROGRAMS = {
    "cura": {
        "program": "Cura",
        "candidates": ["flatpak run com.ultimaker.cura", "cura", "UltiMaker-Cura", "ultimaker-cura"],
        "args": "",
        "after": "Cura cannot take profiles on its command line: import the files (saved in Downloads) as the table says.",
    },
    "prusaslicer": {
        "program": "PrusaSlicer",
        "candidates": ["prusa-slicer", "PrusaSlicer", "flatpak run com.prusa3d.PrusaSlicer"],
        "args": "--load {printer} --load {print} --load {filament}",
        "after": "PrusaSlicer opens with the printer, print and filament settings loaded.",
    },
    "orcaslicer": {
        "program": "OrcaSlicer",
        "candidates": ["flatpak run com.orcaslicer.OrcaSlicer", "orca-slicer", "OrcaSlicer"],
        "args": "",
        "after": "Import the filament file (saved in Downloads) as the table says.",
    },
}
PLACEHOLDERS = ("{printer}", "{print}", "{filament}", "{material}")


def in_flatpak() -> bool:
    return Path("/.flatpak-info").exists()


def _host(argv: list[str]) -> list[str]:
    return ["flatpak-spawn", "--host", *argv] if in_flatpak() else argv


def _quiet(argv: list[str], timeout: float = 10) -> bool:
    try:
        return subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def available(command: str) -> bool:
    """Is the program of this command on the computer?"""
    try:
        argv = shlex.split(command)
    except ValueError:
        return False
    if not argv:
        return False
    if argv[:2] == ["flatpak", "run"] and len(argv) > 2:
        app = next((a for a in argv[2:] if not a.startswith("-")), "")
        return bool(app) and _quiet(_host(["flatpak", "info", app]))
    if in_flatpak():
        return _quiet(_host(["which", argv[0]]))
    return shutil.which(argv[0]) is not None


def detect(slicer: str) -> str:
    """The first of the usual commands whose program is on the computer ('' if none)."""
    for c in PROGRAMS[slicer]["candidates"]:
        if available(c):
            return c
    return ""


def argv(command: str, slicer: str, files: dict[str, str]) -> list[str]:
    """The program and its arguments; {printer} {print} {filament} {material} become the saved files."""
    words = shlex.split(command)
    if not any(p in command for p in PLACEHOLDERS) and PROGRAMS[slicer]["args"]:
        words += shlex.split(PROGRAMS[slicer]["args"])
    out = []
    for w in words:
        for k, v in files.items():
            w = w.replace("{%s}" % k, v)
        if any(p in w for p in PLACEHOLDERS):
            continue  # a file this program does not have (e.g. Cura's {filament})
        out.append(w)
    return out


def start(command_argv: list[str]) -> list[str]:
    """Start the program in the background (not waiting for it); the argv as run."""
    run = _host(command_argv)
    subprocess.Popen(run, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return run
