---
title: Download
weight: 1
---
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: 2026 Nicco Kunzmann -->

**Filament Calibration** is a desktop app for Linux (Flatpak). It includes everything it needs, also the
slicer (PrusaSlicer), and works without an internet connection.

{{< install >}}

## No Flatpak yet?

Most Linux systems have it. If yours does not, see [flatpak.org/setup](https://flatpak.org/setup/) once.

## Other ways

- **Single file:** the [latest release]({{< param "source" >}}/releases/latest) has
  `filament-calibration-wizard.flatpak`. Install it with `flatpak install --user filament-calibration-wizard.flatpak`.
- **On a server:** the source code has a Docker Compose setup for a web version (without USB printing).
- **Windows and macOS:** not yet. Tell us in an [issue]({{< param "source" >}}/issues) if you would use it.

## Printing over USB (optional)

Copying the test prints to the SD card always works. To print directly from the app over USB, Linux must let
your user use the printer's serial port: the app shows the one command for it when it finds the printer.
