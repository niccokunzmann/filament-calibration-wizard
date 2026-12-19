# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""A pretend Marlin printer for tests and demos (FCW_FAKE_PRINTER=1): answers like the Vyper's firmware."""

from __future__ import annotations

import queue
import re
import time

from .usb import checksum


class FakeMarlin:
    def __init__(self, esteps=93.0, fast=True, drop_line=None, delay=0.0):
        self.out: queue.Queue = queue.Queue()
        self.expect = 0
        self.esteps = esteps
        self.saved_esteps = esteps
        self.temps = {"T": [22.0, 0.0], "B": [21.0, 0.0]}
        self.fast = fast
        self.drop_line = drop_line  # pretend this line number arrived broken once
        self.delay = delay  # seconds per command, like a printer that is moving
        self.received: list[str] = []
        self.e_total = 0.0
        self.out.put("start\n")
        self.out.put("echo:Marlin 2.0.x\n")

    def write(self, data: bytes) -> None:
        for raw in data.decode().splitlines():
            self._line(raw)

    def _line(self, raw: str) -> None:
        m = re.match(r"N(\d+) (.*)\*(\d+)$", raw)
        if not m:
            self.out.put("Error:No Line Number with checksum, Last Line: %d\n" % (self.expect - 1))
            return
        n, cmd, cs = int(m.group(1)), m.group(2), int(m.group(3))
        if checksum(raw.rsplit("*", 1)[0]) != cs or (self.drop_line == n):
            self.drop_line = None
            self._put("Error:checksum mismatch, Last Line: %d\nResend: %d\nok\n" % (n - 1, n))
            return
        if cmd.startswith("M110"):
            self.expect = int(re.findall(r"N(\d+)", cmd)[0]) + 1
            self.out.put("ok\n")
            return
        if n != self.expect:
            self._put(
                "Error:Line Number is not Last Line Number+1, Last Line: %d\nResend: %d\nok\n" % (self.expect - 1, self.expect)
            )
            return
        self.expect += 1
        if self.delay:
            time.sleep(self.delay)
        self.received.append(cmd)
        self._put(self._answer(cmd))

    def _put(self, text: str) -> None:
        for line in text.splitlines():
            self.out.put(line + "\n")

    def _answer(self, cmd: str) -> str:
        word = cmd.split()[0]
        s = re.search(r"S(-?[\d.]+)", cmd)
        if word in ("M104", "M109"):
            self.temps["T"] = [float(s.group(1)), float(s.group(1))]
        if word in ("M140", "M190"):
            self.temps["B"] = [float(s.group(1)), float(s.group(1))]
        if word == "M92" and "E" in cmd:
            self.esteps = float(re.search(r"E([\d.]+)", cmd).group(1))
        if word == "M500":
            self.saved_esteps = self.esteps
            return "echo:Settings Stored (612 bytes; crc 1234)\nok\n"
        if word == "G1" and "E" in cmd:
            self.e_total += float(re.search(r"E(-?[\d.]+)", cmd).group(1))
        if word == "M105":
            return "ok T:%.2f /%.2f B:%.2f /%.2f @:0 B@:0\n" % (*self.temps["T"], *self.temps["B"])
        if word == "M115":
            return "FIRMWARE_NAME:Marlin 2.0.8.2 (fake) MACHINE_TYPE:Vyper EXTRUDER_COUNT:1\nok\n"
        if word == "M503":
            return (
                "echo:; Steps per unit:\necho: M92 X80.00 Y80.00 Z400.00 E%.2f\n"
                "echo:; Maximum feedrates (units/s):\necho: M203 X300.00 Y300.00 Z5.00 E80.00\nok\n"
            ) % self.esteps
        if word in ("M109", "M190"):
            return " T:%.2f /%.2f B:%.2f /%.2f\nok\n" % (*self.temps["T"], *self.temps["B"])
        return "ok\n"

    def readline(self) -> str:
        try:
            return self.out.get(timeout=0.2)
        except queue.Empty:
            if not self.fast:
                time.sleep(0.01)
            return ""

    def close(self) -> None:
        pass
