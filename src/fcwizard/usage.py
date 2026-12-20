# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Filament usage log: one line per print in filament-usage.jsonl in the app's data folder.

USB prints are logged when they end, with the filament the printer was actually sent (stopped prints count
what was printed). Prints from the SD card are logged when the person says so, from the slicer's estimate."""

from __future__ import annotations

import json
import math
import re
import threading
import time
import uuid

from . import estimate
from .store import data_dir

_lock = threading.Lock()


def path():
    return data_dir() / "filament-usage.jsonl"


def extrusion(lines: list[str]) -> list[float]:
    """Filament pushed into the nozzle up to and including each line, in mm (retractions do not count twice)."""
    relative, e, pushed, out = False, 0.0, 0.0, []
    for line in lines:
        code = line.split(";", 1)[0].strip().upper()
        word = code.split(" ", 1)[0] if code else ""
        if word == "M82":
            relative = False
        elif word == "M83":
            relative = True
        elif word == "G92":
            m = re.search(r"\bE(-?[\d.]+)", code)
            if m:
                e = float(m.group(1))
        elif word in ("G0", "G1"):
            m = re.search(r"\bE(-?[\d.]+)", code)
            if m:
                v = float(m.group(1))
                d = v if relative else v - e
                e = e + v if relative else v
                pushed += d  # a retraction is negative and the following unretract positive: net is what left
        out.append(max(pushed, 0.0))
    return out


def grams(mm: float, material: str | None, diameter: float) -> float:
    return mm * math.pi * (diameter / 2) ** 2 * estimate.density(material) / 1000


def add(entry: dict) -> dict:
    e = {"id": uuid.uuid4().hex[:12], "time": time.strftime("%Y-%m-%dT%H:%M:%S")} | entry
    for k in ("metres", "grams", "minutes", "percent"):
        if e.get(k) is not None:
            e[k] = round(float(e[k]), 2 if k == "metres" else 1)
    with _lock:
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a") as fh:
            fh.write(json.dumps(e) + "\n")
    return e


def entries(project: str | None = None) -> list[dict]:
    p = path()
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if project is None or e.get("project") == project:
            out.append(e)
    return out


def remove(eid: str) -> bool:
    with _lock:
        all_ = entries()
        keep = [e for e in all_ if e.get("id") != eid]
        if len(keep) == len(all_):
            return False
        path().write_text("".join(json.dumps(e) + "\n" for e in keep))
        return True


def summary(items: list[dict]) -> dict:
    """Totals overall, per filament and per calibration (filament on a printer)."""

    def total(lst):
        return {
            "prints": len(lst),
            "grams": round(sum(e.get("grams") or 0 for e in lst), 1),
            "metres": round(sum(e.get("metres") or 0 for e in lst), 2),
            "minutes": round(sum(e.get("minutes") or 0 for e in lst)),
        }

    def by(key):
        groups: dict[str, list] = {}
        for e in items:
            groups.setdefault(e.get(key) or "", []).append(e)
        return {
            k: total(v) | {"name": v[-1].get("filament_name" if key == "filament_id" else "project_name") or k}
            for k, v in groups.items()
        }

    return {"total": total(items), "by_filament": by("filament_id"), "by_calibration": by("project")}
