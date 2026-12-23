# Decisions

Check command:
  Windows: .venv/Scripts/python -X utf8 .autopilot/contract/verify.py
  Linux: .venv/bin/python -X utf8 .autopilot/contract/verify.py
Install command:
  Windows: python -m venv .venv && .venv/Scripts/python -m pip install -r requirements-dev.txt
  Linux: apt-get install -y libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3 && python3 -m venv .venv && .venv/bin/python -m pip install -r requirements-dev.txt
Start command:
  Windows: run.bat
  Linux: .venv/bin/python -m lorasim window
Lint command:
  Windows: .venv/Scripts/python -m ruff check
  Linux: .venv/bin/python -m ruff check
Test command: `.venv/bin/python -m pytest -q` (Windows: .venv/Scripts/python) with QT_QPA_PLATFORM=offscreen, about 100 s.
  Under a minute as four processes at once, over tests/test_window.py; tests/test_tracking.py tests/test_walks.py;
  tests/test_cli.py; all others. Then also set OPENBLAS_NUM_THREADS=1, or they take several minutes and time out.

## Lasting decisions
- Python, numpy, matplotlib and PySide6 as before; no new library.
- New code in new modules of `lorasim`; the window and the terminal only call them. New terminal commands form one group,
  `python -m lorasim field ...`, so that the existing commands stay as they are.
- The site is one JSON file, read and written only by the program. The receiver gets simple line files and one binary map.
- Recordings hold raw frames, not averages: the averaging can then change without a new scan.
- Every device file carries the site id, so that files of different sites cannot be mixed.
- Text files for the device: ASCII, LF, comma, decimal point. Recordings are read with LF or CRLF.
- The virtual receiver uses the simulated world of `lorasim.simulation` and `lorasim.walks`; with the same seed and
  propagation options the later walks take place in the same world as the scan.
- Modules: `sites` (site, id, plan), `recordings` (reading recordings), `field_commands` (terminal), `outputs` (checks of
  output files, shared with `__main__`). The window later calls the first two, never the commands.
- `add_setting_options(parser, defaults, groups, preset, fields, help_texts)` gives a subset of the setting options, `given_settings(args)` reads
  it. `Site.settings` is a normal `Settings`; the virtual receiver copies only its `SITE_FIELDS` over the preset.
- `Scan.measurements[(node, direction)]` keeps the raw frames as `{seq: (RSSI, SNR)}` per station;
  `recordings.read_lines(path, kind, columns, site)` checks the header of any recording, for the walks too.
- The computation of the site id is pinned by a test: changing it would make existing scans unreadable.
- The CSV map has exact node coordinates like `evaluate --csv`; the plan has them rounded.
- Random streams: default_rng([seed, 8]) is the virtual receiver's; numpy pads with zeros, so [seed, 7] = [seed, 7, 0]. 5, 6 and
  7 are taken. A test compares the keys.
- `virtual_receiver.simulate_scan(site, settings)`: shadowing fields of default_rng(seed) as in `simulate` and
  `simulate_walks`; multipath new for every direction (a quarter turn moves the receiver by about a wavelength); no change
  over time and no receiver offset in the scan, as in `simulate`. SNR -32 to 31.75 dB in steps of 0.25 (from memory of
  the chip, not looked up).
- `figures.figure_scan_rssi(site, scan)` and `figure_scan_coverage(site, scan)` for the terminal and later the window.
- Warnings show the bare file name, or the path as given when two files share a name.

## Interface

All commands: `python -m lorasim field COMMAND ...`; errors as everywhere in the program: `error: ...` on stderr, exit
code 2, no traceback, no output file written or changed; a message about a file names the file, the site file included.
No output may be the site file or one of the files read: refused. Every command has `--json`: one JSON object on stdout.
Points of the grid are called nodes in all texts, stations "station 3".

`field new SITE.json --name TEXT [options]` writes a site file. The name is required and tells sites apart: 1 to 40 of the
characters A-Z a-z 0-9 space - _ and no space at either end; anything else is refused. Other options: those of the groups "Area and stations" and "Radio" of
`lorasim.options` with the same names and defaults, except `--spacing`, default 10; and `--frames-per-direction N`,
default 5, 1 to 1000. `--payload` below 10 is refused: the radio frame needs 10 bytes. An existing file is refused.

`field plan SITE.json --out plan.csv` writes the plan (an existing file is overwritten).
JSON: `site` (id), `nodes`, `frames_per_direction`, `warnings`, `measuring_time_s` = nodes x 4 directions x frames x period.
The period is the time between two frames of one station, as `lorasim.walks.update_timing` gives it.
`warnings`: the text of `evaluate`, without its ending about the result, when the Tx power exceeds the e.r.p. limit of the sub-band; the readable report shows
it too, because the plan sets the power of real transmitters.

`field simulate-scan SITE.json --out scan.csv [options]`: the virtual receiver. Options: `--preset`, `--seed`, `--body-loss`
and those of the groups "Path loss", "Shadowing" and "Multipath and frame noise". JSON: `site`, `nodes`,
`rows` (all below the header). An existing file is refused: it could be a real recording of hours.
The area, the stations and the radio always come from the site file, also with `--preset`. The nodes are measured in the
order 1, 2, ..., each in the directions 1 to 4 in order. Frame rows are the received frames only.

`field scan SITE.json SCAN.csv [SCAN.csv ...] [--csv map.csv] [--figures DIR]`: reads recordings in the given order.
`--csv` has the format of `lorasim.export.save_map_csv`, measured nodes only, by node number. `--figures` writes `rssi.png` and
`coverage.png`. JSON: `site`, `nodes_planned`, `nodes_measured` (any direction complete), `nodes_missing` and
`nodes_partial` (lists of node numbers; partial = 1 to 3 directions), `frames_expected` (one number: frames sent by one
station over the measurements used), `frames_received` and `frame_loss_percent` (lists of 4), `warnings` (list of texts).
Without `--json` the same as a readable report, warnings included.

### plan.csv
```
#lorasim-plan,1
#site,1a2b3c4d
#name,example
#area,20.0,10.0
#station,1,0.0,0.0
#station,2,20.0,0.0
#station,3,0.0,10.0
#station,4,20.0,10.0
#radio,868100000,7,125000,13.0,10
#period,4122
#frames,2
node,x_m,y_m
1,0.0,0.0
...
```
- `#site`: 8 lowercase hex digits computed from the name, the area, the `#radio` line and the nodes. The
  station positions, the period and the frames do not count, so that a corrected typing error or another number of
  frames does not throw away hours of scanning. A station that really moved needs a new scan, and
  every site its own name; the document says both.
- `#radio`: frequency Hz, spreading factor, bandwidth Hz, Tx power dBm, payload bytes. `#period`: ms between two frames
  of one station, rounded up. `#frames`: frames per station and direction.
- Coordinates in m, rounded to 0.001.
- Nodes are numbered from 1 in walking order: line by line, every other line backwards. They are the points of
  `lorasim.simulation.make_grid`.

### scan.csv
```
#lorasim-scan,1
#site,1a2b3c4d
node,direction,station,seq,rssi_dbm,snr_db
1,1,0,0,,
1,1,1,1,-61.5,9.25
1,1,1,2,-62.0,9.0
1,1,0,2,,
```
- A measurement is one node in one direction. Station 0 marks its start (`seq` 0) and its end (`seq` = the number of
  frames every station has sent, 1 to 1000). Between them one row per received frame: station 1-4, `seq` 1 to the number
  sent, each at most once per station; RSSI -200 to 20 dBm, SNR -50 to 50 dB. A frame not received has no row.
- One file has one header. After every power-up the receiver, when it goes on with a file, first writes a line end: the
  cut may have come in the middle of a line, and the next start must not be glued to it. Then it repeats the
  interrupted measurement from its start: the one of the last whole start row, when no end follows it. Without one it
  goes on with the first node and direction, in the order of the plan, that has no complete measurement in any recording
  of this site on the receiver and was not skipped by the person. Or it begins a new file. The document
  states all this as duties of the firmware.
- More firmware duties, in the document: a start row reaches the flash while waiting for the cycle, or the measurement
  starts one cycle later; skips are kept in a file of the receiver's
  own, never in scan.csv; the last start is looked for over all recordings of the site; recordings stay on the receiver
  until the scan is finished; IQ standard, not inverted. Numbers in a plan never have an exponent.
- The radio frame, for the firmware (docs/device-files.md, short section): 10 bytes: site id (4), station number (1),
  cycle counter (4), battery in 20 mV steps (1). In one cycle every station sends once. `seq` = cycle - first cycle of
  the measurement + 1; the measurement ends after the planned number of cycles, by the clock when nothing is heard, and
  that number is the `seq` of its end. Site id in the order of its hex digits, cycle counter highest byte first, zeros up
  to the payload length. A measurement covers whole cycles; a receiver that has heard nothing since power-up listens for
  one cycle, then measures by its own clock, and starts again if a frame arrives or the counter jumps. Tx power is
  rounded down to whole dBm. How the stations keep their turns is left to the firmware.
- Direction: 1 = facing along +x, 2 = +y, 3 = -x, 4 = -y.
- Only a measurement with both its start and its end counts. A new start before the end leaves out the unfinished one,
  all its frames included (the battery was cut), and begins anew.
- A line that breaks any rule (columns, numbers, ranges, unknown node, another node or direction than the start said)
  spoils the measurement it stands in: everything up to the next start is left out.
- After an end only a start or a blank line may follow. Any other line (a cut or faulty start, rows without a start)
  opens a spoilt stretch in the same way, up to the next good start. A line with station 0 and `seq` 0 that is faulty
  otherwise, e.g. an unknown node, always opens a new spoilt stretch. Blank lines are ignored everywhere.
- The same node and direction measured again, later in the file or in a later file, replaces the earlier one. Only a
  complete measurement replaces anything.
- Warnings: one for every unfinished measurement and every spoilt stretch, with the file name, the number of a line of
  it (from 1, as `line 12`; for a faulty line its own number), the node where the start named one (as `node 2`), and the
  reason. One for all missing nodes and one for all partial ones, with their numbers as `nodes 3, 4, 5` (`node 2` for
  one; after 20 numbers `and 7 more`). One for every station that was never received (`station 3`).
- Fingerprint of a node and station: the mean over the directions with a received frame of the mean RSSI (dB) in that
  direction; frames = all received frames of the directions used. No frame at all: -140 dBm and 0 frames.
- Refused as a whole: a missing or unreadable file, first line other than `#lorasim-scan,1` (another kind and another
  version get different messages), another site id, no complete measurement in all files together. The message names the
  file.

### docs/device-files.md
Holds the plan of the site `--name example --width 20 --height 10 --spacing 10 --frames-per-direction 2`, complete, in a fenced block that
starts with "```csv plan", and a recording for it in a block "```csv scan", which loads without a warning except for
missing or partial nodes. Both as the program writes and accepts them. The duty after a power cut uses the words
"line end", the section on the radio frame "cycle counter", the note about a station that moved "moved".

### Window
`python -m lorasim window --screenshot PATH` with QT_QPA_PLATFORM=offscreen.
