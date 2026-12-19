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
- Test prints need PrusaSlicer: `make docker-test` runs every test print in the image.
- File names: `<test>-<parameters>-<filament>-<printer>.gcode` (printer last).
- Docker: Debian (python:3.12-slim-trixie), not Alpine: cadquery-ocp has no musl builds.

## Working here (agents MUST follow)
- `make setup` once (venv, git hooks). `make check` before every commit: format, lint, REUSE, secrets, tests.
- The pre-commit hook (.githooks/pre-commit) refuses API keys/tokens, REUSE errors and unformatted code.
- Log every decision that is not obvious from the code in docs/decisions.md (newest first, with the reason).
- Prompts are recorded in docs/prompts.md by the UserPromptSubmit hook in .claude/settings.json
  (tools/record-prompt.py, secrets replaced). Never put API keys in prompts, code or docs.
- Stay REUSE 3.3 compliant: code GPL-3.0-or-later, docs CC-BY-SA-4.0; third-party files get a REUSE.toml entry.
- Work on main. Publishing (PyPI, GitHub releases, images) only after the user said yes.
