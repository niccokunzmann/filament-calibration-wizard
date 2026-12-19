# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Step 1 of `make guides`: build the test models with their suggested parameters (STL only) and
write the list of pictures to render (build/guides/spec.json). Run with the app's venv."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "build/guides")
os.environ.setdefault("FCW_DATA", str(OUT / "data"))

from fcwizard import printers, runner  # noqa: E402
from fcwizard import steps as S  # noqa: E402

pr = printers.register_all()["anycubic-vyper"]
project = {"id": "guides", "name": "PLA", "type": "PLA", "printer": pr.id, "steps": {}}
ctx = runner.context(project, pr)
spec = {}
for st in S.STEPS:
    if not st.tool:
        continue
    params = runner.clean_params(st, {}, ctx)
    stl = runner.preview(project, pr, st, params)
    spec[st.id] = {"stl": str(stl.resolve()), "levels": st.levels(params) if st.levels else None, "params": params}
    print("model", st.id, stl.stat().st_size, "bytes", flush=True)
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "spec.json").write_text(json.dumps(spec, indent=1))
print("wrote", OUT / "spec.json")
