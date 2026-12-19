# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Test parts that filament-calibrator does not have, built with CadQuery.

python -m fcwizard.parts press_fit out.stl keepout.json [slot_width]

Press fit: a block with a tapered slot (a long triangle, open at the front, closed at the back, with a
floor, so it cannot bend open) and a wedge with the same taper. Push the wedge in by hand until it is
firm and read the scale on its top where it meets the block's front edge:

    reading = the gap (mm, both sides together) a model needs for two parts to just touch
    +1 ... the prints come out too big: give the model 1 mm more gap (0.5 mm per side)
     0 ... the prints are exact (the longest mark)
    -1 ... the prints come out too small: parts may overlap by 1 mm in the model

The taper is 1:20 per side (0.1 mm of width per 1 mm of length), so 0.1 on the scale is 1 mm of travel.
Every layer of the block is one piece, so the nozzle need not cross the slot; the keep-out area
(the slot, shrunk by 0.3 mm) lets the safety check make sure no travel move does.
"""

from __future__ import annotations

import json
import sys

import cadquery as cq

TAPER = 0.05  # per side: the half width shrinks 0.05 mm per mm, the width 0.1 mm per mm
SLOT_LENGTH, END_WALL = 31.0, 3.0
RAIL, FLOOR, TOP = 5.0, 1.6, 5.6  # side walls, floor (8 layers of 0.2 mm), block height
WEDGE_BACK, WEDGE_LENGTH, WEDGE_HEIGHT = -12.0, 30.0, 6.5  # wedge back face at reading 0 (outside the slot)
GROOVE = 0.4  # depth of the engraved scale
SEG = {"0": "abcdef", "1": "bc", "-": "g"}


def box(x, y, z, dx, dy, dz):
    return cq.Workplane("XY").box(dx, dy, dz, centered=False).translate((x, y, z))


def prism(points, z0, h):
    return cq.Workplane("XY").workplane(offset=z0).polyline(points).close().extrude(h)


def text7(txt, x, y, z, depth, h=3.0, w=2.0, st=0.7, gap=0.5):
    """Seven-segment text made of boxes: lower left corner at (x, y), reading along +X."""
    out = None
    for ch in txt:
        parts = []
        if ch == "+":
            parts = [(x, y + h / 2 - st / 2, w, st), (x + w / 2 - st / 2, y + h / 2 - w / 2, st, w)]
        else:
            s = {
                "a": (x, y + h - st, w, st),
                "d": (x, y, w, st),
                "g": (x, y + h / 2 - st / 2, w, st),
                "b": (x + w - st, y + h / 2, st, h / 2),
                "c": (x + w - st, y, st, h / 2),
                "f": (x, y + h / 2, st, h / 2),
                "e": (x, y, st, h / 2),
            }
            parts = [s[c] for c in SEG[ch]]
        for px, py, dx, dy in parts:
            b = box(px, py, z, dx, dy, depth)
            out = b if out is None else out.union(b)
        x += w + gap
    return out


def text_width(txt, w=2.0, gap=0.5):
    return len(txt) * w + gap * (len(txt) - 1)


def press_fit(slot_width: float = 10.0):
    """(block + wedge as one CadQuery solid, keep-out dict in model coordinates, report)."""
    w0 = float(slot_width)

    def hw(x):
        return w0 / 2 - TAPER * x

    lb, bw = SLOT_LENGTH + END_WALL, w0 + 2 * RAIL
    block = box(0, -bw / 2, 0, lb, bw, TOP)
    block = block.cut(
        prism([(-1, hw(-1)), (SLOT_LENGTH, hw(SLOT_LENGTH)), (SLOT_LENGTH, -hw(SLOT_LENGTH)), (-1, -hw(-1))], FLOOR, TOP)
    )
    block = block.cut(box(12.0, -1.5, -1, 12.0, 3.0, FLOOR + 2))  # push the wedge out from below

    xb, xf = WEDGE_BACK, WEDGE_BACK + WEDGE_LENGTH
    wedge = prism([(xb, hw(xb)), (xf, hw(xf)), (xf, -hw(xf)), (xb, -hw(xb))], 0, WEDGE_HEIGHT)
    wedge = wedge.edges("<Z").chamfer(0.5)  # no elephant foot
    cuts = None
    for k in range(-10, 11):  # reading r = k / 10 mm: the block's front (x = 0) meets the wedge at x = r / (2 TAPER)
        x = (k / 10) / (2 * TAPER)
        length = 5.0 if k == 0 else 3.5 if k % 5 == 0 else 2.0
        c = box(x - 0.25, hw(x) - length, WEDGE_HEIGHT - GROOVE, 0.5, length + 0.5, 1)
        cuts = c if cuts is None else cuts.union(c)
    for r, txt in ((1, "+1"), (0, "0"), (-1, "-1")):
        x = r / (2 * TAPER)
        tw = text_width(txt)
        x0 = min(max(x - tw / 2, xb + 0.8), xf - tw - 0.8)
        cuts = cuts.union(text7(txt, x0, -hw(x0) + 1.0, WEDGE_HEIGHT - GROOVE, 1))
    wedge = wedge.cut(cuts).translate((lb + 5.0 - xb, 0, 0))  # printed behind the closed end

    keep = {
        "note": "the slot of the press-fit block, shrunk by 0.3 mm: no travel may cross it above the floor",
        "z_min": FLOOR + 0.05,  # the floor's last layer is printed at z = FLOOR
        # 0.3 mm inside the slot's walls; 0.5 mm inside the opening, where the slicer may travel along the
        # front face from one rail to the other (on the line of the outer wall, not over the slot)
        "polygon": [
            [0.5, hw(0.5) - 0.3],
            [SLOT_LENGTH - 0.3, hw(SLOT_LENGTH - 0.3) - 0.3],
            [SLOT_LENGTH - 0.3, -hw(SLOT_LENGTH - 0.3) + 0.3],
            [0.5, -hw(0.5) + 0.3],
        ],
    }
    report = {"slot_entry_mm": w0, "taper_per_side": TAPER, "reading_range_mm": [-1, 1], "block_mm": [lb, bw, TOP]}
    return block.union(wedge), keep, report


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[0] != "press_fit":
        print(__doc__, file=sys.stderr)
        return 2
    solid, keep, report = press_fit(*(float(a) for a in argv[3:4]))
    cq.exporters.export(solid, argv[1], tolerance=0.01, angularTolerance=0.1)
    with open(argv[2], "w") as f:
        json.dump(keep, f, indent=1)
    print("REPORT", json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
