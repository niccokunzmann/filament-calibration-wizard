# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Build the GitHub Pages site: the Flatpak repository plus how to install it.

    python3 packaging/pages/build_site.py --repo repo --out site [--version 0.1.0] [--gpg-public-key public.gpg]

site/repo/                 the Flatpak (OSTree) repository
site/<app>.flatpakref      one-click install (also adds the repository)
site/filament-calibration-wizard.flatpakrepo
site/filament-calibration-wizard.gpg   public key the repository is signed with (if signed)
site/index.html, version.txt"""

from __future__ import annotations

import argparse
import base64
import html
import shutil
import subprocess
import sys
from pathlib import Path

APP_ID = "io.github.niccokunzmann.FilamentCalibrationWizard"
NAME = "filament-calibration-wizard"
TITLE = "Filament Calibration"
BASE = "https://niccokunzmann.github.io/filament-calibration-wizard/"
HOMEPAGE = "https://github.com/niccokunzmann/filament-calibration-wizard"
FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"
# The key shared with child-time-keeper; the repository must be signed with it.
PUBLISHED_KEY = Path(__file__).resolve().parents[1] / "flatpak" / "flatpak-repo.gpg"


def fingerprint(key: Path) -> str:
    out = subprocess.run(["gpg", "--show-keys", "--with-colons", str(key)], capture_output=True, text=True, check=True).stdout
    return next(line.split(":")[9] for line in out.splitlines() if line.startswith("fpr:"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", default="site")
    ap.add_argument("--version", default="")
    ap.add_argument("--base-url", default=BASE)
    ap.add_argument("--gpg-public-key")
    a = ap.parse_args()
    out, base = Path(a.out), a.base_url.rstrip("/") + "/"
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(a.repo, out / "repo")
    gpg = ""
    if a.gpg_public_key:
        if fingerprint(Path(a.gpg_public_key)) != fingerprint(PUBLISHED_KEY):
            sys.exit(
                "the repository is signed with %s, but the published key is %s"
                % (fingerprint(Path(a.gpg_public_key)), fingerprint(PUBLISHED_KEY))
            )
        key = Path(a.gpg_public_key).read_bytes()
        gpg = "GPGKey=%s\n" % base64.b64encode(key).decode()
        (out / (NAME + ".gpg")).write_bytes(key)
    (out / (APP_ID + ".flatpakref")).write_text(
        "[Flatpak Ref]\nName=%s\nBranch=stable\nTitle=%s\nUrl=%srepo/\nRuntimeRepo=%s\nIsRuntime=false\n"
        "SuggestRemoteName=%s\nHomepage=%s\n%s" % (APP_ID, TITLE, base, FLATHUB, NAME, HOMEPAGE, gpg)
    )
    (out / (NAME + ".flatpakrepo")).write_text(
        "[Flatpak Repo]\nTitle=%s\nUrl=%srepo/\nHomepage=%s\nComment=Calibrate a new 3D printer filament step by step\n%s"
        % (TITLE, base, HOMEPAGE, gpg)
    )
    (out / "version.txt").write_text(a.version.removeprefix("v") + "\n")
    no_verify = "" if gpg else " --no-gpg-verify"
    install = "flatpak install --user %s%s.flatpakref" % (base, APP_ID)
    if not gpg:
        install = "flatpak remote-add --user --if-not-exists%s %s %s%s.flatpakrepo\nflatpak install --user %s %s" % (
            no_verify,
            NAME,
            base,
            NAME,
            NAME,
            APP_ID,
        )
    (out / "index.html").write_text(
        """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s</title>
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#2b2218;background:#faf7f2}
pre{background:#efe7da;padding:.8rem;border-radius:6px;overflow:auto}a{color:#8a5a2b}</style></head><body>
<h1>%(title)s</h1>
<p>Calibrate a new 3D printer filament step by step: measure, print small tests, enter what you see,
and get the slicer settings. Test prints are made with filament-calibrator and PrusaSlicer (included),
and every G-code passes a safety check before it can be saved. Version %(version)s.</p>
<h2>Install (Linux, Flatpak)</h2>
<pre>%(install)s</pre>
<p>Start it from the app menu (<i>Filament Calibration</i>) or with <code>flatpak run %(app)s</code>.
Updates: <code>flatpak update</code>.</p>
<p><a href="%(home)s">Source code, Docker Compose setup and documentation</a> · GPL-3.0-or-later</p>
</body></html>
"""
        % {
            "title": html.escape(TITLE),
            "install": html.escape(install),
            "app": APP_ID,
            "home": HOMEPAGE,
            "version": html.escape(a.version.removeprefix("v") or "(development)"),
        }
    )
    print("site in %s (signed: %s)" % (out, bool(gpg)))


if __name__ == "__main__":
    main()
