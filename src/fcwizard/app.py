# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""The web app: a step-by-step filament calibration on top of filament-calibrator.

fc-wizard --host 0.0.0.0 --port 8000          (data in $FCW_DATA, default ./data)"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

import yaml
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, botprotect, estimate, printers, runner, slicer_guide, store, usage, usb
from . import steps as S

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Filament calibration wizard", version=__version__, docs_url="/api/docs", redoc_url=None)
PRINTERS = printers.register_all()


def _printer(pid: str):
    if pid not in PRINTERS:
        raise HTTPException(400, "unknown printer %r" % pid)
    return PRINTERS[pid]


def _project(pid: str) -> dict:
    try:
        project = store.get(pid)
    except KeyError:
        raise HTTPException(404, "no such filament") from None
    return store.migrate(project, S.scope, lambda m: PRINTERS[m].name if m in PRINTERS else m)


def _owner(project: dict, sid: str) -> tuple[str, dict]:
    """Where a step's record lives: the printer, the filament or the calibration itself."""
    scope = S.scope(sid)
    if scope == "both":
        return "projects", project
    kind, key = ("my-printers", "printer_id") if scope == "printer" else ("filaments", "filament_id")
    try:
        return kind, store.get_item(kind, project.get(key) or "")
    except KeyError:
        raise HTTPException(409, "the %s of this calibration is missing" % scope) from None


SCOPE_LABEL = {"printer": "printer", "filament": "filament", "both": "printer + filament"}


def _named(kind: str, iid: str) -> dict:
    try:
        obj = store.get_item(kind, iid or "")
    except KeyError:
        return {}
    return {k: v for k, v in obj.items() if k != "steps"}


def _step(sid: str) -> S.Step:
    if sid not in S.BY_ID:
        raise HTTPException(404, "no such step")
    return S.BY_ID[sid]


def _view(project: dict) -> dict:
    pr = _printer(project["printer"])
    ctx = runner.context(project, pr)
    recs = runner.records(project)
    out = dict(project)
    out["printer_profile"] = pr.public()
    out["settings"] = ctx["own"]
    out["start_sources"] = ctx["start_sources"]
    out["my_printer"] = _named("my-printers", project.get("printer_id"))
    out["filament"] = _named("filaments", project.get("filament_id"))
    heat = estimate.heating_minutes(pr.id)
    out["step_list"] = [
        {
            "id": s.id,
            "title": s.title,
            "kind": s.kind,
            "optional": s.optional,
            "extra": s.extra,
            "gains": S.TUNES[s.id].gains if s.id in S.TUNES else [],
            "estimate": estimate.with_heating(S.ESTIMATES.get(pr.id, {}).get(s.id), heat),
            "scope": SCOPE_LABEL[S.scope(s.id)],
            "status": (recs.get(s.id) or {}).get("status", "todo"),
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
    # tested printers first, then by name
    return [p.public() for p in sorted(PRINTERS.values(), key=lambda p: (not p.tested, p.name.lower()))]


@app.get("/api/projects")
def list_projects():
    out = []
    for p in store.list_projects():
        recs = runner.records(p)
        out.append(
            {k: p.get(k) for k in ("id", "name", "brand", "type", "color", "printer", "printer_id", "filament_id", "created")}
            | {
                "printer_name": _named("my-printers", p.get("printer_id")).get("name") or p.get("printer"),
                "done": sum(1 for s in recs.values() if s.get("status") == "done"),
            }
        )
    return out


def _with_settings(kind: str, obj: dict) -> dict:
    recs = obj.get("steps") or {}
    found = {}
    for st in S.STEPS:
        found.update(((recs.get(st.id) or {}).get("computed") or {}).get("settings") or {})
    key = "printer_id" if kind == "my-printers" else "filament_id"
    cals = [
        {
            "id": p["id"],
            "name": p.get("name"),
            "printer_name": _named("my-printers", p.get("printer_id")).get("name"),
            "filament_name": _named("filaments", p.get("filament_id")).get("name"),
        }
        for p in store.list_projects()
        if p.get(key) == obj["id"]
    ]
    return {k: v for k, v in obj.items() if k != "steps"} | {"settings": found, "calibrations": cals}


@app.get("/api/my-printers")
def my_printers():
    """Your printers (a name and a model): what was found for the machine, and its calibrations."""
    return [
        _with_settings("my-printers", p)
        | {"model_name": PRINTERS[p["model"]].name if p.get("model") in PRINTERS else p.get("model")}
        for p in store.items("my-printers")
    ]


@app.post("/api/my-printers")
def add_printer(data: dict = Body(...)):
    _printer(data.get("model") or "")
    return store.create_printer(str(data.get("name") or "").strip() or PRINTERS[data["model"]].name, data["model"])


@app.get("/api/credits")
def credits():
    """Designs, code and guides this app builds on, with their authors and licenses."""
    return S.all_credits()


@app.get("/api/filaments")
def filaments():
    """Your filaments: what was found for the filament itself, and on which printers it is calibrated."""
    return [_with_settings("filaments", f) for f in store.items("filaments")]


@app.post("/api/projects")
def create_project(data: dict = Body(...)):
    filament = printer = None
    if data.get("filament_id"):
        try:
            filament = store.get_item("filaments", str(data["filament_id"]))
        except KeyError:
            raise HTTPException(400, "unknown filament") from None
    elif not (data.get("name") or "").strip():
        raise HTTPException(400, "the filament needs a name")
    if data.get("printer_id"):
        try:
            printer = store.get_item("my-printers", str(data["printer_id"]))
        except KeyError:
            raise HTTPException(400, "unknown printer") from None
    else:
        _printer(data.get("printer") or "")
        printer = store.printer_for_model(data["printer"], PRINTERS[data["printer"]].name)
    _printer(printer.get("model") or "")
    if filament and any(
        p.get("filament_id") == filament["id"] and p.get("printer_id") == printer["id"] for p in store.list_projects()
    ):
        raise HTTPException(400, "this filament is already being calibrated on this printer")
    return _view(store.create(data, filament, printer))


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
    rec = runner.records(project).get(sid) or {}
    jobs = []
    for jid in rec.get("jobs", [])[-5:]:
        try:
            j = runner.get_job(jid)
            jobs.append(
                runner.job_for_step(j, sid) | {"prefill": runner.prefill(j, sid), "current": runner.job_is_current(j)}
            )  # a plate job: this part's settings
        except KeyError:
            pass
    out = step.public(ctx)
    pr = ctx["printer"]
    if step.id == "linear_advance" and pr.linear_advance is False:
        out["warning"] = (
            "The %s's stock firmware has no Linear Advance: skip this step unless you installed firmware with it." % pr.name
        )
    out["scope"] = SCOPE_LABEL[S.scope(sid)]
    return {"step": out, "record": rec, "jobs": jobs, "start_sources": ctx["start_sources"]}


NUMBER_FIELDS = {s.id: {f.name for f in s.results if f.type in ("float", "level", "per_level")} for s in S.STEPS}


def _decimal_point(v):
    """ "3,5" -> "3.5" in a number result (also each value of a per-level list)."""
    if isinstance(v, str):
        return v.strip().replace(",", ".")
    if isinstance(v, list):
        return [_decimal_point(x) for x in v]
    return v


@app.put("/api/projects/{pid}/steps/{sid}")
def save_results(pid: str, sid: str, results: dict = Body(...)):
    project, step = _project(pid), _step(sid)
    pr = _printer(project["printer"])
    kind, owner = _owner(project, sid)
    rec = owner.setdefault("steps", {}).setdefault(sid, {})
    allowed = {f.name for f in step.results}
    rec["results"] = {k: _decimal_point(v) if k in NUMBER_FIELDS.get(sid, ()) else v for k, v in results.items() if k in allowed}
    ctx = runner.context(project, pr)
    if rec.get("jobs"):
        try:
            ctx["job_params"] = runner.job_for_step(runner.get_job(rec["jobs"][-1]), sid).get("params") or {}
        except KeyError:
            pass
    rec["computed"] = step.compute(rec["results"], ctx) if step.compute else {}
    rec["status"] = (
        "done" if (rec["computed"].get("settings") or (step.id == "real_print" and rec["results"].get("notes"))) else "started"
    )
    rec["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
    store.save_item(kind, owner)
    return {"record": rec, "project": _view(store.get(pid))}


@app.post("/api/projects/{pid}/steps/{sid}/generate")
def generate(pid: str, sid: str, params: dict = Body(...)):
    project, step = _project(pid), _step(sid)
    if step.kind != "print":
        raise HTTPException(400, "this step has no test print")
    try:
        job = runner.start(project, _printer(project["printer"]), step, params)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    for s in [sid] + list(step.parts):  # a plate's print also shows on each part's page, to measure there
        project = store.get(pid)
        kind, owner = _owner(project, s)
        rec = owner.setdefault("steps", {}).setdefault(s, {})
        rec.setdefault("jobs", []).append(job["id"])
        rec.setdefault("status", "started")
        store.save_item(kind, owner)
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
    key = runner.preview_meta(path)["key"]
    return FileResponse(path, media_type="model/stl", filename="%s-preview.stl" % step.short, headers={"X-Model-Key": key})


@app.get("/api/jobs")
def jobs(project: str | None = None, step: str | None = None, limit: int = 20):
    """Recent test print jobs (newest first), for debugging: status, safety check result, files."""
    keep = ("id", "project", "step", "status", "params", "created", "finished", "gcode_name", "files", "error")
    return [
        {k: j.get(k) for k in keep if j.get(k) is not None}
        | {"safety_check_ok": (j.get("audit") or {}).get("ok"), "errors": ((j.get("audit") or {}).get("errors") or [])[:3]}
        for j in runner.list_jobs(project, step, limit)
    ]


@app.get("/api/jobs/{jid}/debug")
def job_debug(jid: str):
    """Everything about a job: the full safety check report, the slicer log, the keep-out areas and every file
    (with its size, its place on disk and how to read or save it)."""
    j = job(jid)
    d = runner.job_dir(jid)
    files = [f | {"read": "/api/jobs/%s/raw/%s" % (jid, f["name"]), "path": str(d / f["name"])} for f in runner.job_files(jid)]
    return j | {"job_dir": str(d), "all_files": files}


@app.get("/api/jobs/{jid}/raw/{name}")
def job_raw(jid: str, name: str, start: int = 1, lines: int = 200, download: bool = False):
    """Lines of a job's file (also a rejected G-code), numbered from 1; download=true sends the whole file.
    A rejected G-code keeps its .gcode.rejected name so it cannot be mistaken for one to print."""
    try:
        path = runner.job_file_path(jid, name)
    except KeyError:
        raise HTTPException(404, "no such file in this job (see /api/jobs/%s/debug)" % jid) from None
    if download:
        return FileResponse(path, media_type="application/octet-stream", filename=name)
    if name.endswith(".stl"):
        raise HTTPException(400, "a 3D model is not text: use download=true")
    start, lines = max(1, int(start)), max(1, min(int(lines), 1000))
    out, total = [], 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for total, ln in enumerate(fh, 1):
            if start <= total < start + lines:
                out.append(ln.rstrip("\n"))
    return {"name": name, "start": start, "total_lines": total, "lines": out}


@app.post("/api/jobs/{jid}/raw/{name}/save")
def job_raw_save(jid: str, name: str):
    """Copy any file of a job (also a rejected G-code, under its .rejected name) into the Downloads folder."""
    try:
        path = runner.job_file_path(jid, name)
    except KeyError:
        raise HTTPException(404, "no such file in this job") from None
    dst = downloads_dir()
    dst.mkdir(parents=True, exist_ok=True)
    target = dst / ("%s-%s" % (jid[:8], name) if name == "job.json" else name)
    shutil.copyfile(path, target)
    return {"saved": str(target)}


@app.get("/api/jobs/{jid}")
def job(jid: str):
    try:
        j = runner.get_job(jid)
    except KeyError:
        raise HTTPException(404, "no such job") from None
    # measurement fields the finished print already fixes, for its step and the parts of a plate
    sids = [j.get("step")] + list((j.get("part_params") or {}).keys())
    return j | {"prefill": {sid: runner.prefill(j, sid) for sid in sids if sid}, "current": runner.job_is_current(j)}


STALE = "this G-code was made from another model than the app shows now (an older version of the app or other settings): generate the test print again"


def _need_current(j: dict) -> None:
    """Only a G-code sliced from the model the app shows may be printed or downloaded."""
    if not j.get("current", runner.job_is_current(j)):
        raise HTTPException(409, STALE)


@app.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: str):
    """Stop a test print that is still being made (sliced and checked)."""
    try:
        return runner.cancel(jid)
    except KeyError:
        raise HTTPException(404, "no such job") from None


# --- settings of this installation (the desktop app): may AI agents use it (MCP)?
def _settings_file():
    return store.data_dir() / "settings.json"


def app_settings() -> dict:
    try:
        return json.loads(_settings_file().read_text())
    except (OSError, ValueError):
        return {}


@app.get("/api/settings")
def get_settings():
    s = app_settings()
    return {
        "agents": bool(s.get("agents")),
        "desktop": bool(os.environ.get("FCW_USB")),
        "slicer_commands": dict(s.get("slicer_commands") or {}),
    }


@app.put("/api/settings")
def put_settings(request: Request, body: dict = Body(...)):
    if request.headers.get("x-fcw-agent"):
        raise HTTPException(403, "only the person using the app can change its settings")
    s = app_settings()
    if "agents" in body:
        s["agents"] = bool(body["agents"])
    if "slicer_commands" in body:
        from . import launch

        cmds = dict(s.get("slicer_commands") or {})
        for k, v in dict(body["slicer_commands"] or {}).items():
            if k not in launch.PROGRAMS:
                raise HTTPException(400, "unknown program %r" % k)
            v = str(v or "").strip()
            if len(v) > 500 or "\n" in v:
                raise HTTPException(400, "one line, at most 500 characters")
            try:
                launch.shlex.split(v)
            except ValueError as e:
                raise HTTPException(400, "cannot read the command: %s" % e) from None
            if v:
                cmds[k] = v
            else:
                cmds.pop(k, None)  # empty: find the program again
        s["slicer_commands"] = cmds
    _settings_file().parent.mkdir(parents=True, exist_ok=True)
    _settings_file().write_text(json.dumps(s))
    return get_settings()


# --- the window of the desktop app: agents may show a page in it
UI_OPEN = None  # set by desktop.py: a function that shows a route (#/...) in the window
_ROUTE = re.compile(r"^#/[A-Za-z0-9_/-]{0,200}$")


@app.post("/api/ui/open")
def ui_open(body: dict = Body(...)):
    route = str(body.get("route") or "#/")
    if not _ROUTE.match(route):
        raise HTTPException(400, "not a page of this app")
    if UI_OPEN is None:
        raise HTTPException(409, "the app window is not open")
    UI_OPEN(route)
    return {"ok": True, "route": route}


def _last_page_file():
    return store.data_dir() / "last_page.json"


@app.put("/api/ui/last")
def ui_last_put(body: dict = Body(...)):
    """The page the window shows (sent by the page itself), kept across restarts."""
    route = str(body.get("route") or "#/")
    if not _ROUTE.match(route):
        raise HTTPException(400, "not a page of this app")
    _last_page_file().parent.mkdir(parents=True, exist_ok=True)
    _last_page_file().write_text(json.dumps({"route": route, "time": time.strftime("%Y-%m-%dT%H:%M:%S")}))
    return {"ok": True}


@app.get("/api/ui/last")
def ui_last():
    """The page that was open last, also before the app was restarted."""
    try:
        d = json.loads(_last_page_file().read_text())
        if _ROUTE.match(str(d.get("route", ""))):
            return d
    except (OSError, ValueError):
        pass
    return {"route": "#/", "time": None}


UI_STATE = None  # set by desktop.py: what the window shows (route, title, and a PNG of it)
UI_QUIT = None  # set by desktop.py: close the app window (restart=True: start it again, same page)


def _usb_busy() -> str:
    """Why the app must stay open: a USB print is running or paused (closing would stop it mid-print)."""
    p = USB.p
    if p is not None and p.alive and p.state in ("printing", "paused"):
        return "a USB print is %s (%s): closing the app would stop it" % (p.state, (p.job or {}).get("name", ""))
    return ""


@app.post("/api/app/{what}")
def app_quit(what: str):
    """Close or restart the desktop app (agents too), never while a USB print runs."""
    if what not in ("close", "restart"):
        raise HTTPException(404, "close or restart")
    if UI_QUIT is None:
        raise HTTPException(409, "the app window is not open")
    busy = _usb_busy()
    if busy:
        raise HTTPException(409, busy)
    threading.Timer(0.5, UI_QUIT, kwargs={"restart": what == "restart"}).start()  # after this answer is sent
    return {"ok": True, "app": "restarting" if what == "restart" else "closing"}


def _ui_state(with_picture: bool) -> dict:
    if UI_STATE is None:
        raise HTTPException(409, "the app window is not open")
    try:
        return UI_STATE(with_picture)
    except TimeoutError as e:
        raise HTTPException(504, str(e)) from None


@app.get("/api/ui/view")
def ui_view():
    """The page the app window shows now."""
    s = _ui_state(False)
    route = "#" + s["uri"].split("#", 1)[1] if "#" in s["uri"] else "#/"
    return {"route": route, "title": s["title"]}


@app.get("/api/ui/screenshot.png")
def ui_screenshot():
    """A picture of the visible part of the app window."""
    s = _ui_state(True)
    if "png" not in s:
        raise HTTPException(500, s.get("error") or "no picture")
    return Response(content=s["png"], media_type="image/png")


@app.get("/api/jobs/{jid}/files/{name}")
def job_file(jid: str, name: str):
    j = job(jid)
    if name not in (j.get("files") or {}).values() or not name.endswith((".gcode", ".stl")):
        raise HTTPException(404, "no such file (a G-code that failed the safety check cannot be downloaded)")
    if name.endswith(".gcode"):
        _need_current(j)
    media = "model/stl" if name.endswith(".stl") else "text/x.gcode"
    return FileResponse(runner.job_dir(jid) / name, media_type=media, filename=name)


@app.get("/api/projects/{pid}/settings/{key}")
def setting_guide(pid: str, key: str):
    """How to put one setting that was found into Cura, PrusaSlicer, OrcaSlicer, the printer or your models."""
    v = _view(_project(pid))
    g = slicer_guide.guide(key, v["settings"], PRINTERS.get(v["printer"]))
    if not g:
        raise HTTPException(404, "no such setting found for this filament yet")
    return g


def downloads_dir() -> Path:
    """The Downloads folder (the Flatpak may write there: --filesystem=xdg-download)."""
    try:
        from gi.repository import GLib

        d = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        if d:
            return Path(d)
    except Exception:  # noqa: BLE001 - no GLib: the usual place
        pass
    return Path.home() / "Downloads"


@app.post("/api/jobs/{jid}/save")
def job_save(jid: str, body: dict = Body(...)):
    """Copy the G-code (only if it passed the safety check) or the 3D model of a job into the Downloads folder."""
    j = job(jid)
    which = str(body.get("which") or "gcode")
    if which not in ("gcode", "stl"):
        raise HTTPException(400, "which must be gcode or stl")
    name = (j.get("files") or {}).get(which)
    if not name:
        raise HTTPException(404, "this job has no %s file (a G-code that failed the safety check is not kept)" % which)
    if which == "gcode" and not (j.get("audit") or {}).get("ok"):
        raise HTTPException(400, "this G-code did not pass the safety check")
    if which == "gcode":
        _need_current(j)
    out_dir = downloads_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / name
    n = 1
    while target.exists():
        target = out_dir / ("%s-%d%s" % (Path(name).stem, n, Path(name).suffix))
        n += 1
    import shutil

    shutil.copyfile(runner.job_dir(jid) / name, target)
    return {"saved": str(target)}


@app.get("/api/projects/{pid}/export.yaml", response_class=PlainTextResponse)
def export(pid: str):
    v = _view(_project(pid))
    s = v["settings"]
    doc = {
        "filament": {k: v.get(k) for k in ("name", "brand", "type", "color", "link")},
        "printer": v["printer"],
        "my_printer": v["my_printer"].get("name"),
        "settings_by_owner": {
            "printer": _with_settings("my-printers", store.get_item("my-printers", v["printer_id"]))["settings"],
            "filament": _with_settings("filaments", store.get_item("filaments", v["filament_id"]))["settings"],
        },
        "exported": datetime.date.today().isoformat(),
        "settings": s,
        "cura": slicer_guide.slicer_values(s, PRINTERS.get(v["printer"]), "cura"),
        "prusaslicer": slicer_guide.slicer_values(s, PRINTERS.get(v["printer"]), "prusaslicer"),
        "orcaslicer": slicer_guide.slicer_values(s, PRINTERS.get(v["printer"]), "orcaslicer"),
        "steps": {
            sid: {"results": r.get("results"), "summary": (r.get("computed") or {}).get("summary")}
            for sid, r in runner.records(v).items()
            if r
        },
    }
    return PlainTextResponse(
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True),
        media_type="text/yaml",
        headers={"Content-Disposition": 'attachment; filename="%s.yaml"' % pid},
    )


def _profile(pid: str, slicer: str):
    from . import profiles

    v = _view(_project(pid))
    try:
        return profiles.build(_project(pid), v["settings"], PRINTERS.get(v["printer"]), slicer)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None


@app.get("/api/slicers")
def slicers():
    from . import profiles

    return [{"id": k, "program": s["program"], "import": s["import"]} for k, s in profiles.SLICERS.items()]


@app.get("/api/projects/{pid}/profile/{slicer}")
def profile_file(pid: str, slicer: str):
    """The slicer profile of a calibration as a file to import (PrusaSlicer .ini, Cura .curaprofile, OrcaSlicer .json)."""
    name, content, _ = _profile(pid, slicer)
    return Response(
        content, media_type="application/octet-stream", headers={"Content-Disposition": 'attachment; filename="%s"' % name}
    )


@app.get("/api/projects/{pid}/profile/{slicer}/info")
def profile_info(pid: str, slicer: str):
    return _profile(pid, slicer)[2]


@app.post("/api/projects/{pid}/profile/{slicer}/save")
def profile_save(pid: str, slicer: str):
    """Save the slicer profile into the Downloads folder (for agents and the desktop app)."""
    name, content, info = _profile(pid, slicer)
    out_dir = downloads_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / name
    n = 1
    while target.exists() and target.read_bytes() != content:
        target = out_dir / ("%s-%d%s" % (Path(name).stem, n, Path(name).suffix))
        n += 1
    target.write_bytes(content)
    return info | {"saved": str(target)}


# --- the slicer files of a calibration (Cura: printer, material, print; PrusaSlicer: printer, print, filament)
def _slicer_parts(pid: str, slicer: str) -> list[dict]:
    from . import slicer_files

    v = _view(_project(pid))
    try:
        return slicer_files.parts(_project(pid), v["settings"], PRINTERS.get(v["printer"]), slicer)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None


def _launch_info(slicer: str) -> dict:
    from . import launch

    cmd = (app_settings().get("slicer_commands") or {}).get(slicer, "")
    configured = bool(cmd)
    if not cmd:
        cmd = launch.detect(slicer)
    return {
        "program": launch.PROGRAMS[slicer]["program"],
        "command": cmd,
        "configured": configured,
        "found": bool(cmd) and launch.available(cmd),
        "after": launch.PROGRAMS[slicer]["after"],
        "args": launch.PROGRAMS[slicer]["args"],
    }


@app.get("/api/slicer-commands")
def slicer_commands():
    from . import launch

    return {k: _launch_info(k) for k in launch.PROGRAMS}


@app.get("/api/projects/{pid}/slicer-files/{slicer}")
def slicer_files_list(pid: str, slicer: str):
    """The files for one program: what is in each, what the calibration changed, how to import it, how to start it."""
    parts = [{k: v for k, v in p.items() if k != "content"} for p in _slicer_parts(pid, slicer)]
    info = _launch_info(slicer)
    from . import launch
    from .store import data_dir

    files = {p["kind"]: str(data_dir() / "slicer-launch" / slicer / p["file"]) for p in parts}
    info["argv"] = launch.argv(info["command"], slicer, files) if info["command"] else []
    info["display"] = launch.shlex.join(info["argv"])
    return {"slicer": slicer, "files": parts, "launch": info}


@app.get("/api/projects/{pid}/slicer-files/{slicer}/{kind}")
def slicer_file(pid: str, slicer: str, kind: str):
    p = next((p for p in _slicer_parts(pid, slicer) if p["kind"] == kind), None)
    if p is None:
        raise HTTPException(404, "no %s file for %s" % (kind, slicer))
    return Response(
        p["content"],
        media_type="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="%s"' % p["file"]},
    )


def _save_parts(pid: str, slicer: str) -> dict[str, str]:
    out_dir = downloads_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = {}
    for p in _slicer_parts(pid, slicer):
        (out_dir / p["file"]).write_bytes(p["content"])  # the same name: the newest settings
        saved[p["kind"]] = str(out_dir / p["file"])
    return saved


def _launch_copies(pid: str, slicer: str) -> dict[str, str]:
    """The files the program is started with: PrusaSlicer's --load reads plain configs, not the bundles in
    Downloads (those are for importing), so plain copies go into the app's data folder."""
    from . import slicer_files
    from .store import data_dir

    out_dir = data_dir() / "slicer-launch" / slicer
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for p in _slicer_parts(pid, slicer):
        (out_dir / p["file"]).write_bytes(slicer_files.plain_config(p))
        paths[p["kind"]] = str(out_dir / p["file"])
    return paths


@app.post("/api/projects/{pid}/slicer-files/{slicer}/save")
def slicer_files_save(pid: str, slicer: str):
    """Save all files for this program into Downloads."""
    return {"saved": _save_parts(pid, slicer)}


@app.post("/api/projects/{pid}/slicer-files/{slicer}/open")
def slicer_open(pid: str, slicer: str):
    """Save the files into Downloads and start the program with them (the command from the settings, or the one found)."""
    from . import launch

    info = _launch_info(slicer)
    if not info["command"]:
        raise HTTPException(409, "%s was not found on this computer: set its command in Settings" % info["program"])
    saved = _save_parts(pid, slicer)
    argv = launch.argv(info["command"], slicer, _launch_copies(pid, slicer))
    try:
        ran = launch.start(argv)
    except OSError as e:
        raise HTTPException(409, "could not start %s: %s" % (info["program"], e)) from None
    return {"saved": saved, "started": launch.shlex.join(ran), "after": info["after"]}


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


# -- the printer on USB (desktop app only: FCW_USB=1) ----------------------------------------------
USB = usb.Usb()


def usb_enabled() -> bool:
    return os.environ.get("FCW_USB", "").lower() in ("1", "true", "yes", "on")


def _usb_check():
    if not usb_enabled():
        raise HTTPException(404, "USB printing is only in the desktop app")


def _fake() -> bool:
    return os.environ.get("FCW_FAKE_PRINTER", "").lower() in ("1", "true", "yes", "on", "only")


def _fake_only() -> bool:
    """FCW_FAKE_PRINTER=only: real serial ports are neither listed nor opened (tests next to a printing printer)."""
    return os.environ.get("FCW_FAKE_PRINTER", "").lower() == "only"


@app.get("/api/usb")
def usb_state():
    if not usb_enabled():
        return {"enabled": False}
    ports = [] if _fake_only() else usb.ports()
    if _fake():
        ports.append({"device": "fake", "description": "pretend printer (FCW_FAKE_PRINTER)"})
    return {"enabled": True, "ports": ports, "status": USB.status()}


@app.post("/api/usb/connect")
def usb_connect(body: dict = Body(...)):
    _usb_check()
    dev = str(body.get("device") or "")
    pr = _printer(str(body.get("printer") or "anycubic-vyper"))
    try:
        if dev == "fake" and _fake():
            from .fake_marlin import FakeMarlin

            return USB.connect(dev, pr, transport=FakeMarlin())
        found = {p["device"]: p for p in usb.ports()}
        if _fake_only() or dev not in found:
            raise HTTPException(400, "no such port")
        if not found[dev].get("access", True):
            raise HTTPException(
                400,
                "No permission for %s: add your user to the group %s, then log out and in again."
                % (dev, found[dev].get("group", "dialout")),
            )
        return USB.connect(dev, pr)
    except (usb.UsbError, OSError) as e:
        raise HTTPException(400, str(e)) from None


@app.post("/api/usb/disconnect")
def usb_disconnect():
    _usb_check()
    try:
        USB.disconnect()
    except usb.UsbError as e:
        raise HTTPException(400, str(e)) from None
    return USB.status()


@app.post("/api/usb/action")
def usb_action(body: dict = Body(...)):
    _usb_check()
    try:
        return usb.action(USB.need(), str(body.get("name")), dict(body.get("args") or {}))
    except usb.UsbError as e:
        raise HTTPException(400, str(e)) from None


def _usage_base(job: dict) -> dict:
    """What the filament log needs to know about a test print."""
    project = store.get(job["project"])
    ctx = runner.context(project, _printer(project["printer"]))
    return {
        "project": project["id"],
        "project_name": project.get("name", ""),
        "filament_id": project.get("filament_id") or project["id"],
        "filament_name": project.get("name", ""),
        "material": project.get("type") or "PLA",
        "diameter": float(ctx["settings"].get("filament_diameter") or 1.75),
        "printer": project["printer"],
        "step": job.get("step"),
        "name": S.BY_ID[job["step"]].title if job.get("step") in S.BY_ID else (job.get("gcode_name") or "test print"),
        "job": job["id"],
        "file": job.get("gcode_name") or (job.get("files") or {}).get("gcode"),
        "estimate": job.get("estimate") or {},
    }


def _log_usb(base: dict, j: dict) -> dict:
    b = dict(base)
    b.pop("estimate")
    diameter, material = b.pop("diameter"), b.pop("material")
    est = base.get("estimate") or {}
    mm = float(j.get("filament_mm") or 0)
    result = j.get("result") or "ended"
    return usage.add(
        b
        | {
            "how": "usb",
            "date": time.strftime("%Y-%m-%d", time.localtime(j.get("ended") or time.time())),
            "result": result if result in ("done", "stopped") else "failed",
            "percent": j.get("percent"),
            "metres": mm / 1000,
            "grams": usage.grams(mm, material, diameter),
            "minutes": ((j.get("ended") or time.time()) - j.get("started", time.time())) / 60,
            **({"heating_s": j["heating_s"]} if j.get("heating_s") is not None else {}),
            **({"estimated_minutes": est.get("print_minutes", est.get("minutes"))} if est.get("minutes") is not None else {}),
            "source": "the filament sent to the printer over USB",
        }
    )


@app.get("/api/usage")
def usage_log(project: str | None = None):
    """The filament usage log, newest first, with totals overall, per filament and per calibration."""
    items = usage.entries(project)
    return {"entries": list(reversed(items)), "summary": usage.summary(items)}


@app.post("/api/jobs/{jid}/printed")
def job_printed(jid: str, body: dict = Body(default={})):
    """The person printed this test print from the SD card (or another way): log its filament from the estimate."""
    j = job(jid)
    if j.get("status") != "done" or not (j.get("files") or {}).get("gcode"):
        raise HTTPException(400, "only a finished test print with a G-code can be logged")
    try:
        percent = float(body.get("percent", 100))
    except (TypeError, ValueError):
        raise HTTPException(400, "percent must be a number") from None
    if not 0 < percent <= 100:
        raise HTTPException(400, "percent must be between 0 and 100")
    date = str(body.get("date") or time.strftime("%Y-%m-%d"))
    try:
        if datetime.date.fromisoformat(date) > datetime.date.today():
            raise ValueError
    except ValueError:
        raise HTTPException(400, "date must be the day it was printed, as YYYY-MM-DD (not in the future)") from None
    name = " ".join(str(body.get("name") or "").split())[:100]
    b = _usage_base(j)
    est = b.pop("estimate")
    b.pop("diameter"), b.pop("material")
    if not est:
        raise HTTPException(400, "this G-code has no filament estimate")
    f = percent / 100
    return usage.add(
        b
        | {
            "how": "sd",
            "date": date,
            **({"name": name} if name else {}),
            "result": "done" if percent == 100 else "stopped",
            "percent": percent,
            "metres": (est.get("metres") or 0) * f,
            "grams": (est.get("grams") or 0) * f,
            "minutes": (est.get("minutes") or 0) * f,
            "source": "the slicer's estimate" + ("" if percent == 100 else " x %g %%" % percent),
        }
    )


@app.post("/api/usage")
def usage_log_other(body: dict = Body(...)):
    """Log any print (e.g. your own model): which filament, its name, the day, and the filament it used
    (grams or metres, from the slicer). It counts on the calibration of that filament on that printer, if there is one."""
    try:
        fil = store.get_item("filaments", str(body.get("filament_id") or ""))
    except KeyError:
        raise HTTPException(400, "unknown filament: take filament_id from /api/filaments") from None
    printer = str(body.get("printer") or "")
    if printer:
        try:
            store.get_item("my-printers", printer)
        except KeyError:
            raise HTTPException(400, "unknown printer: take it from /api/my-printers") from None
    name = " ".join(str(body.get("name") or "").split())[:100]
    if not name:
        raise HTTPException(400, "give the print a name")
    date = str(body.get("date") or time.strftime("%Y-%m-%d"))
    try:
        if datetime.date.fromisoformat(date) > datetime.date.today():
            raise ValueError
    except ValueError:
        raise HTTPException(400, "date must be the day it was printed, as YYYY-MM-DD (not in the future)") from None
    diameter = float(_with_settings("filaments", fil).get("settings", {}).get("filament_diameter") or 1.75)
    try:
        grams = float(body["grams"]) if body.get("grams") not in (None, "") else None
        metres = float(body["metres"]) if body.get("metres") not in (None, "") else None
        minutes = float(body["minutes"]) if body.get("minutes") not in (None, "") else None
    except (TypeError, ValueError):
        raise HTTPException(400, "grams, metres and minutes must be numbers") from None
    per_metre = usage.grams(1000, fil.get("type"), diameter)
    if grams is None and metres is None:
        raise HTTPException(400, "give the filament it used: grams or metres (the slicer shows both)")
    if grams is None:
        grams = metres * per_metre
    if metres is None:
        metres = grams / per_metre
    if not 0 < grams <= 5000:
        raise HTTPException(400, "grams must be between 0 and 5000")
    how = body.get("how") if body.get("how") in ("sd", "usb", "other") else "sd"
    project = next(
        (
            p["id"]
            for p in store.list_projects()
            if p.get("filament_id") == fil["id"] and p.get("printer_id", p.get("printer")) == printer
        ),
        None,
    )
    return usage.add(
        {
            "project": project,
            "project_name": fil.get("name", ""),
            "filament_id": fil["id"],
            "filament_name": fil.get("name", ""),
            "printer": printer or None,
            "name": name,
            "date": date,
            "how": how,
            "result": "stopped" if body.get("stopped") else "done",
            "grams": grams,
            "metres": metres,
            "minutes": minutes,
            "source": "entered (from the slicer)",
        }
    )


@app.delete("/api/usage/{eid}")
def usage_remove(eid: str):
    if not usage.remove(eid):
        raise HTTPException(404, "no such entry")
    return {"ok": True}


@app.post("/api/usb/print")
def usb_print(body: dict = Body(...)):
    """Print a test print this app generated, only if the safety check passed."""
    _usb_check()
    try:
        job = runner.get_job(str(body.get("job")))
    except KeyError:
        raise HTTPException(404, "no such job") from None
    name = (job.get("files") or {}).get("gcode")
    if not name or not (job.get("audit") or {}).get("ok"):
        raise HTTPException(400, "this G-code did not pass the safety check")
    _need_current(job)
    try:
        p = USB.need()
        if p.profile is not None and p.profile.id != job["printer"]:
            raise usb.UsbError("this G-code is for the %s" % job["printer"])
        base = _usage_base(job)
        p.print_file(runner.job_dir(job["id"]) / name, job["gcode_name"], job.get("levels"), on_end=lambda j: _log_usb(base, j))
        p.job.update(project=job.get("project"), step=job.get("step"))  # the app links back to the step page
    except usb.UsbError as e:
        raise HTTPException(400, str(e)) from None
    return USB.status()


@app.post("/api/usb/{what}")
def usb_control(what: str):
    _usb_check()
    if what not in ("pause", "resume", "stop"):
        raise HTTPException(404, "unknown")
    try:
        getattr(USB.need(), what)()
    except usb.UsbError as e:
        raise HTTPException(400, str(e)) from None
    return USB.status()


if __name__ == "__main__":
    main()
