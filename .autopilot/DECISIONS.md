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

### docs/device-files.md
Holds the plan of the site `--name example --width 20 --height 10 --spacing 10 --frames-per-direction 2`, complete, in a fenced block that
starts with "```csv plan", and a recording for it in a block "```csv scan", which loads without a warning except for
missing or partial nodes. Both as the program writes and accepts them. The duty after a power cut uses the words
"line end", the section on the radio frame "cycle counter", the note about a station that moved "moved".
From stage 2 also map.bin: the table above with every offset, and a section "Live position" with every step of the
calculation, all its constants, and the memory it needs in kB. The section names every number it uses as the table does:
particles, period, noise variance, correlation distance, receiver offset, body loss, straight leg, variance. The document says
"CRC-32" and "map id". A reader who knows only the document can write a working receiver.

### Window
`python -m lorasim window --screenshot PATH` with QT_QPA_PLATFORM=offscreen.
