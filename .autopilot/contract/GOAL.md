# Goal

Firmware for the five devices of the existing LoRa fingerprinting program: one code for the 4 transmitters (stations) and one for the receiver, in the new folder `firmware/`. One person uses it outdoors: scan a site, do a refresh walk, do a walk with the live position, and exchange files with the Windows program over USB.

Finished when: the recordings written by this code on a computer with a fake radio are accepted by the program, the live position agrees with the program's, everything compiles in GitHub Actions, ready images can be downloaded, and the user has trial programs and instructions for the first start. The devices do not exist yet: nothing here can be tested on them.

## Binding documents
- `docs/device-files.md`: every **duty** and definition in it holds. README, chapter "In the field": how the devices must behave.
- The desktop program (`lorasim/`, `tests/`, `docs/`, root `README.md`, other root files, `.github/workflows/tests.yml`) is not changed without asking the user. Only `firmware/`, `.github/workflows/firmware.yml` and additions to `.gitignore` are new.
- Exception, approved by the user on 2026-12-26: `README.md` (two places) and `docs/device-files.md` (one place) no longer say that the firmware does not exist, in exactly the words of `APPROVED` in `verify.py`. Nothing else there changes without asking.

## Hardware (user's drawings, and the maker's schematic "Wio-SX1262 for XIAO V1.0")
- 5 sets XIAO ESP32-S3 (8 MB flash, 8 MB octal PSRAM) + Seeed Wio-SX1262, joined by the B2B connector. Antenna 868 MHz, 3 dBi, on the Wio board (the connector on the XIAO is for Wi-Fi).
- Radio: SCK D8/GPIO7, MISO D9/GPIO8, MOSI D10/GPIO9, antenna switch GPIO38, DIO1 GPIO39, BUSY GPIO40, NSS GPIO41, RESET GPIO42 (10k pull-up on the board).
- Wio board: green LED on GPIO48, lit when high; button K1 on GPIO21 to ground with a 10k pull-up. The LED of the XIAO is on GPIO21 too, so GPIO21 is never an output.
- Receiver: buttons D1/GPIO2 up, D2/GPIO3 middle, D3/GPIO4 down, each to ground through 220 ohm: internal pull-ups needed.
- Receiver screen ST7789 without CS: SCL D7/GPIO44, SDA D6/GPIO43, RES D5/GPIO6, DC D4/GPIO5, SPI mode 3, on another SPI bus than the radio. 240x240 is assumed; the size is one setting. The backlight is always on.
- All five devices run on one LiPo cell each (1S, 3.7 V nominal, 4.2 V full), as in the user's drawings; confirmed by the user on 2026-12-24. Its voltage is on D0/GPIO1 through a divider 1:2. LED1 on 3V3 is always lit and not controllable. The battery charges only with the switch on.
- No SD card, GPS or compass.

## Stations
- A station shows up as a USB disk too. The user copies the same `plan.csv` as on the receiver and `station.txt` with the number 1 to 4. A new site needs only a new `plan.csv`, no new code.
- `station.txt` holds only the number; spaces and line ends around it do not matter.
- A station goes on sending while a cable is connected and while files are saved: the cable is there for copying and for charging the LiPo cell. When `plan.csv` or `station.txt` has changed, it starts anew with them.
- After power-up the green LED blinks as many times as the station's number; with missing or wrong files it blinks fast.

## Buttons of the receiver (D1 up, D2 middle, D3 down)
- Main menu: up and down choose, middle confirms. Items: scan, refresh walk, walk, information.
- Scan: middle starts the measurement, down opens a menu (skip, repeat, finish). "Skip" asks: the whole node or this direction only. "Repeat" offers the latest measurement; up and down choose another node and direction, also a skipped one.
- Walk and refresh walk: middle writes "next checkpoint" at once, without a menu, because the moment of the press counts. Up is "same checkpoint, I walk on". Down opens a menu (skip the next checkpoint, undo, finish).
- While a menu is open, receiving and recording the stations go on.
- "Finish" asks for confirmation.
- The bottom of the screen always shows what each button does now.
- A walk without a map or without a route is allowed after a warning. A refresh walk never uses a map.
- Texts on the screen: English.
- The look, chosen by the user on 2026-12-25 from sketches: plain and large, black background, dark blue bars at the top and bottom, yellow signs for the buttons, the simple pixel font. Every station has its number in a coloured square with its signal beside it, or "silent" in red. Before a measurement a small picture of the site shows with an arrow which way to face.
- "Same checkpoint, I walk on" is called "LEAVING 2 now" on the screen, with the number of the checkpoint.
- "Finish" is chosen with the middle button and confirmed with the lower one, so a double press ends nothing.
- After power-up the main menu comes, with "Scan" chosen. A battery below 3.50 V counts as weak, in the receiver and in the stations.

## Files and USB
- In the field all five devices work alone, on their batteries, without a computer. The cable is only for files and charging: before the scan (plan, routes, station numbers), after it (recordings out, map in) and after a walk.
- Files are in the 8 MB flash; the partition table leaves as much as possible for them. Free space is checked before a scan and a walk.
- Recordings must survive a power cut at any moment. They lie in a file system made for that; a connected computer sees a copy of them as an ordinary USB disk. Files copied or deleted there are taken over into the flash; the screen says "Saved".
- A cable connected during a scan or walk changes nothing until it is finished; only then the disk appears. While the disk is visible, no measurement can start. A charger without a computer changes nothing.
- This is the largest risk of the project: planned first, with a trial program and a fallback, file transfer through the serial port.

## Tools
- PlatformIO with Arduino. RadioLib for the radio, Adafruit ST7735 and ST7789 Library for the screen, TFT_eSPI in reserve. Other libraries only if necessary and well known. Exact versions, licences checked and listed.
- The user also allows compiling in the cloud container before a push, with what github.com and PyPI serve; GitHub Actions stays the official build.
- Compile in GitHub Actions with `permissions: contents: read`; look at the result after every push. The existing tests must keep passing. The sites of PlatformIO stay blocked in the cloud session.
- GitHub Actions leaves images ready to flash. `firmware/README.md` explains step by step how to flash them over USB on Windows without PlatformIO.
- No passwords or keys in the repository.

## Folder `firmware/`
`transmitter` (one code for 4 stations), `receiver`, `common` (radio settings, messages, shared code), `bringup` (trial programs), `tests`, `README.md`.

## No devices yet
The user has no boards yet (2026-12-24). No stage waits for a trial on a board. The trials are collected and stay marked as untried; when boards are there, the USB disk with Windows comes first.

## Order wanted by the user
First what can be checked on a computer with a fake radio: files, plan and route, map and live position, buttons and menu, power cut. At the end short trial programs for the first start: radio alone, screen alone, buttons alone, USB disk alone.

## Sizes to cope with
- A plan of 40,000 nodes with 1000 frames per direction loads and can be walked through; route up to 999 checkpoints; map up to 10,000 cells and 10,000 particles; the shortest period is 207 ms.
- The flash holds about 6.4 MB of files: a scan of about 3500 nodes with 5 frames per direction, or 45 h of walks with the default radio settings (3 h at the shortest period). Larger recordings do not fit, and the receiver says so: before a scan it shows whether the rest of the plan fits, before a walk how many hours fit. It warns, and the person decides.
- When the flash runs full: a measurement that does not fit whole is not started, and a walk is ended by the receiver with a regular `end` row. A reserve is kept so that this always works. Nothing recorded before is lost, and the screen says what to do.

## Out of scope
Changes of the desktop program, over-the-air updates, Wi-Fi and Bluetooth, security of the radio frames.

## Existing program
Python 3.11+, numpy, matplotlib, PySide6; started with `python -m lorasim` or `run.bat`; field commands `python -m lorasim field ...`. Lint: ruff, line length 120. Comments, documentation and texts in English, LF line endings except `*.bat`. Before this work: 1169 tests pass, 3 skipped; `test_window.py::test_save_figures_checks_every_target_before_writing_any` fails only for the user root, and passes in GitHub Actions.

## Limits
8 iterations per stage (or twice the number of tasks if that is more), stop after 2 without progress. `.autopilot/` is removed in the last commit, after the user accepts the result.
