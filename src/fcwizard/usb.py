# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""The printer on USB: a small Marlin host.

One connection at a time. Every line is numbered and checksummed and the next one is sent only after
the printer's "ok" (resends are handled), so nothing is lost. Only two kinds of things are sent:

* test prints that this app generated and gcode-audit passed (print_job), streamed line by line;
* a short list of actions (ACTIONS) with checked values: read the settings, heat, cool, home,
  extrude a measured length, set and save E-steps or Linear Advance.

There is no free console: a typo cannot crash the head into the bed or overheat the nozzle.
"""

from __future__ import annotations

import collections
import os
import queue
import re
import threading
import time
from pathlib import Path

from . import usage

BAUD = 115200
TEMP_RE = re.compile(r"\b(T|B)(\d*):\s*(-?[\d.]+)\s*/\s*(-?[\d.]+)")


def checksum(line: str) -> int:
    cs = 0
    for ch in line.encode("ascii"):
        cs ^= ch
    return cs


def ports() -> list[dict]:
    """Serial ports that can be a printer (USB serial adapters)."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    for p in list_ports.comports():
        if p.vid is None and not re.search(r"ttyUSB|ttyACM|usbserial|usbmodem|COM\d", p.device):
            continue
        out.append({"device": p.device, "description": p.description or "", "vid": p.vid, "pid": p.pid} | port_access(p.device))
    return out


def port_access(device: str) -> dict:
    """Whether this user may open the port, found without opening it (opening resets many printers).

    On Linux serial ports belong to a group (dialout; uucp on Arch) that the user must be in."""
    if os.name != "posix" or not os.path.exists(device):
        return {"access": True}
    ok = os.access(device, os.R_OK | os.W_OK)
    if ok:
        return {"access": True}
    try:
        import grp

        group = grp.getgrgid(os.stat(device).st_gid).gr_name
    except (KeyError, OSError, ImportError):
        group = ""
    if not group or group in ("nogroup", "nfsnobody", "overflow"):
        group = "dialout"  # inside the Flatpak sandbox the name of the host group is not known
    return {"access": False, "group": group}


class SerialTransport:
    def __init__(self, device: str, baud: int = BAUD):
        import serial

        s = serial.Serial()
        s.port, s.baudrate, s.timeout, s.write_timeout = device, baud, 0.5, 5
        s.dtr = False  # as few resets as possible; Linux may still reset the board when opening
        s.rts = False
        try:
            s.open()
        except Exception as e:
            if "Permission denied" in str(e) or getattr(e, "errno", None) == 13:
                raise UsbError(
                    "No permission for %s: add your user to the group %s, then log out and in again."
                    % (device, port_access(device).get("group", "dialout"))
                ) from None
            raise
        self.s = s

    def write(self, data: bytes) -> None:
        self.s.write(data)

    def readline(self) -> str:
        return self.s.readline().decode("ascii", "replace")

    def close(self) -> None:
        self.s.close()


class UsbError(Exception):
    pass


def clean(line: str) -> str:
    """A G-code line without comment and spaces at the ends ("" for comment-only lines)."""
    return line.split(";", 1)[0].strip()


class Printer:
    """The connection to one printer. Thread-safe; status() is cheap and can be polled."""

    def __init__(self, transport, profile=None, name: str = ""):
        self.t = transport
        self.profile = profile
        self.name = name
        self.n = 0
        self.lock = threading.Lock()  # one line in flight at a time
        self.oks: queue.Queue = queue.Queue()
        self.resend: int | None = None
        self.sent: dict[int, str] = {}
        self.log: collections.deque = collections.deque(maxlen=200)
        self.temps = {"nozzle": None, "nozzle_target": None, "bed": None, "bed_target": None}
        self.firmware = ""
        self._extruded: list[float] = []
        self._on_end = None
        self.collect: list[str] | None = None
        self.state = "connecting"
        self.error = ""
        self.job: dict | None = None
        self._pause = threading.Event()
        self._stop = threading.Event()
        self.alive = True
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    # -- low level --------------------------------------------------------------------------
    def _read(self):
        while self.alive:
            try:
                line = self.t.readline()
            except Exception as e:  # unplugged
                self.state, self.error, self.alive = "error", "connection lost: %s" % e, False
                self.oks.put("lost")
                return
            if not line:
                continue
            line = line.strip()
            if not line:
                continue
            self.log.append(("<", line))
            for kind, idx, cur, target in TEMP_RE.findall(line):
                key = "nozzle" if kind == "T" else "bed"
                if kind == "T" and idx not in ("", "0"):
                    continue
                self.temps[key], self.temps[key + "_target"] = float(cur), float(target)
            low = line.lower()
            if low.startswith("resend:") or low.startswith("rs:"):
                self.resend = int(re.findall(r"\d+", line)[0])
            elif low.startswith("ok"):
                self.oks.put(line)
            elif low.startswith("error:") and "resend" not in low and "checksum" not in low and "line number" not in low:
                self.error = line[6:].strip()
            elif "firmware_name" in low:
                self.firmware = line
            if self.collect is not None and not low.startswith("ok"):
                self.collect.append(line)

    def send(self, cmd: str, timeout: float = 30.0) -> str:
        """Send one command, wait for its ok. Long commands (heating, homing) get a long timeout."""
        cmd = clean(cmd)
        if not cmd:
            return ""
        if re.match(r"M(109|190)\b", cmd):
            timeout = max(timeout, 1200)
        elif re.match(r"G28|G29|M400\b", cmd):
            timeout = max(timeout, 300)
        with self.lock:
            if not self.alive:
                raise UsbError(self.error or "not connected")
            self.n += 1
            n = self.n
            self._write(n, cmd)
            deadline = time.time() + timeout
            while True:
                try:
                    ok = self.oks.get(timeout=0.5)
                except queue.Empty:
                    if time.time() > deadline:
                        raise UsbError("no answer from the printer to %s" % cmd) from None
                    continue
                if ok == "lost":
                    raise UsbError(self.error)
                if self.resend is not None:  # the printer missed a line: send from there again
                    r, self.resend = self.resend, None
                    for k in range(r, n + 1):
                        if k in self.sent:
                            self._write(k, self.sent[k])
                    deadline = time.time() + timeout
                    continue
                return ok

    def _write(self, n: int, cmd: str) -> None:
        body = "N%d %s" % (n, cmd)
        self.sent[n] = cmd
        self.sent.pop(n - 50, None)
        self.log.append((">", cmd))
        self.t.write(("%s*%d\n" % (body, checksum(body))).encode("ascii"))

    def query(self, cmd: str, timeout: float = 10.0) -> list[str]:
        """Send a command and return the lines the printer printed before its ok."""
        self.collect = []
        try:
            self.send(cmd, timeout)
            time.sleep(0.05)
            return list(self.collect)
        finally:
            self.collect = None

    def start(self) -> None:
        """After opening: wait for the boot text, reset the line numbers, ask what it is."""
        time.sleep(0.2)
        with self.lock:
            self.n = 0
            body = "N0 M110 N0"
            self.t.write(("%s*%d\n" % (body, checksum(body))).encode("ascii"))
            try:
                self.oks.get(timeout=10)
            except queue.Empty:
                raise UsbError("the printer does not answer (wrong port or speed?)") from None
        self.query("M115")
        try:
            self.send("M155 S2")  # report temperatures every 2 s
        except UsbError:
            pass
        self.send("M105")
        self.state = "idle"

    def close(self) -> None:
        self.alive = False
        self._stop.set()
        try:
            self.t.close()
        except Exception:
            pass
        self.state = "disconnected"

    # -- status -----------------------------------------------------------------------------
    def status(self) -> dict:
        out = {
            "connected": self.alive and self.state not in ("disconnected", "error"),
            "state": self.state,
            "name": self.name,
            "firmware": self.firmware,
            "temps": dict(self.temps),
            "error": self.error,
            "log": ["%s %s" % x for x in list(self.log)[-30:]],
        }
        if self.job:
            j = dict(self.job)
            j["elapsed_s"] = round((j.get("ended") or time.time()) - j["started"])
            out["job"] = j
        return out

    # -- printing ---------------------------------------------------------------------------
    def print_file(self, path: Path, label: str, levels: list | None = None, on_end=None) -> None:
        """Stream a G-code file; on_end(job) is called when it ends (done, stopped or failed)."""
        if self.state != "idle":
            raise UsbError("the printer is busy (%s)" % self.state)
        lines = [c for c in (clean(x) for x in path.read_text(errors="replace").splitlines()) if c]
        self._extruded = usage.extrusion(lines)
        self._on_end = on_end
        self._pause.clear()
        self._stop.clear()
        self.job = {
            "label": label,
            "file": path.name,
            "lines": len(lines),
            "done": 0,
            "percent": 0.0,
            "started": time.time(),
            "ended": None,
            "z": None,
            "now": "",
            "result": "",
            "heating_s": 0.0,  # time spent waiting for the bed and nozzle (M190/M109): the slicer's time leaves it out
        }
        self.state = "printing"
        threading.Thread(target=self._stream, args=(lines,), daemon=True).start()

    def _stream(self, lines: list[str]) -> None:
        j = self.job
        result = "done"
        try:
            for i, cmd in enumerate(lines):
                while self._pause.is_set() and not self._stop.is_set():
                    time.sleep(0.2)
                if self._stop.is_set():
                    result = "stopped"
                    self._safe_stop()
                    break
                t0 = time.time()
                self.send(cmd, timeout=120)
                if re.match(r"M(109|190|116)\b", cmd):
                    j["heating_s"] = round(j["heating_s"] + time.time() - t0, 1)
                j["done"] = i + 1
                j["percent"] = round(100.0 * (i + 1) / len(lines), 1)
                m = re.search(r"\bZ(-?[\d.]+)", cmd) if cmd.startswith(("G0", "G1")) else None
                if m:
                    j["z"] = float(m.group(1))
                if cmd.startswith("M117"):
                    j["now"] = cmd[4:].strip()
                elif re.match(r"M10[49] S", cmd):
                    j["now"] = "nozzle %s °C" % cmd.split("S")[1].split()[0]
                elif cmd.startswith("M106 S"):
                    j["now"] = "fan %d %%" % round(float(cmd.split("S")[1].split()[0]) / 2.55)
        except UsbError as e:
            result = "failed: %s" % e
        j["ended"] = time.time()
        j["filament_mm"] = round(self._extruded[j["done"] - 1], 1) if j["done"] else 0.0
        self.state = "idle" if self.alive else self.state
        j["result"] = result  # last: whoever sees a result also sees the printer idle again
        if self._on_end is not None:
            try:
                self._on_end(dict(j))
            except Exception:  # the log must never break the printer connection
                pass

    def pause(self) -> None:
        if self.state == "printing":
            self._pause.set()
            self.state = "paused"

    def resume(self) -> None:
        if self.state == "paused":
            self._pause.clear()
            self.state = "printing"

    def stop(self) -> None:
        if self.state in ("printing", "paused"):
            self._stop.set()
            self._pause.clear()

    def _safe_stop(self) -> None:
        for c in ("M104 S0", "M140 S0", "M107", "G91", "G1 Z10 F600", "G90", "M84"):
            try:
                self.send(c)
            except UsbError:
                pass


# -- actions -----------------------------------------------------------------------------------
def _num(v, lo, hi, what) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise UsbError("%s: not a number" % what) from None
    if not lo <= x <= hi:
        raise UsbError("%s must be between %g and %g" % (what, lo, hi))
    return x


def read_settings(p: Printer) -> dict:
    """M503: the firmware settings the guide needs."""
    out = {}
    for line in p.query("M503"):
        line = line.replace("echo:", "").strip()
        m = re.match(r"M92 .*E([\d.]+)", line)
        if m:
            out["esteps"] = float(m.group(1))
        m = re.match(r"M900 .*K([\d.]+)", line)
        if m:
            out["linear_advance_k"] = float(m.group(1))
        m = re.match(r"M203 .*E([\d.]+)", line)
        if m:
            out["max_e_speed"] = float(m.group(1))
    return out


def action(p: Printer, name: str, args: dict) -> dict:
    """The only commands besides test prints. Values are checked against the printer profile."""
    pr = p.profile
    max_noz = getattr(pr, "max_nozzle_temp", 260)
    max_bed = getattr(pr, "max_bed_temp", 110)
    if p.state not in ("idle",):
        raise UsbError("the printer is busy (%s)" % p.state)
    if name == "read_settings":
        return read_settings(p)
    if name == "preheat":
        noz = _num(args.get("nozzle", 0), 0, max_noz, "nozzle temperature")
        bed = _num(args.get("bed", 0), 0, max_bed, "bed temperature")
        p.send("M140 S%d" % bed)
        p.send("M104 S%d" % noz)
        return {"ok": True}
    if name == "cooldown":
        p.send("M104 S0")
        p.send("M140 S0")
        p.send("M107")
        return {"ok": True}
    if name == "home":
        p.send("G28")
        return {"ok": True}
    if name == "motors_off":
        p.send("M84")
        return {"ok": True}
    if name == "extrude":  # E-steps: push a measured length through a hot nozzle, slowly
        mm = _num(args.get("mm", 100), 1, 150, "length")
        temp = _num(args.get("temp", 200), 170, max_noz, "nozzle temperature")
        p.send("M109 S%d" % temp)  # waits: never extrude with a cold nozzle
        p.send("M83")
        p.send("G1 E%.1f F100" % mm)
        p.send("M400")
        return {"ok": True}
    if name == "set_esteps":
        v = _num(args.get("value"), 50, 2000, "E-steps")
        p.send("M92 E%.2f" % v)
        if args.get("save"):
            p.send("M500")
        return read_settings(p)
    if name == "set_linear_advance":
        if getattr(pr, "linear_advance", None) is False:
            raise UsbError("this printer's firmware has no Linear Advance")
        k = _num(args.get("value"), 0, 2, "K")
        p.send("M900 K%.3f" % k)
        if args.get("save"):
            p.send("M500")
        return read_settings(p)
    raise UsbError("unknown action %s" % name)


class Usb:
    """The app's one printer connection."""

    def __init__(self):
        self.p: Printer | None = None
        self.lock = threading.Lock()

    def connect(self, device: str, profile, baud: int = BAUD, transport=None) -> dict:
        with self.lock:
            if self.p and self.p.alive:
                self.p.close()
            t = transport or SerialTransport(device, baud)
            self.p = Printer(t, profile, name=device)
            try:
                self.p.start()
            except UsbError:
                self.p.close()
                self.p = None
                raise
            return self.p.status()

    def disconnect(self) -> None:
        with self.lock:
            if self.p:
                if self.p.state in ("printing", "paused"):
                    raise UsbError("stop the print first")
                self.p.close()
                self.p = None

    def need(self) -> Printer:
        if not self.p or not self.p.alive:
            raise UsbError("no printer connected")
        return self.p

    def status(self) -> dict:
        return self.p.status() if self.p else {"connected": False, "state": "disconnected"}
