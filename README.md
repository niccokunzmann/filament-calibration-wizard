# Filament calibration wizard

[![Download on sloppack](https://sloppack.github.io/badge.svg)](https://sloppack.github.io/apps/niccokunzmann/filament-calibration-wizard/)

A desktop app (Flatpak) that walks you through calibrating a new 3D printer filament, one step at a time:
measure, print a small test, look at it, type in what you see, and get the slicer settings at the end.

- **Steps** in the order of the guide
  [Perfect Prints: the Ultimate Guide to Filament Calibration](https://www.instructables.com/Perfect-Prints-the-Ultimate-Guide-to-Filament-Cali/):
  filament diameter, E-steps, Linear Advance, extrusion multiplier, temperature, retraction distance and
  speed, maximum volumetric speed, overhangs, a real print. More tests: cooling, shrinkage, holes and pegs, bridges.
- **Test prints** are made by [filament-calibrator](https://pypi.org/project/filament-calibrator/)
  by Hyiger (GPL-3.0-only; CadQuery + PrusaSlicer), for your printer, with suggestions that use the earlier results
  (the retraction speed test uses the retraction you found, and so on).
- **Every G-code passes a safety check** ([gcode-audit](../gcode-audit)) before it can be downloaded:
  homing, build volume, temperature limits, cold extrusion, the nozzle running into the print, and more.
- **3D preview** of each test part in the browser, STL and G-code download.
- **Results** are kept per filament; the profile downloads as YAML with PrusaSlicer and Cura setting names.

Printers: Anycubic Vyper so far. Another printer is one YAML file (see
`src/fcwizard/printers/anycubic-vyper.yaml`) plus its model in gcode-audit.

## Printer on USB (desktop app)

The desktop app can drive the printer over USB: every test print has a walk-through for the SD card
or for USB (heat, home, print line by line with progress, pause, stop), and the E-steps step reads the
current value (M503), pushes 100 mm through a hot nozzle and saves the new value (M92, M500) after you
confirm. Only test prints that passed gcode-audit and a short list of checked actions are sent: there
is no free G-code console. Connecting can restart the printer: do not connect while it prints from the
SD card. Linux needs access to serial ports (group `dialout`); on Qubes attach the USB device to the qube.
`FCW_FAKE_PRINTER=1` adds a pretend printer, `=only` hides real ports (for tests next to a printing printer).

## Install the desktop app (Flatpak)

The app in its own window, with PrusaSlicer included (from Flathub's PrusaSlicer). Nothing is
reachable from the network: the server only runs inside the app's sandbox.

```sh
flatpak install --user https://filament-calibration-wizard.quelltext.eu/io.github.niccokunzmann.FilamentCalibrationWizard.flatpakref
```

Or download `filament-calibration-wizard.flatpak` from the latest GitHub release and
`flatpak install --user filament-calibration-wizard.flatpak`. Saved G-code, STL and profiles go to
your Downloads folder; the filaments and results stay in
`~/.var/app/io.github.niccokunzmann.FilamentCalibrationWizard/data/`.

Build it yourself: `make flatpak` (needs `flatpak install flathub org.flatpak.Builder`), then
`make flatpak-run`. `make flatpak-test` generates test prints in the installed Flatpak without a window.

**Publishing** (GitHub Actions, `.github/workflows/build.yml`): a tag `v0.1.0` builds the Flatpak,
attaches the single-file installer to the GitHub release and puts the Flatpak repository on GitHub
Pages (Settings → Pages → Source: GitHub Actions). The repository is signed with the **same key as
child-time-keeper**, so both apps can later share one Flatpak repository:

    C04C B052 7231 E7EE 4A4B  B6C8 DBB1 4FB8 A158 FD2E

The public key is `packaging/flatpak/flatpak-repo.gpg`; the private key goes into the GitHub secret
`FLATPAK_GPG_PRIVATE_KEY` (the same value as in child-time-keeper). Locally: `make flatpak-sign` signs
`repo/` with `GPG_PRIVATE_KEY=../child-time-keeper/flatpak-repo-private.asc`, `make site` builds the
Pages site. Both refuse any other key.

## Run it from the source

The app is made as a desktop app (the Flatpak above). To work on it, you need Python 3.11 to 3.14 and
PrusaSlicer 2.8 or newer on the PATH (`prusa-slicer`).

```sh
make setup      # .venv with this app and ../gcode-audit
make run        # http://127.0.0.1:8000, data in ./data
```

## Development

`make check` (format, lint, REUSE, tests), `make flatpak flatpak-test` (build and install the Flatpak, then
in it: test prints through PrusaSlicer and the safety check, and the window, inside it). Decisions are logged in [docs/decisions.md](docs/decisions.md).

## Credits

- Step order: [Perfect Prints: the Ultimate Guide to Filament Calibration](https://www.instructables.com/Perfect-Prints-the-Ultimate-Guide-to-Filament-Cali/)
  by Caelestis Workshop (CC BY-NC-SA 4.0). Only the order of the steps is followed; no text or pictures are used.
- Test print models: [filament-calibrator](https://pypi.org/project/filament-calibrator/) by Hyiger (GPL-3.0-only).
- Temperature tower: inspired by the [Smart compact temperature calibration tower](https://www.thingiverse.com/thing:2729076)
  by gaaZolee (CC BY-SA 3.0). Up to 0.2.0 the app printed a smaller copy of it; since then a simpler tower of its own.
- Linear Advance pattern: [Ellis' Pressure Advance / Linear Advance Calibration Tool](https://ellis3dp.com/Pressure_Linear_Advance_Tool/)
  by Andrew Ellis (GPL-3.0), based on Sineos' K-factor pattern for Marlin.

The app shows these credits on each step's page and under About → Licenses.

## License

GPL-3.0-or-later (code), CC-BY-SA-4.0 (docs); three.js (MIT) is included for the 3D preview.
REUSE compliant. The steps follow the guide by Caelestis Workshop; its text and files (CC BY-NC-SA)
are not part of this project.
