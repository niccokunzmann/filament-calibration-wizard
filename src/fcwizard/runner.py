# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Generate a test print: run the filament-calibrator tool in a subprocess, name the files,
and check the G-code with gcode-audit before anyone can download it.

What is shown is what is printed: there is one model per (step, parameters, filament type, printer,
model code) - its *model key*. preview() builds it once (data_dir/previews/<key>/model.stl) and the
step page shows that file. A job slices exactly that file: a plate is sliced from it directly, and a
filament-calibrator tool, which builds its own model before slicing, must build the same bytes
(run_tool.py compares them, FCW_EXPECT_STL) or the job fails. The job keeps a copy of the model and
its key and checksum; a job whose key is no longer the current one (other app version or settings)
is not printed or downloaded: generate it again."""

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
from gcode_audit.keepout import check_keepout

from . import estimate, store
from . import steps as S
from .store import data_dir, slug

RETRACTION_TOOLS = {"retraction_cli", "retraction_speed_cli"}
TIMEOUT = int(os.environ.get("FCW_TIMEOUT", "900"))

_pool = ThreadPoolExecutor(max_workers=int(os.environ.get("FCW_WORKERS", "1")))
_jobs: dict[str, dict] = {}
_procs: dict[str, subprocess.Popen] = {}  # running test-print tools, so a job can be cancelled
_lock = threading.Lock()


def _model_code_version() -> str:
    """Changes when the code that shapes a test model changes: then models are built again and older
    G-codes count as made from another model."""
    import inspect
    from importlib.metadata import PackageNotFoundError, version

    h = hashlib.sha256()
    here = Path(__file__).resolve().parent
    for name in ("run_tool.py", "parts.py", "plate.py"):
        f = here / name
        h.update(f.read_bytes() if f.exists() else b"")
    try:
        h.update(version("filament-calibrator").encode())
    except PackageNotFoundError:
        pass
    h.update(inspect.getsource(sys.modules[__name__].plate_model).encode() if "plate_model" in globals() else b"")
    return h.hexdigest()[:16]


MODEL_VERSION = ""  # set at the end of this module (it reads plate_model's source)


def model_key(project: dict, printer, step: S.Step, params: dict) -> str:
    """The identity of the 3D model of a test print. params must be clean_params() output."""
    return hashlib.sha256(
        json.dumps([step.id, params, project.get("type", "PLA"), printer.id, step.model, MODEL_VERSION], sort_keys=True).encode()
    ).hexdigest()[:24]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def records(project: dict) -> dict:
    """The step records of a calibration: from its printer, its filament or itself (steps.scope)."""
    own = {"both": project.get("steps") or {}}
    for scope, kind, key in (("printer", "my-printers", "printer_id"), ("filament", "filaments", "filament_id")):
        try:
            own[scope] = store.get_item(kind, project.get(key) or "").get("steps") or {}
        except KeyError:
            own[scope] = {}
    return {st.id: own[S.scope(st.id)].get(st.id) or {} for st in S.STEPS}


def _settings(recs: dict) -> dict:
    out = {}
    for st in S.STEPS:
        out.update(((recs.get(st.id) or {}).get("computed") or {}).get("settings") or {})
    return out


def context(project: dict, printer) -> dict:
    """What the suggestions and computations may use: earlier settings, printer, project.

    settings: what this calibration found, on top of starting values from related calibrations
    (other filaments of the same type on this printer, then this filament on other printers).
    own: only what this calibration (with its printer and filament) found."""
    own = _settings(records(project))
    start, sources = {}, {}
    others = [p for p in store.list_projects() if p.get("id") != project.get("id")]
    related = [
        (p, "the same type on this printer")
        for p in others
        if p.get("printer_id") == project.get("printer_id")
        and (p.get("type") or "") == (project.get("type") or "")
        and p.get("filament_id") != project.get("filament_id")
    ]
    related += [
        (p, "this filament on another printer")
        for p in others
        if p.get("filament_id")
        and p.get("filament_id") == project.get("filament_id")
        and p.get("printer_id") != project.get("printer_id")
    ]
    for p, why in related:
        for k, v in _settings({sid: (p.get("steps") or {}).get(sid) or {} for sid in (p.get("steps") or {})}).items():
            start[k], sources[k] = v, "%s (%s)" % (p.get("name") or p["id"], why)
    return {
        "project": project,
        "printer": printer,
        "settings": {**start, **own},
        "own": own,
        "start_sources": {k: v for k, v in sources.items() if k not in own},
    }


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
                v = float(str(v).strip().replace(",", "."))  # a comma works as the decimal point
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
        *(() if "fan_speed" in params else ("--fan-speed", str(int(st.get("fan_percent", pre["fan"]))))),
        "--no-upload",
        "--keep-files",
        "--ascii-gcode",
        "--output-dir",
        str(outdir),
    ]
    if step.tool != "temp_cli":
        argv += ["--nozzle-temp", str(S.nozzle_temp(ctx))]
    return argv + ["--extra-slicer-args"] + slicer_extra(step, ctx)


def slicer_extra(step: S.Step, ctx: dict) -> list[str]:
    """PrusaSlicer options from earlier steps and the printer (shared by the tools and the plates)."""
    pr, st = ctx["printer"], ctx["settings"]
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
    return extra


# ------------------------------------------------------------------ plates and own parts
def is_plate(step: S.Step) -> bool:
    """Built by this app (own part, or several parts on one plate) instead of one filament-calibrator tool."""
    return bool(step.parts or step.own)


def plate_parts(step: S.Step) -> list[S.Step]:
    return [S.BY_ID[p] for p in step.parts] if step.parts else [step]


def part_params(step: S.Step, params: dict, ctx: dict) -> dict:
    """The parameters of each part: the plate's own step uses its params, the others their suggestions."""
    return {p.id: (params if p is step else clean_params(p, {}, ctx)) for p in plate_parts(step)}


def own_options(part: S.Step, params: dict, ctx: dict) -> dict:
    """The options of an own part (fcwizard.parts) from the step's parameters."""
    if part.own == "press_fit":
        return {
            "slot_width": float(params["slot_width"]),
            "low": float(params["scale_min"]),
            "high": float(params["scale_max"]),
            "center": S.expected_gap(ctx)[0],
        }
    if part.own == "peg_fit":
        return {"hole": float(params["hole"]), "gaps": S.peg_gaps(params)}
    raise ValueError("unknown own part %s" % part.own)


def _part_stl(part: S.Step, params: dict, ctx: dict, work: Path, call) -> tuple[Path, dict | None]:
    work.mkdir(parents=True, exist_ok=True)
    if part.own:
        stl, keep = work / "part.stl", work / "keepout.json"
        call(
            [sys.executable, "-m", "fcwizard.parts", part.own, str(stl), str(keep), json.dumps(own_options(part, params, ctx))],
            work,
        )
        return stl, json.loads(keep.read_text())
    argv = build_argv(part, params, ctx, work)
    call(
        [sys.executable, "-m", "fcwizard.run_tool", "--preview", part.tool, *argv],
        work,
        dict(os.environ, FCW_MODEL=json.dumps(part.model)),
    )
    stls = sorted(work.glob("*.stl"))
    if not stls:
        raise ValueError("no 3D model for %s" % part.title)
    return stls[0], None


def plate_model(step: S.Step, params: dict, ctx: dict, work: Path, call) -> tuple[Path, list[dict]]:
    """All parts placed on the bed as one STL (work/plate.stl) and the keep-out areas in bed coordinates."""
    from fcwizard import plate

    parts = []
    for i, (sid, pp) in enumerate(part_params(step, params, ctx).items()):
        part = S.BY_ID[sid]
        stl, keep = _part_stl(part, pp, ctx, work / ("part%d" % i), call)
        parts.append({"name": part.title, "tris": plate.read_stl(stl), "keepout": keep})
    pr = ctx["printer"]
    cx, cy = (float(v) for v in pr.bed_center.split(","))
    tris, keeps = plate.layout(parts, pr.bed_x, pr.bed_y, (cx, cy))
    out = work / "plate.stl"
    plate.write_stl(out, tris)
    return out, keeps


def plate_slice_cmd(step: S.Step, ctx: dict, stl: Path, out: Path) -> list[str]:
    import gcode_lib as gl

    pr, st = ctx["printer"], ctx["settings"]
    pre = S.preset(ctx)
    t, bed = S.nozzle_temp(ctx), int(st.get("bed_temperature", pre["bed"]))
    fan = int(st.get("fan_percent", pre["fan"]))
    bx, by = pr.bed_x, pr.bed_y
    return [
        gl.find_prusaslicer_executable(),
        "--printer-technology",
        "FFF",
        "--export-gcode",
        "--output",
        str(out),
        "--center=" + pr.bed_center,
        "--bed-shape=0x0,%gx0,%gx%g,0x%g" % (bx, bx, by, by),
        "--max-print-height=%g" % pr.max_z,
        "--nozzle-diameter=%g" % float(pr.nozzle),
        "--layer-height=0.2",
        "--first-layer-height=0.2",
        "--extrusion-width=0.45",
        "--skirts=1",
        "--avoid-crossing-perimeters",
        "--temperature=%d" % t,
        "--first-layer-temperature=%d" % t,
        "--bed-temperature=%d" % bed,
        "--first-layer-bed-temperature=%d" % bed,
        "--max-fan-speed=%d" % fan,
        "--min-fan-speed=%d" % fan,
        *slicer_extra(step, ctx),
        str(stl),
    ]


def job_for_step(job: dict, sid: str) -> dict:
    """A plate job as seen from one of its parts' steps: that part's parameters and levels."""
    if sid in (job.get("part_params") or {}) and sid != job.get("step"):
        job = dict(job, params=job["part_params"][sid], levels=(job.get("part_levels") or {}).get(sid))
    return job


def prefill(job: dict, sid: str) -> dict:
    """Measurement fields of a step that its finished test print already fixes (e.g. the line width it was sliced with)."""
    step = S.BY_ID.get(sid)
    if not step or job.get("status") != "done":
        return {}
    j = job_for_step(job, sid)
    name = (j.get("files") or {}).get("gcode")
    gpath = job_dir(j["id"]) / name if name else None
    if gpath is not None and not gpath.exists():
        gpath = None
    out = {}
    for f in step.results:
        if f.prefill is None:
            continue
        try:
            v = f.prefill(j, gpath)
        except (OSError, ValueError, TypeError):
            v = None
        if v is not None:
            out[f.name] = v
    return out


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
    if not step.tool and not is_plate(step):
        raise ValueError("this step has no test print")
    ctx = context(project, printer)
    params = clean_params(step, raw_params, ctx)
    key = model_key(project, printer, step, params)
    d = data_dir() / "previews" / key
    out = d / "model.stl"
    meta = d / "meta.json"
    with _lock:
        lock = _preview_locks.setdefault(key, threading.Lock())
    with lock:
        if out.exists() and meta.exists():
            return out
        work = d / "work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        if is_plate(step):

            def call(cmd, cwd, env=None):
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=str(cwd), env=env)
                if r.returncode != 0:
                    raise ValueError("no 3D model: " + (r.stderr or r.stdout)[-400:].strip())
                return r

            stl, keeps = plate_model(step, params, ctx, work, call)
            shutil.move(str(stl), out)
            shutil.rmtree(work, ignore_errors=True)
            meta.write_text(json.dumps({"key": key, "sha256": sha256_file(out), "keepouts": keeps}))
            return out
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
        if len(stls) != 1:
            raise ValueError("the tool built %d models, expected one" % len(stls))
        shutil.move(str(stls[0]), out)
        shutil.rmtree(work, ignore_errors=True)
        meta.write_text(json.dumps({"key": key, "sha256": sha256_file(out), "keepouts": []}))
        return out


def preview_meta(stl: Path) -> dict:
    return json.loads((Path(stl).parent / "meta.json").read_text())


def job_is_current(job: dict) -> bool:
    """True when the job's G-code was sliced from the model the app shows now for its settings."""
    if not job.get("model_key"):
        return False  # made before models were tracked
    try:
        project = store.get(job["project"])
        printer = _printer_of(job)
        step = S.BY_ID[job["step"]]
        ctx = context(project, printer)
        return job["model_key"] == model_key(project, printer, step, clean_params(step, job.get("params") or {}, ctx))
    except (KeyError, ValueError, OSError):
        return False


def _printer_of(job: dict):
    from . import printers

    return printers.register_all()[job["printer"]]


def job_dir(jid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", jid):
        raise KeyError(jid)
    return data_dir() / "jobs" / jid


def _save(job: dict) -> None:
    d = job_dir(job["id"])
    (d / "job.json").write_text(json.dumps(job, indent=1))


def list_jobs(project: str | None = None, step: str | None = None, limit: int = 20) -> list[dict]:
    """The newest test print jobs first, optionally of one calibration and step (for debugging)."""
    out = []
    root = data_dir() / "jobs"
    for f in root.glob("*/job.json") if root.exists() else []:
        try:
            j = get_job(f.parent.name)
        except (KeyError, ValueError):
            continue
        if (project and j.get("project") != project) or (step and j.get("step") != step):
            continue
        out.append(j)
    out.sort(key=lambda j: j.get("created") or 0, reverse=True)
    return out[: max(1, min(int(limit), 200))]


def job_files(jid: str) -> list[dict]:
    """Every file a job keeps (its 3D model, its G-code or the rejected one, job.json), with sizes."""
    d = job_dir(jid)
    return [{"name": p.name, "bytes": p.stat().st_size} for p in sorted(d.iterdir()) if p.is_file()] if d.exists() else []


def job_file_path(jid: str, name: str) -> Path:
    """A file of a job by its name (only files the job keeps, no paths)."""
    if name not in {f["name"] for f in job_files(jid)}:
        raise KeyError(name)
    return job_dir(jid) / name


def get_job(jid: str) -> dict:
    with _lock:
        if jid in _jobs:
            return dict(_jobs[jid])
    f = job_dir(jid) / "job.json"
    if not f.exists():
        raise KeyError(jid)
    return json.loads(f.read_text())


def _plate_info(step: S.Step, params: dict, ctx: dict) -> dict:
    pp = part_params(step, params, ctx)
    return {
        "part_params": pp,
        "part_levels": {sid: S.BY_ID[sid].levels(p) if S.BY_ID[sid].levels else None for sid, p in pp.items()},
    }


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
        **(_plate_info(step, params, ctx) if step.parts else {}),
        "gcode_name": "%s-%s-%s.gcode" % (base, slug(project.get("name") or project["id"]), printer.id),
        "stl_name": base + ".stl",
        "model_key": model_key(project, printer, step, params),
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


class _Cancelled(Exception):
    pass


def _call(jid: str, cmd: list[str], cwd: Path, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run a command for a job; cancel() stops it with its whole process group (PrusaSlicer too)."""
    p = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=str(cwd),
        env=env or dict(os.environ, PYTHONUNBUFFERED="1"),
        start_new_session=True,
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
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def _run_plate(jid: str, step: S.Step, params: dict, ctx: dict, work: Path) -> tuple[str, str | None]:
    """Build every part, place them on the bed, slice them together. Returns (log, error or None)."""
    logs = []

    def call(cmd, cwd, env=None):
        if get_job(jid).get("status") == "cancelled":
            raise _Cancelled
        r = _call(jid, cmd, cwd, env)
        logs.append((r.stdout + r.stderr)[-4000:])
        if r.returncode != 0:
            raise ValueError("%s failed (exit %d)" % (Path(cmd[0]).name if cmd[1:2] != ["-m"] else cmd[2], r.returncode))
        return r

    try:
        stl = preview(ctx["project"], ctx["printer"], step, params)  # the model the page shows
        keeps = preview_meta(stl).get("keepouts") or []
        if keeps:
            (work / "keepout.json").write_text(json.dumps(keeps))
        shutil.copy(stl, work / "plate.stl")
        call(plate_slice_cmd(step, ctx, work / "plate.stl", work / "plate.gcode"), work)
    except _Cancelled:
        return "\n".join(logs), None
    except (ValueError, OSError) as e:
        return "\n".join(logs), str(e)
    return "\n".join(logs)[-20000:], None


def _run(jid: str, step: S.Step, params: dict, ctx: dict) -> None:
    d = job_dir(jid)
    work = d / "work"
    _update(jid, status="running", started=time.time())
    if get_job(jid).get("status") == "cancelled":
        return
    try:
        if is_plate(step):
            log, err = _run_plate(jid, step, params, ctx, work)
        else:
            shown = preview(ctx["project"], ctx["printer"], step, params)  # the model the page shows
            argv = build_argv(step, params, ctx, work)
            r = _call(
                jid,
                [sys.executable, "-m", "fcwizard.run_tool", step.tool, *argv],
                work,
                dict(os.environ, PYTHONUNBUFFERED="1", FCW_MODEL=json.dumps(step.model), FCW_EXPECT_STL=str(shown)),
            )
            log = (r.stdout + r.stderr)[-20000:]
            err = None if r.returncode == 0 else fits_message(work, ctx["printer"]) or "the tool failed (exit %d)" % r.returncode
        if get_job(jid).get("status") == "cancelled":
            return
        if err:
            _update(jid, status="failed", log=log, error=err, finished=time.time())
            return
    except subprocess.TimeoutExpired:
        _update(jid, status="failed", error="timed out after %d s" % TIMEOUT, finished=time.time())
        return
    except ValueError as e:  # the model could not be built
        _update(jid, status="failed", error=str(e), finished=time.time())
        return
    keeps = json.loads((work / "keepout.json").read_text()) if (work / "keepout.json").exists() else []
    job = get_job(jid)
    gcodes = [p for p in work.glob("*.gcode") if "_raw" not in p.name]
    shown = preview(ctx["project"], ctx["printer"], step, params)
    if preview_meta(shown)["key"] != job["model_key"]:
        _update(jid, status="failed", log=log, error="the model changed while slicing: generate again", finished=time.time())
        return
    shutil.copy(shown, d / job["stl_name"])
    files = {"stl": job["stl_name"]}
    _update(jid, model_sha256=sha256_file(d / job["stl_name"]))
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
    est = estimate.with_heating(est, estimate.heating_minutes(pr.id))  # the slicer leaves out heating
    _update(jid, estimate=est)
    opts = dict(step.audit)
    longest = max([float(params.get(k, 0)) for k in ("end_retraction", "retraction_length")] + [0])
    opts["max_retract"] = max(pr.max_retraction_mm, longest + 0.5) if step.tool in RETRACTION_TOOLS else pr.max_retraction_mm
    try:
        res = audit(str(gpath), printer=pr.audit_printer, material=material_of(ctx["project"]), **opts)
        rep = res.as_dict()
        rep["options"] = opts
        for keep in keeps:  # e.g. the slot of the press-fit block: no travel may cross it
            ok, msg, _ = check_keepout(str(gpath), keep)
            if not ok:
                rep["ok"] = False
                rep["errors"].append(msg)
                rep["error_count"] = rep.get("error_count", 0) + 1
            rep.setdefault("notes", []).append(msg)
    except Exception as e:  # the audit must never be skipped silently
        rep = {"ok": False, "errors": ["the safety check crashed: %s" % e], "warnings": []}
    if rep["ok"]:
        files["gcode"] = job["gcode_name"]
        status = "done"
    else:
        gpath.rename(gpath.with_suffix(".gcode.rejected"))
        status = "rejected"
    shutil.rmtree(work, ignore_errors=True)
    _update(jid, status=status, log=log, files=files, audit=rep, keepouts=keeps, finished=time.time())


MODEL_VERSION = _model_code_version()
