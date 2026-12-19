# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Run one filament-calibrator tool with this app's printers registered.

python -m fcwizard.run_tool temp_cli --start-temp 230 ...   (the tool's own options)
python -m fcwizard.run_tool --preview temp_cli ...          only the 3D model (STL), no slicing"""

import importlib
import sys

from fcwizard import printers


class _ModelDone(Exception):
    """Raised instead of slicing in preview mode: the STL has been written by then."""


def _stop(*_a, **_k):
    raise _ModelDone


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
