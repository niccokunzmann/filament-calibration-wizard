# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Run one filament-calibrator tool with this app's printers registered.

python -m fcwizard.run_tool temp_cli --start-temp 230 ...   (the tool's own options)"""

import importlib
import sys

from fcwizard import printers


def main() -> int:
    tool, argv = sys.argv[1], sys.argv[2:]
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
    mod.main(argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
