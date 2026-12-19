# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""What the app keeps, as YAML files under the data directory.

Three kinds, because settings belong to different things:
- my-printers/ your printers (a name and the printer model): settings of the machine, like the E-steps
- filaments/  your filaments (name, brand, type, colour): settings of the filament, like the diameter
- projects/   a calibration = one filament on one printer: everything that depends on both
              (temperature, flow, retraction, ...). It keeps a copy of the filament's name and type.
"""

from __future__ import annotations

import datetime
import os
import re
import threading
from pathlib import Path

import yaml

_lock = threading.Lock()


def data_dir() -> Path:
    d = Path(os.environ.get("FCW_DATA", "data")).resolve()
    for kind in ("projects", "my-printers", "filaments"):
        (d / kind).mkdir(parents=True, exist_ok=True)
    (d / "jobs").mkdir(parents=True, exist_ok=True)
    return d


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:40] or "filament"


KINDS = ("projects", "my-printers", "filaments")  # printers/ holds printer models (printers.py)


def _path(pid: str, kind: str = "projects") -> Path:
    if kind not in KINDS or not isinstance(pid, str) or not re.fullmatch(r"[a-z0-9-]{1,60}", pid):
        raise KeyError(pid)
    return data_dir() / kind / (pid + ".yaml")


def items(kind: str) -> list[dict]:
    out = [yaml.safe_load(f.read_text()) for f in sorted((data_dir() / kind).glob("*.yaml"))]
    return sorted(out, key=lambda p: p.get("created", ""), reverse=True)


def get_item(kind: str, iid: str) -> dict:
    p = _path(iid, kind)
    if not p.exists():
        raise KeyError(iid)
    return yaml.safe_load(p.read_text())


def save_item(kind: str, obj: dict) -> dict:
    with _lock:
        p = _path(obj["id"], kind)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(obj, sort_keys=False, allow_unicode=True))
        tmp.replace(p)
    return obj


def _new_id(kind: str, text: str) -> str:
    base = slug(text)
    iid, n = base, 2
    while _path(iid, kind).exists():
        iid, n = "%s-%d" % (base, n), n + 1
    return iid


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _clean(fields: dict, keys) -> dict:
    return {k: (fields.get(k) or "").strip()[:200] if isinstance(fields.get(k), str) else fields.get(k) for k in keys}


FILAMENT_KEYS = ("name", "brand", "type", "color", "link", "notes")


def create_filament(fields: dict) -> dict:
    f = {"id": _new_id("filaments", fields.get("name") or "filament"), "created": _now(), "steps": {}}
    f.update(_clean(fields, FILAMENT_KEYS))
    f["type"] = (f.get("type") or "PLA").upper()
    return save_item("filaments", f)


def create_printer(name: str, model: str) -> dict:
    p = {
        "id": _new_id("my-printers", name or model),
        "created": _now(),
        "name": (name or model).strip()[:80],
        "model": model,
        "steps": {},
    }
    return save_item("my-printers", p)


def printer_for_model(model: str, name: str = "") -> dict:
    """The first of your printers of this model, or a new one."""
    for p in items("my-printers"):
        if p.get("model") == model:
            return p
    return create_printer(name or model, model)


def migrate(project: dict, scope, model_name=lambda m: m) -> dict:
    """Projects from before printers and filaments were separate: give them both and move the step
    records that belong to the printer or the filament there. scope(step_id) -> printer, filament or both."""
    changed = False
    if not project.get("printer_id"):
        pr = printer_for_model(project.get("printer") or "", model_name(project.get("printer") or ""))
        project["printer_id"], changed = pr["id"], True
    if not project.get("filament_id"):
        same = [
            f
            for f in items("filaments")
            if all((f.get(k) or "") == (project.get(k) or "") for k in ("name", "brand", "type", "color"))
        ]
        fil = same[0] if same else create_filament(project)
        project["filament_id"], changed = fil["id"], True
    owners = {"printer": ("my-printers", project["printer_id"]), "filament": ("filaments", project["filament_id"])}
    for sid in list(project.get("steps") or {}):
        where = scope(sid)
        if where in owners:
            kind, iid = owners[where]
            obj = get_item(kind, iid)
            obj.setdefault("steps", {}).setdefault(sid, project["steps"][sid])
            save_item(kind, obj)
            del project["steps"][sid]
            changed = True
    return save(project) if changed else project


def list_projects() -> list[dict]:
    return items("projects")


def get(pid: str) -> dict:
    return get_item("projects", pid)


def save(project: dict) -> dict:
    return save_item("projects", project)


def create(fields: dict, filament: dict | None = None, printer: dict | None = None) -> dict:
    """A calibration of a filament on a printer (both made here if not given)."""
    filament = filament or create_filament(fields)
    model = printer["model"] if printer else fields.get("printer")
    printer = printer or printer_for_model(model)
    project = {
        "id": _new_id(
            "projects",
            "%s %s" % (filament.get("name") or "filament", printer["name"])
            if any(p.get("filament_id") == filament["id"] for p in items("projects"))
            else filament.get("name") or "filament",
        ),
        "created": _now(),
        "filament_id": filament["id"],
        "printer_id": printer["id"],
        "printer": model,
        "steps": {},
    }
    for k in FILAMENT_KEYS:  # a copy, for file names and labels
        project[k] = filament.get(k)
    return save(project)


def delete(pid: str) -> None:
    _path(pid).unlink(missing_ok=True)
