# Changelog

## Unreleased

- AI agents can debug test prints: list_jobs, job_details, read_job_file and save_job_file (also a G-code the safety check rejected).
- Press fit: no more false "travel over the slot" rejections at the slot's opening.
- Press fit, stage 2: the gap on each tab is 6 mm high (was 2.6 mm), as large as the tab allows; the tabs grow to fit their number.
- Every "pick the best level" field also has "Other:", for a value between the printed ones (or one you measured yourself).
- Every "pick the best level" field starts on "none": nothing picked yet, and a value you picked can be taken back.
- Number fields take only the characters of a number and turn red while what you typed is not one; a comma works as the decimal point.
- Press fit, stage 2: two results per hole, the peg that sticks (press fit) and the tightest one that still turns (sliding fit): "A peg must be X mm smaller than the hole from the side in order to stick" and "... to turn".
- Press fit, stage 2: the pegs go from the wedge's gap to 0.2 mm more (with the wedge at 0.25: 0.25 to 0.45 mm), set as the smallest and biggest gap; a peg pushed in from the top needed more room than the wedge showed.

- Press fit in two stages. Stage 1 (the wedge): the scale's middle is the gap the holes-and-pegs test predicts
  (pegs come out bigger by their offset, holes smaller by theirs), its ends are settings, and the page explains
  what you read: how much smaller a peg must be than its hole, with the wedge's slant (1:20 per side) already
  in the scale. Stage 2 (new): pegs a little smaller and bigger around the wedge's value, each on a tab with its
  gap, for a hole from the top and one from the side. Result: "A peg must be X mm smaller than the hole".
- Bridges: 5 mm is the first span, and the bridges share their pillars (one row, n + 1 pillars for n spans).
- The time estimate includes the heating time without spelling it out.
- Press fit: a picture shows where to read the wedge's scale (each small mark is 0.1 mm).
  `make guides STEPS=press_fit` renders only some pictures.
- Faster test prints: the retraction tests (distance and speed) are one D-shaped tower with each level's
  value on its flat front and a thin pin behind it, joined by a narrow strip instead of two towers on a
  plate. Test prints leave infill out where it does not matter for the measurement (temperature,
  retraction, overhang, bridging, shrinkage, holes and pegs; press-fit keeps it), and their bases only join
  the parts.
- Every setting found has its own page with tabs for Cura, PrusaSlicer, OrcaSlicer, the printer and your own
  models: where the setting is, its name there and the value to enter, converted to that program's units
  (PrusaSlicer and OrcaSlicer measure the support angle from the bed, their shrinkage and hole/size
  compensation work differently from Cura's). The exported profile uses the same conversions and also lists
  OrcaSlicer.
- AI agents can do everything the app can: add printers, delete calibrations (after asking), save test prints
  to the Downloads folder, read how to enter a setting, open any page, and on USB connect, use the printer
  buttons and print a checked test print. They still cannot run commands, use file paths or send their own
  G-code, and the switch for agents stays the person's.
- The printer chip says when a printer is found (and whether it needs permission), and an open printer dialog
  shows a printer as soon as it is plugged in.
- Licenses longer than three lines are folded: the first line, the full text on a click.
- A step that is already done (e.g. the printer's E-steps, measured with another filament) says so at the top
  of its page with "Skip to" the next open step; "Next" on the page before skips it and names what it skipped.
- `make screenshots` takes the app's screenshots for the website and the metainfo again, from the installed
  Flatpak with a demo calibration and the pretend printer.
- Retraction distance and speed: "What you see" draws the two towers with the levels of your own test print
  (the same values you pick from), and marks your choice; before it was a fixed example picture.
- While a USB print runs, the printer chip (top right) opens its progress with Pause, Stop and "Open its step",
  from any page; Disconnect is hidden until the print ends.
- The temperature tower is no longer filled solid (PrusaSlicer fills cross-sections under 70 mm² solid):
  about 25 instead of 42 minutes.
- Slicer profiles: every calibration (filament on a printer) downloads as a profile for PrusaSlicer (.ini
  config bundle), Cura (.curaprofile) and OrcaSlicer (.json), from the home page (choose the calibration
  and the slicer) or the calibration's page. Each says how to import it, which values are still defaults
  and what has to be set by hand. AI agents get it with slicer_profile (saved into Downloads).
- Opening the app a second time shows the open window instead of starting a second server (which took
  over the AI agents' connection and could compete for the printer port).
- AI agents can see the app window (current_view: page and screenshot), get a step's measuring pictures
  (step_pictures), and follow a USB print with its estimated time left.
- What is shown is what is printed: the 3D view and the G-code come from the same model file. A test
  print tool must build exactly that model (checked byte by byte) or nothing is sliced. A G-code made from
  another model (an older version of the app or other settings) is not printed or downloaded until it is
  generated again; the page says whether the G-code prints the model shown.
- Overhang test rebuilt bottom-up: each slab grows from the base and leans out at its angle from straight up (0° vertical, 90° flat); the angle is on the base in front of it. (Before, the slabs hung down from the top of a wall and started in the air.)
- Slicer files: Cura printer settings, custom material and print settings; PrusaSlicer printer, print settings and filament; OrcaSlicer filament. A table per program: download, whether it differs from a new profile (the calibrated values), how to import it, what is in it, and a button to open the program with these settings.
- Settings page: the command that starts each slicer (found on the computer or set by you; AI agents cannot change it). The Flatpak may start programs on the computer for this (flatpak-spawn --host).
- MCP: slicer_files (the files, what they contain, save them), open_in_slicer.
- OrcaSlicer: printer, process and filament files (checked by slicing with OrcaSlicer 2.5.4); the bed temperature is set for every plate type.
- PrusaSlicer: G-code in the printer file is written as PrusaSlicer writes it (no quotes); "Open PrusaSlicer" loads plain copies, which --load reads (the bundles in Downloads are for importing).
- Restart: a newer installed version starts instead of the old one.
- Pages with many sections show them as tabs below the title (start page, a calibration's page, About › Licenses); the tab you chose is remembered. A test's page stays one page to go through.
- Every test page shows "Print it" with the SD card and USB tabs; without a current G-code they offer "Generate the G-code" instead of hiding.
- AI agents can close or restart the app (MCP close_app, restart_app), never while a USB print runs or is paused; a restart opens the page that was open and keeps USB access.
- `make open`: the installed app with USB access (dialout) even before a new login.
- Tests: every test print is printed over USB against a pretend printer (also every test added later), and the overhang and fan test models are checked on the generated STL.
- Fan speed test: each level has a small overhang at the steepest angle the overhang test found clean (45° until then); do the overhang test first.
- Overhang test: new Fan setting, 100 % by default or the fan speed test's result.
- The app remembers the last open page across restarts; agents can open it again (MCP open_page last=true).
- Heating time: USB prints measure how long they wait for the bed and nozzle; after 3 such prints on a printer, every time estimate adds their average ("incl. 6 min heating"). The slicer's own time leaves heating out.
- Every test print shows its values: linear advance (K on the front of a smaller 40 mm box), cooling (fan % on the column, 3 mm levels, no infill, a small foot), overhang (angle on the back of the wall), bridges (span on a tab), holes and pegs (diameter next to each).
- Maximum volumetric speed: a small round vase (40 mm) instead of the 170 mm serpentine, 3 mm per level, with each level's flow engraved on its front.
- The temperature tower is much smaller (24 × 13 × 37 mm): a quarter-round block per level with its
  temperature on the round side, a small overhang and a pin beside it for strings.
- Credits: each step names the designs, code and guides it builds on, with author, license and links;
  all of them are under About → Licenses.
- Filament log entries have a name and the day of the print. Prints that are not test prints (your own models)
  can be logged too, with their filament, on the calibration page or by an AI agent (log_other_print).
  AI agents are told to log every print and to ask which filament is loaded; after saving measurements of a
  test print that is not logged yet, they are asked to log it.
- Filament log: every test print printed over USB is logged when it ends, with the filament actually sent
  (a stopped print counts what was printed). A print from the SD card is logged with "Log the filament" under
  its G-code. Each calibration shows what it used; AI agents read the log (filament_usage) and can log an
  SD card print (log_print).
- Measurement fields that the test print already fixes are filled in when it is made (on the SD card or
  over USB): the line width of the flow cube (Expected width) and the arm length of the shrinkage print.
- The AI agents page shows how to add the app to Claude Code, OpenAI Codex, Gemini CLI, VS Code (GitHub
  Copilot), Cursor, and to OpenCode with an open model running on your computer (Ollama).

## 0.2.0 (2026-12-19)

- The download page shows the "Download on sloppack" badge.

- Printers, filaments and calibrations are separate. The E-steps belong to your printer (done once for
  every filament on it), the diameter to the filament (the same on every printer), and everything else
  to the filament on that printer. A new calibration starts from what similar ones found: other
  filaments of the same type on this printer, then this filament on your other printers. The step
  table shows what each step applies to. Older calibrations are converted when they are opened.
- The list of steps is a table: number, step, kind, time and filament, what it improves and status line up.
  The "improves" tags and the done mark are no longer green.
- The Docker Compose web version is removed for now: the app is a desktop app (Flatpak).
- Press-fit test (optional): a wedge slides into a tapered slot; the scale on top shows how much
  tighter or looser your printer makes parts that slot together, and the app gives the gap for a
  press fit, a sliding fit and a loose fit.
- Combined prints: "Size and fit" (shrinkage and holes and pegs) and "Overhangs and bridges"
  print several tests on one plate; each part is then measured on its own page.

## 0.1.0 (2026-12-19)

- Website for beginners: filament-calibration-wizard.quelltext.eu (download, printers, changes, about).
- AI agents (MCP): switch it on under About → AI agents and add the app to Claude Code with one command.
  Agents can read filaments and measurements, make and cancel test prints, show a page in the window and
  watch, pause or safely stop a USB print. They cannot run commands, use files, send printer commands or
  start a print.
- Printers: Creality Ender-3, Ender-3 V2, Ender-3 S1, Ender-5, CR-10, Anycubic Kobra, i3 Mega, Artillery
  Sidewinder X1, Genius and Elegoo Neptune 2 (Marlin, not tested yet). Tested: Anycubic Vyper.
- Printer on USB from the desktop app: print a test, send the E-steps. On Linux the app explains how to get
  permission for the serial port (group dialout), without touching the port.
- Smaller test prints: all tests together take about 7.5 hours instead of 19.5.
- Every step says what it finds, what you gain, and its estimated time and filament.
- Step pages show the 3D model of the test print and pictures of how to measure.
- About page with the licenses of the app and of everything it contains.
- First version: the guide's steps for one filament, test prints via filament-calibrator for the
  Anycubic Vyper, safety check with gcode-audit, 3D preview, profile export (YAML, PrusaSlicer, Cura names).
