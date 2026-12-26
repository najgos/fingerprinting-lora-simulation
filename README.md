# LoRa Fingerprinting Simulator

[![Tests](https://github.com/najgos/fingerprinting-lora-simulation/actions/workflows/tests.yml/badge.svg)](https://github.com/najgos/fingerprinting-lora-simulation/actions/workflows/tests.yml)

A simulator of RSSI fingerprinting localization with LoRa at 868 MHz: four fixed base stations and one hand-held receiver. For a given site, radio configuration and grid it estimates the localization error and the time the field work takes. It can also add real-world effects that the ideal model leaves out and show how much each of them worsens the result. And it can follow a simulated walking person, which gives a much smaller error than single measurements.

It can also work with a real site: it writes the plan for measuring it, reads what the receiver recorded and computes from it the map with which the receiver shows its position. After a walk it reads the recording and shows the route. The firmware of the radio boards is in the folder [firmware/](firmware/README.md); nobody has tried it on real boards yet. For practice there is a virtual receiver. See [Real measurements](#real-measurements).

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

**In the terminal:** [open it in the program folder](#in-the-terminal) first. The first command prints the errors. The second also draws walk 3 as a map and over time, with the delayed path highlighted, and writes the positions of all walks to a CSV file:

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

The simulator above works without any devices. This part is for a real site: you own four transmitters and one receiver, and you want the receiver to show where you are. The program does this in four steps:

1. It writes a plan of the points to measure. You walk to them with the receiver, which records the signal: the **scan**.
2. It turns the scan into a **map** for the receiver.
3. Optional: a **refresh walk** shows what has changed since the scan, and the program corrects the map.
4. You take a **walk**. The receiver shows your position and records everything. Afterwards the program shows your route and how far the positions were off.

**Nobody has tried the firmware on real devices yet.** Firmware is the program that runs on the transmitters and on the receiver. It is in the folder [firmware/](firmware/README.md), with instructions for flashing it and for the first start. Without the devices you can practise with a simulated receiver. [docs/device-files.md](docs/device-files.md) describes the files and radio frames of the devices exactly.

The words used here:

- **Station:** one of the four transmitters, numbered 1 to 4. In the pictures they are called s1 to s4.
- **Frame:** one short radio message of a station. The **RSSI** is how strongly the receiver heard it, in dBm. The numbers are negative: -60 is strong, -110 is weak.
- **Node:** a point where you stand and measure during the scan. The nodes form a grid over the area.
- **Checkpoint:** a point on the way of a walk that you know exactly and where you press a button.
- **Update:** one new position. With the default settings there is one about every 4 seconds.
- **Site id** and **map id:** 8 characters such as `69e58e85` that tell sites and maps apart. The program refuses files of another site.

You can work [in the window](#in-the-window) or [in the terminal](#in-the-terminal). Both do the same and write the same files.

### In the window

Start the program as described under [Running](#running) and open the last tab, **Real site**. The steps stand on the left, from top to bottom. Below them is the report of the last step, on the right is the picture. A grey button cannot be used yet: hold the mouse over it to read what is missing. The line at the bottom of the window says what was done and what comes next. **Cancel** beside it stops a long calculation.

Every button that needs a file asks for its name and folder. The program keeps nothing by itself: what you want to use again is in these files.

#### Practice first

Here a virtual receiver takes the place of the real one. It "measures" in a simulated world and writes the same kind of files. Make a new, empty folder for them. Choose it the first time you are asked for a file, and keep the names the program suggests.

Before you start, choose the preset **Realistic** at the top of the panel on the left, which belongs to the other tabs. The virtual receiver uses it. Then open the tab Real site and go through the steps:

**1. Site**

1. Press **New site...** Type the name `practice`, the area width 60 and the area height 40, and leave the rest. Press **Create** and save the file. The picture shows the four stations in the corners and the 35 nodes in the order in which you would walk to them.
2. Press **Save plan for the receiver...** A real receiver needs this file.

**2. Scan**

3. Press **Record virtual scan...** (further down, under "Practice without hardware"). The virtual receiver measures all nodes.
4. Press **Read scan...** and choose the file `virtual-scan.csv`. The report must say `35 of 35 measured`.
5. If you like, press **Save RSSI map as CSV...** It writes the measured values for a spreadsheet. Nothing else needs this file.

**3. Map**

6. Press **Make map for the receiver...** A real receiver needs this file to show the position.

**4. Refresh walk (optional)**

7. Leave "Lines at most" at 10 and press **Save refresh route...** The picture shows the lines to walk along.
8. Press **Record virtual refresh walk...**, then **Read refresh walk...** and choose the file `virtual-refresh-walk.csv`.
9. Press **Make map for the receiver...** again and replace the old file. The report now names the refresh walk, and the map has another id.

**5. Walk**

10. Type these checkpoints: `5,5 55,5 55,20 5,20 5,35 55,35 5,5`. Each is x,y in metres, with spaces between them. Then press **Save route...**

    ![The tab Real site with the site, the refresh route and the route](docs/screenshots/real-site/tab-site.png)

11. Press **Record virtual walk...**, then **Read walk...** and choose the file `virtual-walk.csv`. The report gives a mean error of 4.9 m for the live route and 4.1 m for the corrected one. On another computer the last digits may differ.
12. Look at the pictures: the list **Show** above the picture has all of them. **Save pictures...** writes them all into a folder. **Save routes as CSV...** writes the positions for a spreadsheet.

To see what a damaged recording looks like, open `virtual-scan.csv` in a text editor, delete the last hundred lines, save it under another name, and read that file with **Read scan...**

#### With the real receiver

The steps are the same, only the three buttons under "Practice without hardware" are not needed. The receiver shows up on the computer as a disk, like a USB stick, and you copy the files:

| You make on the computer | with the button | The receiver brings back | Read it with |
|---|---|---|---|
| `plan.csv` | **Save plan for the receiver...** | the scan: `scan-001.csv`, `scan-002.csv`, ... | **Read scan...**, all files at once |
| `refresh-route.csv` | **Save refresh route...** | the refresh walk, e.g. `walk-001.csv` | **Read refresh walk...** |
| `map.bin` | **Make map for the receiver...** | | |
| `route.csv` | **Save route...** | the walk, e.g. `walk-002.csv` | **Read walk...** |

- The site file, `site.json`, stays on the computer. Keep it: every later step needs it.
- `map.bin` is not a text file. Do not open and save it in an editor, or the receiver refuses it.
- The program never replaces a recording or a site file.

**Coming back later.** Press **Open site...** and choose the site file. To read another walk, press **Open map...**, choose the map the receiver used, and then press **Read walk...** To make a new map, read the scan again, and then the refresh walk if there was one. Without it the new map comes from the scan alone.

A refresh walk that you have read corrects every map you make after it. **Forget refresh walk** ends that: the next map comes from the scan alone.

#### The pictures

| Show | What you see | What to look for |
|---|---|---|
| Site | the area, the stations, the nodes in walking order, and the routes you saved | Are the stations where you will put them? |
| Scan: RSSI | how strongly each station was heard at every node | It should be strongest near the station. Hatched: not measured. Grey: measured, but the station was not heard. Black dot: not measured in all four directions. |
| Scan: coverage | how many of the frames arrived | Hatched areas and black dots mean the same as in Scan: RSSI. The darkest colour, 0 %: measured, but the station was not heard. |
| Map: RSSI | what the receiver expects, also between the nodes | |
| Map: uncertainty | how far off this may be, in dB | A little more between the nodes is normal. A large area that stands out needs more measuring. |
| Walk: routes | grey the known route, blue the live one, orange the corrected one, each from light to dark as time passes | Ring: start. Square: stop. **Highlight** makes one route stand out. |
| Walk: over time | the same as x and y over time | Easier to read for a long walk. |
| Walk: errors | how far off the live and the corrected position were at every moment | Where did it go wrong? The numbers at the top are the checkpoints. |

This is a scan whose last hundred lines are missing. The report names the nodes to measure again:

![The tab Real site with a scan that is not complete](docs/screenshots/real-site/tab-scan.png)

#### The report, and how to read the error

A line that begins with `warning:` says what is missing or was left out, with the file, the line and the reason. The rest was used. If a file cannot be used at all, the line at the bottom says `error:` and why, and everything stays as it was.

After a walk the report compares three routes:

- **Known route:** where you really were. It comes from your button presses: the program assumes that you went straight and at an even pace from one checkpoint to the next.
- **Live route:** what the receiver showed during the walk.
- **Corrected route:** worked out afterwards on the computer, from the whole walk and without your presses.

The **error** is the distance to the known route at the same moment. The **mean error** is the average. The **90th percentile** is the bound that 9 of 10 positions stay below. The first minute does not count, because the receiver is still finding you. Where the known route is missing, nothing is compared. A late or forgotten press makes the known route wrong, and the error looks larger than it is.

![The tab Real site with a walk that was read](docs/screenshots/real-site/tab-walk.png)

What to expect: these are the mean errors in 12 simulated sites of 100 m x 100 m with a node every 10 m and two walks of about 10 minutes on each.

| Refresh walk | Live route | Corrected route |
|---|---|---|
| none | about 10 m | about 7 m |
| lines 20 m apart | about 8 m | about 5 m |
| lines 10 m apart | about 6 m | about 4 m |

This is a simulation; a real site will probably give larger errors. On large sites (300 m x 300 m and more) the corrected route can be worse than the live one.

### In the field

Which file goes where stands in the [table above](#with-the-real-receiver). Here is what you do outside. One trip can hold everything, in this order: put up the stations, scan, refresh walk, make the map, walk. **Take a laptop along**, because the map is made between the refresh walk and the walk.

#### At home

1. Measure or look up the size of the area. It is a rectangle. One corner is the point (0, 0); x runs along the width, and y along the height, a quarter turn to the left of x.
2. Decide where the stations stand. The corners are the default: station 1 at (0, 0), station 2 at the far end of the width, station 3 at the far end of the height, station 4 opposite station 1. For other places fill in "Stations s1-s4" under **New site...**, e.g. `2,0 58,0 2,40 58,40`. They may also stand outside the area.
3. Give every site its own name. Two sites with the same name, size, radio settings and grid cannot be told apart.
4. Choose the grid, see below. When name, size, grid and radio settings are final, save the plan, the refresh route and the route, and copy them to the receiver. Every station needs the site id, the radio settings, the period (the time between two of its frames) and its own number. All but the number stand in the plan. How the stations get them is up to the firmware. If the report warns about the Tx power, it is above the legal limit: make it smaller first.
5. Compare: the receiver shows the number of nodes and the number of checkpoints. They must be the ones in the report.
6. Press **Save pictures...** and take `site.png` along, on paper or on the phone. It shows the nodes, the checkpoints and the stations.
7. Charge all five devices.

Take along: the five devices, something to put the stations up on, a long tape measure, something to mark the nodes and checkpoints, the laptop and the USB cable.

**Choosing the grid.** **New site...** shows the number of nodes and the measuring time while you type. With the default radio settings and 5 frames per direction, one node takes 82 seconds:

| Area | Node every 5 m | Node every 10 m | Node every 20 m |
|---|---|---|---|
| 60 m x 40 m | 117 nodes, 2.7 h | 35 nodes, 48.1 min | 12 nodes, 16.5 min |
| 100 m x 100 m | 441 nodes, 10.1 h | 121 nodes, 2.8 h | 36 nodes, 49.5 min |
| 200 m x 200 m | 1681 nodes, 38.5 h | 441 nodes, 10.1 h | 121 nodes, 2.8 h |

This is the measuring alone. At every direction the receiver also waits up to 4 seconds before it starts, and you have to walk and turn. For the 35 nodes that is up to 10 minutes of waiting, and about 12 minutes of walking and setting up if you walk 1 m/s and need 10 seconds at every node. So plan 70 minutes instead of 48.

If the time is too short:

- Make the grid coarser. The map then knows less about the places between the nodes. Stay at 10 nodes or more: with fewer, the program can only assume how uncertain the map is.
- Take fewer frames per direction. With 3 instead of 5 the 35 nodes take 28.9 minutes. The values are then less exact.
- Choose the sub-band 869.4-869.65. The stations may send ten times as often there, and the 35 nodes take 4.8 minutes.

You can try any choice with the virtual receiver before you go. Decide before the scan: another grid or sub-band makes a new site id, and an older scan no longer fits.

#### Putting up the stations

- Measure the places with the tape. The program calculates with them, so a wrong one makes the positions worse. In a rectangle both diagonals are equally long; that is a quick check of the corners.
- Put all four at the same height; the program suggests 2 m. The heights typed under **New site...** only matter for the virtual receiver, so what counts is that the real height does not change between the scan and the last walk.
- Station 1 must stand at the place of station 1, and so on.
- Switch on all four and leave them on. Do not move, lower or turn them until the last walk is done. Mark their places if you come back another day.
- **A station that has moved needs a new scan, under a new site name.** The program cannot notice this by itself. The new name gives a new site id: save the plan and the routes again, copy them to the receiver, and give the stations the new id. If a station stands where it always stood and only its numbers were typed wrongly, describe the site again with the same name, the same settings and the right numbers: the scan stays usable. Then save the plan again, read the scan (and the refresh walk, if there was one), and make the map again.

#### The scan

1. Hold the receiver in front of your body, always at the same height, about 1.2 m. Keep this height on the walks too.
2. Go to the node the receiver shows. The nodes follow each other line by line, every other line backwards.
3. Measure four times, a quarter turn to the left apart. Your body weakens the signal of the stations behind you, and the four directions balance this out. With the stations in the corners:

   | Direction | Face towards |
   |---|---|
   | 1 | the side with stations 2 and 4 |
   | 2 | the side with stations 3 and 4 |
   | 3 | the side with stations 1 and 3 |
   | 4 | the side with stations 1 and 2 |

   The receiver has no compass. It shows which way to face, and you have to turn that way.
4. Press the button and stand still until the measurement is over.
5. If a node cannot be reached, e.g. because a tree stands there, skip it. The report will call it missing, and the map works without it. You can measure a skipped node later, and repeat any measurement. The latest complete one counts.
6. You may take a break or go on another day: the receiver goes on with what is missing. The stations must then stand in the same places.

After the first node, copy the scan to the laptop and press **Read scan...** once. The report says for every station how many frames arrived. So you find a station that does not work before you have spent an hour.

Before you put the stations away, read the whole scan. Measure what the report calls missing, and read all files again.

#### The refresh walk

The signal changes with time, and the program does not know your receiver and your body. The refresh walk shows both. You can leave it out, but with it the positions are clearly better in the simulation.

- **When:** shortly before the walk. If you walk again another day, do a new refresh walk first. The scan stays.
- **How:** walk along the lines of the refresh route once and press the button at every checkpoint, that is at both ends of every line. The rules are those of the walk below. Look where you walk.
- **Who:** the same person with the same receiver as on the walk.
- **How long:** with lines 10 m apart it takes 5 minutes on 60 m x 40 m, 18 minutes on 100 m x 100 m and 70 minutes on 200 m x 200 m. It must have at least 20 updates between checkpoints, that is about 82 seconds of walking. The program warns you when it saves a route that is too short; then put the lines closer together.

It needs no map on the receiver. Afterwards read the scan and the refresh walk on the laptop, make the map and copy it to the receiver. **Compare the map id** on the receiver with the one in the report: only this tells you that the receiver has the latest map.

#### The walk

Choose checkpoints that you can find again exactly and between which you can walk straight: at least 1 m apart and inside the area. You may come to the same place twice. Plan a few minutes, because the first one does not count.

1. Start the walk on the receiver and stand at checkpoint 1. The receiver first waits for the stations and then shows that the walk has begun. It takes no press before that.
2. Press **next checkpoint** and walk on at once.
3. Walk straight and at an even pace. Do not stop between two checkpoints. Press **next checkpoint** the moment you reach one.
4. For a pause, stop at a checkpoint. When you walk on, press **same checkpoint, I walk on**.
5. At the last checkpoint press **next checkpoint** and end the walk. Wait until the receiver says that it is saved.

Which button of the receiver has which of these commands is up to the firmware. The receiver shows what every press did and which checkpoint comes next.

#### When something goes wrong

| What happened | What to do |
|---|---|
| You pressed too early or by mistake | Press **undo**. It takes back the latest press. Press again at the right place. |
| You passed a checkpoint without pressing | Do not press late. Press **skip the next checkpoint** and go on to the one after it. The way between its two neighbours is then not compared; the rest is. |
| You used undo after skipping | Checkpoints skipped after the last press that still counts must be skipped again. |
| Power cut of the receiver during the scan | Switch it on again. It repeats the interrupted measurement and goes on. Go to the node it shows. |
| Power cut of the receiver during a walk | That walk is over. What was recorded until then can be read. Start a new walk and skip the checkpoints that are behind you, or go back to checkpoint 1. |
| Power cut during the refresh walk | The part until then can be used if it has 20 updates; **Read refresh walk...** tells you. It corrects the map less well than a whole one, so better walk again. The program uses one recording of a refresh walk, not two parts. |
| The stations were off and are on again | A running measurement starts again by itself, and a walk goes on. |
| A station is not heard | Check its switch and its battery. A station missing in the whole scan cannot be used by the map. |
| The program refuses a recording that is empty or whose first lines are cut | The power went off just as the file began. It holds nothing: leave it out and read the others. |
| The receiver says that the map is damaged | Copy `map.bin` again. |

#### Copying the files

- Connect the receiver with the USB cable. Do not measure while it is connected, and remove the disk safely before you unplug it: if the receiver and the computer write at the same time, files can be damaged.
- **Leave the scan files on the receiver until the scan is finished.** It finds in them what is still to be measured. Only when you want to scan the whole site anew, move all of them away.
- Copy recordings, do not edit them. Keep the originals.

### In the terminal

The commands must run in the program folder, the one with `run.bat`, and with the Python that has the packages.

1. Open a terminal in the program folder. On Windows: open the folder in the Explorer, type `cmd` in the address bar and press Enter.
2. Type the command for your computer. From then on `python` is the right Python, until you close the terminal.

   | How you set up the program | Command |
   |---|---|
   | Windows, with `run.bat` | `"%LOCALAPPDATA%\lora-fingerprinting-sim\venv\Scripts\activate.bat"` |
   | Windows, [by hand](#running) | `.venv\Scripts\activate.bat` |
   | Linux or macOS, [by hand](#running) | `source .venv/bin/activate` |

   If you have only used `run.bat` so far, take the first command. It works once `run.bat` has opened the window for the first time.

The program looks for the files in the program folder and writes them there. For files in another folder, write the folder before the name, e.g. `C:\garden\scan-001.csv`.

These commands do what the buttons of the tab do. With `garden` as the example, a site of 60 m x 40 m:

```
python -m lorasim field new garden.json --name garden --width 60 --height 40 --spacing 10
python -m lorasim field plan garden.json --out plan.csv
python -m lorasim field scan garden.json scan-001.csv scan-002.csv --csv map.csv --figures figures
python -m lorasim field route garden.json --lines 10 --out refresh-route.csv
python -m lorasim field map garden.json scan-001.csv scan-002.csv --refresh walk-001.csv --out map.bin --figures figures
python -m lorasim field route garden.json --points 5,5 55,5 55,20 5,20 5,35 55,35 5,5 --out route.csv
python -m lorasim field walk garden.json map.bin walk-002.csv --csv routes.csv --figures figures
```

- `field new --help` lists all options of a site, e.g. `--stations` for stations that do not stand in the corners.
- `field scan` and `field map` need all files of the scan, in the order they were made. The window sorts them by name.
- `--refresh` may be left out: the map is then made from the scan alone.
- `--figures` writes the pictures into a folder: `rssi.png` and `coverage.png` of the scan, `map_rssi.png` and `map_uncertainty.png` of the map, `walk.png`, `walk_time.png` and `errors.png` of the walk.
- No command replaces a recording or a site file. A plan, a route or a map is only replaced by a new one of its kind. Other CSV files and pictures are replaced without a question.

#### Practice in the terminal

The practice from above, in a terminal prepared as described under [In the terminal](#in-the-terminal). First the scan and the map:

```
python -m lorasim field new practice.json --name practice --width 60 --height 40
python -m lorasim field plan practice.json --out practice-plan.csv
python -m lorasim field simulate-scan practice.json --out practice-scan.csv --preset realistic
python -m lorasim field scan practice.json practice-scan.csv --csv practice-map.csv --figures practice-figures
python -m lorasim field map practice.json practice-scan.csv --out practice.bin --figures practice-figures
python -m lorasim field simulate-live practice.json practice.bin --preset realistic --csv practice-walks.csv
```

The last command has no button in the window. It tries out the map with 8 simulated walks of 10 minutes and reports how far the shown position was from the true one: here 6.3 m on average, and less than 11.5 m in 9 of 10 cases. `--csv` writes the true and the shown position of every moment.

Then the refresh walk, the corrected map, and a walk with it:

```
python -m lorasim field route practice.json --lines 10 --out practice-lines.csv
python -m lorasim field simulate-walk practice.json practice-lines.csv --out practice-refresh.csv --preset realistic --drift-sigma 0
python -m lorasim field map practice.json practice-scan.csv --refresh practice-refresh.csv --out practice.bin --figures practice-figures
python -m lorasim field route practice.json --points 5,5 55,5 55,20 5,20 5,35 55,35 5,5 --out practice-route.csv
python -m lorasim field simulate-walk practice.json practice-route.csv --map practice.bin --out practice-walk.csv --preset realistic --walk 2
python -m lorasim field walk practice.json practice.bin practice-walk.csv --csv practice-routes.csv --figures practice-figures
```

The errors are those of the window: 4.9 m live and 4.1 m corrected. One walk of 6 minutes says little; another number after `--walk` gives another walk. `--drift-sigma 0` belongs to the refresh walk only: nothing has changed since it yet.

Give `simulate-live` and `simulate-walk` the same `--preset`, `--seed` and other options as `simulate-scan`. Only then do the walks take place in the world that was scanned; in another world the map is wrong and the errors grow. In the window the settings of the panel do this, so do not change them during a practice.

## Application

| Tab | Content |
|---|---|
| **Map** | stations, grid nodes, true and estimated positions of the test points |
| **RSSI / coverage** | maps of the mean RSSI or of the received scan frames per grid node, one for each station |
| **Error** | the error distribution (CDF) with the mean and the 90th percentile, and the report of the run |
| **Sweeps** | mean and 90th-percentile error versus grid spacing, zone size, scan frames, localization frames, scan positions, station correlation, station height or k |
| **Compare** | ideal and realistic results side by side |
| **Tracking** | simulated walks with the true path and the positions found: errors, map and position over time |
| **Real site** | the way from the description of a real site to the routes of a recorded walk, see [In the window](#in-the-window). The panel on the left is hidden here, because it belongs to the simulator |

**Save figures...** (Ctrl+S) in the File menu saves the figures as PNG; on the tab Real site it does the same as its button **Save pictures...** The other entries export the fingerprint map (`x_m, y_m, rssi_s1..s4, frames_s1..s4`), the sweep, the comparison and the positions of the walks as CSV.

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

Run them in the program folder, with the right Python: [In the terminal](#in-the-terminal) shows how.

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
  - `track` and the Tracking tab work on simulated walks only. Recorded walks of a real site are read in the tab Real site or with `field walk`. The program does not run on the radio boards.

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

Added after version 2: tracking a walking person (Tracking tab, `track`); the plan, the scan, the receiver map and the walks of a real site (Real site tab, `field`).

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
lorasim/window.py          desktop window (PySide6 + matplotlib): the panel and the tabs of the simulator
lorasim/site_tab.py        the tab Real site; site_dialog.py its dialog "New site"
lorasim/widgets.py         number inputs and other parts that the window and the tab Real site share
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
lorasim/field_steps.py     the steps of a real site one by one, for the window and the terminal
lorasim/field_commands.py  the terminal commands "field ..."; outputs.py checks of the files to write
lorasim/sweeps.py          error versus one parameter
lorasim/comparison.py      ideal versus realistic results
lorasim/figures.py         figures of the simulator
lorasim/site_figures.py    figures of a real site; figure_layout.py fits them to the window
lorasim/export.py          CSV files; reports.py report texts
lorasim/options.py         the settings table; arguments.py command-line options; _checks.py input checks
tests/                     tests (pytest)
.github/workflows/         CI: lint and tests on Windows and Linux
docs/                      screenshots; device-files.md, the files between the program and the receiver
```
