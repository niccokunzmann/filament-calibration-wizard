# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Take the app's screenshots (website and AppStream metainfo) from a running app (make screenshots).

Seeds a demo calibration through the API, generates a test print, connects the pretend printer
(FCW_FAKE_PRINTER) and photographs the pages with Playwright (Firefox).
Usage: screenshots.py <app url> <output folder>"""

import json
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

base, out = sys.argv[1].rstrip("/") + "/", Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)


def call(path, data=None, method=None):
    req = urllib.request.Request(
        base + path,
        data=None if data is None else json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def wait_job(job):
    while job["status"] in ("queued", "running"):
        time.sleep(1)
        job = call("api/jobs/" + job["id"])
    if job["status"] != "done":
        sys.exit("test print failed: %s %s" % (job.get("error"), job.get("log", "")[-800:]))
    return job


# a calibration half way through, as someone would have it
p = call("api/projects", {"name": "Walnut wood PLA", "brand": "Geeetech", "type": "PLA", "printer": "anycubic-vyper"})
pid = p["id"]
step = "api/projects/%s/steps/" % pid
call(step + "diameter", {"d1": "1.74", "d2": "1.75", "d3": "1.76", "d4": "1.75", "d5": "1.74"}, "PUT")
call(step + "esteps", {"current_esteps": "93", "mark_mm": "120", "extruded_mm": "100", "remaining_mm": "21"}, "PUT")
call(step + "temperature", {"best": "200"}, "PUT")
call(step + "extrusion_multiplier", {"s1": "0.47", "s2": "0.46", "s3": "0.47", "s4": "0.48", "expected": "0.45"}, "PUT")
retraction = wait_job(call(step + "retraction/generate", {}))
call("api/usb/connect", {"device": "fake", "printer": "anycubic-vyper"})


def shot(pg, name, scroll_to=None, up=0):
    if scroll_to:
        pg.locator(scroll_to).first.scroll_into_view_if_needed()
        pg.evaluate("window.scrollBy(0, -%d)" % up)
    pg.wait_for_timeout(400)
    pg.screenshot(path=str(out / (name + ".jpg")), type="jpeg", quality=85)
    print("wrote", out / (name + ".jpg"))


errors = []
with sync_playwright() as pw:
    b = pw.firefox.launch()
    pg = b.new_page(viewport={"width": 1100, "height": 760}, device_scale_factor=1)
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(base + "#/f/" + pid)
    pg.wait_for_selector("table.steps")
    shot(pg, "steps")
    pg.goto(base + "#/f/%s/tolerance" % pid)
    pg.wait_for_function(
        "(document.getElementById('pvstate')||{}).textContent"
        " && !document.getElementById('pvstate').textContent.startsWith('Building')",
        timeout=120000,
    )
    pg.wait_for_timeout(1500)
    shot(pg, "preview", "#gen", 90)
    shot(pg, "measure", ".pictures", 120)
    pg.goto(base + "#/f/%s/volumetric_flow" % pid)
    pg.wait_for_selector(".tunes")
    shot(pg, "finds")
    call("api/usb/print", {"job": retraction["id"]})
    pg.goto(base + "#/f/%s/retraction" % pid)
    pg.wait_for_selector("#printit")
    pg.locator('#printit [data-t="usb"]').first.click()
    try:
        pg.wait_for_selector("#printit .progress", timeout=30000)
    except Exception:
        print("PRINTIT", pg.inner_html("#printit")[:3000])
        raise
    shot(pg, "usb", "#job", 30)
    b.close()
call("api/usb/stop", {})
if errors:
    sys.exit("errors in the page: %s" % errors)
