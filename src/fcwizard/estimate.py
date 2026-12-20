# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Print time and filament of a sliced G-code, from the slicer's own summary comments."""

from __future__ import annotations

import math
import re
from pathlib import Path

DENSITY = {"PLA": 1.24, "PETG": 1.27, "ABS": 1.04, "ASA": 1.07, "TPU": 1.21, "PA": 1.14, "PC": 1.20}  # g/cm³


def density(material: str | None) -> float:
    m = (material or "PLA").upper()
    return next((v for k, v in DENSITY.items() if m.startswith(k)), DENSITY["PLA"])


def seconds(text: str) -> int:
    """'1d 2h 3m 4s' -> seconds."""
    unit = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    return sum(int(n) * unit[u] for n, u in re.findall(r"(\d+)\s*([dhms])", text))


def from_gcode(path: Path, material: str | None = "PLA", diameter: float = 1.75) -> dict | None:
    """{"minutes", "grams", "metres"} from PrusaSlicer's (or Cura's) summary, None if there is none."""
    text = Path(path).read_text(errors="replace")
    tail = text[-20000:] + text[:5000]
    t = re.search(r"estimated printing time \(normal mode\) = ([^\n]+)", tail)
    secs = seconds(t.group(1)) if t else None
    if secs is None:
        m = re.search(r";TIME:(\d+)", tail)  # Cura
        secs = int(m.group(1)) if m else None
    mm = re.search(r"filament used \[mm\] = ([\d.]+)", tail)
    metres = float(mm.group(1)) / 1000 if mm else None
    if metres is None:
        m = re.search(r";Filament used: ([\d.]+)m", tail)  # Cura
        metres = float(m.group(1)) if m else None
    if secs is None and metres is None:
        return None
    grams = None
    if metres is not None:
        grams = metres * 1000 * math.pi * (diameter / 2) ** 2 / 1000 * density(material)
    return {
        "minutes": round(secs / 60) if secs is not None else None,
        "grams": round(grams, 1) if grams is not None else None,
        "metres": round(metres, 2) if metres is not None else None,
    }


HEAT_SAMPLES = 3  # USB prints with a measured heating time needed before it counts in estimates


def heating_minutes(printer_id: str | None) -> float | None:
    """Average time the printer spent heating (bed and nozzle waits) at the start of a USB print,
    from the filament log; None until HEAT_SAMPLES prints on this printer have measured it.
    The slicer's time does not include these waits."""
    if not printer_id:
        return None
    from . import usage

    xs = [
        float(e["heating_s"])
        for e in usage.entries()
        if e.get("how") == "usb" and e.get("printer") == printer_id and e.get("heating_s") is not None
    ]
    if len(xs) < HEAT_SAMPLES:
        return None
    return sum(xs) / len(xs) / 60


def with_heating(e: dict | None, heat: float | None) -> dict | None:
    """The estimate plus the average heating time: minutes is the whole time, print_minutes the slicer's."""
    if not e or heat is None or e.get("minutes") is None:
        return e
    h = round(heat)
    return e | {"print_minutes": e["minutes"], "heating_minutes": h, "minutes": e["minutes"] + h}


def text(e: dict | None) -> str:
    if not e:
        return ""
    parts = []
    if e.get("minutes") is not None:
        h, m = divmod(e["minutes"], 60)
        parts.append("%d h %02d min" % (h, m) if h else "%d min" % m)
        if e.get("heating_minutes"):
            parts[-1] += " (incl. %d min heating)" % e["heating_minutes"]
    if e.get("grams") is not None:
        parts.append("%g g" % round(e["grams"]))
    return " · ".join(parts)
