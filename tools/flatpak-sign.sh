#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
# Sign the Flatpak repository with the private key that belongs to the published public key
# (shared with child-time-keeper). Usage: flatpak-sign.sh PRIVATE_KEY PUBLISHED_KEY REPO APP_ID
set -eu
PRIVATE=$1 PUBLISHED=$2 REPO=$3 APP_ID=$4
[ -f "$PRIVATE" ] || { echo "no private key at $PRIVATE (set GPG_PRIVATE_KEY=...)" >&2; exit 1; }
GNUPGHOME=$(mktemp -d)
export GNUPGHOME
trap 'rm -rf "$GNUPGHOME"' EXIT
gpg --batch --quiet --import "$PRIVATE"
KEY=$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr/ {print $10; exit}')
WANT=$(gpg --show-keys --with-colons "$PUBLISHED" | awk -F: '/^fpr/ {print $10; exit}')
[ "$KEY" = "$WANT" ] || { echo "the private key ($KEY) does not belong to $PUBLISHED ($WANT)" >&2; exit 1; }
flatpak build-sign --gpg-sign="$KEY" --gpg-homedir="$GNUPGHOME" "$REPO" "$APP_ID" stable
flatpak build-sign --gpg-sign="$KEY" --gpg-homedir="$GNUPGHOME" "$REPO" "$APP_ID.Locale" stable 2>/dev/null || true
flatpak build-sign --gpg-sign="$KEY" --gpg-homedir="$GNUPGHOME" "$REPO" "$APP_ID.Debug" stable 2>/dev/null || true
flatpak build-update-repo --gpg-sign="$KEY" --gpg-homedir="$GNUPGHOME" "$REPO"
echo "signed $REPO with $KEY"
