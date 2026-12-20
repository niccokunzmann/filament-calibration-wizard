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
  by Caelestis Workshop ([CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)): the order of
  the steps. No text or pictures of the guide are used.
- [filament-calibrator](https://pypi.org/project/filament-calibrator/) by Hyiger
  ([GPL-3.0-only](https://www.gnu.org/licenses/gpl-3.0.html)): the test print models.
- [Smart compact temperature calibration tower](https://www.thingiverse.com/thing:2729076) by gaaZolee
  ([CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)): the temperature tower up to version
  0.2.0 was a smaller copy of it, made by filament-calibrator; the current one is a simpler design inspired by it.
- [Ellis' Pressure Advance / Linear Advance Calibration Tool](https://ellis3dp.com/Pressure_Linear_Advance_Tool/)
  by Andrew Ellis ([GPL-3.0](https://www.gnu.org/licenses/gpl-3.0.html)), based on Sineos' K-factor pattern
  for Marlin: the Linear Advance pattern.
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
