#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Append the user's prompt to docs/prompts.md (Claude Code UserPromptSubmit hook, see .claude/settings.json).

Reads the hook's JSON from stdin. Secrets that look like API keys or tokens are replaced
before anything is written, because the file is published with the repository."""

import datetime
import json
import os
import re
import sys

SECRET = re.compile(
    r"\b[0-9a-f]{32,}\b"  # hex API keys
    r"|\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}"  # sk-..., pk-...
    r"|\bgh[pousr]_[A-Za-z0-9]{20,}"  # GitHub tokens
    r"|\bpypi-[A-Za-z0-9_-]{20,}"  # PyPI tokens
    r"|\bAKIA[0-9A-Z]{16}\b"  # AWS keys
    r"|(?i:(?:password|passwd|token|secret|api[_ -]?key)\s*[:=]\s*)\S+"
)


def redact(text: str) -> str:
    return SECRET.sub("[secret, redacted]", text)


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    prompt = (data.get("prompt") or "").strip()
    if not prompt:
        return 0
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "docs", "prompts.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8") as f:
        if new:
            f.write("<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->\n<!-- SPDX-FileCopyrightText: 2026 Nicco Kunzmann -->\n")
            f.write(
                "# Prompts\n\nThe prompts this project was built from, oldest first (recorded by tools/record-prompt.py;\n"
                "secrets are replaced before writing).\n"
            )
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        f.write("\n## %s\n\n%s\n" % (stamp, redact(prompt)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
