# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Projects (one per filament being calibrated), stored as YAML files under the data directory."""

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
    (d / "projects").mkdir(parents=True, exist_ok=True)
    (d / "jobs").mkdir(parents=True, exist_ok=True)
    return d


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:40] or "filament"


def _path(pid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]{1,60}", pid):
        raise KeyError(pid)
    return data_dir() / "projects" / (pid + ".yaml")


def list_projects() -> list[dict]:
    out = []
    for f in sorted((data_dir() / "projects").glob("*.yaml")):
        out.append(yaml.safe_load(f.read_text()))
    return sorted(out, key=lambda p: p.get("created", ""), reverse=True)


def get(pid: str) -> dict:
    p = _path(pid)
    if not p.exists():
        raise KeyError(pid)
    return yaml.safe_load(p.read_text())


def save(project: dict) -> dict:
    with _lock:
        p = _path(project["id"])
        tmp = p.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(project, sort_keys=False, allow_unicode=True))
        tmp.replace(p)
    return project


def create(fields: dict) -> dict:
    base = slug(fields.get("name") or "filament")
    pid, n = base, 2
    while _path(pid).exists():
        pid, n = "%s-%d" % (base, n), n + 1
    now = datetime.datetime.now().isoformat(timespec="seconds")
    project = {"id": pid, "created": now, "steps": {}}
    for k in ("name", "brand", "type", "color", "link", "printer", "notes"):
        project[k] = (fields.get(k) or "").strip() if isinstance(fields.get(k), str) else fields.get(k)
    project["type"] = (project.get("type") or "PLA").upper()
    return save(project)


def delete(pid: str) -> None:
    _path(pid).unlink(missing_ok=True)
