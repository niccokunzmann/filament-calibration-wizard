# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""The web app: a step-by-step filament calibration on top of filament-calibrator.

fc-wizard --host 0.0.0.0 --port 8000          (data in $FCW_DATA, default ./data)"""

from __future__ import annotations

import argparse
import datetime
import json
import os
from pathlib import Path

import yaml
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, botprotect, printers, runner, store
from . import steps as S

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Filament calibration wizard", version=__version__, docs_url="/api/docs", redoc_url=None)
PRINTERS = printers.register_all()

SLICER_NAMES = {  # our setting -> (PrusaSlicer, Cura)
    "filament_diameter": ("filament_diameter", "material_diameter"),
    "extrusion_multiplier": ("extrusion_multiplier", None),
    "cura_flow_percent": (None, "material_flow"),
    "nozzle_temperature": ("temperature", "material_print_temperature"),
    "retraction_mm": ("retract_length", "retraction_amount"),
    "retraction_speed_mm_s": ("retract_speed", "retraction_speed"),
    "max_volumetric_speed_mm3_s": ("filament_max_volumetric_speed", None),
    "fan_percent": ("max_fan_speed", "cool_fan_speed"),
    "support_angle_deg": ("support_material_threshold", "support_angle"),
    "xy_compensation_mm": ("xy_size_compensation", "xy_offset"),
}


def _printer(pid: str):
    if pid not in PRINTERS:
        raise HTTPException(400, "unknown printer %r" % pid)
    return PRINTERS[pid]


def _project(pid: str) -> dict:
    try:
        return store.get(pid)
    except KeyError:
        raise HTTPException(404, "no such filament") from None


def _step(sid: str) -> S.Step:
    if sid not in S.BY_ID:
        raise HTTPException(404, "no such step")
    return S.BY_ID[sid]


def _view(project: dict) -> dict:
    pr = _printer(project["printer"])
    ctx = runner.context(project, pr)
    out = dict(project)
    out["printer_profile"] = pr.public()
    out["settings"] = ctx["settings"]
    out["step_list"] = [
        {
            "id": s.id,
            "title": s.title,
            "kind": s.kind,
            "optional": s.optional,
            "extra": s.extra,
            "gains": S.TUNES[s.id].gains if s.id in S.TUNES else [],
            "status": (project.get("steps", {}).get(s.id) or {}).get("status", "todo"),
        }
        for s in S.STEPS
    ]
    return out


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/info")
def info():
    import filament_calibrator
    import gcode_audit
    import gcode_lib

    return {
        "version": __version__,
        "filament_calibrator": getattr(filament_calibrator, "__version__", "0.4.0"),
        "gcode_audit": gcode_audit.__version__,
        "gcode_lib": getattr(gcode_lib, "__version__", "?"),
        "filament_types": sorted(gcode_lib.FILAMENT_PRESETS),
    }


@app.get("/api/printers")
def list_printers():
    return [p.public() for p in PRINTERS.values()]


@app.get("/api/projects")
def list_projects():
    return [
        {k: p.get(k) for k in ("id", "name", "brand", "type", "color", "printer", "created")}
        | {"done": sum(1 for s in (p.get("steps") or {}).values() if s.get("status") == "done")}
        for p in store.list_projects()
    ]


@app.post("/api/projects")
def create_project(data: dict = Body(...)):
    if not (data.get("name") or "").strip():
        raise HTTPException(400, "the filament needs a name")
    _printer(data.get("printer") or "")
    return _view(store.create(data))


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    return _view(_project(pid))


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    _project(pid)
    store.delete(pid)
    return {"ok": True}


@app.get("/api/projects/{pid}/steps/{sid}")
def get_step(pid: str, sid: str):
    project, step = _project(pid), _step(sid)
    ctx = runner.context(project, _printer(project["printer"]))
    rec = (project.get("steps") or {}).get(sid) or {}
    jobs = []
    for jid in rec.get("jobs", [])[-5:]:
        try:
            jobs.append(runner.get_job(jid))
        except KeyError:
            pass
    out = step.public(ctx)
    pr = ctx["printer"]
    if step.id == "linear_advance" and pr.linear_advance is False:
        out["warning"] = (
            "The %s's stock firmware has no Linear Advance: skip this step unless you installed firmware with it." % pr.name
        )
    return {"step": out, "record": rec, "jobs": jobs}


@app.put("/api/projects/{pid}/steps/{sid}")
def save_results(pid: str, sid: str, results: dict = Body(...)):
    project, step = _project(pid), _step(sid)
    pr = _printer(project["printer"])
    rec = project.setdefault("steps", {}).setdefault(sid, {})
    allowed = {f.name for f in step.results}
    rec["results"] = {k: v for k, v in results.items() if k in allowed}
    ctx = runner.context(project, pr)
    if rec.get("jobs"):
        try:
            ctx["job_params"] = runner.get_job(rec["jobs"][-1]).get("params") or {}
        except KeyError:
            pass
    rec["computed"] = step.compute(rec["results"], ctx) if step.compute else {}
    rec["status"] = (
        "done" if (rec["computed"].get("settings") or (step.id == "real_print" and rec["results"].get("notes"))) else "started"
    )
    rec["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
    store.save(project)
    return {"record": rec, "project": _view(project)}


@app.post("/api/projects/{pid}/steps/{sid}/generate")
def generate(pid: str, sid: str, params: dict = Body(...)):
    project, step = _project(pid), _step(sid)
    if step.kind != "print":
        raise HTTPException(400, "this step has no test print")
    try:
        job = runner.start(project, _printer(project["printer"]), step, params)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    rec = project.setdefault("steps", {}).setdefault(sid, {})
    rec.setdefault("jobs", []).append(job["id"])
    rec.setdefault("status", "started")
    store.save(project)
    return job


@app.get("/api/projects/{pid}/steps/{sid}/preview.stl")
def preview(pid: str, sid: str, params: str = "{}"):
    """The 3D model the test print would have with these parameters (JSON), before generating it."""
    project, step = _project(pid), _step(sid)
    try:
        raw = json.loads(params)
        if not isinstance(raw, dict):
            raise ValueError("params must be an object")
        path = runner.preview(project, _printer(project["printer"]), step, raw)
    except (ValueError, json.JSONDecodeError) as e:
        raise HTTPException(400, str(e)) from None
    return FileResponse(path, media_type="model/stl", filename="%s-preview.stl" % step.short)


@app.get("/api/jobs/{jid}")
def job(jid: str):
    try:
        return runner.get_job(jid)
    except KeyError:
        raise HTTPException(404, "no such job") from None


@app.get("/api/jobs/{jid}/files/{name}")
def job_file(jid: str, name: str):
    j = job(jid)
    if name not in (j.get("files") or {}).values():
        raise HTTPException(404, "no such file (a G-code that failed the safety check cannot be downloaded)")
    media = "model/stl" if name.endswith(".stl") else "text/x.gcode"
    return FileResponse(runner.job_dir(jid) / name, media_type=media, filename=name)


@app.get("/api/projects/{pid}/export.yaml", response_class=PlainTextResponse)
def export(pid: str):
    v = _view(_project(pid))
    s = v["settings"]
    doc = {
        "filament": {k: v.get(k) for k in ("name", "brand", "type", "color", "link")},
        "printer": v["printer"],
        "exported": datetime.date.today().isoformat(),
        "settings": s,
        "prusaslicer": {SLICER_NAMES[k][0]: val for k, val in s.items() if k in SLICER_NAMES and SLICER_NAMES[k][0]},
        "cura": {SLICER_NAMES[k][1]: val for k, val in s.items() if k in SLICER_NAMES and SLICER_NAMES[k][1]},
        "steps": {
            sid: {"results": r.get("results"), "summary": (r.get("computed") or {}).get("summary")}
            for sid, r in (v.get("steps") or {}).items()
        },
    }
    return PlainTextResponse(
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True),
        media_type="text/yaml",
        headers={"Content-Disposition": 'attachment; filename="%s.yaml"' % pid},
    )


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"ok": True}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return RedirectResponse("/static/icon.svg")


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser(prog="fc-wizard", description=__doc__)
    ap.add_argument("--host", default=os.environ.get("FCW_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("FCW_PORT", "8000")))
    ap.add_argument("--data", default=None, help="data directory (default $FCW_DATA or ./data)")
    a = ap.parse_args()
    if a.data:
        os.environ["FCW_DATA"] = a.data
    data = store.data_dir()
    served = botprotect.wrap(app, data) if botprotect.enabled() else app
    print("bot protection (tollbooth):", "on" if botprotect.enabled() else "off", flush=True)
    uvicorn.run(served, host=a.host, port=a.port, proxy_headers=True)


if __name__ == "__main__":
    main()
