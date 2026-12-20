# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""The MCP server: protocol, the fixed tools, agent switch, no paths, cancel."""

import io
import json
import threading
import time

import pytest

from fcwizard import mcp_server as M


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("FCW_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    (tmp_path / "run").mkdir()
    return M.connect()


def rpc(server, *msgs, wait=5.0):
    out = io.StringIO()
    server.out = out
    server.serve(io.StringIO("".join(json.dumps(m) + "\n" for m in msgs)))
    want = {m["id"] for m in msgs if "id" in m and m.get("method") != "notifications/cancelled"}
    end = time.time() + wait
    while time.time() < end:
        got = [json.loads(line) for line in out.getvalue().splitlines()]
        if want <= {g.get("id") for g in got}:
            return {g["id"]: g for g in got}
        time.sleep(0.05)
    return {g["id"]: g for g in (json.loads(line) for line in out.getvalue().splitlines())}


def call(server, name, args=None, mid=1, wait=10.0):
    r = rpc(
        server,
        {"jsonrpc": "2.0", "id": mid, "method": "tools/call", "params": {"name": name, "arguments": args or {}}},
        wait=wait,
    )
    res = r[mid]["result"]
    return res["isError"], res["content"][0]["text"]


def test_protocol_and_tools(api):
    s = M.Server(api)
    r = rpc(
        s,
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "shell/exec"},
    )
    assert r[1]["result"]["protocolVersion"] == "2025-06-18"
    names = {t["name"] for t in r[2]["result"]["tools"]}
    assert {"get_project", "make_test_print", "cancel_job", "printer_stop", "open_page"} <= names
    # nothing that runs commands, takes paths, sends G-code, starts prints or deletes
    for t in r[2]["result"]["tools"]:
        assert not set(t["inputSchema"]["properties"]) & {"path", "file", "command", "gcode", "url"}
    assert not any(n.startswith(("run", "exec", "send", "shell")) for n in names)
    # everything the app can do is a tool
    assert {
        "setting_guide",
        "add_my_printer",
        "delete_calibration",
        "save_test_print",
        "app_settings",
        "printer_connect",
        "printer_disconnect",
        "printer_action",
        "print_test_print",
    } <= names
    # printer commands only from a fixed list, never free text
    act = next(t for t in r[2]["result"]["tools"] if t["name"] == "printer_action")
    assert act["inputSchema"]["properties"]["name"]["enum"]
    dele = next(t for t in r[2]["result"]["tools"] if t["name"] == "delete_calibration")
    assert dele["annotations"]["destructiveHint"] is True
    assert r[3]["error"]["code"] == -32601


def test_agents_switch_and_ids(api):
    s = M.Server(api)
    err, text = call(s, "list_projects")
    assert err and "switched off" in text
    # an agent cannot switch itself on
    with pytest.raises(M.ToolError):
        api.call("PUT", "/api/settings", {"agents": True})
    M._UnixHTTP  # noqa: B018
    c = M._UnixHTTP(api.path)
    c.request("PUT", "/api/settings", body=json.dumps({"agents": True}), headers={"content-type": "application/json"})
    assert c.getresponse().status == 200  # the person, in the app
    err, text = call(s, "create_project", {"name": "Walnut", "type": "PLA", "printer": "anycubic-vyper"})
    assert not err, text
    pid = json.loads(text)["id"]
    err, text = call(s, "get_step", {"project_id": pid, "step_id": "diameter"})
    assert not err and "d1" in text
    err, text = call(s, "get_project", {"project_id": "../../etc"})
    assert err and "must be an id" in text
    err, text = call(
        s,
        "save_measurements",
        {
            "project_id": pid,
            "step_id": "diameter",
            "results": {"d1": "1.74", "d2": "1.76", "d3": "1.75", "d4": "1.75", "d5": "1.75"},
        },
    )
    assert not err and "filament_diameter" in text
    err, text = call(s, "setting_guide", {"project_id": pid, "setting": "filament_diameter"})
    assert not err and "material_diameter" in text and "Cura" in text
    err, text = call(s, "setting_guide", {"project_id": pid, "setting": "../x"})
    assert err
    err, text = call(s, "delete_calibration", {"project_id": pid, "confirm": False})
    assert err and "not deleted" in text
    err, text = call(s, "add_my_printer", {"name": "Second Vyper", "model": "anycubic-vyper"})
    assert not err and "Second Vyper" in text
    err, text = call(s, "printer_connect", {"port": "/dev/ttyUSB0", "confirm": True})
    assert err  # headless: no printer
    err, text = call(s, "open_page", {"project_id": pid})
    assert err and "app window" in text  # headless: no window, no printer
    err, text = call(s, "printer_stop")
    assert err


JID = "0" * 32  # a job id


def test_cancel_wait(api):
    ev = threading.Event()
    ev.set()
    # wait_for_job returns at once when the request was cancelled
    from fcwizard import runner

    (runner.job_dir(JID)).mkdir(parents=True)
    job = {"id": JID, "status": "running"}
    runner._jobs[JID] = job
    t0 = time.time()
    out = M.t_wait(api, {"job_id": "%s" % JID, "timeout_s": 30}, cancelled=ev)
    assert out["status"] == "running" and time.time() - t0 < 5
    assert runner.cancel("%s" % JID)["status"] == "cancelled"
    runner._update("%s" % JID, status="done")
    assert runner.get_job("%s" % JID)["status"] == "cancelled"
    runner._jobs.pop(JID, None)  # other tests expect no such job


def test_agents_are_told_to_log_every_print_with_the_right_filament():
    from fcwizard import mcp_server as M

    names = {t["name"] for t in M.TOOLS}
    assert {"filament_usage", "log_print", "log_other_print"} <= names
    text = M.INSTRUCTIONS.lower()
    assert "every print" in text and "which filament" in text and "never guess" in text


def test_agents_can_debug_a_rejected_job(tmp_path, monkeypatch):
    """A rejected test print can be listed, inspected, read line by line and saved, but only by file name."""
    monkeypatch.setenv("FCW_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from fastapi.testclient import TestClient

    from fcwizard import app as A
    from fcwizard import runner

    jid = "1" * 32
    d = runner.job_dir(jid)
    d.mkdir(parents=True)
    (d / "t.gcode.rejected").write_text("".join("G1 X%d\n" % i for i in range(1, 51)))
    job = {
        "id": jid,
        "project": "p",
        "step": "press_fit",
        "status": "rejected",
        "created": 1.0,
        "files": {"stl": "t.stl", "rejected": "t.gcode.rejected"},  # even if listed
        "audit": {"ok": False, "errors": ["1 travel moves cross the keep-out area"], "warnings": []},
    }
    (d / "job.json").write_text(json.dumps(job))
    monkeypatch.setattr(A, "downloads_dir", lambda: tmp_path / "Downloads")
    c = TestClient(A.app)

    class Api:
        def call(self, method, url, body=None, raw=False, timeout=60):
            r = c.request(method, url, json=body)
            assert r.status_code < 400, r.text
            return r.json()

    api = Api()
    jobs = M.t_list_jobs(api, {"step_id": "press_fit"})
    assert jobs[0]["id"] == jid and jobs[0]["status"] == "rejected" and "keep-out" in jobs[0]["errors"][0]
    det = M.t_job_details(api, {"job_id": jid})
    assert {"t.gcode.rejected", "job.json"} <= {f["name"] for f in det["all_files"]}
    assert det["audit"]["errors"]
    r = M.t_read_job_file(api, {"job_id": jid, "name": "t.gcode.rejected", "start_line": 10, "lines": 3})
    assert r["lines"] == ["10: G1 X10", "11: G1 X11", "12: G1 X12"] and r["total_lines"] == 50
    s = M.t_save_job_file(api, {"job_id": jid, "name": "t.gcode.rejected"})
    assert (tmp_path / "Downloads" / "t.gcode.rejected").exists() and s["saved"].endswith(".rejected")
    # no paths: only the names of the job's own files
    for bad in ("../job.json", "/etc/passwd", "..", "a/b"):
        with pytest.raises((ValueError, M.ToolError)):
            M.t_read_job_file(api, {"job_id": jid, "name": bad})
    assert c.get("/api/jobs/%s/raw/%s" % (jid, "other.txt")).status_code == 404
    # a rejected G-code still cannot be downloaded as a print
    assert c.get("/api/jobs/%s/files/t.gcode.rejected" % jid).status_code in (404, 409)
