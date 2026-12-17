# LoRa Fingerprinting Simulator

[![Tests](https://github.com/najgos/fingerprinting-lora-simulation/actions/workflows/tests.yml/badge.svg)](https://github.com/najgos/fingerprinting-lora-simulation/actions/workflows/tests.yml)

A simulator of RSSI fingerprinting localization with LoRa at 868 MHz: four fixed base stations and one hand-held receiver. For a given site, radio configuration and grid it estimates the localization error and the time the field work takes. It can also add real-world effects that the ideal model leaves out and show how much each of them worsens the result.

It has a desktop window and terminal commands.

![Map tab](docs/app_map.png)

## Simulated system

- **4 base stations** transmit short frames in turn.
- **1 receiver** averages the RSSI over N frames from each station.
- **Scan:** the receiver measures at every node of a grid over the area; the averaged values form the node's fingerprint.
- **Localization:** a new fingerprint measured at an unknown position is compared with the map. **NN** returns the most similar node, **WkNN** the weighted mean of the k most similar nodes.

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
| Real-world effects | the five effects below |

The propagation parameters describe a particular site and should be measured there: path loss versus distance gives d0, the loss at d0, n and σ; the spatial correlation of the residuals gives the correlation distance; repeated measurements at one position give the frame noise and the multipath spread. The tooltip of each field describes it, and `python -m lorasim defaults` gives the source of each default or marks it as an assumption.

## Presets and real-world effects

The preset chooses the starting settings; options given with it override it.

- **Open area, line of sight (two-ray)**, default: two-ray over moist ground (30 % water), shadowing σ 4 dB with correlation distance 10 m, Ricean K 9 dB, frame noise 2 dB, station correlation 0.5.
- **Free space**: log-distance with n = 2 and the free-space loss at 1 m, with no shadowing, no multipath and no frame noise.
- **Realistic**: the default with the five real-world effects below turned on.

The ideal model leaves out effects that make real results worse. Five of them can be turned on; all are off by default.

| Effect | Option | Realistic value |
|---|---|---|
| Change over time between the scan and the localization: an extra shadowing field that only the localization sees | `--time-sigma` | 3 dB |
| Body loss, depending on the direction the person faces: the full value for a station straight behind them, none straight ahead | `--body-loss` | 10 dB |
| A localization receiver with a constant RSSI offset | `--rssi-offset` | 3 dB |
| Walking between grid nodes and set-up time at each node, added to the scan time | `--walk-speed`, `--setup` | 1 m/s, 10 s |
| Correlation of the per-frame noise and multipath between consecutive frames | `--frame-correlation` | 0.9 |

These values are assumptions, not measurements.

**Compare** runs the ideal model, each effect that is on by itself, and all of them together, with the same seeds. With the realistic preset and seeds 1–5:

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

## Application

| Tab | Content |
|---|---|
| **Map** | stations, grid nodes, true and estimated positions of the test points |
| **RSSI / coverage** | maps of the mean RSSI or of the received scan frames per grid node, one for each station |
| **Error** | the error distribution (CDF) with the mean and the 90th percentile, and the report of the run |
| **Sweeps** | mean and 90th-percentile error versus grid spacing, zone size, scan frames, localization frames, scan positions, station correlation, station height or k |
| **Compare** | ideal and realistic results side by side |

The File menu saves the figures as PNG and exports the fingerprint map (`x_m, y_m, rssi_s1..s4, frames_s1..s4`), the sweep and the comparison as CSV.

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
- **Map and localization:** the map exists only at grid nodes; one fingerprint match per localization, with no tracking over time; uniform test points.
- **The real-world effects are simple models themselves:** one extra time field, one cosine body pattern, walking at constant speed on a serpentine route, one AR(1) frame correlation.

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
lorasim/sweeps.py          error versus one parameter
lorasim/comparison.py      ideal versus realistic results
lorasim/figures.py         figures; export.py CSV files; reports.py report texts
lorasim/options.py         the settings table; arguments.py command-line options; _checks.py input checks
tests/                     tests (pytest)
.github/workflows/         CI: lint and tests on Windows and Linux
docs/                      screenshots
```
