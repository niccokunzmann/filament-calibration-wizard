#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
# The app's screenshots, taken from the installed Flatpak (it has PrusaSlicer) with its own empty data
# folder and the pretend printer; Playwright runs outside the sandbox (make screenshots).
set -eu
APP_ID=io.github.niccokunzmann.FilamentCalibrationWizard
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${1:?python with playwright}
OUTDIR=${2:?output folder}
DATA=$(mktemp -d)
LOG="$DATA/server.log"
flatpak run --share=network --filesystem="$DATA" --env=FCW_DATA="$DATA/data" --env=FCW_FAKE_PRINTER=1 \
  --command=filament-calibration-wizard "$APP_ID" --server-only > "$LOG" 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null; rm -rf "$DATA"' EXIT
for _ in $(seq 1 120); do grep -q "^http" "$LOG" && break; sleep 0.5; done
URL=$(grep -m1 "^http" "$LOG") || { cat "$LOG"; exit 1; }
"$PY" -I "$HERE/screenshots.py" "$URL" "$OUTDIR"
