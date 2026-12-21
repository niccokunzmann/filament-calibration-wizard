# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Test parts that filament-calibrator does not have, built with CadQuery.

python -m fcwizard.parts press_fit out.stl keepout.json '{"slot_width": 10, "low": -0.3, "high": 0.7, "center": 0.2}'
python -m fcwizard.parts peg_fit out.stl keepout.json '{"hole": 8, "gaps": [0.1, 0.15, 0.2, 0.25, 0.3]}'

Press fit (stage 1): a block with a tapered slot (a long triangle, open at the front, closed at the back,
with a floor, so it cannot bend open) and a wedge with the same taper. Push the wedge in by hand until it
is firm and read the scale on its top where it meets the block's front edge:

    reading = how much smaller (mm, the width: both sides together) a peg must be drawn than its hole
              so that the printed parts just fit; negative: the peg may be drawn bigger (unlikely)

The scale runs from low to high; its middle (center) is the gap the holes-and-pegs test predicts.
The taper is 1:20 per side (2.86 deg): the wedge's width changes 0.1 mm for every 1 mm it goes in, so
each small mark (1 mm of travel) is 0.1 mm of gap. Across the slanted wall the gap is cos(2.86 deg) =
0.9988 of that: 0.0012 mm less per 1 mm, far below what a printer makes, so the reading is the gap.

Peg fit (stage 2): a block with a round hole from the top and one from the side, and pegs drawn
smaller than the hole by the given gaps, each standing on a tab with its gap on it. The peg that goes in
firmly by hand gives the gap a design needs.
Every layer of the block is one piece, so the nozzle need not cross the slot; the keep-out area
(the slot, shrunk by 0.3 mm) lets the safety check make sure no travel move does.
"""

from __future__ import annotations

import json
import math
import sys

import cadquery as cq

TAPER = 0.05  # per side: the half width shrinks 0.05 mm per mm, the width 0.1 mm per mm
SLOT_LENGTH, END_WALL = 31.0, 3.0
RAIL, FLOOR, TOP = 5.0, 1.6, 7.6  # side walls, floor (8 layers of 0.2 mm), block height
BELOW_TOP = 1.0  # the wedge in the slot stays this far below the block's top (the scale is read in the slot)
WEDGE_HEIGHT = TOP - FLOOR - BELOW_TOP  # 5.0
INSIDE_MIN = 10.0  # mm of the wedge in the slot at the highest reading
GROOVE = 1.0  # depth of the engraved marks and numbers (shallower ones are hard to see)
SEG = {
    "0": "abcdef",
    "1": "bc",
    "2": "abged",
    "3": "abgcd",
    "4": "fgbc",
    "5": "afgcd",
    "6": "afgedc",
    "7": "abc",
    "8": "abcdefg",
    "9": "abcdfg",
    "-": "g",
}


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
        elif ch == ".":
            parts = [(x, y, st, st)]
            x += st + gap
            for px, py, dx, dy in parts:
                b = box(px, py, z, dx, dy, depth)
                out = b if out is None else out.union(b)
            continue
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


def text_width(txt, w=2.0, gap=0.5, st=0.7):
    n = len(txt.replace(".", ""))
    dots = txt.count(".")
    return n * w + dots * st + gap * (len(txt) - 1)


def gap_text(v: float) -> str:
    """0.25 -> "0.25", 0.2 -> "0.2", -0.1 -> "-0.1"."""
    t = "%.2f" % v
    t = t.rstrip("0").rstrip(".") if "." in t else t
    return "0" if t in ("-0", "") else t


def press_fit_layout(slot_width=10.0, low=-0.3, high=0.7):
    """Where the wedge's ends are (in its own x, where the scale's reading r is at x = r / (2 TAPER))."""
    low, high = float(low), float(high)
    if not 0.3 <= high - low <= 1.6:
        raise ValueError("the scale must span 0.3 to 1.6 mm (it is %.2f mm)" % (high - low))
    xf = high / (2 * TAPER) + INSIDE_MIN  # at the highest reading this much of the wedge is in the slot
    xb = min(low / (2 * TAPER) - 3.0, xf - 25.0)  # a handle behind the lowest mark
    return {"wedge_back": xb, "wedge_front": xf, "low": low, "high": high, "slot_width": float(slot_width)}


def press_fit(slot_width: float = 10.0, low: float = -0.3, high: float = 0.7, center: float | None = None):
    """(block + wedge as one CadQuery solid, keep-out dict in model coordinates, report)."""
    w0 = float(slot_width)
    lay = press_fit_layout(w0, low, high)
    low, high = lay["low"], lay["high"]

    def hw(x):
        return w0 / 2 - TAPER * x

    lb, bw = SLOT_LENGTH + END_WALL, w0 + 2 * RAIL
    block = box(0, -bw / 2, 0, lb, bw, TOP)
    block = block.cut(
        prism([(-1, hw(-1)), (SLOT_LENGTH, hw(SLOT_LENGTH)), (SLOT_LENGTH, -hw(SLOT_LENGTH)), (-1, -hw(-1))], FLOOR, TOP)
    )
    block = block.cut(box(12.0, -1.5, -1, 12.0, 3.0, FLOOR + 2))  # push the wedge out from below

    xb, xf = lay["wedge_back"], lay["wedge_front"]
    wedge = prism([(xb, hw(xb)), (xf, hw(xf)), (xf, -hw(xf)), (xb, -hw(xb))], 0, WEDGE_HEIGHT)
    wedge = wedge.edges("<Z").chamfer(0.5)  # no elephant foot
    cuts = None
    mid = (low + high) / 2 if center is None else float(center)
    k0, k1 = math.ceil(low * 10 - 1e-6), math.floor(high * 10 + 1e-6)
    for k in range(k0, k1 + 1):  # reading r = k / 10 mm: the block's front (x = 0) meets the wedge at x = r / (2 TAPER)
        x = (k / 10) / (2 * TAPER)
        length = 3.0 if k % 5 == 0 else 1.8
        c = box(x - 0.25, hw(x) - length, WEDGE_HEIGHT - GROOVE, 0.5, length + 0.5, 1)
        cuts = c if cuts is None else cuts.union(c)
    x = mid / (2 * TAPER)  # the expected gap: the longest mark
    cuts = cuts.union(box(x - 0.3, hw(x) - 4.0, WEDGE_HEIGHT - GROOVE, 0.6, 4.5, 1))
    # the middle (expected gap) big, on the side away from the marks
    big = dict(h=4.0, w=2.5, st=0.9, gap=0.6)
    txt = gap_text(mid)
    tw = text_width(txt, big["w"], big["gap"], big["st"])
    x = mid / (2 * TAPER)
    x0 = min(max(x - tw / 2, xb + 0.8), xf - tw - 0.8)
    cuts = cuts.union(text7(txt, x0, -hw(x0) + 0.6, WEDGE_HEIGHT - GROOVE, 1, **big))
    mid_span = (x0, x0 + tw)
    # the ends small, below the marks: the lowest to the left of its mark, the highest to the right
    small = dict(h=2.8, w=1.7, st=0.7, gap=0.4)
    for r, side in ((low, -1), (high, 1)):
        txt = gap_text(r)
        tw = text_width(txt, small["w"], small["gap"], small["st"])
        x = r / (2 * TAPER)
        x0 = x - tw - 0.4 if side < 0 else x + 0.4
        x0 = min(max(x0, xb + 0.6), xf - tw - 0.6)
        if x0 < mid_span[1] + 0.6 and mid_span[0] < x0 + tw + 0.6:
            y0 = max(-hw(x0) + 0.5, hw(x0) - 3.3 - small["h"])
            if y0 < -hw(x0) + 0.6 + big["h"] + 0.4:  # would touch the middle label
                continue
        y0 = max(-hw(x0) + 0.5, hw(x0) - 3.3 - small["h"])
        cuts = cuts.union(text7(txt, x0, y0, WEDGE_HEIGHT - GROOVE, 1, **small))
    wedge = wedge.cut(cuts).translate((lb + 5.0 - xb, 0, 0))  # printed behind the closed end

    keep = {
        "note": "the slot of the press-fit block, shrunk by 0.3 mm: no travel may cross it above the floor",
        "z_min": FLOOR + 0.05,  # the floor's last layer is printed at z = FLOOR
        # 0.3 mm inside the slot's walls; 1.0 mm inside the opening, where the slicer may travel along the
        # front face from one rail to the other (on the inner side of the outer wall line, about 0.6 mm in)
        "polygon": [
            [1.0, hw(1.0) - 0.3],
            [SLOT_LENGTH - 0.3, hw(SLOT_LENGTH - 0.3) - 0.3],
            [SLOT_LENGTH - 0.3, -hw(SLOT_LENGTH - 0.3) + 0.3],
            [1.0, -hw(1.0) + 0.3],
        ],
    }
    report = {
        "slot_entry_mm": w0,
        "taper_per_side": TAPER,
        "reading_range_mm": [low, high],
        "center_mm": mid,
        "block_mm": [lb, bw, TOP],
        "wedge_back": xb,
    }
    return block.union(wedge), keep, report


PEG_LENGTH, TAB_T = 10.0, 1.2  # pegs stand on a tab (a handle) with their gap on it
# The gap on each tab, as large as the tab allows: 6 mm high (2.3 times the first version's 2.6 mm).
LABEL = dict(h=6.0, w=3.4, st=1.0, gap=0.7)
LABEL_RAISE = 0.6  # the numbers stand this high on the tab
TAB_MIN = (13.0, 17.0)


def tab_size(d: float, gaps=()) -> tuple[float, float]:
    """A tab is wide enough for its peg and its widest number, and deep enough for the number in
    front of the peg: 1 mm edge, the number, 1 mm, the peg (at most the hole), 1.5 mm edge."""
    widest = max((text_width(gap_text(float(g)), LABEL["w"], LABEL["gap"], LABEL["st"]) for g in gaps), default=0.0)
    return (
        round(max(TAB_MIN[0], d + 3.0, widest + 2.0), 2),
        round(max(TAB_MIN[1], 1.0 + LABEL["h"] + 1.0 + d + 1.5), 2),
    )


def peg_fit_layout(d: float, gaps=()) -> dict:
    """Where things are in the peg-fit part (model coordinates; the pictures use it too)."""
    wall = 3.0
    bx = 2 * d + 3 * wall
    tab = tab_size(d, gaps)
    return {
        "hole": d,
        "block": [bx, d + 2 * wall, d + 2 * wall],
        "top_x": wall + d / 2,  # the hole from the top, through Z at y = 0
        "side_x": 2 * wall + 1.5 * d,  # the hole from the side, along Y at mid height
        "first_tab_x": bx + 4.0,
        "pitch": tab[0] + 2.0,
        "tab": list(tab),
        "tab_t": TAB_T,
        "peg_length": PEG_LENGTH,
        "peg_y_from_tab_back": 1.5,  # the peg's edge is this far from the tab's back edge (+Y)
    }


def peg_fit(hole: float = 8.0, gaps=(0.1, 0.15, 0.2, 0.25, 0.3)):
    """Stage 2: a block with a hole from the top and one from the side, and one peg per gap.

    Peg diameter = hole - gap. The block's hole from the top goes through (push the peg out from
    below); the side hole runs through along Y, at mid height, round (it bridges at its top: fine up
    to about 12 mm)."""
    d = float(hole)
    if not 4.0 <= d <= 12.0:
        raise ValueError("hole: 4 to 12 mm")
    gaps = [float(g) for g in gaps]
    if not 1 <= len(gaps) <= 9 or any(not -0.5 <= g <= 1.5 for g in gaps):
        raise ValueError("1 to 9 gaps of -0.5 to 1.5 mm")
    lay = peg_fit_layout(d, gaps)
    tw, td = lay["tab"]
    bx, by, bz = lay["block"]
    xt, xs = lay["top_x"], lay["side_x"]
    block = box(0, -by / 2, 0, bx, by, bz)
    top = cq.Workplane("XY").circle(d / 2).extrude(bz + 2).translate((xt, 0, -1))
    side = cq.Workplane("XZ").circle(d / 2).extrude(by + 2, both=True).translate((xs, 0, bz / 2))
    block = block.cut(top).cut(side)
    # no elephant foot at the bottom of the top hole
    block = block.cut(cq.Workplane("XY").circle(d / 2 + 0.5).workplane(offset=0.5).circle(d / 2).loft().translate((xt, 0, 0)))
    out = block
    x = lay["first_tab_x"]
    for g in gaps:
        pd = d - g
        tab = box(x, -td / 2, 0, tw, td, TAB_T)
        peg = (
            cq.Workplane("XY")
            .circle(pd / 2)
            .extrude(PEG_LENGTH)
            .faces(">Z")
            .edges()
            .chamfer(0.5)
            .translate((x + tw / 2, td / 2 - pd / 2 - lay["peg_y_from_tab_back"], TAB_T))
        )
        txt = gap_text(g)
        width = text_width(txt, LABEL["w"], LABEL["gap"], LABEL["st"])
        lab = text7(txt, x + tw / 2 - width / 2, -td / 2 + 1.0, TAB_T, LABEL_RAISE, **LABEL)
        out = out.union(tab).union(peg).union(lab)
        x += lay["pitch"]
    report = {"hole_mm": d, "gaps_mm": gaps, "peg_diameters_mm": [round(d - g, 3) for g in gaps], "block_mm": [bx, by, bz]}
    return out, None, report


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[0] not in ("press_fit", "peg_fit"):
        print(__doc__, file=sys.stderr)
        return 2
    opts = json.loads(argv[3]) if len(argv) > 3 else {}
    if argv[0] == "press_fit":
        solid, keep, report = press_fit(**opts)
    else:
        solid, keep, report = peg_fit(**opts)
    cq.exporters.export(solid, argv[1], tolerance=0.01, angularTolerance=0.1)
    with open(argv[2], "w") as f:
        json.dump(keep, f, indent=1)
    print("REPORT", json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
