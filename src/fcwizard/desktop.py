# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Desktop app (Flatpak): the web app in its own window.

Starts the server on a free port on 127.0.0.1 and shows it in a GTK 4 window with WebKit, so it
needs no browser. Downloads (G-code, STL, profile) are saved to the Downloads folder. Links to
other sites open in the default browser, only when clicked."""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

APP_ID = "io.github.niccokunzmann.FilamentCalibrationWizard"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return Path(base) / "filament-calibration-wizard"


def start_server(port: int, agents: bool = True) -> None:
    import uvicorn

    os.environ.setdefault("FCW_USB", "1")  # the desktop app may talk to a printer on USB

    from .app import app

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    threading.Thread(target=uvicorn.Server(config).run, daemon=True).start()
    if agents:
        start_agent_socket(app)
    for _ in range(200):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/healthz" % port, timeout=1)
            return
        except OSError:
            time.sleep(0.05)
    raise SystemExit("the server did not start")


def start_agent_socket(app) -> None:
    """The same API on a Unix socket in the app's runtime directory, for the MCP server (fcw-mcp), which
    runs as another instance of this Flatpak. It only answers when the person switched agents on."""
    import uvicorn

    from .mcp_server import socket_path

    path = socket_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            import socket

            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                s.connect(str(path))
                return  # another open app already serves agents: leave it
            except OSError:
                path.unlink()  # left over from an app that ended
            finally:
                s.close()
    except OSError:
        return
    server = uvicorn.Server(uvicorn.Config(app, uds=str(path), log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()


def downloads_dir() -> Path:
    from gi.repository import GLib

    d = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or os.path.expanduser("~/Downloads")
    return Path(d)


def unique(path: Path) -> Path:
    n, p = 2, path
    while p.exists():
        p = path.with_name("%s-%d%s" % (path.stem, n, path.suffix))
        n += 1
    return p


_PRIMARY = None  # the registered Gtk.Application of this process, reused by run_window


def already_open() -> bool:
    """True when the app window is open in another process: then that window is shown and this process
    starts no server of its own (two servers would fight over the printer port and the agents' socket)."""
    if os.environ.get("FCW_WINDOW_TEST"):
        return False
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gio, Gtk

    probe = Gtk.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
    try:
        probe.register(None)
    except Exception:  # no session bus: cannot tell, start normally
        return False
    if probe.get_is_remote() and os.environ.get("FCW_REPLACING"):
        # started by a restart of the old version: wait until that one has closed
        import time

        for _ in range(40):
            time.sleep(0.25)
            probe = Gtk.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
            probe.register(None)
            if not probe.get_is_remote():
                break
    if probe.get_is_remote():
        probe.activate()  # bring the open window to the front
        return True
    global _PRIMARY
    _PRIMARY = probe  # registered on the bus: a second Gtk.Application with this id would fail
    return False


RESTART = [False]


def run_window(url: str) -> int:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gio, GLib, Gtk, WebKit

    # the window test (make flatpak-test) must not hand over to an app window that is already open
    flags = Gio.ApplicationFlags.NON_UNIQUE if os.environ.get("FCW_WINDOW_TEST") else Gio.ApplicationFlags.DEFAULT_FLAGS
    app = _PRIMARY if _PRIMARY is not None and not os.environ.get("FCW_WINDOW_TEST") else None
    app = app or Gtk.Application(application_id=APP_ID, flags=flags)

    def notice(view, text):
        view.evaluate_javascript("window.fcwNotice && window.fcwNotice(%r)" % text, -1, None, None, None, None, None)

    def on_download(_session, download, view):
        def decide(dl, suggested):
            target = unique(downloads_dir() / os.path.basename(suggested or "download"))
            dl.set_destination(str(target))
            dl.connect("finished", lambda *_: notice(view, "Saved to %s" % target))
            return True

        download.connect("decide-destination", decide)

    def on_decide_policy(view, decision, kind):
        if kind not in (WebKit.PolicyDecisionType.NAVIGATION_ACTION, WebKit.PolicyDecisionType.NEW_WINDOW_ACTION):
            return False
        uri = decision.get_navigation_action().get_request().get_uri()
        if uri.startswith(url.rstrip("/")):
            if kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
                decision.ignore()
                view.load_uri(uri)
                return True
            return False
        decision.ignore()
        if decision.get_navigation_action().is_user_gesture():
            Gtk.UriLauncher.new(uri).launch(view.get_root(), None, None, None)
        return True

    def activate(application):
        view = WebKit.WebView()
        session = view.get_network_session()
        session.set_proxy_settings(WebKit.NetworkProxyMode.NO_PROXY, None)
        session.connect("download-started", on_download, view)
        view.connect("decide-policy", on_decide_policy)
        win = Gtk.ApplicationWindow(application=application, title="Filament calibration")
        win.set_default_size(1100, 860)
        win.set_child(view)
        if os.environ.get("FCW_WINDOW_TEST"):  # make flatpak-test: load the page, report, quit

            def finished(v, event):
                if event == WebKit.LoadEvent.FINISHED:

                    def got(v2, res):
                        print("WINDOW_OK", v2.evaluate_javascript_finish(res).to_string(), flush=True)
                        application.quit()

                    GLib.timeout_add(
                        1500,
                        lambda: (
                            v.evaluate_javascript(
                                "document.title + ' | ' + document.body.innerText.slice(0, 80)", -1, None, None, None, got
                            )
                            and False
                        ),
                    )

            def failed(v, event, uri, error):
                print("WINDOW_FAILED", uri, error.message, flush=True)
                application.exit_code = 1
                application.quit()
                return True

            view.connect("load-changed", finished)
            view.connect("load-failed", failed)
        from . import app as webapp

        def show(route):
            GLib.idle_add(lambda: (view.load_uri(url.rstrip("/") + "/" + route), win.present(), False)[-1])

        webapp.UI_OPEN = show  # agents (MCP) may show a page of this app in the window

        def view_state(with_picture: bool) -> dict:
            """What the window shows now (route, title) and, if asked, a PNG of the visible page."""
            import threading

            done, out = threading.Event(), {}

            def on_main():
                out["uri"], out["title"] = view.get_uri() or "", view.get_title() or ""
                if not with_picture:
                    done.set()
                    return False

                def got(v, res):
                    try:
                        tex = v.get_snapshot_finish(res)
                        out["png"] = bytes(tex.save_to_png_bytes().get_data())
                    except GLib.Error as e:
                        out["error"] = e.message
                    done.set()

                view.get_snapshot(WebKit.SnapshotRegion.VISIBLE, WebKit.SnapshotOptions.NONE, None, got)
                return False

            GLib.idle_add(on_main)
            if not done.wait(15):
                raise TimeoutError("the window did not answer")
            return out

        webapp.UI_STATE = view_state  # agents (MCP) may see what the person sees

        def quit_app(restart=False):
            RESTART[0] = restart
            GLib.idle_add(lambda: (application.quit(), False)[-1])

        webapp.UI_QUIT = quit_app  # agents (MCP) may close or restart the app (app.py refuses during a USB print)
        start = url
        try:  # the page that was open last time (also after a restart)
            start = url.rstrip("/") + "/" + webapp.ui_last()["route"]
        except Exception:  # noqa: BLE001 - the start page then
            pass
        view.load_uri(start)
        win.present()

    app.exit_code = 0
    app.connect("activate", activate)
    rc = app.run([sys.argv[0]])
    return rc or app.exit_code


def main() -> int:
    os.environ.setdefault("FCW_DATA", str(data_dir()))
    # The app has no network permission, so the desktop portal refuses the network monitor and
    # proxy resolver ("This call is not available inside the sandbox") and WebKit could not load
    # even the local page. Only 127.0.0.1 is used: no proxy, no portal (also for WebKit's helpers).
    os.environ["GIO_USE_PROXY_RESOLVER"] = "dummy"
    os.environ["GIO_USE_NETWORK_MONITOR"] = "base"
    server_only = "--server-only" in sys.argv  # for tests
    if not server_only and already_open():
        return 0
    port = free_port()
    # tests (a server only, or the window test) never take over the agents' socket of the open app
    start_server(port, agents=not (server_only or os.environ.get("FCW_WINDOW_TEST")))
    url = "http://127.0.0.1:%d/" % port
    if server_only:  # keep serving, print the address
        print(url, flush=True)
        threading.Event().wait()
    rc = run_window(url)
    if RESTART[0]:
        restart()
    return rc


def _commit_running() -> str:
    try:
        for line in open("/.flatpak-info"):
            if line.startswith("app-commit="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def _commit_installed() -> str:
    import subprocess

    try:
        r = subprocess.run(
            ["flatpak-spawn", "--host", "flatpak", "info", "--show-commit", APP_ID], capture_output=True, text=True, timeout=20
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _host_start_argv() -> list[str]:
    """How the computer starts the app: with the dialout group (USB) also when the person was added to it after
    logging in (sg, like make open)."""
    import subprocess

    run = ["flatpak", "run", "--env=FCW_REPLACING=1", APP_ID]
    try:
        groups = subprocess.run(
            ["flatpak-spawn", "--host", "id", "-nG"], capture_output=True, text=True, timeout=10
        ).stdout.split()
        member = subprocess.run(
            ["flatpak-spawn", "--host", "getent", "group", "dialout"], capture_output=True, text=True, timeout=10
        ).stdout
        user = subprocess.run(["flatpak-spawn", "--host", "id", "-un"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return run
    if "dialout" not in groups and user and user in member.strip().split(":")[-1].split(","):
        return ["sg", "dialout", "-c", " ".join(run)]
    return run


def restart() -> None:
    """Start the app again on the page that was open. A newer installed version starts as a new Flatpak instance
    (a restart inside this sandbox would run the old files again); the same version restarts in this process
    (keeps its groups, e.g. dialout for USB)."""
    from . import app as webapp

    if webapp.USB.p is not None:
        webapp.USB.p.close()
    sys.stdout.flush()
    running, installed = _commit_running(), _commit_installed()
    if running and installed and running != installed:
        import subprocess

        subprocess.Popen(
            ["flatpak-spawn", "--host", *_host_start_argv()],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        os._exit(0)
    exe = sys.argv[0]
    if os.path.isfile(exe) and os.access(exe, os.X_OK):
        os.execv(exe, [exe] + [x for x in sys.argv[1:]])
    os.execv(sys.executable, [sys.executable, "-m", "fcwizard.desktop"] + sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
