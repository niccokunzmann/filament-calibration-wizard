<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: 2026 Nicco Kunzmann -->
# Filament calibration wizard

A small web app (FastAPI + plain JS) that walks through calibrating a new filament, step by step,
following the guide "Perfect Prints: the Ultimate Guide to Filament Calibration" (ideas only: the guide is
CC BY-NC-SA, so none of its text or files are copied). Test prints come from filament-calibrator
(PyPI, GPL-3.0); every G-code passes gcode-audit (~/gcode-audit) before it can be downloaded.

- src/fcwizard: steps.py (the steps, suggestions, formulas), runner.py (jobs, slicing in a subprocess,
  file names, audit), printers.py + printers/*.yaml (printer profiles, registered into gcode-lib at runtime),
  store.py (one YAML per filament under $FCW_DATA), app.py (API), static/ (frontend, three.js viewer).
- Test prints need PrusaSlicer: `make flatpak flatpak-test` runs test prints inside the installed Flatpak;
  `make estimates` slices every test there too.
- File names: `<test>-<parameters>-<filament>-<printer>.gcode` (printer last).
- The app ships as a desktop Flatpak only; the Docker setup was removed (decisions.md).

## Working here (agents MUST follow)
- `make setup` once (venv, pre-commit hooks). `make check` before every commit: tests + all pre-commit hooks.
- pre-commit (.pre-commit-config.yaml) refuses API keys/tokens, REUSE errors and unformatted code.
- Log every decision that is not obvious from the code in docs/decisions.md (newest first, with the reason).
- Prompts are recorded by ai-prompt-auto-commit (.prompts/, appended to each commit message).
  docs/prompts.md holds the prompts from before that. Never put API keys in prompts, code or docs.
- Stay REUSE 3.3 compliant: code GPL-3.0-or-later, docs CC-BY-SA-4.0; third-party files get a REUSE.toml entry.
- Work on main. Publishing (PyPI, GitHub releases, images) only after the user said yes.
