# Decisions

Commands (Linux; run in the repository root):

- Check command: `.venv/bin/python -X utf8 .autopilot/contract/verify.py`
- Install command: `sh firmware/tests/setup.sh` (creates `.venv` from `requirements-dev.txt`, installs the system packages, fetches the pinned sources for the host tests into `firmware/.deps/`). Until it exists: `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && apt-get install -y libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3 mtools dosfstools cmake g++`
- Start command: none for the devices; the images come from GitHub Actions
- Lint command: `.venv/bin/ruff check`
- Test command: `.venv/bin/python -m pytest -q firmware/tests`; the desktop program: `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q` (8.5 min in one process: run groups of files at the same time, at most 4)

## Technology
- **pioarduino 55.03.313** (Arduino 3.3.13, ESP-IDF 5.5.6, Apache-2.0), pinned by its release URL, with PlatformIO Core 6.2.0 from PyPI. Every package it loads has a fixed address on GitHub, so a build can be repeated. The official platform offers Arduino 2.0.17 (old) or 4.x (just out). Changing later touches only `platformio.ini`.
- **Libraries** are pinned by git tag or commit, with licences listed in `firmware/README.md`: Adafruit ST7735 and ST7789 Library 1.12.0, Adafruit GFX 1.13.0 (BSD), Adafruit BusIO 1.17.4 (MIT), RadioLib 7.8.1 or 8.0.0 (MIT, see open questions). The core brings littlefs, FatFs and TinyUSB.
- **One `firmware/platformio.ini`** with one environment per image.
- **Hardware-free logic, thin hardware layer.** Everything but pins, SPI, radio chip, USB and flash driver compiles with `g++` on Linux and does not include `Arduino.h`; the screen code draws on an `Adafruit_GFX` object, on the computer on its `GFXcanvas16`. Proven with a sample on 2026-12-24: GFX canvas to PNG, littlefs on a simulated flash, FAT image read by mtools and fsck.fat. Logic gets the time as an argument and never reads a clock itself.
- **Host tests**: C++ built with CMake, driven by pytest, with `lorasim` as the reference.

## Storage and USB
- **littlefs in the flash.** FAT on this core has 4096-byte sectors on wear levelling; a power cut while a directory sector is erased can lose the list of files, and Windows support for such sectors is unsure. littlefs is made for power cuts.
- **The USB disk is a FAT image with 512-byte sectors in the PSRAM**, made with FatFs when a computer connects, from the files in littlefs. The computer never writes to the flash itself. FatFs is the one of ESP-IDF, on the computer too.
- **Taking over** happens after the computer ejects the disk, or after the cable is pulled. New and changed files are written under a temporary name and renamed. Deletions count only after a clean eject. Only files in the root folder count. An image that is damaged changes nothing.
- **Fallback:** the same files through the serial port of the same USB cable, with a small Python script on the computer.
- **Partitions:** no over-the-air slots; one app partition as small as the app allows, the rest for files.

## Stations
- **No master.** Every station listens when it does not send, and takes cycle and counter from any station of the same site it hears. So any station may be switched off and on.
- Each station's turn lies at a fixed place in the cycle, in `common`, used by stations and receiver alike.

## Interface
(stage by stage, see the stage contract)
