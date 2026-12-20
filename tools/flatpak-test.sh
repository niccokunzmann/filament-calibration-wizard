#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
# Start the installed Flatpak without a window and generate test prints, then load the page in its
# window on an invisible display, all inside its sandbox
# (the sandbox has its own network: its server cannot be reached from outside).
set -eu
APP_ID=${1:-io.github.niccokunzmann.FilamentCalibrationWizard}
HERE=$(cd "$(dirname "$0")" && pwd)
flatpak run --filesystem="$HERE":ro --command=sh "$APP_ID" -c '
  # its own data folder: the test must never add calibrations or filaments to yours
  FCW_DATA=$(mktemp -d); export FCW_DATA
  OUT=$(mktemp)
  trap "rm -rf $FCW_DATA $OUT" EXIT
  filament-calibration-wizard --server-only > "$OUT" 2>&1 &
  SERVER=$!
  for _ in $(seq 1 120); do grep -q "^http" "$OUT" && break; sleep 0.5; done
  URL=$(grep -m1 "^http" "$OUT") || { cat "$OUT"; exit 1; }
  echo "server: $URL"
  python3 '"$HERE"'/flatpak_test_client.py "$URL"; s=$?
  kill $SERVER 2>/dev/null; [ $s = 0 ] || exit $s
  # the window: load the page in WebKit on an invisible display (GTK broadway)
  gtk4-broadwayd :7 >/dev/null 2>&1 & B=$!; sleep 1
  W=$(GDK_BACKEND=broadway BROADWAY_DISPLAY=:7 FCW_WINDOW_TEST=1 timeout 90 filament-calibration-wizard 2>&1 | grep -E "^WINDOW_(OK|FAILED)")
  kill $B; echo "$W"; case "$W" in WINDOW_OK*) exit 0;; *) exit 1;; esac'
