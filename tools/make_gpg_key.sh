#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
# Create a GPG key for signing the Flatpak repository (after child-time-keeper's script).
set -eu
HOME_DIR=$(mktemp -d)
export GNUPGHOME="$HOME_DIR"
gpg --batch --passphrase '' --quick-gen-key "Filament Calibration Wizard Flatpak repo" ed25519 sign never
gpg --armor --export-secret-keys > flatpak-repo-private.asc
gpg --export > packaging/flatpak/filament-calibration-wizard.gpg
rm -rf "$HOME_DIR"
cat <<EOF

Created flatpak-repo-private.asc and packaging/flatpak/filament-calibration-wizard.gpg (public, commit it).

1. GitHub -> repository -> Settings -> Secrets and variables -> Actions -> New repository secret
      Name:  FLATPAK_GPG_PRIVATE_KEY
      Value: the full content of flatpak-repo-private.asc
2. Keep flatpak-repo-private.asc somewhere safe and delete it here. Never commit it.
EOF
