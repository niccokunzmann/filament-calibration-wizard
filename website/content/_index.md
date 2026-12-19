---
title: Filament Calibration
---
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: 2026 Nicco Kunzmann -->

# Better prints with every new filament

**3D printing made easy for beginners.** Every roll of filament prints a little differently: a bit
hotter or colder, more or less stringing, holes a bit too small. Experts tune their printer for each new
filament. **Filament Calibration** walks you through the same steps, one at a time, without needing to
know the settings first.

<figure class="shot"><img src="screenshots/steps.jpg" alt="The steps for one filament, with time and filament for each test print" width="900" height="620"></figure>

## How it works

1. **Measure** the filament with a caliper. The app shows where to hold it.
2. **Print a small test.** The app makes it for your printer, checks it for mistakes, and tells you how
   long it takes and how much filament it uses. Copy it to the SD card, or print over USB.
3. **Look and measure.** Pictures show what a good and a bad result look like, and which number goes into
   which field.
4. **Get the setting.** The app says what it found and what you gain: cleaner, stronger, more accurate,
   or faster. At the end you get a profile for PrusaSlicer and Cura.

<figure class="shot"><img src="screenshots/measure.jpg" alt="How to measure: numbered places on a picture match the numbered fields" width="900" height="620"></figure>

## Small tests, little filament

The main steps print in about **4½ hours** and use about **32 g** of filament on an Anycubic Vyper; the
optional extra tests (overhangs, bridges, size, holes) add 3 hours. The most useful ones (temperature, flow,
retraction) take about 2 hours. Every test print passes a
safety check before you can print it: it may not crash into the bed, overheat, or leave the build area.

<figure class="shot"><img src="screenshots/preview.jpg" alt="The 3D model of a test print, before printing" width="900" height="620"></figure>

## What you need

- A 3D printer with **Marlin firmware**: see the [printers](printers/) that work.
- A **caliper** (digital, 0.01 mm).
- A Linux computer: the app is a [Flatpak](download/). It works offline.

<p><a class="button" href="download/">Download</a></p>

The steps follow the guide
[Perfect Prints: the Ultimate Guide to Filament Calibration](https://www.instructables.com/Perfect-Prints-the-Ultimate-Guide-to-Filament-Cali/).
