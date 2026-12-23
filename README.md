# LoRa Fingerprinting Simulator

[![Tests](https://github.com/najgos/fingerprinting-lora-simulation/actions/workflows/tests.yml/badge.svg)](https://github.com/najgos/fingerprinting-lora-simulation/actions/workflows/tests.yml)

A simulator of RSSI fingerprinting localization with LoRa at 868 MHz: four fixed base stations and one hand-held receiver. For a given site, radio configuration and grid it estimates the localization error and the time the field work takes. It can also add real-world effects that the ideal model leaves out and show how much each of them worsens the result. And it can follow a simulated walking person, which gives a much smaller error than single measurements.

It can also work with a real site: it writes the plan for scanning it, reads the scan its receiver recorded and computes from it the map with which the receiver shows its position. After a walk it reads the recording and shows the route, see [Real measurements](#real-measurements). The firmware of the radio boards does not exist yet.

It has a desktop window and terminal commands.

![Map tab](docs/app_map.png)

## Simulated system

- **4 base stations** transmit short frames in turn.
- **1 receiver** averages the RSSI over N frames from each station.
- **Scan:** the receiver measures at every node of a grid over the area; the averaged values form the node's fingerprint.
- **Localization:** a new fingerprint measured at an unknown position is compared with the map. **NN** returns the most similar node, **WkNN** the weighted mean of the k most similar nodes.
- **Tracking:** the whole series of measurements along a walk is used, see [Tracking a walking person](#tracking-a-walking-person).

## Model

Received power of one frame from station *s* at position *x*:

```
P_rx = P_tx + 2·G − PL(d) − S_s(x) − M_s(x) − N
```

| Term | Model |
|---|---|
| PL(d) | **two-ray** (default, open ground): direct wave plus the wave reflected by flat ground, from the station and receiver antenna heights and the ground type (vertical polarization, ground permittivity and conductivity from the ITU-R P.527-6 soil model: silty loam with 7 %, 30 % or 50 % water); about free space up to the breakpoint `4·h_station·h_receiver / λ` (28 m for 2 m and 1.2 m), then 40 dB per decade. **Log-distance**: `PL(d0) + 10·n·log10(d / d0)` on the 3-D distance, never below free-space loss. **Free space** (ITU-R P.525) |
| S_s(x) | shadowing: Gaussian random field with standard deviation σ and correlation `exp(−Δ / d_c)`; `S_s = √ρ·C + √(1−ρ)·I_s`, a field C shared by all stations plus the station's own field I_s, so any two stations are correlated with ρ. The scan and the localization see the same fields |
| M_s(x) | multipath: Ricean with a K-factor (default), Rayleigh (no line of sight) or none. A fixed part per receiver position plus a share of the multipath power that is new in every frame |
| N | frame noise: normal in dB, independent for every frame |

**Receiver positions.** At every grid node and test point the receiver can stand at several positions more than half a wavelength apart; the frames are spread over them in turn. Averaging over positions reduces the fixed multipath, averaging over frames only the part that changes from frame to frame.

**Receiver**

- Noise floor `−174 dBm/Hz + 10·log10(BW) + NF`. A frame is received when its SNR reaches the limit of its spreading factor (SF7 −7.5 dB … SF12 −20 dB).
- Reported RSSI = signal + noise in 0.5 dB steps.
- A fingerprint is the mean of the received frames; a station with no received frame is stored as −140 dBm.

**Localization:** Euclidean distance between fingerprints in dB; WkNN weights `1 / distance`. Default WkNN with k = 4.

**Timing**

- Time on air from the Semtech LoRa formula (coding rate 4/5, 8-symbol preamble, explicit header, CRC on, low data rate optimisation for symbols longer than 16 ms).
- Transmission time of one grid node: `4 · N · (time on air + gap)` for N frames per station. Each station respects the duty cycle of its sub-band (1 % or 10 %), so the scan time per node is the larger of the transmission time and `N · time on air / duty cycle`.
- Localizations per hour: rounded down, limited by the duty cycle and by the time of one localization.

**Evaluation:** random test points over the whole area (not on grid nodes); mean, median, 90th-percentile and maximum error, frame loss, scan time, time of one localization and localizations per hour.

Every default either has a source (ITU-R P.525, P.527-6, 3GPP TR 38.901 UMi LOS for σ, d_c and K, 3GPP TR 36.942 for ρ, Semtech AN1200.13, ERC/REC 70-03) or is marked as an assumption: `python -m lorasim defaults` lists them all.

## Parameters

All parameters are set in the panel of the window, or with the options of the terminal commands; every change is applied with **Run**.

| Group | Parameters |
|---|---|
| Area and stations | width, height, grid spacing (the grid always reaches all edges; at most 40 000 nodes), coordinates of the four stations (empty: the corners), station and receiver antenna heights |
| Radio | EU868 sub-band, spreading factor, bandwidth, Tx power (with an e.r.p. check against the sub-band limit), antenna gain, payload, gap after a frame, noise figure |
| Path loss | model (two-ray, log-distance), ground type (two-ray), d0, loss at d0 and exponent n (log-distance) |
| Shadowing | standard deviation σ, correlation distance, correlation between stations ρ |
| Multipath and frame noise | Ricean K (or Rayleigh, or none), share of the multipath new in every frame, frame noise σ |
| Frames and receiver positions | frames per station for the scan and for one localization, receiver positions per grid node and per test point |
| Evaluation | number of test points, NN or WkNN, k, seed |
| Real-world effects | the first five effects below |
| Tracking a walking person | number and length of the walks, delay, distance between the lines of the refresh walk, and the last two effects below |

The propagation parameters describe a particular site and should be measured there: path loss versus distance gives d0, the loss at d0, n and σ; the spatial correlation of the residuals gives the correlation distance; repeated measurements at one position give the frame noise and the multipath spread. The tooltip of each field describes it, and `python -m lorasim defaults` gives the source of each default or marks it as an assumption.

## Presets and real-world effects

The preset chooses the starting settings; options given with it override it.

- **Open area, line of sight (two-ray)**, default: two-ray over moist ground (30 % water), shadowing σ 4 dB with correlation distance 10 m, Ricean K 9 dB, frame noise 2 dB, station correlation 0.5.
- **Free space**: log-distance with n = 2 and the free-space loss at 1 m, with no shadowing, no multipath and no frame noise.
- **Realistic**: the default with the real-world effects below turned on.

The ideal model leaves out effects that make real results worse. Seven of them can be turned on; all are off by default.

| Effect | Option | Realistic value |
|---|---|---|
| Change over time between the scan and the localization: an extra shadowing field that only the localization sees | `--time-sigma` | 3 dB |
| Body loss, depending on the direction the person faces: the full value for a station straight behind them, none straight ahead | `--body-loss` | 10 dB |
| A localization receiver with a constant RSSI offset | `--rssi-offset` | 3 dB |
| Walking between grid nodes and set-up time at each node, added to the scan time | `--walk-speed`, `--setup` | 1 m/s, 10 s |
| Correlation of the per-frame noise and multipath between consecutive frames | `--frame-correlation` | 0.9 |
| Tracking only: a further change of the site after the refresh walk | `--drift-sigma` | 1 dB |
| Tracking only: the body turned away from the walking direction, by an angle that is constant within a walk (standard deviation) | `--facing-spread` | 10 degrees |

These values are assumptions, not measurements.

**Compare** runs the ideal model, each of the first five effects that is on by itself, and all of them together, with the same seeds. With the realistic preset and seeds 1–5:

| Row | Mean error (m) | 90th percentile (m) | Scan time (h) |
|---|---|---|---|
| ideal | 13.13 | 24.40 | 10.10 |
| time change | 15.42 | 28.58 | 10.10 |
| body loss | 20.80 | 37.70 | 10.10 |
| receiver offset | 14.07 | 26.00 | 10.10 |
| walking | 13.13 | 24.40 | 11.93 |
| frame correlation | 14.33 | 26.77 | 10.10 |
| all effects | 22.61 | 40.38 | 11.93 |

The body loss has the largest effect. Together, the effects raise the mean error from about 13 m to about 23 m, and walking and set-up add almost 2 hours to the scan.

![Compare tab](docs/app_compare.png)

## Tracking a walking person

A single measurement leaves an error of more than 20 m with the realistic preset. Tracking uses the whole series of measurements along a walk: a person can only be near the place where they were a moment ago. It needs only the RSSI, no other sensors. The people, their walks and the RSSI are simulated.

**In the window:** choose the preset Realistic, open the Tracking tab and press Run tracking. Under the table of errors, Walk chooses the walk to draw, Show switches between the map and the position over time, and Highlight makes one path stand out. The settings are in the panel's last group, "Tracking a walking person".

**In the terminal:** the first command prints the errors. The second also draws walk 3 as a map and over time, with the delayed path highlighted, and writes the positions of all walks to a CSV file:

```
python -m lorasim track --preset realistic
python -m lorasim track --preset realistic --walk 3 --highlight later --png walk.png --time-png time.png --csv walks.csv
```

This takes a few seconds; more or longer walks and a larger area take longer. The program measures about every 4 s and gives the errors of three positions for each measurement:

- **WkNN:** each measurement located on its own, for comparison.
- **now:** the position the program gives at that moment, from the measurements so far.
- **after 40 s:** the position at the same moment, corrected with the measurements of the next 40 s. It is more accurate, but you wait for it. `--track-delay` changes the delay.

**The refresh walk.** Before the tracking, a person walks once along known lines across the area. From this walk the program learns the receiver offset, the body loss and what has changed since the scan, and corrects the map. It takes about 18 minutes with the default settings (lines 10 m apart, at 1 m/s). `--refresh-gap` sets the distance between the lines, and 0 leaves the walk out.

### Which walks you get

Every walk is a different random route on the same terrain. By default there are 8.

| Setting | What it does |
|---|---|
| Seed (`--seed`) | With the same settings, the same seed gives the same walks and results. Another seed gives new walks and a new terrain. |
| Walks (`--track-walks`) | A higher number adds new routes on the same terrain; the first routes stay, only their measurement noise is new. The average error becomes more reliable, but the tracking does not become more accurate. |
| Walk (`--walk`) | Only chooses which of the walks is drawn. Nothing is calculated again in the window. |

### Reading the map

![Tracking tab, map](docs/app_tracking_map.png)

Grey is the true path, blue is "now" and orange is "after 40 s". Each path runs from light to dark as time passes, from a ring (start) to a square (stop).

The blue dots are the real result "now". The blue line is smoothed for the drawing only. It also uses positions up to 12 s later, so it looks better than what the program gives at that moment. The table and the CSV file are not smoothed.

The map of a walk of an hour is a tangle. The figure over time is easier to read there.

![Tracking tab, position over time](docs/app_tracking_time.png)

### Results of the simulation

Mean errors with the preset Realistic on 100 m x 100 m, unless the row says otherwise. Every seed is another terrain with 8 walks. The first minute of each walk, while the person is being found, is left out.

| Case | Seeds | WkNN (m) | now (m) | after 40 s (m) |
|---|---|---|---|---|
| Realistic | 1-20 | 23.3 | 5.8 | 3.9 |
| 10 % sub-band (`--sub-band 869.4-869.65`), a measurement every 2 s | 1-10 | 21.8 | 3.9 | 2.5 |
| No refresh walk (`--refresh-gap 0`) | 1-10 | 23.1 | 8.8 | 7.3 |
| Change of 3 dB after the refresh walk (`--drift-sigma 3`) | 1-20 | 23.9 | 7.3 | 5.4 |
| Body turned by about 40 degrees (`--facing-spread 40`) | 1-20 | 23.3 | 6.9 | 4.7 |
| 400 m x 400 m, grid 10 m, refresh lines 15.5 m apart (a refresh walk of 3 hours) | 1-10 | 83.3 | 14.1 | 9.8 |

These are averages. After 40 s, 2 of the 20 terrains in the first row are above 5 m, the worst at 5.5 m. With the body turned by about 40 degrees it is 4 of 20, the worst at 7.0 m. In three cases the average itself is above 5 m: without a refresh walk (all 10 terrains), with the change of 3 dB (15 of 20 terrains) and on the large area (all 10).

## Real measurements

The commands `python -m lorasim field ...` take a real site from its description to the map file for the receiver, and read the walks recorded with it. With the map the receiver works out by itself where it is during a walk and shows the position. The commands work in the terminal only, not yet in the window.

**The firmware does not exist yet**, so for now only a [practice run](#a-practice-run-without-hardware) is possible. The files between the program and the receiver are described in [docs/device-files.md](docs/device-files.md), exactly enough to write the firmware from it.

### From the site to the map

1. Describe the site once. Every site needs a name of its own:

   ```
   python -m lorasim field new garden.json --name garden --width 60 --height 40 --spacing 10
   ```

   Give the positions of the stations with `--stations` if they do not stand in the corners; `field new --help` lists all options. By default the grid has a node every 10 m and the receiver takes 5 frames from every station in each of 4 body directions.

2. Write the plan and copy it to the receiver:

   ```
   python -m lorasim field plan garden.json --out plan.csv
   ```

   The command prints the number of nodes and the measuring time: 35 nodes and 48 minutes here, without walking and turning. It warns when the Tx power is above the legal limit.

3. Walk through the nodes in the order of the plan. At every node the receiver measures while you face +x, +y, -x and -y in turn, because your body weakens the signal of the stations behind you.

4. Copy the recordings to the computer and read them, all files of the site in the order they were made. Leave them on the receiver too until the scan is finished: it finds in them what is still to be measured.

   ```
   python -m lorasim field scan garden.json scan-001.csv scan-002.csv --csv map.csv --figures figures
   ```

   The report names the nodes that are missing or not measured in all directions, the frame loss of every station, and every line that was left out and why, e.g. after a power cut. `--csv` writes the RSSI map, `--figures` the pictures `rssi.png` and `coverage.png`. Measure what is missing and read all files again: a later measurement of a node and direction replaces the earlier one.

   If the program refuses a recording because it is empty or because its first or second line is cut, a power cut hit the receiver just as it began that file. It holds no measurement: leave it out and run the command again with the other files.

5. Make the map for the receiver, from all recordings of the site again, and copy it to the receiver:

   ```
   python -m lorasim field map garden.json scan-001.csv scan-002.csv --out map.bin --figures figures
   ```

   The map says how strongly every station should be received anywhere in the area, also between the nodes, and how sure that is. Two pictures show it: `map_rssi.png` the expected RSSI, `map_uncertainty.png` how many dB it may be off. The uncertainty is always a little higher between the nodes. A large area that stands out from the rest means that nodes are missing there or were not measured in all directions; measure them and make the map again.

   The command repeats the warnings about the scan. It also warns when the map cannot use a station, because no frame of it was received, or when so few nodes received it that the uncertainty is only assumed.

   It prints the id of the map, 8 characters such as `69e58e85`. Every changed map has another id, so you can check that the receiver has the latest one. `map.bin` is not a text file: opening and saving it in an editor damages it, and the receiver then refuses it. An older map may be overwritten; if `--out` names an existing file that is not a map, the program refuses.

A scan and a map belong to their site: the program refuses those of another one. If a station moves, scan again under a new site name.

### Walks

A walk follows a route of numbered checkpoints. You go straight and at an even pace from one to the next and press a button at each, so the program knows where you really were. If you stop at a checkpoint, press again when you walk on.

The first three steps are the **refresh walk**. It is optional, but it makes the position clearly more accurate: the program learns from it how your receiver and your body change the signal and what has changed at the site since the scan. Do it shortly before the actual walk.

1. Write a route of parallel lines over the area, here at most 10 m apart, and copy it to the receiver:

   ```
   python -m lorasim field route garden.json --lines 10 --out refresh-route.csv
   ```

2. Walk along the lines, looking where you go, and copy the recording to the computer.

3. Make the map again, this time with the refresh walk, and copy it to the receiver:

   ```
   python -m lorasim field map garden.json scan-001.csv scan-002.csv --refresh walk-001.csv --out map.bin
   ```

   The report gives the receiver offset and the body loss that were found. The corrected map has a new id.

4. Write the route of the actual walk with its checkpoints, x and y in metres, and copy it to the receiver:

   ```
   python -m lorasim field route garden.json --points 5,5 55,5 55,20 5,20 5,35 55,35 5,5 --out route.csv
   ```

5. Walk. The receiver shows your position and records everything.

6. Copy the recording to the computer and read it, with the map the receiver used:

   ```
   python -m lorasim field walk garden.json map.bin walk-002.csv --csv routes.csv --figures figures
   ```

   The command compares two routes with the known one from your button presses: the **live** route, which the receiver showed, and the **corrected** route, which the program works out afterwards from the frames of the whole walk. It reports the mean error of both and the error that 9 of 10 positions stay below, without the first minute. `walk.png` shows the routes on the map in shades that darken with time, `walk_time.png` the positions over time, `errors.png` the errors over time, and `--csv` writes all positions.

Where a checkpoint was not pressed, the true position is unknown, and nothing is compared there. A power cut ends a walk: what was recorded until then can be read, and the receiver begins a new recording. Everything left out of a recording is reported with its line and the reason. No command writes over a recording.

### A practice run without hardware

Three commands take the place of the receiver. `field simulate-scan` follows the plan in a simulated world and writes the recording a real receiver would write. `field simulate-live` tries out the map: simulated people walk over the site, and a virtual receiver that knows nothing but the map file and the RSSI follows them. `field simulate-walk` writes the recording of a walk along a route.

The scan and the map:

```
python -m lorasim field new practice.json --name practice --width 60 --height 40
python -m lorasim field plan practice.json --out practice-plan.csv
python -m lorasim field simulate-scan practice.json --out practice-scan.csv --preset realistic
python -m lorasim field scan practice.json practice-scan.csv --csv practice-map.csv --figures practice-figures
python -m lorasim field map practice.json practice-scan.csv --out practice.bin --figures practice-figures
python -m lorasim field simulate-live practice.json practice.bin --preset realistic --csv practice-walks.csv
```

The last command reports how far the shown position was from the true one: here 6.3 m on average over 8 walks of 10 minutes. In 9 of 10 cases it was less than 11.5 m. The first minute of every walk does not count, because the receiver is still finding the person. `--csv` writes the true and the shown position of every moment. These are results of a simulation; a real site will probably give larger errors.

The refresh walk, the corrected map, and a walk with it:

```
python -m lorasim field route practice.json --lines 10 --out practice-lines.csv
python -m lorasim field simulate-walk practice.json practice-lines.csv --out practice-refresh.csv --preset realistic --drift-sigma 0
python -m lorasim field map practice.json practice-scan.csv --refresh practice-refresh.csv --out practice.bin --figures practice-figures
python -m lorasim field route practice.json --points 5,5 55,5 55,20 5,20 5,35 55,35 5,5 --out practice-route.csv
python -m lorasim field simulate-walk practice.json practice-route.csv --map practice.bin --out practice-walk.csv --preset realistic --walk 2
python -m lorasim field walk practice.json practice.bin practice-walk.csv --csv practice-routes.csv --figures practice-figures
```

The last command reports a mean error of 4.9 m for the live route and 4.1 m for the corrected one. One walk of 6 minutes says little; another number after `--walk` gives another walk. `--drift-sigma 0` belongs to the refresh walk only: nothing has changed since it yet.

Give `simulate-live` and `simulate-walk` the same `--preset`, `--seed` and other options as `simulate-scan`. Only then do the walks take place in the world that was scanned; in another world the map is wrong and the errors grow.

To see how damage is reported, cut a line of `practice-scan.csv` in the middle or delete its last hundred lines in a text editor, and run `field scan` again. `simulate-scan` and `simulate-walk` never replace an existing file, because it could be a real recording.

## Application

| Tab | Content |
|---|---|
| **Map** | stations, grid nodes, true and estimated positions of the test points |
| **RSSI / coverage** | maps of the mean RSSI or of the received scan frames per grid node, one for each station |
| **Error** | the error distribution (CDF) with the mean and the 90th percentile, and the report of the run |
| **Sweeps** | mean and 90th-percentile error versus grid spacing, zone size, scan frames, localization frames, scan positions, station correlation, station height or k |
| **Compare** | ideal and realistic results side by side |
| **Tracking** | simulated walks with the true path and the positions found: errors, map and position over time |

The File menu saves the figures as PNG and exports the fingerprint map (`x_m, y_m, rssi_s1..s4, frames_s1..s4`), the sweep, the comparison and the positions of the walks as CSV.

| | |
|---|---|
| ![RSSI map](docs/app_rssi.png) | ![Error](docs/app_error.png) |
| ![Grid spacing sweep](docs/app_sweep_grid.png) | ![k sweep](docs/app_sweep_k.png) |

## Running

Requires Python 3.11 or newer.

**Windows:** double-click `run.bat`. The first start creates a virtual environment in `%LOCALAPPDATA%\lora-fingerprinting-sim\venv` and installs the packages (a few minutes); later starts open the window directly, and a new version of `requirements.txt` is installed automatically. The short path avoids the Windows path-length limit that Qt files hit when the project sits in a deep folder.

**By hand** (any system):

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt     # Linux, macOS: .venv/bin/python
.venv/Scripts/python -m lorasim window
```

## Terminal commands

| Command | What it does | Example |
|---|---|---|
| `evaluate` | one simulation: errors, frame loss, scan time, localizations per hour | `python -m lorasim evaluate --spacing 10 --figures figures --csv map.csv` |
| `sweep` | mean and 90th-percentile error over the values of one parameter | `python -m lorasim sweep --param spacing_m --values 2 5 10 --repeats 3` |
| `compare` | the ideal model, each real-world effect that is on, and all of them together | `python -m lorasim compare --preset realistic` |
| `track` | follows simulated walking people and reports how far off their positions are | `python -m lorasim track --preset realistic` |
| `field` | a real site: `new` describes it, `plan` writes the plan for the receiver, `scan` reads a scan, `map` computes the map file for the receiver, `route` writes the checkpoints of a walk, `walk` reads a recorded walk; `simulate-scan`, `simulate-walk` and `simulate-live` replace the receiver for practice | `python -m lorasim field plan garden.json --out plan.csv` |
| `link` | one link: time on air, noise floor, sensitivity, path loss | `python -m lorasim link --distance 10 50 100 200` |
| `defaults` | every setting with its default and its source | `python -m lorasim defaults` |
| `window` | the desktop window with the same setting options | `python -m lorasim window --preset realistic` |

`python -m lorasim COMMAND --help` lists the options of one command. Most commands accept `--json`. The program stores no data; it writes files only where you point it.

A negative number in exponent form must be joined to its option with `=`, e.g. `--rssi-offset=-1e1`.

## Simplifications and limits

The simulator is a simplified model, even with the realistic preset.

- **Terrain:** flat and open, with no buildings, trees, hills or indoor spaces. Shadowing is a random field with the same statistics everywhere, not specific obstacles.
- **Constant environment during the scan:** the scan takes hours, but every grid node sees the same shadowing fields; the change over time acts only between the scan and the localization.
- **Stations:** always four, with the same antenna height, Tx power and gain. Antennas are omnidirectional; only the body effect depends on direction.
- **Channel:** one K-factor and one soil type everywhere; frame noise and multipath independent between stations. No interference and no collisions: frames are lost only below the SNR limit.
- **Receiver:** ideal: a frame is received exactly at the SNR limit, with no gradual packet error rate, saturation or non-linearity.
- **Map and localization:** the map exists only at grid nodes; except in the tracking, one fingerprint match per localization; uniform test points.
- **The real-world effects are simple models themselves:** one extra time field, one cosine body pattern, walking at constant speed on a serpentine route, one AR(1) frame correlation.
- **Tracking:**
  - The walks are simulated in the way the tracker expects people to walk: straight legs at a normal pace, with short stops. The terrain fits its assumptions too. Real results will be worse.
  - The person faces roughly the way they walk. A body turned further away makes the error larger.
  - The refresh walk helps less, the more the site changes after it.
  - A missing frame is not read as a weak signal, so positions at the edge of reception are not accurate.
  - `track` and the Tracking tab work on simulated walks only. Recorded walks of a real site are read by `field walk`. The program does not run on the radio boards.

In real terrain, especially in built-up areas or indoors, the errors will likely be larger than simulated. The simulator is best for comparing settings with each other (grid spacing, number of frames, station height, ...), not for predicting the absolute error at a real site.

## Changes from version 1

Version 2 is a rewrite with the same model and these additions:

- the five real-world effects, the realistic preset and the comparison (Compare tab, `compare`);
- terminal commands with JSON output, and a `defaults` table with the source of every default;
- exact package versions in `requirements.txt`, so results can be repeated;
- 472 tests instead of 27.

Its random numbers differ, so results are close to version 1, not identical: with default settings over seeds 1–5 the mean error is 13.13 m (version 1: 13.2 m), the 90th percentile 24.40 m (23.5 m), the scan 10.1 h for 441 nodes in both. Two figures are corrected:

- version 1 called the 30.1 min of the scan "on air", but it includes the gaps between frames; the frames alone take about 24.2 min;
- the duty-cycle limit is 3600 s · 1 % / (20 frames · 41.2 ms) ≈ 43.7 localizations per hour, so at most 43, not 44.

Version 1 stays in the repository's history.

Added after version 2: tracking a walking person (Tracking tab, `track`); the plan, the scan, the receiver map and the walks of a real site (`field`).

## Tests

The model, the commands and the window are covered by tests (pytest, the window with Qt offscreen); the code is checked with ruff. GitHub Actions runs both on every push, on Windows and Linux with Python 3.11 and 3.13.

```
python -m pip install -r requirements-dev.txt
python -m ruff check .
python -m pytest -q
```

## Project layout

```
run.bat                    sets up the environment on the first start and opens the window (Windows)
lorasim/__main__.py        terminal commands (python -m lorasim)
lorasim/window.py          desktop window (PySide6 + matplotlib)
lorasim/simulation.py      settings, presets, scan, localization, timing
lorasim/radio.py           time on air, noise floor, sensitivity, reported RSSI, EU868 sub-bands
lorasim/propagation.py     path loss: free space, log-distance, two-ray
lorasim/shadowing.py       correlated shadowing fields
lorasim/multipath.py       Ricean and Rayleigh multipath, frame correlation
lorasim/localization.py    NN and WkNN
lorasim/walks.py           simulated walks and their measurements
lorasim/radiomap.py        the map for the tracking and its correction by the refresh walk
lorasim/tracking.py        position of a walking person, now and after a delay
lorasim/sites.py           a real site: its file and the plan for the receiver
lorasim/recordings.py      reads the scan of a real site
lorasim/device_map.py      the map file for the receiver, computed from a scan and a refresh walk
lorasim/routes.py          the checkpoints of a walk at a real site
lorasim/walk_recordings.py  reads the recording of a walk at a real site
lorasim/corrected_route.py  the route of a recorded walk, corrected afterwards
lorasim/live_position.py   the position as the receiver computes it, the model for the firmware
lorasim/virtual_receiver.py  simulated scans and walks of a real site, for practice
lorasim/field_commands.py  the terminal commands "field ..."; outputs.py checks of the files to write
lorasim/sweeps.py          error versus one parameter
lorasim/comparison.py      ideal versus realistic results
lorasim/figures.py         figures of the simulator; site_figures.py of a real site, figure_layout.py their layout
lorasim/export.py          CSV files; reports.py report texts
lorasim/options.py         the settings table; arguments.py command-line options; _checks.py input checks
tests/                     tests (pytest)
.github/workflows/         CI: lint and tests on Windows and Linux
docs/                      screenshots; device-files.md, the files between the program and the receiver
```
