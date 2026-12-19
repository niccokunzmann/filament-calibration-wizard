<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: 2026 Nicco Kunzmann -->
# Decisions

Decisions that are not obvious from the code, newest first, with the reason.

## 2026-12-19

- **Flatpak like child-time-keeper** (user: "an installable package/flatpak like the other flatpak that was built, served from gh pages"): offline build with every wheel from uv.lock (tools/gen_flatpak_deps.py), single-file bundle on the GitHub release, OSTree repository + .flatpakref on GitHub Pages, signed with a key from `make gpg-key`.
- **Flatpak based on Flathub's PrusaSlicer** (`base: com.prusa3d.PrusaSlicer`, GNOME 50 runtime): PrusaSlicer has no Linux AppImage any more and building it is long; the base app brings /app/bin/prusa-slicer (2.9.8). Its own desktop entry is removed: only its command line is used.
- **Own window (GTK 4 + WebKit 6), not the browser**: the default browser is not wanted for this (and the app needs no network permission: the server runs on 127.0.0.1 inside the sandbox, unreachable from outside). Downloads go to ~/Downloads; external links open in the browser only when clicked.
- **x86_64 only for now**: cadquery-ocp and vtk wheels for aarch64 were not checked.
- **Built on filament-calibrator 0.4.0 (pinned)** (user: use the existing package as a base). It already models and slices 11 tests; the app adds the guide's order, measurements, formulas, printer profiles and the safety check. Pinned because printers.py registers printers into gcode-lib internals (_presets).
- **Printers are registered at runtime** (printers.py) instead of patching filament-calibrator: gcode-lib only knows Prusa/Bambu-style printers; a YAML profile adds bed size, limits and start/end G-code.
- **Start/end G-code always passed by the app** (--extra-slicer-args with real line breaks): filament-calibrator escapes newlines as "\\n", which PrusaSlicer 2.9.2 (Debian) keeps as one comment line, so the printer was never homed (found by gcode-audit).
- **Firmware retraction rewritten** for printers without FWRETRACT: the retraction tests use M207 + G10/G11; the stock Vyper firmware (Marlin example config) has FWRETRACT and LIN_ADVANCE off, so the app turns them into G1 E moves; Linear Advance shows a warning.
- **Debian image, not Alpine** (user asked for Alpine if possible): cadquery-ocp (OpenCascade) has only manylinux wheels; Debian trixie ships PrusaSlicer 2.9.2. Unused CadQuery extras (trame viewer, numba, scipy, matplotlib) are removed: 4.0 -> 3.5 GB, all test prints still pass.
- **A G-code that fails the safety check cannot be downloaded** (renamed .gcode.rejected; the API only serves files listed in the job).
- **Only one test print at a time** (FCW_WORKERS=1): slicing is CPU and memory heavy; parameters are validated (types, ranges, max retraction per printer, label text) before anything runs.
- **Bridge test default 10-40 mm on beds under 320 mm**: 10-60 mm is 305 mm wide; a test that does not fit gets a clear message with its size.
- **No bot protection yet**: compose binds to 127.0.0.1 by default. For a public deployment put it behind a reverse proxy with authentication (README). The earlier request for a public generator service with bot protection was paused in favour of this app.
- **Prompts are recorded with ai-prompt-auto-commit** (pre-commit), as in child-time-keeper: prompts go to .prompts/ and into the commit messages. docs/prompts.md keeps the prompts from before.
- **pre-commit for all checks** (ruff, REUSE, secrets, file hygiene), the same setup as child-time-keeper.
