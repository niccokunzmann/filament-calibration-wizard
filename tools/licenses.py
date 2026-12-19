# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Write src/fcwizard/static/licenses.json for the Licenses tab of the About page.

    make licenses

The app's own files: from REUSE (reuse spdx), grouped by license and copyright.
The Python packages it runs with: the runtime dependencies in uv.lock (uv export --no-dev),
their licenses from pip-licenses. The Flatpak also contains PrusaSlicer and the GNOME runtime."""

import collections
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "fcwizard" / "static" / "licenses.json"


def run(*cmd):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout


def own_files():
    spdx = run("reuse", "spdx")
    groups = collections.defaultdict(list)
    for block in spdx.split("\nFileName: ")[1:]:
        name = block.split("\n", 1)[0].removeprefix("./")
        lic = sorted(set(re.findall(r"^LicenseInfoInFile: (.+)$", block, re.M)))
        cr = re.search(r"^FileCopyrightText: <text>(.*?)</text>", block, re.M | re.S)
        key = (
            " AND ".join(lic) or "NOASSERTION",
            (cr.group(1).strip() if cr else "").replace("SPDX-" + "FileCopyrightText: ", ""),
        )
        groups[key].append(name)
    out = []
    for (lic, cr), files in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        top = sorted({f.split("/")[0] if f.count("/") < 2 else "/".join(f.split("/")[:3]) for f in files})
        out.append({"license": lic, "copyright": cr, "files": len(files), "where": top[:12]})
    return out


def packages():
    req = run("uv", "export", "--no-dev", "--no-hashes", "--no-emit-project", "--format", "requirements-txt")
    names = {
        re.split(r"[=<>\[ ;]", line, maxsplit=1)[0].lower().replace("_", "-")
        for line in req.splitlines()
        if line and line[0].isalnum()
    }
    names.discard("gcode-audit")  # path dependency: listed below with the others from the venv
    data = json.loads(
        run(
            sys.executable,
            "-m",
            "piplicenses",
            "--python",
            str(ROOT / ".venv/bin/python"),
            "--format=json",
            "--with-urls",
            "--from=mixed",
        )
    )
    out = []
    for p in data:
        n = p["Name"].lower().replace("_", "-")
        if n in names or n == "gcode-audit":
            out.append({"name": p["Name"], "version": p["Version"], "license": p["License"], "url": p["URL"]})
    return sorted(out, key=lambda p: p["name"].lower())


def main():
    doc = {
        "app": own_files(),
        "packages": packages(),
        "bundled": [
            {
                "name": "PrusaSlicer",
                "license": "AGPL-3.0-or-later",
                "url": "https://github.com/prusa3d/PrusaSlicer",
                "note": "slices the test prints (in the Flatpak, from Flathub)",
            },
            {
                "name": "GNOME runtime",
                "license": "various free licenses",
                "url": "https://flathub.org/",
                "note": "GTK, WebKit and the Python of the Flatpak",
            },
        ],
    }
    OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    print("%s: %d groups of own files, %d packages" % (OUT.relative_to(ROOT), len(doc["app"]), len(doc["packages"])))


if __name__ == "__main__":
    main()
