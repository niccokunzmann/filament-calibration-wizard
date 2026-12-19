#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Generate packaging/flatpak/python3-deps.json from uv.lock (after child-time-keeper's tool).

The Flatpak build has no network, so every wheel is a source with URL + sha256, in exactly the
versions of uv.lock, for the Python of the GNOME runtime. gcode-audit and this app are built from
source by their own modules. Packages that CadQuery pulls in but generating the test parts never
imports are left out (the same list as in the Dockerfile).

    make flatpak-deps
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import tomllib
from packaging.markers import Marker

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "packaging" / "flatpak" / "python3-deps.json"
PY = (3, 13)  # Python of org.gnome.Platform 50
ARCHES = ("x86_64",)  # cadquery-ocp and vtk: x86_64 wheels; aarch64 to be checked
FROM_SOURCE = {"gcode-audit"}
UNUSED = {
    "trame",
    "trame-client",
    "trame-common",
    "trame-components",
    "trame-server",
    "trame-vtk",
    "trame-vuetify",
    "wslink",
    "aiohttp",
    "numba",
    "llvmlite",
    "scipy",
    "matplotlib",
    "contourpy",
    "cycler",
    "kiwisolver",
    "pygments",
}
WHEEL_RE = re.compile(r"^(?P<name>[^-]+)-(?P<ver>[^-]+)(-\d[^-]*)?-(?P<py>[^-]+)-(?P<abi>[^-]+)-(?P<plat>[^-]+)\.whl$")
ENV = {
    "python_version": "%d.%d" % PY,
    "python_full_version": "%d.%d.0" % PY,
    "sys_platform": "linux",
    "platform_system": "Linux",
    "os_name": "posix",
    "implementation_name": "cpython",
    "platform_python_implementation": "CPython",
    "platform_machine": "x86_64",
    "extra": "",
}


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def requirements() -> dict[str, str]:
    cmd = [
        "uv",
        "export",
        "--frozen",
        "--no-dev",
        "--group",
        "flatpak-build",
        "--no-emit-project",
        "--no-hashes",
        "--no-header",
        "--no-annotate",
    ]
    for p in sorted(FROM_SOURCE):
        cmd += ["--no-emit-package", p]
    out = subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True, text=True).stdout
    reqs = {}
    for raw in out.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "-e", ".")):
            continue
        spec, _, marker = line.partition(";")
        if marker.strip() and not Marker(marker.strip()).evaluate(ENV):
            continue
        name, ver = spec.strip().split("==")
        name = norm(name.split("[")[0])
        if name not in UNUSED:
            reqs[name] = ver.strip()
    return reqs


def score(fname: str, arch: str) -> int | None:
    """Higher is better; None = not installable on this arch / Python."""
    m = WHEEL_RE.match(fname)
    if not m:
        return None
    pys, abi, plats = m["py"].split("."), m["abi"], m["plat"].split(".")
    cp = "cp%d%d" % PY
    if plats == ["any"]:
        return 1 if any(p in ("py3", "py%d%d" % PY, cp) or p.startswith("py2.py3") for p in pys) else None
    if not any(p.startswith("manylinux") and p.endswith(arch) for p in plats):
        return None
    if cp in pys and abi in (cp, "none"):
        return 3
    if abi == "abi3" and any(p.startswith("cp3") and int(p[3:]) <= PY[1] for p in pys):
        return 2
    return None


def main() -> int:
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    packages: dict[str, list] = {}
    for p in lock["package"]:
        packages.setdefault(norm(p["name"]), []).append(p)
    sources, missing = [], []
    for name, ver in sorted(requirements().items()):
        pkg = next((p for p in packages.get(name, []) if p.get("version") == ver), None)
        if pkg is None:
            missing.append("%s==%s not in uv.lock" % (name, ver))
            continue
        for arch in ARCHES:
            best = None
            for whl in pkg.get("wheels", []):
                s = score(whl["url"].rsplit("/", 1)[1], arch)
                if s is not None and (best is None or s > best[0]):
                    best = (s, whl)
            if best is None:
                missing.append("no wheel for %s==%s on %s, Python %d.%d" % (name, ver, arch, *PY))
                continue
            entry = {"type": "file", "url": best[1]["url"], "sha256": best[1]["hash"].removeprefix("sha256:")}
            if entry not in sources:
                sources.append(entry)
    if missing:
        print("\n".join(missing), file=sys.stderr)
        return 1
    module = {
        "name": "python3-deps",
        "buildsystem": "simple",
        "build-commands": ["pip3 install --no-index --no-deps --no-build-isolation --prefix=${FLATPAK_DEST} *.whl"],
        "sources": sources,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(module, indent=2) + "\n")
    print("Wrote %s with %d wheels" % (OUT.relative_to(ROOT), len(sources)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
