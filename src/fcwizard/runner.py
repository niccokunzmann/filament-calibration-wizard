# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Generate a test print: run the filament-calibrator tool in a subprocess, name the files,
and check the G-code with gcode-audit before anyone can download it."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gcode_audit import audit

from . import estimate
from . import steps as S
from .store import data_dir, slug

RETRACTION_TOOLS = {"retraction_cli", "retraction_speed_cli"}
TIMEOUT = int(os.environ.get("FCW_TIMEOUT", "900"))

_pool = ThreadPoolExecutor(max_workers=int(os.environ.get("FCW_WORKERS", "1")))
_jobs: dict[str, dict] = {}
_procs: dict[str, subprocess.Popen] = {}  # running test-print tools, so a job can be cancelled
_lock = threading.Lock()


def context(project: dict, printer) -> dict:
    """What the suggestions and computations may use: earlier settings, printer, project."""
    settings = {}
    for st in S.STEPS:
        rec = project.get("steps", {}).get(st.id) or {}
        settings.update((rec.get("computed") or {}).get("settings") or {})
    return {"project": project, "printer": printer, "settings": settings}


def clean_params(step: S.Step, raw: dict, ctx: dict) -> dict:
    """Validate the parameters against the step's definitions (types, limits)."""
    out = {}
    for p in step.params:
        v = raw.get(p.name)
        if v in (None, ""):
            v = p.suggest(ctx) if p.suggest else None
        if v is None:
            raise ValueError("%s is missing" % p.label)
        if p.type in ("float", "int"):
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError("%s: %r is not a number" % (p.label, v)) from None
            if (p.min is not None and v < p.min) or (p.max is not None and v > p.max):
                raise ValueError("%s must be between %s and %s" % (p.label, p.min, p.max))
            v = int(round(v)) if p.type == "int" else v
        elif p.type == "floats":
            vals = S.nums(v)
            if not vals or len(vals) > 20:
                raise ValueError("%s: 1 to 20 numbers, separated by commas" % p.label)
            v = ",".join("%g" % x for x in vals)
        elif p.type == "select":
            if v not in (p.choices or []):
                raise ValueError("%s must be one of %s" % (p.label, ", ".join(p.choices or [])))
        else:
            v = re.sub(r"[^A-Za-z0-9 .,+-]", "", str(v))[:16]
        out[p.name] = v
    if step.tool in RETRACTION_TOOLS:
        longest = out.get("end_retraction", out.get("retraction_length", 0))
        if float(longest) > ctx["printer"].max_retraction_mm:
            raise ValueError("retraction longer than %g mm is not allowed on this printer" % ctx["printer"].max_retraction_mm)
    return out


def fmt(v) -> str:
    return "%g" % v if isinstance(v, float) else str(v)


def build_argv(step: S.Step, params: dict, ctx: dict, outdir: Path) -> list[str]:
    pr, proj, st = ctx["printer"], ctx["project"], ctx["settings"]
    pre = S.preset(ctx)
    argv = []
    for k, v in params.items():
        argv += ["--" + k.replace("_", "-"), fmt(v)]
    argv += [
        "--filament-type",
        proj.get("type", "PLA"),
        "--nozzle-size",
        fmt(float(pr.nozzle)),
        "--printer",
        pr.fc_name,
        "--bed-center",
        pr.bed_center,
        "--bed-temp",
        str(int(st.get("bed_temperature", pre["bed"]))),
        "--fan-speed",
        str(int(st.get("fan_percent", pre["fan"]))),
        "--no-upload",
        "--keep-files",
        "--ascii-gcode",
        "--output-dir",
        str(outdir),
    ]
    if step.tool != "temp_cli":
        argv += ["--nozzle-temp", str(S.nozzle_temp(ctx))]
    extra = ["--gcode-flavor=marlin2"]
    if "filament_diameter" in st:
        extra.append("--filament-diameter=%g" % st["filament_diameter"])
    if "extrusion_multiplier" in st and step.tool not in ("em_cli",):
        extra.append("--extrusion-multiplier=%g" % st["extrusion_multiplier"])
    if step.tool not in RETRACTION_TOOLS:
        extra.append("--retract-length=%g" % float(st.get("retraction_mm", pr.suggest.get("retraction_length", 0.8))))
        extra.append("--retract-speed=%g" % float(st.get("retraction_speed_mm_s", pr.suggest.get("retraction_speed", 35))))
    extra += list(step.slicer)
    extra += ["--start-gcode=" + pr.start_prusaslicer(), "--end-gcode=" + pr.end_prusaslicer()]
    return argv + ["--extra-slicer-args"] + extra


def rewrite_firmware_retraction(text: str, default_speed: float) -> tuple[str, int]:
    """For firmware without FWRETRACT: turn M207 S<len> [F<mm/min>] + G10/G11 into G1 E moves.

    The retraction tests vary the retraction per level with M207. Without firmware retraction
    the printer ignores G10/G11 and the test would show no retraction at all."""
    length, feed, relative = 0.0, default_speed * 60, False
    out, n = [], 0
    for line in text.split("\n"):
        code = line.split(";", 1)[0].strip().upper()
        word = code.split(" ", 1)[0] if code else ""
        if word == "M82":
            relative = False
        elif word == "M83":
            relative = True
        if word == "M207":
            for part in code.split()[1:]:
                if part[0] == "S":
                    length = float(part[1:])
                elif part[0] == "F":
                    feed = float(part[1:])
            out.append("; " + line.strip() + "  (rewritten: retraction %.2f mm at %.0f mm/s)" % (length, feed / 60))
            continue
        if word in ("G10", "G11") and length > 0:
            e = -length if word == "G10" else length
            move = "G1 E%.4f F%.0f ; %s" % (e, feed, "retract" if word == "G10" else "unretract")
            out += [move] if relative else ["M83", move, "M82"]
            n += 1
            continue
        if word in ("G10", "G11"):
            out.append("; " + line.strip() + " (no retraction)")
            continue
        out.append(line)
    return "\n".join(out), n


def fits_message(work: Path, printer) -> str | None:
    """If the slicer refused the model: say how big it is compared with the bed."""
    import struct

    for stl in work.glob("*.stl"):
        data = stl.read_bytes()
        if len(data) < 84:
            continue
        n = struct.unpack("<I", data[80:84])[0]
        xs, ys = [], []
        for i in range(n):
            off = 84 + i * 50 + 12
            for k in range(3):
                x, y, _ = struct.unpack("<3f", data[off + 12 * k : off + 12 * k + 12])
                xs.append(x)
                ys.append(y)
        if xs:
            w, d = max(xs) - min(xs), max(ys) - min(ys)
            if w > printer.bed_x - 10 or d > printer.bed_y - 10:
                return "the test is %.0f x %.0f mm, too big for the %g x %g mm bed: choose fewer or smaller values" % (
                    w,
                    d,
                    printer.bed_x,
                    printer.bed_y,
                )
    return None


_preview_locks: dict[str, threading.Lock] = {}


def preview(project: dict, printer, step: S.Step, raw_params: dict) -> Path:
    """The 3D model this step would print with these parameters (STL only, no slicing), cached."""
    if not step.tool:
        raise ValueError("this step has no test print")
    ctx = context(project, printer)
    params = clean_params(step, raw_params, ctx)
    key = hashlib.sha256(
        json.dumps([step.id, params, project.get("type", "PLA"), printer.id, step.model], sort_keys=True).encode()
    ).hexdigest()[:24]
    d = data_dir() / "previews" / key
    out = d / "model.stl"
    with _lock:
        lock = _preview_locks.setdefault(key, threading.Lock())
    with lock:
        if out.exists():
            return out
        work = d / "work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        argv = build_argv(step, params, ctx, work)
        r = subprocess.run(
            [sys.executable, "-m", "fcwizard.run_tool", "--preview", step.tool, *argv],
            capture_output=True,
            text=True,
            timeout=300,
            cwd=str(work),
            env=dict(os.environ, FCW_MODEL=json.dumps(step.model)),
        )
        stls = sorted(work.glob("*.stl"))
        if r.returncode != 0 or not stls:
            raise ValueError("no 3D model: " + (r.stderr or r.stdout)[-400:].strip())
        shutil.move(str(stls[0]), out)
        shutil.rmtree(work, ignore_errors=True)
        return out


def job_dir(jid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", jid):
        raise KeyError(jid)
    return data_dir() / "jobs" / jid


def _save(job: dict) -> None:
    d = job_dir(job["id"])
    (d / "job.json").write_text(json.dumps(job, indent=1))


def get_job(jid: str) -> dict:
    with _lock:
        if jid in _jobs:
            return dict(_jobs[jid])
    f = job_dir(jid) / "job.json"
    if not f.exists():
        raise KeyError(jid)
    return json.loads(f.read_text())


def start(project: dict, printer, step: S.Step, raw_params: dict) -> dict:
    ctx = context(project, printer)
    params = clean_params(step, raw_params, ctx)
    jid = uuid.uuid4().hex
    d = job_dir(jid)
    (d / "work").mkdir(parents=True)
    base = "%s-%s" % (step.short, step.file_params(params)) if step.file_params else step.short
    job = {
        "id": jid,
        "project": project["id"],
        "step": step.id,
        "printer": printer.id,
        "params": params,
        "status": "queued",
        "created": time.time(),
        "log": "",
        "files": {},
        "audit": None,
        "levels": step.levels(params) if step.levels else None,
        "gcode_name": "%s-%s-%s.gcode" % (base, slug(project.get("name") or project["id"]), printer.id),
        "stl_name": base + ".stl",
    }
    with _lock:
        _jobs[jid] = job
    _save(job)
    _pool.submit(_run, jid, step, params, ctx)
    return dict(job)


def _kill(p: subprocess.Popen) -> None:
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        p.terminate()


def material_of(project: dict) -> str:
    """The material for the safety check (its temperature window); unknown types are checked as PLA."""
    from gcode_audit import MATERIALS

    t = str(project.get("type") or "PLA").lower()
    return t if t in MATERIALS else "pla"


def cancel(jid: str) -> dict:
    """Stop a test print that is still being made. Nothing is left behind but the log."""
    job = get_job(jid)
    if job.get("status") not in ("queued", "running"):
        return job
    job = _update(jid, status="cancelled", error="cancelled", finished=time.time())
    with _lock:
        p = _procs.get(jid)
    if p is not None:
        _kill(p)
    return job


def _update(jid: str, **kw) -> dict:
    with _lock:
        if _jobs[jid].get("status") == "cancelled" and "status" in kw and kw["status"] != "cancelled":
            return dict(_jobs[jid])  # a cancelled job stays cancelled
        _jobs[jid].update(kw)
        job = dict(_jobs[jid])
    _save(job)
    return job


def _run(jid: str, step: S.Step, params: dict, ctx: dict) -> None:
    d = job_dir(jid)
    work = d / "work"
    _update(jid, status="running", started=time.time())
    argv = build_argv(step, params, ctx, work)
    if get_job(jid).get("status") == "cancelled":
        return
    try:
        p = subprocess.Popen(
            [sys.executable, "-m", "fcwizard.run_tool", step.tool, *argv],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=str(work),
            env=dict(os.environ, PYTHONUNBUFFERED="1", FCW_MODEL=json.dumps(step.model)),
            start_new_session=True,  # cancel stops PrusaSlicer too
        )
        with _lock:
            _procs[jid] = p
        try:
            out, err = p.communicate(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            _kill(p)
            p.communicate()
            raise
        finally:
            with _lock:
                _procs.pop(jid, None)
        if get_job(jid).get("status") == "cancelled":
            return
        r = subprocess.CompletedProcess(p.args, p.returncode, out, err)
        log = (r.stdout + r.stderr)[-20000:]
        if r.returncode != 0:
            err = fits_message(work, ctx["printer"]) or "the tool failed (exit %d)" % r.returncode
            _update(jid, status="failed", log=log, error=err, finished=time.time())
            return
    except subprocess.TimeoutExpired:
        _update(jid, status="failed", error="timed out after %d s" % TIMEOUT, finished=time.time())
        return
    job = get_job(jid)
    gcodes = [p for p in work.glob("*.gcode") if "_raw" not in p.name]
    stls = sorted(work.glob("*.stl"))
    files = {}
    if stls:
        shutil.copy(stls[0], d / job["stl_name"])
        files["stl"] = job["stl_name"]
    if not gcodes:
        _update(jid, status="failed", log=log, error="no G-code was written", files=files, finished=time.time())
        return
    gpath = d / job["gcode_name"]
    shutil.copy(gcodes[0], gpath)
    pr = ctx["printer"]
    if step.tool in RETRACTION_TOOLS and not pr.firmware_retraction:
        text, n = rewrite_firmware_retraction(gpath.read_text(), float(pr.suggest.get("retraction_speed", 35)))
        gpath.write_text(text)
        log += "\nrewrote %d firmware retractions (G10/G11) into G1 E moves\n" % n
    try:
        est = estimate.from_gcode(gpath, ctx["project"].get("type"), float(ctx["settings"].get("filament_diameter") or 1.75))
    except (OSError, ValueError):
        est = None
    _update(jid, estimate=est)
    opts = dict(step.audit)
    longest = max([float(params.get(k, 0)) for k in ("end_retraction", "retraction_length")] + [0])
    opts["max_retract"] = max(pr.max_retraction_mm, longest + 0.5) if step.tool in RETRACTION_TOOLS else pr.max_retraction_mm
    try:
        res = audit(str(gpath), printer=pr.audit_printer, material=material_of(ctx["project"]), **opts)
        rep = res.as_dict()
        rep["options"] = opts
    except Exception as e:  # the audit must never be skipped silently
        rep = {"ok": False, "errors": ["the safety check crashed: %s" % e], "warnings": []}
    if rep["ok"]:
        files["gcode"] = job["gcode_name"]
        status = "done"
    else:
        gpath.rename(gpath.with_suffix(".gcode.rejected"))
        status = "rejected"
    shutil.rmtree(work, ignore_errors=True)
    _update(jid, status=status, log=log, files=files, audit=rep, finished=time.time())
