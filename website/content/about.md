---
title: About
weight: 4
---
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: 2026 Nicco Kunzmann -->

**Filament Calibration** makes tuning a 3D printer for a new filament easy for beginners: it explains each
step, makes small test prints, shows how to measure them and turns the results into slicer settings.

## Links

- **Source code:** [github.com/niccokunzmann/filament-calibration-wizard]({{< param "source" >}})
- **Problems, ideas, a printer to add:** [issues]({{< param "source" >}}/issues)
- **What changed:** [changes](../changelog/)
- **Safety check for G-code:** [gcode-audit](https://github.com/niccokunzmann/gcode-audit), also on its own

## Built on

- [Perfect Prints: the Ultimate Guide to Filament Calibration](https://www.instructables.com/Perfect-Prints-the-Ultimate-Guide-to-Filament-Cali/)
  by Caelestis Workshop: the order of the steps.
- [filament-calibrator](https://pypi.org/project/filament-calibrator/) (GPL-3.0): the test print models.
- [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer) (AGPL-3.0): slicing.
- [three.js](https://threejs.org/) (MIT): the 3D view.

## License

Free software: GPL-3.0-or-later; texts and pictures CC-BY-SA-4.0. The app's About page lists the licenses
of everything it contains. No warranty: stay near your printer while it prints.

## AI agents

The desktop app can let an AI agent such as Claude Code help you through the steps (MCP). It is off until
you switch it on in the app. The agent can then do what you can do in the app, including the printer on
USB (it asks you before connecting, printing or deleting), but it cannot run commands, use your files or
send its own commands to the printer.
