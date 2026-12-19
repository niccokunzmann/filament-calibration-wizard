#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
# Refuse staged changes that contain something that looks like an API key or token.
# Lines with checksums (sha256, hash) are not keys: uv.lock and the Flatpak wheel list are full of them;
# neither are GitHub Actions pinned to a commit (uses: owner/action@<40 hex>).
pattern='[0-9a-f]{32,}|(sk|pk|rk)-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|pypi-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}'
added() {
  git diff --cached -U0 --no-color -- . ':!LICENSES' | grep -E '^\+' | grep -v -E '^\+\+\+' |
    grep -v -E 'sha256|"hash"|hash = |Commit: |files\.pythonhosted\.org/packages/|uses: [A-Za-z0-9_./-]+@[0-9a-f]{40}( |$)'
}
if added | grep -E -q "$pattern"; then
  echo "pre-commit: a staged change looks like it contains an API key or token:" >&2
  added | grep -E "$pattern" | cut -c1-120 >&2
  exit 1
fi
