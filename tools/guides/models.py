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

from fcwizard import parts, printers, runner  # noqa: E402
from fcwizard import steps as S  # noqa: E402

pr = printers.register_all()["anycubic-vyper"]
project = {"id": "guides", "name": "PLA", "type": "PLA", "printer": pr.id, "steps": {}}
ctx = runner.context(project, pr)
ONLY = [s for s in os.environ.get("STEPS", "").split(",") if s]  # make guides STEPS=a,b
spec = {"_only": ONLY} if ONLY else {}
for st in S.STEPS:
    if not (st.tool or st.own) or (ONLY and st.id not in ONLY):
        continue
    params = runner.clean_params(st, {}, ctx)
    stl = runner.preview(project, pr, st, params)
    spec[st.id] = {"stl": str(stl.resolve()), "levels": st.levels(params) if st.levels else None, "params": params}
    if st.own == "press_fit":  # where the parts are on the plate, for putting the wedge into the slot
        spec[st.id]["press"] = {
            "block_length": parts.SLOT_LENGTH + parts.END_WALL,
            "slot_width": float(params["slot_width"]),
            "rail": parts.RAIL,
            "top": parts.TOP,
            "floor": parts.FLOOR,
            "wedge_height": parts.WEDGE_HEIGHT,
            "taper": parts.TAPER,
            "wedge_shift": parts.SLOT_LENGTH
            + parts.END_WALL
            + 5.0
            - parts.press_fit_layout(params["slot_width"], params["scale_min"], params["scale_max"])["wedge_back"],
        }
    if st.own == "peg_fit":  # where the block's holes and the pegs are, for putting two pegs in
        spec[st.id]["pegs"] = dict(parts.peg_fit_layout(float(params["hole"]), st.levels(params)), gaps=st.levels(params))
    print("model", st.id, stl.stat().st_size, "bytes", flush=True)
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "spec.json").write_text(json.dumps(spec, indent=1))
print("wrote", OUT / "spec.json")
