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
  tests/test_cli.py tests/test_site_figures.py; all others. Then also set OPENBLAS_NUM_THREADS=1, or they take several minutes and time out.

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

## Walks (stage 3)
Reference in 12 worlds with 4 walks each, existing tracking: without a refresh walk 10.0 m live and 8.7 m afterwards (40 s later;
120 s: 9.0 m); with one, lines 20 m apart, 7.0 m live and 5.3 m afterwards.
The corrected route needs a limited delay: a throwaway version with 5000 particles was best with 40 to 120 s (0.95 to 1.00 of the existing
tracking), 1.09 with the whole walk; 2000 particles with 60 s gave 1.14 and fail.

- Corrected route (`corrected_route.py`): delay 90 s, 3 x the particles of the tracking (15,000 on 100 x 100 m, at most 30,000), random stream
  [0, 12]. 12 worlds, against the existing tracking 40 s later: 4.8 m / 5.2 m with a refresh walk, 7.3 m / 9.0 m without. `ParticleWalk`
  in `tracking.py` serves `track` and the corrected route, with numbers from a `RadioMap` or a map file.
- Without a refresh walk its noise is up to twice that of the map file, at most 16 dB2: an assumption tuned on simulated worlds (300 x 300 m:
  31.1 to 25.8 m).
- No corrected position more than max(1, floor(30 s / update)) updates from the nearest update with a usable frame. A walk in which no station usable in the map was heard
  is refused. Progress goes to stderr every 5 s, also with --json.
- Corrected map: 7.73 m live against 7.49 m for the existing tracking (1.03, 12 worlds). Its noise is the larger of the raw-frame noise and
  the noise found on the refresh walk: raw frames alone gave 1.06, the walk alone was worse with 5 frames per update. The variance of
  stations with few nodes is raised before the refresh; near the walk it falls, because the walk measured there. A usable station never heard
  on the refresh walk gets the whole found change added to its variance. Deviation of the body loss: 1 dB as in the tracking, larger when
  the walk cannot tell it from the offset. `refresh.updates` counts updates in which a station usable in the map was heard.
- `field walk` runs the receiver's model (`virtual_receiver.live_positions`) over the recorded RSSI and refuses the map when a position is not
  finite, as `simulate-live` does. The check sits in the command: the window (stage 4) needs it too.
- Rules for the firmware (in the document): a frame one cycle off the receiver's clock corrects the clock, more than one is a counter jump; the
  new cycle then gets floor(t / period) + 1. Cycle numbers never go down. A frame of an update already calculated is recorded, but not used
  live. `point`, `undo` and `end` never get a smaller time than earlier rows. A live row is in flash by the end of the next update.
- `make_device_map(site, scan, refresh=None)` takes `refresh_walk(scan, walk)`, which refuses fewer than 20 updates. All recordings are read by
  `read_recording(path, kind, site)`; `beside=` of `read_scan` and `read_walk` names the other files read, for the warnings.
- The margin of wrapped titles overrides a private method of matplotlib (`_get_wrap_line_width`); a test guards it.
- The one check against overwriting recordings is `outputs.device_kind`.
- One reader for both commands: `walk_recordings.read_walk(path, site, device_map=None)` returns a `Walk` (per update RSSI, known position,
  direction, live position; nan = no value). On the way = `facing` is finite. Without a map the timing of the site counts, with one the map's.
- An undo takes back the latest press that counts at that moment; then the remaining presses are judged again, so that a press taken back
  never makes another one faulty.
- Virtual walk: every station sends in its own quarter of the cycle; the straying stops during a pause.

## Live position (stage 2)
Measured in the 12 worlds of E2.K5, several random streams each; the existing tracking (5000 particles) has 10.02 m.
- 2000 particles and at most 5000 cells: 9.7 m, worst stream 9.9 m, about 210 kB. 1000: 10.3 m; 3000: 9.5 m and 66 kB more.
  The grid from 2500 to 10,000 cells makes no measurable difference; neither do 32-bit floats and the integer grids.
- Noise of one frame = scatter between the 4 directions of a node that the body cosine does not explain + scatter within a
  direction x (n-1)/n, n frames per direction. For every node with 4 whole directions and every station: the direction means minus
  their average; one common slope on the cosine; 3 degrees of freedom per node and station. The scatter within a
  direction alone (0.8 dB2) is far too small, because the receiver stands still: the error is then 16 to 21 % above the
  existing tracking. Nodes with fewer directions are left out; without any whole node the existing guess of `RadioMap` is used.
- With several frames per update the noise of one frame is not divided by their number (8 worlds, 5 frames: 9.0 m undivided,
  10.4 m divided).
- Partial nodes: weight 4 for a node and station heard in 4 directions, else v / (v/m + (slope x mean cosine)^2): m directions
  heard, v the scatter between directions, slope half the body loss. Only the variance grows, the RSSI is not corrected.
- Grid: about 5000 square cells; very long areas get 2 rows and at least 2500 cells.
- `device_map`: `make_device_map(site, scan)` gives the bytes, `parse_device_map(raw)` reads them, `read_device_map(path, site)` also
  refuses. `RadioMap` has optional `weight` and `shape`; without them it gives the old numbers.
- `lorasim/live_position.py` is the model for the firmware: `LivePosition(device_map, rng).update(rssi)` -> (x, y), nan = station
  not heard; its docstring gives the steps in order. The generator stands for the chip's; random stream [seed, 9, walk]. The
  walking constants repeat those of `tracking.py` on purpose, because the firmware has them built in.
- One logarithm per station heard, not one of the product: large variances cannot overflow. Costs 3 more per update.
- The assumed terrain variance of few nodes also enters the noise of an update and the part for later changes.
- Body loss as mean and deviation after a refresh walk (flag bit 0) is already handled by `LivePosition`, for stage 3.
- Receiver state: 64 bytes per particle, resampled in place with a u16 copy count. Estimated, not measured: 157 additions and
  multiplications per particle and update, some 55 ms for 2000 particles; memory is the limit, not time. The memory of the
  board (512 kB internal, 8 MB external) is from memory, to be compared with the data sheet.
- Duties of the receiver with a map, in the document: checks in the order kind, version, size, CRC-32, numbers, site id, memory; a
  refused map is not used, changed or silently replaced by an older one; site id and map id are shown; frames with another
  site id are never used; time without updates is made up by updates with no station heard; no position before the first
  station was heard; the number of stations heard is shown with every position.
- Comparing a port with the model needs about 20 random streams per world; 4 streams differ by 3 % by chance.

## Steps for window and terminal (stage 4)
- `lorasim/field_steps.py` has the steps of a real site one by one, without user interface; the terminal commands and the tab only call it:
  `open_site`, `open_scan`, `open_refresh_walk`, `open_map`, `make_map` (raw, device_map, report), `work_out_routes` (result, report),
  `record_virtual_walk` (walk, report), `check_map_file`, `check_route_file`, `check_figures`, `save_map`, `save_figures`; `simulate_scan` is in
  `virtual_receiver`; `check_output`, `refuse_existing` in `outputs`. The report goes to the `format_...` functions of `reports`.
- `progress` gets a finished text ("map check: 3 of 20 updates"), up to thousands of times a second: the window thins it out. A map has no
  total ("making the map: 37 steps done").
- Refusals are `UsageError`, whose text must not go through `name_settings`; settings not allowed stay `ValueError`.
- `Scan` and `Walk` keep their paths, and names in warnings are chosen when the report is made, so files read one by one give the
  warnings of the terminal.

## Pictures of a real site (stage 4)
- All in `lorasim/site_figures.py`, arranged for a canvas by `figure_layout.py` before every drawing. `size_px=(w, h)` gives the version for the
  window, without it the one for the file. `figure_walk`, `figure_walk_time(site, device_map, result, highlight=None, size_px=None)` with
  highlight "true"/"now"/"later"; `figure_site(site, refresh_route=None, route=None, size_px=None)`; map figures take `scan=None` for an opened map.
- The walk shares the drawing code of `figure_track` / `figure_track_time`. Legend and time bars beside or below the map, whichever leaves the
  larger map; beside it the names stand above the bars. Known route from press to press (`Walk.known_path`), so corners are not cut.
  A route the walk does not have gets no bar and no legend entry; highlighting it shows all routes.
- A title in the window is one line: smaller first, then the site name is cut. A checkpoint number is shown only when it is clearly nearer to its own checkpoint
  than to any other (of both routes) and has a digit of space beside it; the first and the last choose first. The files keep all numbers.
- More than 3000 updates are drawn in fewer shades, for speed.

## The tab "Real site" (stage 4)
- `lorasim/site_tab.py` (the tab), `site_dialog.py` (New site), `widgets.py` (inputs shared with the panel). The tab uses the worker, status line and
  Cancel of the window; a timer in the main thread shows the progress.
- Steps in the left column with the report below them, the picture on the right with "Show", "Highlight" (works for the two route pictures only)
  and "Save pictures..." above it.
- Files are written beside their place and moved in when whole (`outputs.write_whole`): a step is cancelled with nothing written, or finished.
- Several scan files are read in the order of their names (scan-2 before scan-10).
- Size of the pictures: the user first found "Site" and "Walk: routes" small (300 x 30 m in the smallest window), then decided to leave them as they are:
  true proportions, no stretching, layout unchanged.
- Ctrl+S (File > Save figures) presses "Save pictures..." of the tab while "Real site" is shown, and is enabled with it.
- On a canvas the first and last checkpoint share one label ("1, 4") when they are closer than 3 pt (`SAME_PLACE_PT`).
- A refusal in the status line ends with its reason: long texts are cut in the middle.
- The New site dialog says "Area width/height"; the simulator panel keeps "Width (m)", "Height (m)".
- `figure_layout.Label.instead`: a shorter label shown when the first finds no place.
- `figure_site`: station names choose their place first only if one would otherwise not be clear.

## Font of this machine
- /etc/matplotlib/matplotlibrc of the cloud machine sets the font Inter; users and GitHub Actions have DejaVu Sans. Tests and pictures count with
  the usual font: `export MATPLOTLIBRC=$(.venv/bin/python -c "import matplotlib; print(matplotlib.get_data_path())")/matplotlibrc`. With it the old
  test of the track map (E0.K1) passes here too; test_save_figures_checks_every_target... fails only because the machine runs as root.
- `tests/conftest.py` applies matplotlib's defaults to the tests and the programs they start; verify.py, window_driver.py and screenshots still need
  MATPLOTLIBRC. Buttons and report in the screenshots keep the window font of the machine.
- `CanvasLayout` puts the axes back to their first position before each arrangement, so a picture does not depend on the size it had before.
- After every push look at the result of GitHub Actions (Linux and Windows, Python 3.11 and 3.13).

## Interface

All commands: `python -m lorasim field COMMAND ...`; errors as everywhere in the program: `error: ...` on stderr, exit
code 2, no traceback, no output file written or changed; a message about a file names the file, the site file included.
No output may be the site file or one of the files read: refused. Every command has `--json`: one JSON object on stdout.
Points of the grid are called nodes in all texts, stations "station 3".

`field new SITE.json --name TEXT [options]` writes a site file. The name is required and tells sites apart: 1 to 40 of the
characters A-Z a-z 0-9 space - _ and no space at either end; anything else is refused. Other options: those of the groups "Area and stations" and "Radio" of
`lorasim.options` with the same names and defaults, except `--spacing`, default 10; and `--frames-per-direction N`,
default 5, 1 to 1000. `--payload` below 10 is refused: the radio frame needs 10 bytes. An existing file is refused.

`field plan SITE.json --out plan.csv` writes the plan (an existing file is overwritten, but not a
`#lorasim-` file of another kind).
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
  complete measurement replaces anything, and one in which no station was heard never replaces one with frames.
- Warnings: one for every unfinished measurement and every spoilt stretch, with the file name, the number of a line of
  it (from 1, as `line 12`; for a faulty line its own number), the node where the start named one (as `node 2`), and the
  reason. One for all missing nodes and one for all partial ones, with their numbers as `nodes 3, 4, 5` (`node 2` for
  one; after 20 numbers `and 7 more`). One for every station that was never received (`station 3`). One
  for all nodes where no station was heard in any direction, `no station heard: nodes 3, 4`; they count as measured.
  One when the same file is given twice, `NAME: given twice`; it is read once.
- A UTF-8 byte order mark at the start of a recording or a site file is ignored.
- Fingerprint of a node and station: the mean over the directions with a received frame of the mean RSSI (dB) in that
  direction; frames = all received frames of the directions used. No frame at all: -140 dBm and 0 frames.
- Refused as a whole: a missing or unreadable file, first line other than `#lorasim-scan,1` (another kind and another
  version get different messages), another site id, no complete measurement in all files together. The message names the
  file.

### map.bin
Little-endian. Header of 128 bytes, then the grids, then the checksum:

| Offset | Type | Content |
|---|---|---|
| 0 | char[4] | `LMAP` |
| 4 | u16 | version, 1 |
| 6 | u16 | size of the header, 128 |
| 8 | u32 | size of the whole file in bytes |
| 12 | u32 | site id |
| 16 | f32 x 2 | width and height of the area, m |
| 24 | f32 x 8 | x and y of stations 1 to 4, m |
| 56 | u16 x 2 | columns nx and rows ny of the grids, at least 2 each |
| 60 | u8 | usable stations, bit 0 = station 1; bits 4 to 7 ignored; none usable: refused |
| 61 | u8 | bit 0 = corrected by a refresh walk (stage 3), else 0 |
| 62 | u16 | particles |
| 64 | u32 | frequency, Hz |
| 68 | u32 | bandwidth, Hz |
| 72 | u8 | spreading factor |
| 73 | u8 | payload, bytes |
| 74 | u16 | frames of a station averaged in one update |
| 76 | u32 | period between two frames of one station, ms |
| 80 | f32 | correlation distance of the map errors, m |
| 84 | f32 | noise variance of one update for a particle, dB2, with everything added that the calculation needs |
| 88 | f32 x 2 | receiver offset: mean and standard deviation, dB |
| 96 | f32 x 2 | body loss, dB: lowest and highest value (uniform) without a refresh walk; mean and standard deviation with one |
| 104 | f32 | mean duration of a straight leg of a walk, s |
| 108 | 20 bytes | zero |
| 128 | i16 x 4 nx ny | expected RSSI without offset and body cosine, 0.01 dBm: station 1, then 2, 3, 4 |
| then | u16 x 4 nx ny | its variance, 0.01 dB2, cut at 65535, with the part for later changes of the site added |
| last 4 | u32 | CRC-32 (as zlib.crc32) of all bytes before it |

- A grid runs row by row from y = 0, in a row from x = 0; cell (i, j) lies at x = i width / (nx - 1), y = j height / (ny - 1).
  2,500 to 10,000 cells. An unusable station has 0 in all its cells.
- In the default site with the preset realistic the check expects: correlation distance 2 to 150 m, noise variance 1 to 60 dB2,
  median variance of the cells 4 to 40 dB2, offset -10 to 10 with a deviation of 2 to 10 dB, body loss from 0 to 15 at least
  to 8 to 30 dB at most, leg 10 to 120 s.
- The map id is the checksum as 8 lowercase hex digits. The walk recordings of stage 3 name it.
- The receiver computes nothing that the program could have computed: it draws the particles, moves and weighs them.

`field map SITE.json SCAN.csv [SCAN.csv ...] --out map.bin [--figures DIR]`: reads the scan like `field scan`. JSON: `site`, `map`
(id), `bytes`, `cells` [nx, ny], `particles`, `usable_stations` (list of numbers), `nodes_measured`, `warnings` (those of the
scan, and one for every station the map cannot use). Pictures `map_rssi.png` and `map_uncertainty.png`. No usable station:
refused. `--out` may overwrite any file that starts with `LMAP`, also a damaged map or that of another site; any other existing
file is refused. A site of 441 nodes takes at most 20 s, 100 to 10,000 particles are allowed. The noise variance is worked out from
the raw frames, see "Live position" above. Partial nodes count with a larger variance than whole ones:
with 1 direction of 4, along a whole row of nodes of the default site, at least 1.08 times that of a whole row.
Fewer than 10 nodes where a station was heard cannot show how much the terrain varies: the variance of the terrain is then at
least 16 dB2 for that station (4 dB, an assumption), with the warning `only 4 nodes heard station 2: the uncertainty is assumed`.
The new map is written beside the old one and replaces it only when it is complete.

`field simulate-live SITE.json MAP.bin [options] [--csv FILE]`: simulated walks and the live position of the virtual receiver,
which gets nothing but the map file and the RSSI. Options: those of `simulate-scan` (`--preset`, `--seed`, ...), the group
"Real-world effects" and `--drift-sigma`, `--facing-spread`, `--track-walks`, `--track-minutes`. The walks are those of
`lorasim.walks.simulate_walks` with the settings of the site and these options, so they lie in the world of the scan with the
same seed. No refresh walk. JSON: `site`, `map`, `walks`, `updates` (per walk), `interval_s`, `mean_live_m`, `p90_live_m` (from
60 s on, as in `track`). CSV: `walk,time_s,true_x_m,true_y_m,live_x_m,live_y_m`, floats as in `lorasim.export`.
The virtual receiver takes every number it needs from the map file (area, stations, usable stations, period, frames per
update, particles, noise, correlation, offset, body loss, leg, both grids), and compares only the site id with the site: a
file with other numbers and a right checksum is followed. The same command gives the same positions.
`simulate-live` refuses a map that is damaged (checksum or size), of another version, no map at all, or of another site, each
with its own message that names the file.

### route.csv
`field route SITE.json --out route.csv (--points X,Y X,Y ... | --lines GAP)`: the checkpoints of a walk in walking order. `--points`: 2
to 999 points inside the area, neighbours at least 1 m apart. `--lines`: the corners of `lorasim.walks.refresh_route` with this
largest distance of the lines. JSON: `site`, `points` (their number), `length_m`, `walking_time_s` (at 1 m/s), `warnings`.
```
#lorasim-route,1
#site,1a2b3c4d
point,x_m,y_m
1,0.0,10.0
2,100.0,10.0
```
Points are numbered from 1; coordinates as in plan.csv. An existing file is overwritten only when it is a route.

### walk.csv
One file is one walk. After a power cut the walk is over; the receiver begins a new file.
```
#lorasim-walk,1
#site,1a2b3c4d
#map,dd70c903
#period,4122
#update,1
time_ms,event,number,x_m,y_m,rssi_dbm,snr_db
0,point,1,0.0,10.0,,
1030,frame,1,,,-61.5,9.25
4122,live,4,3.2,11.8,,
...
99000,end,,,,,
```
- `#map`: the id of the map in use, or `none` without one (then there are no live rows). `#period` as in plan.csv, `#update` =
  frames averaged in one update (F), both as `lorasim.walks.update_timing` gives them for the site. Without a map (a refresh walk) the
  receiver works F out itself: max(1, round(2000 / period in ms)), a half to the even number. For unusual gaps
  this can differ by one from `update_timing`, so `field map --refresh` accepts both.
- `time_ms`: whole ms since the first cycle of the walk began, 0 to 86,400,000. Cycle c lasts from c x period to (c + 1) x period.
  A walk begins with the first whole cycle after a station was heard; until then the receiver does not start it. The cycle of a frame
  comes from the cycle counter, its place in the cycle (0 to period - 1, limited to that) from the clock at the end of its reception;
  presses use the same time, so the clock never drifts away from the stations. When the counter jumps (stations switched off and on),
  the first new cycle gets the next whole number after the time passed by the clock.
  Update k (from 0) covers the cycles kF to (k + 1)F - 1, also after such a jump; its middle is (k + 0.5) x F x period. The live
  position uses the same updates: each is calculated once at its end, by the clock, from all frames recorded in its cycles, or from none.
- Power cut: at the end of every update at the latest, its rows are in the flash memory.
- `frame`: one received frame. number = station, RSSI and SNR with the ranges of scan.csv. At most one per station and cycle.
- `point`: a button press at checkpoint `number`, with its coordinates from the route. The same checkpoint pressed again means
  that the person stood there from the first press to the last and walks on now. All presses of a checkpoint have the same coordinates.
- `undo`: takes back the latest press that still counts; number = its checkpoint, the other cells empty. With another number, or without such
  a press, the row is faulty. A press taken back counts nowhere, also not in the rules below. Presses and undos count in the
  order of their times, at the same time in the order of the lines. After an undo the next checkpoint is the one after the latest press that
  still counts; checkpoints skipped since then have to be skipped again. When no press counts any more, it is checkpoint 1.
- Buttons of the receiver: "next checkpoint", "same checkpoint, I walk on", "skip the next checkpoint" (no row; its number is missing) and "undo".
- Coordinates of `point` and `live` lie inside the area.
- `live`: the position shown after an update. number = stations heard in it, 1 to 4 or 0; time_ms = the end of the update. Before the first
  station is heard there is no row.
- `end`: the walk was ended by the person. It is the last line; a row below it, or with a later time, is faulty. The other rows may
  stand in any order.
- Known position at a time t: between two presses that follow each other in time, on the same checkpoint: there; on n and n + 1: on the
  straight line between them at even pace; otherwise, and before the first and after the last press: unknown, never guessed.
- A last line without a line end is left out (the battery was cut in it). A row that breaks a rule is left out alone, with a warning that names the
  file, `line 12` and the reason; so is a press whose number is smaller than that of an earlier press, a second frame of a
  station in a cycle and a second live row of an update (the first line counts). Other warnings: no `end` (`has no end`), checkpoints
  between the first and the last pressed one that were not pressed (`not pressed: checkpoint 3`).
- The walk has as many updates as fit whole before its end; without an `end` it ends with the cycle of its last frame (also `duration_s`),
  and later live rows are ignored; later presses count.
- Refused, naming the file: another kind, version or site; an incomplete header; a period or number of frames per update other than those of
  the site (`field map --refresh`) or of the map (`field walk`); no frame; no whole update.

`field simulate-walk SITE.json ROUTE.csv --out walk.csv [--map MAP.bin] [--walk N] [options]`: the virtual receiver on a walk along the
route, in the world of `simulate-scan` with the same seed. Options: those of `simulate-scan`, `--drift-sigma` (the change of the site
since the refresh walk: 0 for the refresh walk itself) and `--facing-spread`. Settings of the preset without an option act too (offset of the
receiver, change since the scan). As in `lorasim.walks`: 0.6 to 1.4 m/s drawn for every leg, straying as in the refresh walk, and with
probability 0.3 a pause of 5 to 30 s with a second press at each checkpoint between the first and the last. It begins with the first
press and ends with the last one. The world, both changes included, depends on the seed alone; `--walk` (default 1) gives another walk in it. Random stream [seed, 10, N], live position [seed, 11, N]. JSON: `site`, `map` (id or null), `duration_s`, `rows`. An existing
file is refused.

`field map ... --refresh WALK.csv`: a corrected map. Uses the updates whose middle has a known position on the way between two
checkpoints (not the pauses) and in which a station was heard, the person facing along the line; `updates` is their number. Flag bit 0 set; offset and body loss as mean and deviation. JSON has also
`refresh`: null, or `{"updates", "offset_db", "body_loss_db"}`. Fewer than 20 of them: refused. The rules for few nodes and
partial nodes still hold. The warnings of the recording are among `warnings`.

`field walk SITE.json MAP.bin WALK.csv [--csv FILE] [--figures DIR]`: the route of a recorded walk. The corrected route is worked out
from the map file and the frames of the whole walk alone (never from the presses or the live rows), on the computer, with its own
particles; the same command gives the same route.
The live route is the one recorded. JSON: `site`, `map`, `recorded_with` (id or null), `updates`, `interval_s`, `duration_s`,
`points_pressed` (list), `updates_compared`, `mean_live_m`, `p90_live_m`, `mean_corrected_m`, `p90_corrected_m`, `warnings`. Errors:
distance to the known position in the middle of the update, over the updates from 60 s on that have one (live: and a live row);
percentile as in `track`; null when there is none. `updates_compared` counts those of the corrected route. CSV:
`time_s,known_x_m,known_y_m,live_x_m,live_y_m,corrected_x_m,corrected_y_m`, one row per update, its middle as time, empty where there is
no value. Pictures `walk.png` (known, live and corrected route, stations, checkpoints) and `errors.png` (over time). A recording made
with another map: a warning with both ids.

Added while building: `simulate-live` and `simulate-walk` have `warnings` in the JSON (a map whose area, stations or timing differ from the site
is outdated); `simulate-walk` refuses a map with another timing, a walk over 24 h and one in which no station is heard; `--lines` also gives 2 to
999 points at least 1 m apart; a recording whose frames all lie after its last whole update is refused; live rows with `#map,none` are faulty;
`live` counts only stations usable according to the map.

No `--csv` or other output replaces a file that starts with `#lorasim-`, except a plan by `field plan` and a route by `field route`.
This holds for every command of the program, also `simulate`, `evaluate`, `track`, `sweep`, `compare` and the exports of the window.

### docs/device-files.md
Stage 3 replaces two passages of "Live position", which contradict walk.csv: in "Updates" the duty when the cycles begin anew (no frames are
discarded, no other grid of updates, no remainder ignored), and in "The start of a walk" the start by the own clock without any station.
Holds the plan of the site `--name example --width 20 --height 10 --spacing 10 --frames-per-direction 2`, complete, in a fenced block that
starts with "```csv plan", and a recording for it in a block "```csv scan", which loads without a warning except for
missing or partial nodes. Both as the program writes and accepts them. The duty after a power cut uses the words
"line end", the section on the radio frame "cycle counter", the note about a station that moved "moved".
From stage 2 also map.bin: the table above with every offset, and a section "Live position" with every step of the
calculation, all its constants, and the memory it needs in kB. The section names every number it uses as the table does:
particles, period, noise variance, correlation distance, receiver offset, body loss, straight leg, variance. The document says
"CRC-32" and "map id".
From stage 3 also route.csv and walk.csv with every duty of the receiver: one block "```csv route", the file of `field route` for the
example site with `--points 0,0 20,0 20,10`, and one block "```csv walk", a complete recording of that route that `field walk` reads
without a warning about a line, with all events but `undo`. The words "refresh walk", "time_ms", "even pace", "undo" and "power cut". A reader who knows only the document can write a working receiver.

### Window
`python -m lorasim window --screenshot PATH` with QT_QPA_PLATFORM=offscreen: the Map tab. The tab "Real site":
`.venv/bin/python -X utf8 .autopilot/contract/window_driver.py STEPS.json [setting options]`; its head says what a step is, "size" and
"screenshot" give pictures at any size and step.

The tab is the seventh and last, text `Real site`. The check finds everything by object name; the texts may be changed, except those of the views:

| Object name | Text, in the order of the steps | Works when there is |
|---|---|---|
| `site_new` | New site... | always |
| `site_open` | Open site... | always |
| `plan_save` | Save plan for the receiver... | a site |
| `scan_read` | Read scan... (several files at once) | a site |
| `scan_csv_save` | Save RSSI map as CSV... | a scan |
| `map_save` | Make map for the receiver... | a scan |
| `map_open` | Open map... | a site |
| `refresh_route_save` | Save refresh route... | a site |
| `refresh_read` | Read refresh walk... | a scan |
| `refresh_forget` | Forget refresh walk | a refresh walk read |
| `route_save` | Save route... | a site |
| `walk_read` | Read walk... | a map |
| `walk_csv_save` | Save routes as CSV... | a walk |
| `pictures_save` | Save pictures... | a site |
| `virtual_scan` | Record virtual scan... | a site |
| `virtual_refresh` | Record virtual refresh walk... | a refresh route saved for this site since it was opened |
| `virtual_walk` | Record virtual walk... | a route saved for this site since it was opened, and a map |

- The picture is the canvas `site_canvas`, only one at a time (`_set_view` removes the old one with `setParent(None)`), at least 900 x 500 pixels at the usual size of the window and 400 x 300 at the smallest (give it a minimum size). The window may need at
  most 1270 x 720. The user wants the pictures to use the room there is (their request before the approval): the panel on the left, which belongs to the
  simulator, is hidden while this tab is shown and comes back with the others; the route is drawn for the size of the canvas, with a title of one line
  (the report has the details) and the legend beside or below the map, whichever leaves the larger map.
- The pictures of a file (`figure_walk` and others) do not fit the tab as they are: small plots, legends cut off. At the usual size nothing of a picture
  may stick out of the canvas, and the plot takes at least 75 % of its width or height (four maps together 65 %, the map of `Site` and `Walk: routes` without legend
  and time bars 70 %). The files keep
  their present look.
- The user wants the pictures of a recorded walk to look as in the tab Tracking, in the window and in the files: `Walk: routes` (walk.png) like `figure_track`,
  `Walk: over time` (walk_time.png, also written by `field walk --figures`) like `figure_track_time`, sharing their code. That is: colours that darken with
  time, a ring at the start, a square at the stop, live as dots with a smoothed line, arrows, three time bars. The names are `known route`, `live`,
  `corrected`; the lines have the gids `true`, `now`, `later` as there, one line collection for each, also with gaps. Different from there: gaps where the known route is missing, small numbers
  at the checkpoints, no other marks for them, and the legend and the time bars beside the map when that leaves a larger map. `site_highlight` (choice: `All
  paths`, `Known route`, `Live`, `Corrected`) as `track_highlight`; it changes both pictures. `Walk: errors` keeps its look.
- Inputs: `refresh_lines` (spin box, m, default 10: `--lines`), `route_points` (line of text, `5,5 55,5 ...`: `--points`). `site_view` (choice
  of the picture): `Site`, `Scan: RSSI`, `Scan: coverage`, `Map: RSSI`, `Map: uncertainty`, `Walk: routes`, `Walk: over time`, `Walk: errors`, only those there are, in this
  order; after a step the first picture of that step is chosen. `site_report` (QPlainTextEdit, read-only): the readable report of the last step, the
  text of the terminal command. A map opened from a file has pictures too, always without nodes; one made in the tab shows the nodes
  of its scan. Steps without a terminal command: `refresh_read` reports the updates that can be used and the warnings, and refuses a walk with too few
  at once; `map_open` the id of the map, whether it is corrected, and the warnings; the other steps leave the report and say in the status line
  what was written or forgotten.
- `site_new` opens a modal dialog `site_dialog` (QDialog) with the inputs `site_name`, `site_width_m`, `site_height_m`, `site_spacing_m`, `site_stations`,
  `site_h_station_m`, `site_h_receiver_m`, `site_sub_band`, `site_sf`, `site_bw_khz`, `site_tx_dbm`, `site_gain_dbi`, `site_payload_bytes`, `site_gap_ms`,
  `site_noise_figure_db`, `site_frames_per_direction`, with the defaults of `field new`, and shows the number of nodes and the measuring time while
  typing. The button `site_create` checks the values: a refusal stands in the label `site_error` and the dialog stays; otherwise it closes, and
  the window asks where to save the site file. `site_cancel` closes it. Values whose site was not saved (dialog cancelled, file name
  cancelled or refused) stand there again at the next `site_new`.
- Files are asked for with the static functions of `QFileDialog`; no other dialogs, no message boxes. For files the program never replaces (site,
  virtual recordings) the system does not ask "Replace?" (`DontConfirmOverwrite`). No text in the window names a terminal command (`'field map'`).
- The tooltip of a button that does not work says what is missing. The tab names the preset and the seed of the simulator, which the virtual receiver uses, and says that they
  are chosen in the panel of the other tabs; area, stations and radio always come from the site. Refusals: `error: ...` in the status line
  with the name of the file. The same rules against overwriting as in the terminal.
- The map made or opened last is the one for `walk_read` and `virtual_walk`. A refresh walk read is used by every map made until it is forgotten.
  A new scan or refresh walk does not change a map already made, nor the walk read with it. Another map removes the results of the walk, which
  belong to the former; the walk can be read again.
- The virtual receiver takes the world (preset, seed, path loss, shadowing, effects) from the panel (it keeps its values while hidden), and area, stations and radio from
  the site: `simulate-scan`; `simulate-walk --drift-sigma 0` without a map for the refresh walk; `simulate-walk --map ... --walk 2` for the walk.
- `pictures_save` writes all pictures there are into a folder: site.png, rssi.png, coverage.png, map_rssi.png, map_uncertainty.png, walk.png, walk_time.png, errors.png. `Site`
  shows the area, the stations, the nodes in walking order and the routes saved, with their checkpoints.
- Everything longer than a moment, `pictures_save` and the virtual recordings included, runs in the worker of the window with `Cancel`; the window never
  stops reacting for more than a second. Long calculations show a number in the status line at least once a second. After Cancel the
  calculation really ends (within 2.5 s for a virtual recording, 5 s for the others), the status says `cancelled` and nothing has changed.
- One module without user interface does the steps "make the map" and "read the walk" for the window and the terminal, with `stop` and `progress`.

`field route --lines`: a warning with the words "refresh" and "20" when the route, at 1 m/s without pauses, gives fewer than 20 updates.
No CSV file or picture replaces a device map (`LMAP`).

README: `### In the window` (the steps of the tab, with the text of every button) and `### In the field` (equipment, placing and measuring the stations,
the scan, both walks, what to do when something goes wrong; at least 300 words, among them height, button, checkpoint, power cut and
refresh walk; `####` for its parts), both under "Real measurements"; the practice commands stay, each on one line. The sentence that the commands do not work in the window yet goes.
