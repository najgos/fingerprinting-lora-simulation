# Decisions

Commands (Linux; run in the repository root):

- Check command: `.venv/bin/python -X utf8 .autopilot/contract/verify.py`
- Install command: `sh firmware/tests/setup.sh` (creates `.venv` from `requirements-dev.txt`, installs the system packages, fetches the pinned sources for the host tests into `firmware/.deps/`). Until it exists: `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && apt-get install -y libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3 mtools dosfstools cmake g++`
- Start command: none for the devices; the images come from GitHub Actions
- Lint command: `.venv/bin/ruff check`
- Test command: `.venv/bin/python -m pytest -q firmware/tests`; the desktop program: `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q` (8.5 min in one process: run groups of files at the same time, at most 4)

## Technology
- **pioarduino 55.03.313** (Arduino 3.3.13, ESP-IDF 5.5.6, Apache-2.0), pinned by its release URL, with PlatformIO Core 6.2.0 from PyPI. Its compiler, core and tools have fixed addresses on GitHub, so a build can be repeated (only some small Python helpers of the build are taken in open ranges). The official platform offers Arduino 2.0.17 (old) or 4.x (just out). Changing later touches only `platformio.ini`.
- **Compiling in the cloud container:** `pio run` does not work there, because PlatformIO Core 6.2.0 fetches `platformio/tool-scons` from api.registry.platformio.org, which the user keeps blocked. This is not got round, also not with the copy on github.com/pioarduino/registry: GitHub Actions is the only build with PlatformIO. In the container the sources are only compiled as a quick check, with the compiler and the core from github.com and the core's own flag files, by a script outside the project (scratchpad).
- **Libraries** are pinned by git tag or commit, with licences listed in `firmware/README.md`: Adafruit ST7735 and ST7789 Library 1.12.0, Adafruit GFX 1.13.0 (BSD), Adafruit BusIO 1.17.4 (MIT), RadioLib 7.8.1 or 8.0.0 (MIT, see open questions). The core brings littlefs, FatFs and TinyUSB.
- **One `firmware/platformio.ini`** with one environment per image.
- **Hardware-free logic, thin hardware layer.** Everything but pins, SPI, radio chip, USB and flash driver compiles with `g++` on Linux and does not include `Arduino.h`; the screen code draws on an `Adafruit_GFX` object, on the computer on its `GFXcanvas16`. Proven with a sample on 2026-12-24: GFX canvas to PNG, littlefs on a simulated flash, FAT image read by mtools and fsck.fat. Logic gets the time as an argument and never reads a clock itself.
- **Host tests**: C++ built with CMake, driven by pytest, with `lorasim` as the reference.

## Storage and USB
- **littlefs in the flash.** FAT on this core has 4096-byte sectors on wear levelling; a power cut while a directory sector is erased can lose the list of files, and Windows support for such sectors is unsure. littlefs is made for power cuts.
- **The USB disk is a FAT image with 512-byte sectors in the PSRAM**, made with FatFs when a computer connects, from the files in littlefs. The computer never writes to the flash itself. FatFs is the one of ESP-IDF, on the computer too.
- **What is taken over.** New files, and changed files that are no recordings. An existing recording (`scan-*.csv`, `walk-*.csv`, or a file whose first line says so) is never changed from the disk, only deleted: Excel or a half-written copy must not replace an original. Deletions count only after a clean eject. Only files in the root folder count; names are compared without regard to case, as Windows does. Internal files (skip marks, temporary files) are not shown on the disk.
- **How.** The whole image is checked first, also the space needed: a damaged image, or one that does not fit, changes nothing. Then deletions, then every file under a temporary name and renamed. "Saved" appears only when all is in the flash.
- **A recording is deleted only on clear evidence.** After an eject a recording missing from the root folder is deleted, unless its content is still in a file in any folder of the disk (a file in the root folder that the flash already holds unchanged under the same name does not count: the content is safe there, so a renamed recording leaves its old name and a duplicate can be deleted), or the disk holds a recording that is not taken over (in a folder, hidden, or under an impossible name) and whose content the flash does not have (it may be the edited copy of any missing one, so then no recording is deleted), or the disk has clusters that belong to no file (Windows leaves them behind, and an emptied root folder looks like that). In these cases it stays and is reported as `kept`; the other changes are taken over. Another recording reported as `kept` does not hold a deletion back (E0.K4 demands the deletion). Accepted limit: edit recording A, delete B and rename A to B in one session, and A is gone. A new formatted, empty disk is a clear wish: it deletes everything.
- **Details of taking over.** A file renamed on the disk is renamed in the flash, because delete-then-write could lose a recording in a power cut; if it took the name of a kept recording, both stay and both are reported as `kept`. Recordings are deleted last, after the new files are written, when the space allows it. Names that start with a dot are ignored. A file with an impossible or too long name is skipped and reported as `kept`, two files with one name or more than 1024 files (in the root folder, or empty ones anywhere) count as damage. The space check errs on the safe side. The image must not change while it is taken over: the board holds back USB writes meanwhile.
- **The image:** one FAT, 512-byte clusters, away from the FAT12/FAT16 limit, up to 2048 spare root entries. FatFs R0.15 from esp-idf commit a45de8ccca14543ede6e6342f1e16931a9c601ac, the one named by the core; its licence is ChaN's own (BSD-like, one clause), Espressif's glue files are Apache-2.0.
- **When.** (a) After an eject. (b) 5 s after the last write of the computer, without deletions, while the disk stays visible: so a pulled cable or a power cut costs nothing that was copied earlier. (c) When the USB bus sleeps for 3 s. The board cannot see the cable (no pin senses the USB voltage, and none is free), a pulled cable and a sleeping computer look alike. The device then leaves the bus, takes over without deletions, and joins the bus again.
- **The session** (`firmware/common/disk_session.*`): `DiskSession` holds the logic, `DiskDriver` is the USB side. The board passes the events in order, with the time they happened, from one task, then calls `run(now)`.
  - Set up anew within 3 s, or after a USB reset by the computer: the same disk stays visible with its unsaved changes, like an ordinary USB stick, because the computer may still have it cached.
  - Connected while measuring: the disk comes at `finish`, unless the bus sleeps then (no disk until `resume` or `connect`); an eject during the measurement cancels it.
  - The disk cannot be made at `connect`: `failed`, measuring stays possible, the next `connect` tries again.
  - After a take-over that failed at an eject or sleep, the next connect shows a fresh disk from the flash; the user copies again.
  - A write that arrives during a sleep restarts the 3 s; it does not end the sleep, because it may be one that was held back.
  - Interrupted copy: when the last write came less than 500 ms before the sleep began, the disk is not taken over but reported as `failed`, or half a `plan.csv` could replace a whole one. A write during a sleep counts as interrupted too. It stays refused after a quick wake-up or reconnect, also at an eject, until the computer writes again. `DiskDriver::has_new_writes()`: a late write postpones the 5 s save.
  - The board reports `suspended` also when the computer drops the device without a suspend (bus reset, configuration 0): "not mounted or asleep" counts. Only START STOP UNIT with `start == 0 && load_eject` is an eject.
  - Serial fallback: before the first `put` or `delete` while the disk is visible, the disk is taken over without deletions and hidden until the next `connect` (the device stays on the bus). Otherwise the later eject would delete the new file as missing on the disk. If that take-over fails, the serial command fails too. `put` and `delete` are refused during a measurement, and while the computer is copying to the disk (last write under 500 ms ago, or interrupted); then the disk stays. A starting measurement, an appearing disk or a sleeping bus drops an unfinished `put`.
- **Serial protocol** (`firmware/common/serial_files.*`, `firmware/bringup/serial_files.py`): the 3 tries count per file and continue where the transfer stopped; after `busy` the tool waits up to 120 s. `get` does not replace a different recording on the computer, unless the new one begins with the old one. 1 MB is 1.41 MB on the wire; estimated 5 s to fetch, 15 to 20 s to send. About 12 kB of memory on the device.
- After an eject the disk stays away until the computer sets the device up anew (cable pulled and plugged in again).
- `ARDUINO_USB_MODE=0` (TinyUSB) is needed for the disk; the board definition says 1. Flashing again may then need the BOOT button.
- **Erasing stalls the chip** (code in flash and the PSRAM) for about 45 ms, sometimes more. The time of a frame is taken in an interrupt that runs from the internal memory, and syncs are placed right after a station's turn. The fake radio of stages 1 and 2 models the stall.
- **Fallback:** the same files through the serial port of the same USB cable, with a small Python script on the computer.
- **Partitions:** no over-the-air slots; one app partition as small as the app allows, the rest for files.

## Board layer (`firmware/common/board/`)
- Own `tud_msc_*` callbacks; the core's `USBMSC` must not be used beside them. Bus events come from the TinyUSB hook and a listening class driver, `firmware/common/usb_events.*` holds the hardware-free part.
- A program formats the partition `files` by itself only when no mark of littlefs is there, otherwise only at the user's word.
- The serial port cannot start the boot loader, so flashing always needs the button BOOT. No update slots; all programs keep `partitions.csv` (app 1.25 MB, files 7,012,352 bytes). The app of the trial has 442 kB.
- Measured in Espressif's emulator: 3.6 kB of stack for an import with names of 240 characters. About 1 MB of PSRAM is left beside the disk image.

## File store (`firmware/common/store.*`, `file_system.h`)
- `FileSystem`/`OpenFile` is the boundary: littlefs on the simulated flash here, the file API of the Arduino core on the board (it does not expose littlefs itself). `Store` holds all shared logic and compiles without exceptions and RTTI.
- `Store::replace` and `append` give a `Writer`, one at a time. `commit()` means "survives a power cut", for a replaced file also the moment of the swap. Errors stick, because littlefs reports success for a sync after a failed write.
- On the board `FileSystem` is built on the POSIX calls of the mount path (`open`, `write`, `fsync`, `rename`, `unlink` with errno), not on the `File`/`FS` classes, whose `flush()` hides errors; free blocks come from `LittleFS.totalBytes()` and `usedBytes()`. A file that is open cannot be renamed, replaced or removed there (EBUSY).
- 4 blocks stay in reserve before a new name is written: on a flash full of small files littlefs stops the program with an assertion. The `Store` constructor lets littlefs finish a rename that a power cut interrupted, or it would hide an untouched file.
- `Store` keeps the names in memory. Case is compared with `ff_wtoupper` of FatFs, as on the disk.
- Names that start with a dot are internal (`.new` is the temporary file). Names Windows cannot show are refused.
- The host uses littlefs 2.11.3 (BSD-3-Clause, commit 6cb4e865) with the settings of Arduino core 3.3.13.

## Old data
`firmware/tests/old-data/stage-N/` holds a flash of each stage, made at its end with `.venv/bin/python firmware/tests/make_old_data.py stage-N`; `test_old_data.py` opens every set with the present program. Offset and size of the partition `files` must never change, or the user's files are lost (the test sees only the size). The contents of stage-0 are made up: no valid map or plan.

## Stations
- **No master.** Every station listens when it does not send, and takes cycle and counter from any station of the same site it hears. So any station may be switched off and on.
- **Which cycle wins:** the higher counter; with equal counters the lower station number. So groups that meet become one, and drift is corrected by the lowest station heard.
- **Start:** a station listens for one period plus a random part of one, then begins at counter 0 if it heard nobody. Two that started together may send at the same moment and never hear each other: during its first 32 cycles a station therefore leaves out its turn at random, one in 4, and listens, until it has heard all three others.
- A station never sends earlier than one period after its last frame, also when it changes its cycle (duty cycle).
- **LED (green, GPIO48):** steadily lit while the disk is visible and something is not saved yet, blinking the number when all is well, blinking fast when files are missing or wrong or could not be saved.
- Each station's turn lies at a fixed place in the cycle, in `common`, used by stations and receiver alike.

## Interface
Host tools, used from the repository root on Linux with the Python of `.venv`.

**`firmware/tests/build_host.py --out DIR`** builds the host program from the same sources as the firmware (within 5 minutes, sources of libraries from `firmware/.deps/`) and prints its path as the last line. Several builds may run at once in different folders.

**`fwhost [--cut N] [--count] COMMAND ...`** Exit code 0: done; 1: refused, with one line `error: ...` first on stdout (for `append` after the `synced K` lines already printed); 3: power cut. FLASH is a file with the raw bytes of the files partition (4096-byte blocks); every command mounts it, works and writes it back, also after a cut. `--cut N`: the power fails during the N-th flash operation (program or erase, counted from 1); that operation is done only in part (program: the first half of its bytes; erase: the first half of the block is erased, the rest holds random bytes), no later one happens. `--count`: at the end prints `operations N` on stderr, the program and erase operations of this command (0 when only reading).

| Command | Does |
|---|---|
| `format FLASH SIZE` | creates an empty flash of SIZE bytes |
| `list FLASH` | one line `SIZE NAME` per file, without internal files |
| `put FLASH NAME` | writes the bytes of stdin as the file, replacing an older one at once or not at all |
| `get FLASH NAME` | the bytes of the file on stdout |
| `append FLASH NAME` | appends every line of stdin and synchronizes after each; prints `synced K` after the K-th |
| `disk-export FLASH IMAGE` | writes the disk a computer would see: a FAT12 or FAT16 volume without a partition table, with long names, at most 256 kB larger than FLASH. It works for up to 512 files and every filling of the flash; only when hundreds of tiny files with long names and an otherwise full flash come together (more than about 480 on 6 MB) may `disk-export` refuse with an error |
| `disk-import FLASH IMAGE --eject` or `--unplug` | takes a disk over as after an eject, or without deletions as after a pulled cable. An unchanged disk causes no flash operation. `kept NAME` for every recording changed on the disk and for everything else that stays as it is against the disk (see "Storage and USB"); after `--unplug` a file missing on the disk is not reported; last line `Saved` |
| `disk-session FLASH` | plays the events of stdin, below |
| `serial FLASH` | speaks the protocol of the serial fallback on stdin and stdout until stdin ends |

`disk-session` reads lines `MS EVENT`, MS in rising order, and lets the timers in between run out first. Events: `connect` (the computer has set the device up), `write IMAGE` (the disk now holds these bytes), `eject`, `suspend` and `resume` (the USB bus), `measure` and `finish` (a scan or walk begins, ends), `end` (the power goes off); for tests also `late-write IMAGE` and `serial FILE` (prints `answer-WORD`). It prints `MS WORD` for what the device does: `disk-on`, `disk-off`, `saved`, `failed` (could not be taken over, or the disk could not be made), `leave-bus`, `join-bus`, `refused` (measuring while the disk is visible; an accepted `measure` prints nothing). MS may be up to 100 ms late. After an eject and after 3 s of sleep the disk is taken over once more in any case; at one moment the order is `leave-bus`, `disk-off`, `saved` or `failed`, `join-bus`. A bus that sleeps while no disk is visible needs nothing.

**`firmware/bringup/serial_files.py (--port COM5 | --command "PROGRAM ARGS") [--timeout S] list | get NAME... --to DIR | put FILE... | delete NAME...`** `--command` talks to a program through its stdin and stdout instead of a port, closes its stdin at the end and waits for it to finish; only `--port` needs pyserial. `list` prints like `fwhost list`. S (default 3) is the longest wait for an answer; at most 3 tries per file, so a command never hangs. When the connection ends in the middle, the old file stays whole on both sides. Exit code 0 only when everything arrived whole; a file that did not is not left behind. An existing recording is not replaced by `put`.

`fwhost usb-events FLASH` feeds the shared code with raw USB events, for the tests.

**GitHub Actions:** `.github/workflows/firmware.yml` runs on every push: `pytest firmware/tests` (its closing line `N passed in ...` stands in the log), then the images. `firmware/platformio.ini` pins the platform by its release address; every line of `lib_deps` ends with `#` and a commit (40 digits) or a version tag. `firmware/partitions.csv` has one app partition and the data partition `files`. The artifact `firmware-images` holds one merged image per environment, to be flashed at address 0, here `usb-disk.bin`. It holds boot loader, partition table and app and ends before the partition `files`, so flashing keeps the files. The storage of the artifacts cannot be reached from the cloud container, so the log tells what was uploaded (both the upload and the download print the digest of the artifact, no other step comes between, the script of the describing step is fixed, see below, and the word `uploaded` appears nowhere else in the workflow): right after `actions/upload-artifact` (with `path: images/`) the job fetches the artifact `firmware-images` with `actions/download-artifact` into the fresh folder `uploaded`, and the next step, "Describe the images", prints facts about each file in `uploaded/`: `image NAME SIZE`, and `bytes NAME OFFSET HEX` for 16 bytes at 0, 3072 at 32768 (the partition table) and 16 at 65536 (the app).

```
set -o pipefail
for image in uploaded/*; do
  name=$(basename "$image")
  size=$(stat -c %s "$image")
  echo "image $name $size"
  for part in 0:16 32768:3072 65536:16; do
    hex=$(od -An -v -tx1 -j "${part%:*}" -N "${part#*:}" "$image" | tr -d ' \n')
    echo "bytes $name ${part%:*} $hex"
  done
done
```
