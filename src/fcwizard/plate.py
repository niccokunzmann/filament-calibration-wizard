# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Several test prints on one plate: print once, measure each part in its own step.

The parts are built as on their own (same settings), placed side by side here (so the positions are
known, also of keep-out areas such as the slot of the press-fit block), merged into one STL and
sliced once with PrusaSlicer."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

GAP = 8.0  # mm between parts
MARGIN = 12.0  # mm from the bed edge (skirt, purge line)
_DT = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])


def read_stl(path) -> np.ndarray:
    """Triangles of a binary or ASCII STL as an (n, 3, 3) float array."""
    data = Path(path).read_bytes()
    if data[:5] == b"solid" and b"facet" in data[:1000]:
        nums = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
        return np.array(nums, dtype=np.float64).reshape(-1, 3, 3)
    n = int.from_bytes(data[80:84], "little")
    if len(data) < 84 + n * 50:
        raise ValueError("%s: not a complete STL" % Path(path).name)
    return np.frombuffer(data, dtype=_DT, count=n, offset=84)["v"].astype(np.float64)


def write_stl(path, tris: np.ndarray) -> None:
    rec = np.zeros(len(tris), dtype=_DT)
    rec["v"] = tris
    a, b = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    nrm = np.cross(a, b)
    length = np.linalg.norm(nrm, axis=1, keepdims=True)
    rec["n"] = np.divide(nrm, length, out=np.zeros_like(nrm), where=length > 0)
    with open(path, "wb") as f:
        f.write(b"filament-calibration-wizard plate".ljust(80, b" "))
        f.write(len(tris).to_bytes(4, "little"))
        f.write(rec.tobytes())


def layout(parts: list[dict], bed_x: float, bed_y: float, center: tuple[float, float]) -> tuple[np.ndarray, list[dict]]:
    """Place parts ({"name", "tris", "keepout"?}) in rows, biggest first.

    Returns the merged triangles (as PrusaSlicer will center them on `center`) and the keep-out
    areas in bed coordinates. Raises ValueError when the parts do not fit on the bed."""
    width = bed_x - 2 * MARGIN
    items = []
    for p in parts:
        if p.get("keepout"):  # turn it so the opening of its keep-out area (at its lowest X) faces outward, to the right
            p = dict(p, tris=p["tris"] * np.array([-1.0, -1.0, 1.0]))
            k = p["keepout"]
            p["keepout"] = dict(k, polygon=[[-x, -y] for x, y in k["polygon"]])
        t = p["tris"]
        lo, hi = t.reshape(-1, 3).min(0), t.reshape(-1, 3).max(0)
        items.append((p, lo, hi - lo))
    # biggest first; parts with a keep-out area last, so they end their row and nothing lies beyond their opening
    items.sort(key=lambda it: (bool(it[0].get("keepout")), -it[2][1], -it[2][0]))
    x = y = row_depth = 0.0
    placed = []
    for p, lo, size in items:
        if size[0] > width:
            raise ValueError("%s is wider than the bed" % p["name"])
        if x > 0 and x + size[0] > width:
            x, y, row_depth = 0.0, y + row_depth + GAP, 0.0
        placed.append((p, lo, np.array([x, y, 0.0])))
        x += size[0] + GAP
        row_depth = max(row_depth, size[1])
    total = np.array([max(o[0] + it[2][0] for (_, _, o), it in zip(placed, [i for i in items])), y + row_depth])
    if total[1] > bed_y - 2 * MARGIN:
        raise ValueError("the parts do not fit on the bed together: print them one by one")
    shift = np.array([center[0] - total[0] / 2, center[1] - total[1] / 2, 0.0])
    tris, keeps = [], []
    for p, lo, off in placed:
        move = off - lo + shift
        tris.append(p["tris"] + move)
        k = p.get("keepout")
        if k:
            keeps.append(
                {
                    "note": "%s: %s" % (p["name"], k.get("note", "")),
                    "z_min": k["z_min"],
                    "polygon": [[px + move[0], py + move[1]] for px, py in k["polygon"]],
                }
            )
    return np.concatenate(tris), keeps
