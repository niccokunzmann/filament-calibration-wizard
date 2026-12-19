# Filament calibration wizard

A small web app that walks you through calibrating a new 3D printer filament, one step at a time:
measure, print a small test, look at it, type in what you see, and get the slicer settings at the end.

- **Steps** in the order of the guide
  [Perfect Prints: the Ultimate Guide to Filament Calibration](https://www.instructables.com/Perfect-Prints-the-Ultimate-Guide-to-Filament-Cali/):
  filament diameter, E-steps, Linear Advance, extrusion multiplier, temperature, retraction distance and
  speed, maximum volumetric speed, overhangs, a real print. More tests: cooling, shrinkage, holes and pegs, bridges.
- **Test prints** are made by [filament-calibrator](https://pypi.org/project/filament-calibrator/)
  (CadQuery + PrusaSlicer), for your printer, with suggestions that use the earlier results
  (the retraction speed test uses the retraction you found, and so on).
- **Every G-code passes a safety check** ([gcode-audit](../gcode-audit)) before it can be downloaded:
  homing, build volume, temperature limits, cold extrusion, the nozzle running into the print, and more.
- **3D preview** of each test part in the browser, STL and G-code download.
- **Results** are kept per filament; the profile downloads as YAML with PrusaSlicer and Cura setting names.

Printers: Anycubic Vyper so far. Another printer is one YAML file (see
`src/fcwizard/printers/anycubic-vyper.yaml`) plus its model in gcode-audit.

## Run it with Docker Compose

Needs Docker with Compose v2.

```sh
git clone <this repository> filament-calibration-wizard
git clone <gcode-audit repository> gcode-audit      # next to it (until gcode-audit is on PyPI)
cd filament-calibration-wizard
docker compose up -d --build
```

Open http://localhost:8000. The first build takes a few minutes (the image is about 3.5 GB:
PrusaSlicer and CadQuery's OpenCascade). Data (filaments, results, generated files) is in the
volume `data`.

Settings (environment or an `.env` file next to `compose.yaml`):

| Variable | Default | Meaning |
|---|---|---|
| `FCW_BIND` | `127.0.0.1` | address the port is published on; `0.0.0.0` for the whole network |
| `FCW_PORT` | `8000` | port |
| `GCODE_AUDIT_DIR` | `../gcode-audit` | where the gcode-audit source is |

Update: `git pull && docker compose up -d --build`. Backup: `docker compose cp wizard:/data ./backup`.

**On a server**: the app has no logins. Keep `FCW_BIND=127.0.0.1` and put it behind a reverse
proxy with authentication (Caddy `basicauth`, nginx `auth_basic`, or your SSO), with HTTPS.
The container runs as a normal user with a read-only file system, no capabilities, and one
test print at a time.

**Why not Alpine**: CadQuery's geometry kernel (OpenCascade, `cadquery-ocp`) is only built for
glibc systems, so the image uses Debian (`python:3.12-slim-trixie`), which also has PrusaSlicer as a package.

## Run it without Docker

Needs Python 3.10 to 3.13 and PrusaSlicer 2.8 or newer on the PATH (`prusa-slicer`).

```sh
make setup      # .venv with this app and ../gcode-audit
make run        # http://127.0.0.1:8000, data in ./data
```

## Development

`make check` (format, lint, REUSE, tests), `make docker-test` (every test print through PrusaSlicer in the
image). Decisions are logged in [docs/decisions.md](docs/decisions.md).

## License

GPL-3.0-or-later (code), CC-BY-SA-4.0 (docs); three.js (MIT) is included for the 3D preview.
REUSE compliant. The steps follow the guide by Caelestis Workshop; its text and files (CC BY-NC-SA)
are not part of this project.
