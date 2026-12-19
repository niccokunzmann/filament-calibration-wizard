# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Bot protection for web serving, with tollbooth (https://github.com/libcaptcha/tollbooth, MIT).

On (FCW_BOT_PROTECTION=1; off by default, and the desktop app never uses it), a visitor's browser solves a short
proof-of-work once (SHA256-Balloon, a second or two) and gets a signed cookie bound to its IP address
for 7 days. tollbooth's default rules turn away scanners (sqlmap, .env/.git probes) and challenge AI
crawlers and headless browsers harder. The API answers with a JSON challenge instead of the page.

The desktop app (Flatpak) does not use it: there the server is only reachable inside the sandbox."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

ACCENT = "#8a5a2b"


def enabled() -> bool:
    return os.environ.get("FCW_BOT_PROTECTION", "0").strip().lower() in ("1", "true", "yes", "on")


def secret(data: Path) -> str:
    """FCW_SECRET, or a random secret kept in the data directory (so cookies survive restarts)."""
    s = os.environ.get("FCW_SECRET", "").strip()
    if s:
        return s
    f = data / "tollbooth-secret"
    if not f.exists():
        f.write_text(secrets.token_hex(32))
        f.chmod(0o600)
    return f.read_text().strip()


class _State(dict):
    """Starlette keeps scope["state"] as a dict; tollbooth 0.3.9.2 sets an attribute on it and
    fails on every request it lets through. This dict also takes attributes."""

    def __setattr__(self, key, value):
        self[key] = value


def rules():
    """tollbooth's default rules, with lower-case header names: ASGI gives header names in lower
    case and tollbooth 0.3.9.2 looks them up as written in its rules ("CF-Worker", "Accept"), so
    rules on headers never matched as meant: the CF-Worker rule refused everyone."""
    import tollbooth.engine
    from tollbooth import Rule

    defaults = json.loads((Path(tollbooth.engine.__file__).parent / "rules.json").read_text())
    for r in defaults:
        if "headers" in r:
            # ".*" also matches a missing header (tollbooth reads it as ""): "present" is ".+"
            r["headers"] = {k.lower(): (".+" if v == ".*" else v) for k, v in r["headers"].items()}
    return [Rule(name="health-check", action="allow", path=r"^/healthz$")] + [Rule(**r) for r in defaults]


class ClientAddressOnly:
    """tollbooth takes the first X-Forwarded-For entry, which any client can set, and could then
    be fooled about its IP address (rate limits, blocklist, the cookie's IP binding). Uvicorn already
    takes the address from a trusted reverse proxy (FORWARDED_ALLOW_IPS) and puts it in the scope,
    so the header is removed and tollbooth uses that address."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            scope = dict(scope)
            scope["headers"] = [(k, v) for k, v in scope["headers"] if k.lower() not in (b"x-forwarded-for", b"x-real-ip")]
            if isinstance(scope.get("state"), dict):
                scope["state"] = _State(scope["state"])
        await self.app(scope, receive, send)


def wrap(app, data: Path):
    from tollbooth.integrations.fastapi import TollboothMiddleware

    protected = TollboothMiddleware(
        app,
        secret(data),
        json_mode=lambda req: req["path"].startswith("/api/"),
        rules=rules(),
        default_rules=False,
        exclude=[r"^/static/"],
        accent_color=ACCENT,
        token_rate_limit=600,  # a running test print polls its job every second
        token_total_limit=20000,
    )
    return ClientAddressOnly(protected)
