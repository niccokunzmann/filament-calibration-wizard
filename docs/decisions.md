<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: 2026 Nicco Kunzmann -->
# Decisions

Decisions that are not obvious from the code, newest first, with the reason.

## 2026-12-20 — agents can use everything, slicer pages

- **MCP covers every function of the app** (user: "make sure that the MCP server is always able to use the app for all functionality"). Added: add printer, delete calibration, save a job's G-code/STL to Downloads, setting guide, any page, and on USB connect/disconnect, the printer buttons and printing a checked test print. Kept out: free G-code or commands (only the app's fixed actions with checked values), file paths, and the agents switch (consent stays with the person). Connect, print and delete need `confirm: true`, and the instructions tell the agent to ask first, because connecting can restart a printer that prints from its SD card.
- **Slicer pages convert units** instead of copying one number: PrusaSlicer/OrcaSlicer support thresholds are measured from the bed (90 − Cura's angle), PrusaSlicer shrinkage is the shrink in %, OrcaSlicer's is the resulting size in %, Cura's is the scale; the hole/peg results are errors, so the compensations are minus half of them per side. The export uses the same code, which also fixed the old export (it copied the support angle and the XY compensation without converting).

## 2026-12-19 — printer, filament, calibration

- **Three owners for settings** (user: "some settings are valid by printer … some depend only on the filament … some on both"). E-steps → printer, diameter → filament (strictly per spool, but kept per filament), all test prints → filament on printer: a printer's thermometer, Bowden or direct drive, hot end and fan duct change temperature, retraction, flow, overhangs and fits. Starting values (not results) come from other filaments of the same type on the same printer, then the same filament on other printers. Own printers live in `data/my-printers/` because `data/printers/` already holds user printer models.

## 2026-12-19 — desktop only

- **Docker removed for now** (user: "for now, remove docker from the filament app"; 2026-12-19): the app ships as a desktop Flatpak only. Dockerfile, compose.yaml, the CI image job and the README section are gone; test prints and `make estimates` run in the installed Flatpak (it has PrusaSlicer). The tollbooth bot protection stays in the code, off by default, for serving `make run` on a network later.

## 2026-12-19 — printer on USB

- **Only audited prints and fixed actions over USB, no console**: a mistyped command (or an agent) cannot
  crash the head or overheat the nozzle. Values are checked against the printer profile; extruding always
  waits for the nozzle temperature first (M109).
- **USB is off in the web server** (FCW_USB, set by the desktop app): a public server must not drive a printer.
- **Flatpak --device=all**: Flatpak has no narrower permission for serial ports.
- **FCW_FAKE_PRINTER=only for tests**: real ports are hidden and refused, because opening the port can
  reset a printer in the middle of a print.

## 2026-12-19 — measuring pictures

- **Pictures are rendered, not photographed**: `make guides` builds the real test models, renders them in
  Blender with a modelled caliper and puts numbered badges on them, so pictures always match the models
  and the field numbers. Photos of real prints can replace them later.
- **3D preview without slicing**: the tool runs with its slicer call stopped after the STL is written
  (run_tool --preview), cached per parameter set, so the preview takes 2-15 s instead of a full slice.

## 2026-12-19

- **Bot protection with tollbooth** (user: "use the bot blocker lib from pypi for web serving", then "tollbooth is cool"): on by default in the Docker image, off in the desktop app. tollbooth 0.3.9.2's ASGI part refused every request (its rules look up "CF-Worker"/"Accept" but ASGI header names are lower case, and `CF-Worker: .*` also matches a missing header) and crashed on every request it let through (`state.tollbooth = …` on Starlette's dict): botprotect.py loads its default rules with lower-case names and `.+`, and gives it a state dict that takes attributes. It also trusts the first `X-Forwarded-For` entry, which clients can set: the header is removed and uvicorn's proxy handling (FORWARDED_ALLOW_IPS) decides the address. Worth reporting upstream.
- **Flatpak signing key shared with child-time-keeper** (user: "reuse the signing key from the other repo, so that I can create a common flatpak repo"): fingerprint C04C B052 … A158 FD2E; `make flatpak-sign`, `make site` and CI refuse any other key.
- **Desktop window: no proxy, no network monitor** (user: "GDBus.Error:org.freedesktop.portal.Error.NotAllowed … when started"): without network permission the desktop portal refuses its NetworkMonitor/ProxyResolver, and WebKit then showed that error instead of the page. GIO_USE_PROXY_RESOLVER=dummy, GIO_USE_NETWORK_MONITOR=base and WebKit's NO_PROXY: the page only comes from 127.0.0.1. `make flatpak-test` now also loads the page in the window (GTK broadway, nothing appears on screen).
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
