# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Bot protection (tollbooth) when serving on the web."""

import importlib

from fastapi.testclient import TestClient

BROWSER = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0",
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.5",
}


def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FCW_DATA", str(tmp_path))
    monkeypatch.setenv("FCW_BOT_PROTECTION", "1")
    from fcwizard import app as appmod
    from fcwizard import botprotect

    importlib.reload(botprotect)
    assert botprotect.enabled()
    return TestClient(botprotect.wrap(appmod.app, tmp_path)), botprotect


def test_health_check_passes(tmp_path, monkeypatch):
    c, _ = client(tmp_path, monkeypatch)
    assert c.get("/healthz", headers={"User-Agent": "curl/8.5"}).status_code == 200


def test_page_and_api_are_challenged(tmp_path, monkeypatch):
    c, _ = client(tmp_path, monkeypatch)
    page = c.get("/", headers=BROWSER)  # tollbooth's page that solves the challenge in the browser
    assert "<title>Verifying</title>" in page.text and "Filament calibration" not in page.text
    api = c.get("/api/projects", headers=BROWSER)
    assert "challenge" in api.json() and "projects" not in api.json()
    assert c.get("/static/app.js", headers=BROWSER).status_code == 200  # static files are not protected


def test_scanners_are_refused(tmp_path, monkeypatch):
    c, _ = client(tmp_path, monkeypatch)
    assert c.get("/", headers={**BROWSER, "CF-Worker": "example.com"}).status_code == 403
    assert c.get("/api/projects", headers={"User-Agent": "sqlmap/1.8"}).status_code == 403
    assert c.get("/.env", headers=BROWSER).status_code == 403


def test_secret_is_kept(tmp_path, monkeypatch):
    _, bp = client(tmp_path, monkeypatch)
    monkeypatch.delenv("FCW_SECRET", raising=False)
    s = bp.secret(tmp_path)
    assert len(s) == 64 and bp.secret(tmp_path) == s
    assert (tmp_path / "tollbooth-secret").stat().st_mode & 0o077 == 0
    monkeypatch.setenv("FCW_SECRET", "from-env")
    assert bp.secret(tmp_path) == "from-env"


def test_forwarded_for_is_ignored(tmp_path, monkeypatch):
    _, bp = client(tmp_path, monkeypatch)
    seen = {}

    async def inner(scope, receive, send):
        seen["h"] = dict(scope["headers"])

    import asyncio

    scope = {"type": "http", "headers": [(b"x-forwarded-for", b"1.2.3.4"), (b"accept", b"*/*")]}
    asyncio.run(bp.ClientAddressOnly(inner)(scope, None, None))
    assert b"x-forwarded-for" not in seen["h"] and b"accept" in seen["h"]
