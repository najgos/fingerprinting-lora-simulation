# Plan

Criteria marked (slow) run only in the full check.

## Stage 0: safety net
Checks only, no change to the program. All of them pass from the start: they guard today's behaviour.
- E0.K1 (slow) The tests of the version before this project (commit a7eb699) pass against the current program. Not
  counted: two tests that already fail on the cloud machine (root account, fonts).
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
Routes with checkpoints. The program reads the recording of a refresh walk and writes a corrected device map; it reads
the recording of the actual walk, which names the map id it was made with, and gives the route live and corrected
afterwards, the errors in metres, pictures and a CSV file. The virtual receiver records both kinds of walks.

## Stage 4: window
A tab with the whole path: site, plan, scan, map, refresh walk, walk, with the reports and pictures. README with the
instructions for the field, and without the sentence that the program reads no real measurements. Practice from the first
to the last step with the virtual receiver. After the user accepts the result, `.autopilot/` is removed.

## Open questions
- How many particles does the live position need, and can the receiver afford them in memory and in computing time per
  update (2 to 4 s)? | before the live calculation of stage 2 is fixed | first task of stage 2: measures the error with
  500 to 5000 particles and counts memory and operations; the check of stage 2 assumes no number. The computing time on
  the chip itself can only be measured with the firmware
