# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Step 3 of `make guides`: put the numbers and labels on the rendered pictures and save the JPGs
the app shows (src/fcwizard/static/guides/). Numbers match the numbered input fields (Field.mark).

python tools/guides/compose.py build/guides src/fcwizard/static/guides"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SRC, DST = Path(sys.argv[1]), Path(sys.argv[2])
PAPER = (246, 241, 233)
ACCENT = (138, 90, 43)
OK = (46, 125, 50)
BAD = (198, 40, 40)
INK = (43, 34, 24)


def font(size, bold=True):
    name = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold" if bold else "sans"], capture_output=True, text=True).stdout
    return ImageFont.truetype(name or "DejaVuSans-Bold.ttf", size)


F_NUM, F_TAG = font(22), font(17)


def badge(d, xy, text):
    x, y = xy
    r = 15 if len(text) == 1 else 19
    d.ellipse((x - r, y - r, x + r, y + r), fill=ACCENT, outline="white", width=3)
    d.text((x, y), text, font=F_NUM, fill="white", anchor="mm")


def pill(d, xy, text, color, to=None):
    x, y = xy
    if to:
        d.line((x, y, to[0], to[1]), fill=color, width=3)
        d.ellipse((to[0] - 5, to[1] - 5, to[0] + 5, to[1] + 5), fill=color)
    w = d.textlength(text, font=F_TAG)
    box = (x - w / 2 - 10, y - 15, x + w / 2 + 10, y + 15)
    d.rounded_rectangle(box, 14, fill=color)
    d.text((x, y), text, font=F_TAG, fill="white", anchor="mm")


def clamp(xy, w, h, m=70):
    return (min(max(xy[0], m), w - m), min(max(xy[1], 24), h - 24))


# image -> list of (anchor, kind, text, offset): kind num = numbered mark, ok/bad/tag = label
MARKS = {
    "diameter-places": [("p%d" % i, "num", str(i), None) for i in range(1, 6)],
    "diameter": [("reading", "caption", "Read the value on the display: here 1.75 mm", None)],
    "esteps-mark": [
        ("mark", "num", "A", (-60, 0)),
        ("mark", "tag", "mark at 120 mm", (150, 0)),
        ("entry", "tag", "extruder entry", (150, 0)),
    ],
    "esteps-measure": [
        ("reading", "num", "B", (-90, 0)),
        ("entry", "tag", "extruder entry", (160, 20)),
        ("reading", "caption", "B: from the extruder entry to the mark, here 20.0 mm", None),
    ],
    "em-walls": [("s%d" % i, "num", str(i), None) for i in range(1, 5)]
    + [("reading", "caption", "Across the wall, in the middle of each side: here side 2, 0.45 mm", None)],
    "shrinkage": [
        ("X", "num", "X", None),
        ("Y", "num", "Y", None),
        ("Z", "num", "Z", None),
        ("reading", "caption", "Each arm from end to end: here X, {x:.1f} mm", None),
    ],
    "tolerance-holes": [("h%d" % i, "num", str(i), None) for i in range(1, 7)]
    + [("reading", "caption", "Holes: the small upper jaws inside the hole, here hole 4", None)],
    "tolerance-pegs": [("p%d" % i, "num", str(i), None) for i in range(1, 7)]
    + [("reading", "caption", "Pegs: the big lower jaws around the peg, here peg 4", None)],
    "press-fit": [
        ("mark", "ok", "read here: 0.2", (-150, 70)),
        ("edge", "tag", "front edge of the block", (-120, -80)),
        ("mark", "caption", "Read at the block's edge: here 0.2 mm (marks: 0.1 mm)", None),
    ],
    "peg-fit": [
        ("top", "ok", "from the top: gap on the tab", (-130, -70)),
        ("side", "tag", "from the side", (150, 70)),
        ("top", "caption", "The peg that holds: its gap is on its tab", None),
    ],
    "temperature-best": [
        ("best", "ok", "best level", (140, 0)),
        ("bad0", "bad", "too hot: strings", (-150, 0)),
        ("bad1", "bad", "too cold: rough, weak", (-170, 0)),
    ],
    "retraction-best": [("best", "ok", "first level without strings", (120, -60))],
    "retraction_speed-best": [("best", "ok", "slowest speed without strings", (120, -60))],
    "volumetric_flow-best": [("best", "ok", "last good level", (130, -40)), ("bad0", "bad", "first with gaps", (-140, -50))],
    "cooling-best": [("best", "ok", "lowest fan with clean overhangs", (110, -70))],
    "linear_advance-best": [("best", "ok", "sharpest corners", (130, -50))],
    "overhang-best": [("best", "ok", "steepest clean angle", (0, -80))],
    "bridging-best": [("best", "ok", "longest flat bridge", (0, -80))],
}


def main():
    DST.mkdir(parents=True, exist_ok=True)
    for name, marks in MARKS.items():
        if not (SRC / (name + ".json")).exists():  # not rendered (make guides STEPS=...)
            continue
        meta = json.loads((SRC / (name + ".json")).read_text())
        im = Image.open(SRC / (name + ".png")).convert("RGBA")
        bg = Image.new("RGBA", im.size, PAPER + (255,))
        bg.alpha_composite(im)
        d = ImageDraw.Draw(bg)
        w, h = bg.size
        notes = meta["notes"]
        if name in ("overhang-best", "bridging-best"):  # the value of each part under it
            unit = "°" if name.startswith("overhang") else " mm"
            for i, v in enumerate(notes["levels"][: notes["parts"]]):
                p = meta["anchors"].get("part%d" % i)
                if p:
                    d.text(
                        clamp((p[0], p[1] + 18), w, h, 20),
                        "%g%s" % (v, unit),
                        font=F_TAG,
                        fill=OK if i == notes["best"] else INK,
                        anchor="mm",
                    )
        for key, kind, text, off in marks:
            if key not in meta["anchors"]:
                continue
            at = meta["anchors"][key]
            if kind == "caption":  # at the bottom, so it never covers the caliper's display
                if "{" in text:  # values of this model, e.g. the arm length
                    text = text.format(x=(notes.get("size") or [0])[0])
                pill(d, (w / 2, h - 26), text, INK)
                continue
            if kind == "num":
                pos = clamp((at[0] + off[0], at[1] + off[1]) if off else at, w, h, 20)
                if off:
                    d.line((pos[0], pos[1], at[0], at[1]), fill=ACCENT, width=3)
                badge(d, pos, text)
            else:
                pos = clamp((at[0] + off[0], at[1] + off[1]), w, h, 100 + len(text) * 4)
                pill(d, pos, text, {"ok": OK, "bad": BAD, "tag": INK}[kind], to=at)
        bg.convert("RGB").save(DST / (name + ".jpg"), quality=84, optimize=True)
        print("wrote", DST / (name + ".jpg"))


main()
