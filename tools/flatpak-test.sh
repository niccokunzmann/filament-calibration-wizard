#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
# Start the installed Flatpak without a window and generate test prints, all inside its sandbox
# (the sandbox has its own network: its server cannot be reached from outside).
set -eu
APP_ID=${1:-io.github.niccokunzmann.FilamentCalibrationWizard}
HERE=$(cd "$(dirname "$0")" && pwd)
flatpak run --filesystem="$HERE":ro --command=sh "$APP_ID" -c '
  OUT=$(mktemp)
  filament-calibration-wizard --server-only > "$OUT" 2>&1 &
  for _ in $(seq 1 120); do grep -q "^http" "$OUT" && break; sleep 0.5; done
  URL=$(grep -m1 "^http" "$OUT") || { cat "$OUT"; exit 1; }
  echo "server: $URL"
  python3 '"$HERE"'/flatpak_test_client.py "$URL"; s=$?
  kill %1 2>/dev/null; exit $s'
