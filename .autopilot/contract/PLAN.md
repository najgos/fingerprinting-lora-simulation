# Plan

Criteria marked (slow) run only in the full check.

## Stage 0: safety net
Checks only, no change to the program. All of them pass from the start: they guard today's behaviour.
- E0.K1 (slow) The tests of the version before this project (commit a7eb699) pass against the current program. Not
  counted: two tests that already fail on the cloud machine (root account, fonts), and since stage 4 the one that
  expects exactly six tabs (`test_layout_and_defaults`); E4.K5 checks that the six are still there.
- E0.K2 `evaluate`, `sweep`, `compare`, `track`, `link` and `defaults` give the recorded numbers.
- E0.K3 The CSV files of `evaluate` and `track` keep their columns, rows and numbers.
- E0.K4 The window starts and saves its screenshot.

## Stage 1: site, plan and scan
The user describes the site, gets the plan for the receiver, and loads a scan into the program. A virtual receiver makes
scans for trials. Terminal commands.
- E1.K1 `field new` and `field plan` make a plan with every grid point once, in an order without jumps, with the
  measuring time worked out by hand.
- E1.K2 `field simulate-scan` makes a scan of the documented form from the plan: 4 directions at every point, repeatable
  with the same seed; the body loss shows between the directions.
- E1.K3 `field scan` turns a small hand-written scan into the fingerprints worked out by hand, also with lost frames, a
  station that was never received and a point measured again in a second file.
- E1.K4 A scan with broken lines, an interrupted measurement and missing points is loaded; the bad parts are left out,
  and the report names the lines and the points.
- E1.K5 A file of another site, another kind or another version, an empty or missing one and one without any complete
  measurement are refused with a clear message, and nothing is written.
- E1.K6 A full scan of 441 points loads within 10 s and gives the report, the CSV map and the pictures.
- E1.K7 `docs/device-files.md` describes both files; its examples are what the program writes and accepts.

For the user to check: whether the plan order and the 4 directions are practical on the real site; whether the report
of a scan is understandable; whether the RSSI pictures are readable.

## Stage 2: device map
From a scan the program computes everything the receiver needs for the live position and writes one compact file with a
checksum. A virtual receiver that knows only this file follows simulated walks. The document describes the file and the
live calculation, so that the firmware can be written from it. The noise of one update comes from the raw frames of the
scan, because the existing guess assumes a scan in random directions. First task: the open question about the particles.
- E2.K1 The site and the scan saved by stage 1 are read with the same result.
- E2.K2 `field map` writes the documented file: right header, size and checksum, the same for the same scan. In a world
  without noise the expected RSSI is right within 1 dB on average, also between the nodes. More scatter of the raw frames
  gives a larger noise in the file.
- E2.K3 The map is honest about doubtful data: larger uncertainty where nodes are missing or partial, a station never
  received is marked unusable, and nodes where no station was heard are named in a warning and replace nothing. The same
  recording given twice is warned about, and a byte order mark (some Windows editors add it) does no harm.
- E2.K4 The virtual receiver follows walks from the map file alone: no worse than 25 % above the existing tracking in 3
  square and in 3 oblong worlds. It uses every number of the tracking in the file, and wrong ones make it clearly worse.
- E2.K5 (slow) In 12 worlds with 4 walks each, the mean live error is at most 10 % above that of the existing tracking on
  the same scans and walks without a refresh walk (about 10 m with the preset realistic on the 10 m grid).
- E2.K6 A damaged, cut or foreign map, another version and another kind of file are refused with a clear message; no
  command overwrites its inputs. A map with corrected station positions has another map id.
- E2.K7 `docs/device-files.md` describes the map byte by byte and the live calculation with its memory.

For the user to check: whether the pictures of the map and its uncertainty are readable.

## Stage 3: walks
The program writes routes with numbered checkpoints for the receiver. The person walks a route and presses the button at every
checkpoint; the receiver records the raw frames, the presses and its live positions. The program reads the recording and
gives the route live and corrected afterwards, with the errors in metres, pictures and a CSV file. The recording of a walk along
known lines before the actual walk (refresh walk) corrects the device map. The virtual receiver records both.
- E3.K1 The files saved by stages 1 and 2 are read with the same result, the device map included.
- E3.K2 `field route` writes the checkpoints given, or the lines of a refresh walk. `field simulate-walk` records a walk along
  a route in the documented form: frames, button presses at the checkpoints, live positions when a map is given, an end.
- E3.K3 `field walk` gives, for a hand-written recording, the known positions and the live errors worked out by hand. A
  checkpoint not pressed, a press taken back, a pause, a cut last line and faulty rows are handled as documented and named; nothing
  is guessed. The corrected route uses neither the presses nor the live positions.
- E3.K4 `field map --refresh` finds the offset of the receiver and the body loss, and corrects the map where the site has
  changed. The corrected map is marked as such and has another map id.
- E3.K5 (slow) In 12 worlds with 2 walks each: with a refresh walk the mean live error and the mean error corrected
  afterwards are at most 10 % above those of the existing tracking on the same recordings (about 7 and 5 m with the preset
  realistic), and the corrected route is at least 10 % better than the live one.
- E3.K6 Recordings of another site or kind, without any usable data, and maps with another timing are refused with a clear message; a
  recording made with another map is read with a warning. No command overwrites its inputs or any recording.
- E3.K7 `docs/device-files.md` describes route.csv and walk.csv with the duties of the receiver; its examples are what
  the program writes and accepts.

For the user to check: whether a route with a button press at every checkpoint is practical; whether the picture of the
route (known, live, corrected) is readable.

## Stage 4: window
A tab "Real site" with the whole path, step by step: site, plan, scan, map, refresh walk, walk, with the reports and pictures, and the
virtual receiver for practice. README with the instructions for the field, and without the sentence that the program reads no
real measurements. After the user accepts the result, `.autopilot/` is removed.
- E4.K1 The files saved by stages 1 to 3 give the same results in the window and in the terminal.
- E4.K2 The whole path, from a new site to a recorded walk with the virtual receiver, can be done in the tab alone. It writes the same
  files, byte for byte, and shows the same reports as the terminal commands, with a picture for every step.
- E4.K3 The tab offers only the steps that are possible. A wrong file, a wrong value or a cancelled dialog changes nothing: a clear message
  in the status line, earlier results stay, no file of the user is overwritten. Another site clears the results of the former.
- E4.K4 (slow) A long calculation shows its progress, the window keeps reacting, and Cancel really stops it within 5 s.
- E4.K5 At the usual and at the smallest window size no button is cut and the picture chosen is large enough to see. At the usual
  size every picture fits: nothing is cut off, a recorded walk looks as in the tab Tracking (also in
  the files of `field walk --figures`), and the plot itself takes at least three
  quarters of its width or height (four maps together 65 %); the panel of the simulator on the left is hidden in this tab to make room. The six old tabs are unchanged; the window still fits a screen of 1280 x 800.
- E4.K6 `field route --lines` warns when the route is too short to correct a map; no CSV file replaces a device map.
- E4.K7 (slow) The README leads through the tab, naming every button, and through the work in the field; its practice commands work.

For the user to check: whether the tab can be used without the README; whether the instructions for the field are understandable
and practical.

## Open questions
none
