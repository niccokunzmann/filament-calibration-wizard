# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Run one filament-calibrator tool with this app's printers registered.

python -m fcwizard.run_tool temp_cli --start-temp 230 ...   (the tool's own options)
python -m fcwizard.run_tool --preview temp_cli ...          only the 3D model (STL), no slicing"""

import dataclasses
import importlib
import json
import os
import sys

from fcwizard import printers


class _ModelDone(Exception):
    """Raised instead of slicing in preview mode: the STL has been written by then."""


def _stop(*_a, **_k):
    raise _ModelDone


def _apply_model(mod, spec: dict) -> None:
    """Smaller test models: change fields of the model config and constants of the model module."""
    for name, value in (spec.get("constants") or {}).items():
        module, const = name.rsplit(".", 1)
        m = importlib.import_module("filament_calibrator." + module)
        if not hasattr(m, const):
            raise SystemExit("unknown model constant %s" % name)
        setattr(m, const, value)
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
