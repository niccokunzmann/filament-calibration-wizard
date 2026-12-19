---
title: Printers
weight: 2
---
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: 2026 Nicco Kunzmann -->

The app makes the test prints for your printer: its size, its temperatures, and its start and end G-code.
Printers with **Marlin firmware** work best: most Creality, Anycubic, Artillery and Elegoo printers have it.

## Tested

These printers printed every test and the results were checked.

{{< printers tested >}}

## Supported, not tested yet

These printers use the usual Marlin settings of their makers. They should work. If you print with one of
them, please [tell us how it went]({{< param "source" >}}/issues/new?title=Tested+on+my+printer%3A+) so it
can move up to *tested*.

{{< printers supported >}}

## Your printer is missing?

[Ask for your printer]({{< param "newPrinter" >}}) in an issue. It helps to add:

- the printer's name and its firmware (shown on its screen, often under *Info* or *About*),
- the build volume (for example 220 × 220 × 250 mm),
- the start and end G-code from your slicer.

Printers with Marlin firmware are quick to add. Others (Klipper, Prusa, Bambu Lab) need more work.
