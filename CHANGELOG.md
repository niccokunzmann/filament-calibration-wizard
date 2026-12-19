# Changelog

## 0.2.0 (2026-12-19)

- The download page shows the "Download on sloppack" badge.

- Printers, filaments and calibrations are separate. The E-steps belong to your printer (done once for
  every filament on it), the diameter to the filament (the same on every printer), and everything else
  to the filament on that printer. A new calibration starts from what similar ones found: other
  filaments of the same type on this printer, then this filament on your other printers. The step
  table shows what each step applies to. Older calibrations are converted when they are opened.
- The list of steps is a table: number, step, kind, time and filament, what it improves and status line up.
  The "improves" tags and the done mark are no longer green.
- The Docker Compose web version is removed for now: the app is a desktop app (Flatpak).
- Press-fit test (optional): a wedge slides into a tapered slot; the scale on top shows how much
  tighter or looser your printer makes parts that slot together, and the app gives the gap for a
  press fit, a sliding fit and a loose fit.
- Combined prints: "Size and fit" (shrinkage and holes and pegs) and "Overhangs and bridges"
  print several tests on one plate; each part is then measured on its own page.

## 0.1.0 (2026-12-19)

- Website for beginners: filament-calibration-wizard.quelltext.eu (download, printers, changes, about).
- AI agents (MCP): switch it on under About → AI agents and add the app to Claude Code with one command.
  Agents can read filaments and measurements, make and cancel test prints, show a page in the window and
  watch, pause or safely stop a USB print. They cannot run commands, use files, send printer commands or
  start a print.
- Printers: Creality Ender-3, Ender-3 V2, Ender-3 S1, Ender-5, CR-10, Anycubic Kobra, i3 Mega, Artillery
  Sidewinder X1, Genius and Elegoo Neptune 2 (Marlin, not tested yet). Tested: Anycubic Vyper.
- Printer on USB from the desktop app: print a test, send the E-steps. On Linux the app explains how to get
  permission for the serial port (group dialout), without touching the port.
- Smaller test prints: all tests together take about 7.5 hours instead of 19.5.
- Every step says what it finds, what you gain, and its estimated time and filament.
- Step pages show the 3D model of the test print and pictures of how to measure.
- About page with the licenses of the app and of everything it contains.
- First version: the guide's steps for one filament, test prints via filament-calibrator for the
  Anycubic Vyper, safety check with gcode-audit, 3D preview, profile export (YAML, PrusaSlicer, Cura names).
