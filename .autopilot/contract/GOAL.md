# Goal (draft, interview running)

User's request: prepare the program so that real scans measured by the devices can be loaded into it; the program makes
the map with all calculations needed before it is loaded back onto the devices; after a walk its recording can be
loaded into the program. The transmitter and receiver code does not exist yet.

## The user's answers
- Conversation in Polish; program texts, code and docs stay in English.
- Scope: the program only, with an exact description of the device files and a virtual device for trials without
  hardware. Firmware for the boards is a separate project.
- Files travel as on a USB drive: the receiver shows up as a disk; the program reads and writes ordinary files.
- On the walk the receiver computes and shows the position live and also records the raw RSSI; the program computes the
  more accurate route afterwards. So the device map must hold all that the live tracking needs.
- True position on the walk: a planned route through known points, a button press at each; even pace assumed between them.
- `.autopilot/` is removed from the repository at the end, after the user accepts the result.

## Devices (from the user's two wiring diagrams)
- 4 transmitters and 1 receiver, each XIAO ESP32-S3 + Wio-SX1262, 868 MHz 3 dBi antenna on u.FL, Li-Po 3.7 V with a
  switch, C1 470 uF, VBAT/2 divider 330 + 330 ohm on D0/IO1, power LED on 3V3, USB-C.
- Receiver also: buttons S1 D1/IO2, S2 D2/IO3, S3 D3/IO4 to GND through 220 ohm; TFT ST7789 without CS: SCL D7/IO44,
  SDA D6/IO43, RES D5/IO6, DC D4/IO5, BLK 3V3. No SD card, no GPS, no compass.
- D8-D10 (IO7-IO9) are free on the diagrams: they carry the SPI of the radio.

## Existing program
- `lorasim`: LoRa RSSI fingerprinting simulator, Python >= 3.11, PySide6 window + terminal commands; numpy, matplotlib.
- Everything is simulated; README says "The program does not read real measurements and does not run on the boards".
- `export.save_map_csv` writes x_m,y_m,rssi_s1..4,frames_s1..4. Nothing reads files.
- `tracking.Tracker` already works on observations only (stations, map, RSSI, refresh route), so real data can feed it.
  `radiomap.RadioMap` turns a scan into a raster (up to 10,000 cells) of mean and variance per station: the
  calculation a device map needs.
- Stores no data. Program texts, comments and docs are in English.
- Tests on this machine: 658 passed, 3 skipped, 2 failed: test_track_map_nothing_is_cut_off_or_overlaps[40.0-150.0]
  (probably fonts) and test_save_figures_checks_every_target_before_writing_any (runs as root). CI passes on main.
