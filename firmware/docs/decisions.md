# Decisions

Why the firmware is built as it is, for whoever changes it. How to use it stands in [README.md](../README.md). The section [Interface](#interface) describes the commands of the host program `fwhost` and what the tests expect of the devices.

The work was done in stages, and "stage N" in this folder says when something came: 0 the USB disk and the files, 1 the stations and the scan, 2 the walk and the live position, 3 the screens and buttons, 4 the real parts of the devices, 5 the trial programs and the instructions.

## Technology
- **pioarduino 55.03.313** (Arduino 3.3.13, ESP-IDF 5.5.6, Apache-2.0), pinned by its release URL, with PlatformIO Core 6.2.0 from PyPI. Its compiler, core and tools have fixed addresses on GitHub, so a build can be repeated (only some small Python helpers of the build are taken in open ranges). The official platform offers Arduino 2.0.17 (old) or 4.x (just out). Changing later touches only `platformio.ini`.
- **Libraries** are pinned by git tag or commit, with licences listed in `firmware/README.md`: Adafruit ST7735 and ST7789 Library 1.12.0, Adafruit GFX 1.13.0 (BSD), Adafruit BusIO 1.17.4 (MIT), RadioLib 7.8.1 (MIT, commit 2325a38a89dd0f0e402c19f67fe910111da1e246). The core brings FatFs and TinyUSB; littlefs is our own copy (see "File store").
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
- **Erasing stalls the chip** (code in flash and the PSRAM) for about 45 ms, sometimes more. The time of a frame is taken in an interrupt that runs from the internal memory, and syncs are placed right after a station's turn. The simulated flash and the receiver of stages 1 and 2 model the stall; for stations only `late` does, which delays the logic, not the frames.
- **Fallback:** the same files through the serial port of the same USB cable, with a small Python script on the computer.
- **Partitions:** no over-the-air slots; one app partition as small as the app allows, the rest for files.

## Board layer (`firmware/common/board/`)
- Own `tud_msc_*` callbacks; the core's `USBMSC` must not be used beside them. Bus events come from the TinyUSB hook and a listening class driver, `firmware/common/usb_events.*` holds the hardware-free part.
- A program formats the partition `files` by itself only when no mark of littlefs is there, otherwise only at the user's word.
- The serial port cannot start the boot loader, so flashing always needs the button BOOT. No update slots; all programs keep `partitions.csv` (app 1.25 MB, files 7,012,352 bytes). The app of the trial has about 430 kB.
- Measured in Espressif's emulator: 3.6 kB of stack for an import with names of 240 characters. About 1 MB of PSRAM is left beside the disk image.

## File store (`firmware/common/store.*`, `file_system.h`)
- `FileSystem`/`OpenFile` is littlefs on the computer and on the board alike (`littlefs_files.*`); `Flash` (`flash.h`: read, write, erase) is the only part that differs. `Store` holds all shared logic and compiles without exceptions and RTTI. After one flash error every further call fails until the restart, because going on may damage files (littlefs issues 1228, 1229).
- `Store::replace` and `append` give a `Writer`, one at a time. `commit()` means "survives a power cut", for a replaced file also the moment of the swap. Errors stick, because littlefs reports success for a sync after a failed write.
- On the board `Flash` is the partition `files`. The littlefs of the Arduino core and its file API are no longer used.
- 4 blocks stay in reserve before a new name is written: on a flash full of small files littlefs stops the program with an assertion. A rename that a power cut interrupted is finished when the flash is opened, or it would hide an untouched file.
- `Store` keeps the names in memory. Case is compared with `ff_wtoupper` of FatFs, as on the disk.
- Names that start with a dot are internal (`.new` is the temporary file). Names Windows cannot show are refused.
- Our own littlefs 2.11.3 (BSD-3-Clause, commit 6cb4e865) in `firmware/common/littlefs`, with one change: the search for free blocks counts every stored name as used, whatever move is pending. Without it a rename between two pairs of folder blocks can overwrite the file after the old name (upstream issue 1227 knows only the hiding, not the damage). Rejected: repairing the hiding as pull requests 1232 and 1233 do, which leaves a second gap; `lfs_fs_gc` before the rename, which only makes the damage rarer.

## Shared code for plan and radio (`firmware/common/`)
- `read_plan(OpenFile&, Plan&)` returns the reason of a refusal, or an empty text; it takes any open file. `Plan` keeps the number of nodes and the file position of every 64th node (2.5 kB for 40,000); `read_node` goes through at most 64 lines and fails when the file no longer matches. It does not notice every changed plan: one with lines of the same length passes. A plan needs at least 2.5 ms between two frames (`LEAST_PAUSE_US`), or a station cannot hear its neighbours; the program's plans have 31 ms or more.
- Coordinates are whole mm in 32 bits: more than 2,000 km is refused. Also refused: a node outside the area, more than 3 decimals, no node at all. `12` for `12.0` is accepted.
- `read_station_files(Store&, StationFiles&)` for the stations. `frame_end_us(station, period_ms)` and `time_on_air_us` give exact whole microseconds.
- `LineReader` and `split` in `text.h` are for recordings and skip marks too: they give the start of every line and whether it has its line end. A line above 400 characters is shortened and counts as not whole.
- `fwhost radio FLASH` answers questions about frames, time on air and turns, for the tests.

## Scan (`firmware/common/`: `scan`, `scan_files`, `measurements`, `cycle_clock`)
- `CycleClock` numbers the cycles by itself without gaps, also over a jump of the counter, by the document's rules for walks. It lives outside `Scan`, so the time of the cycles survives between activities. For stage 2: cycle 0 is `next(now)` once `has_heard()` is true.
- `Scan`: the caller first passes on everything that has happened, then calls `run(now)` when `wake_at()` has come. Flash work happens inside these calls, so it belongs in the storage task with the queue of frames.
- `Store`: `open_internal`, `replace_internal`, `remove_internal` for names with a dot; a second replacement beside a running one returns `failed`.
- Skip marks: one internal file per site, `.skipped-SITEID`, one bit per node and direction (at most 20 kB), always replaced whole; removed before a new recording is created. Opening a scan stores the marks file at once, also without a skip and always above 512 bytes, so its room is taken before `fits` is shown (iteration 5). On a completely full flash `skip` can answer `full`.
- A new recording appears only with its whole head (temporary file, then rename). The line end after a power-up is written with the first start, so a power-up without a measurement changes no recording.
- Rows: 10 bytes per cycle in memory, written every 64 rows right after a frame, the rest with the row of the end. A measurement broken off still gets its rows.
- Room is calculated from the block layout of littlefs, on top of the reserve of 4 blocks; walks need the same. `fits` and `check_room` share one rule (`Scan::fitting`). Opening a scan gives the recording its own blocks and lets the folder take what it will need; 2 more blocks are held back when more than 32 are free.
- `fwhost scan` also prints `failed` when the flash cannot be read or written. `fwhost radio` also answers `clock`, `heard` and `cycle`, for tests. `failed` also means that no number is left for a new recording.
- On the ESP32 `int32_t` is `long`: write `std::max<int32_t>(x, 0)`, or it compiles only on the computer.

## Recording, map and route (`firmware/common/`: `recording`, `map`, `route`)
- `Recording` holds what scan and walk share: opening (the file appears only with its whole header), appending, committing, recovery, room; `next_name` and `number_of` take `scan-` or `walk-`. It holds no measuring rule.
- `Recording::room()` is 0 until the recording is open. `free_blocks` goes through the whole file system: a walk asks once and counts its own bytes.
- `read_map(file, site, memory, bytes, map)`: the caller gives one block of memory. The grids are read into it and checked there; `map.rest` behind them has room for 66 bytes per particle. No second copy, at most 820,000 bytes. A map too large for the block is only read through, so that the reasons keep the order of the document.
- `fwhost scan` has the test event `break`: from then on the flash fails and the program goes on. `finish` then shows `failed` before `closed`.
- `Route::place(n)` gives the coordinates exactly as in the file, for the `point` rows; about 25 kB for 999 checkpoints.

## Live position (`firmware/common/`: `live_position`, `random_numbers`)
- `RandomGenerator random(seed); LivePosition live(map, random);`, made anew for each walk (`position --seed S` does the same). `live.update(MeanRssi)` takes 4 `std::optional<float>` and returns `Position{is_known, x, y, heard}`: one blocking call without clock, radio or flash. `heard` counts only stations the map knows.
- Particles and `count` lie in `map.rest`, so only one `LivePosition` can exist at a time; map and generator must outlive it. No other allocation, no recursion.
- The constructor calculates too (step 0, about 0.05 to 0.1 s with 10,000 particles, estimated), so it belongs in the task of the calculation. Neither it nor `update` can be interrupted, and both work in `map.rest`: a new walk or loading a map waits until a running one has returned.
- Left to the walk: no position before a station was heard, and limiting to the area again after rounding for the row.
- Generator: xoshiro128++ seeded by splitmix64, written here from the published algorithm (public domain); normal numbers by Box-Muller, in pairs.
- Single precision only: the build on the computer stops if `float` turns into `double` in these files.
- Time of one update with 10,000 particles, an estimate from the emulator, not measured on a chip: 0.35 to 0.7 s of the 1.8 s allowed for 2 s; the 2000 particles the program writes need a fifth. 10,000 particles with F = 1 at 207 ms would not fit, though the format allows it.

## Walk (`firmware/common/`: `walk`, `walk_files`)
- `Walk` hands an update to a `PositionTask` and gets the result through `Walk::calculated`. On the board that task calls `WalkPositions::calculate`, which also draws the new particles with the first update of a walk. The memory of the map must stay while `Walk::needs_map()` is true.
- Slow calculation: updates that end meanwhile wait in order, and each still gets its `live` row. When more than 32 wait, the receiver ends the walk regularly and shows `falling behind`, then `saved`. Maps made by the program should never get there.
- `start` between `finish` and `saved` is `refused`. A walk started after a failed one waits for the old calculation and drops its result.
- While waiting for cycle 0 every frame sets it anew to the next cycle that begins; a frame of a cycle already begun does not start the walk. So the walk begins one cycle later than the document's first whole cycle when the receiver's clock is late by more than the place of the first turn; the file is right all the same.
- A frame whose update is already over, and a position later than the next update, are stored at once.
- `other site` comes 3 periods after the first foreign frame.
- `Recording::room_of_new` arranges the folder first, so power-up and `start` can write to the flash without changing a file. It then allows 3 blocks, one for the file and two for the folder: the name of the walk can divide one pair of blocks, the temporary name none. `start` can say `full` although up to about 12 kB would still fit.
- A flash operation stops the calculation too (at 45 ms per erase 54 to 67 ms per update on average; about 115 to 120 ms once positions are late, because each then gets a commit of its own). When calculation and flash together take longer than an update, positions come later and later, in order; presses and frames never wait for them. Maps of the program leave enough room up to a load of 90 %, except for a short time after a jump of the counter, which shortens an update.
- `fwhost`: a flash operation also delays the calculation; the test event `break` works for walks too. `receiver_player` holds what the players of scan and walk share.

## Receiver in the hand (`firmware/common/receiver/`)
- It is shared code without a board: the host only feeds it events with their times and prints or draws its screens.
- `Screen` is plain data (title, voltage, texts with tone and form, buttons, picture of the site). The text form and the drawing are both made from it, so they cannot disagree.
- Every button on a screen carries its action, the number of the page and the measurement. `Receiver` keeps the recent screens with their times, so a press acts on what was shown at its first contact, however late it is handled.
- `Scan` refuses a command that names a measurement which is over.
- `CycleClock` is kept only while site id and period stay the same.
- The message of a weak battery shows the latest weak voltage before it appeared, and does not change while it stands there.
- `Receiver` owns the `DiskSession`. It is held off before the files are chosen, because opening `Scan` or `Walk` writes to the flash, and let go when the main menu is back and all waiting messages are closed.
- Map and disk image share one block of memory (`ReceiverMemory`), so the PSRAM does not need both. A walk is left only when `needs_map()` is false; until then the screen says `PLEASE WAIT`.
- `UpdateRequest` carries the map.
- `CHECKPOINT N` and `LEAVING N now` count only when N is still right as the press is handled: a second press before the screen has changed does nothing.
- Names that would look the same in a list are cut where they begin to differ, in one place or two, and numbered when that is not enough. A refused file is named as in its list.
- The drawing (`layout`, `draw`) is shared code on `Adafruit_GFX`: the display of the board or a `GFXcanvas16` gets the same calls. It reads no file and never waits.
- The picture of a walk shows up to 2 checkpoints on each side of the next one, white, and the way between them in dark yellow; the next one is larger and yellow, with its number where that covers nothing. Blue is only for stations: without a route the picture shows their numbers. `REFRESH` moves the time below the bar once it has hours.
- No other file stays open while the room is calculated: with the plan open littlefs reported about 2 blocks less, and `ROOM FOR N` was too small. The plan is opened only to read the place of a node.

## Old data
`firmware/tests/old-data/stage-N/` holds a flash of each stage, made at its end with `PYTHONPATH=. .venv/bin/python firmware/tests/make_old_data.py stage-N`; `test_old_data.py` opens every set with the present program. Offset and size of the partition `files` must never change, or the user's files are lost (tested). The contents of stage-0 are made up: no valid map or plan. stage-1 was written by the desktop program and `fwhost scan`: two sites, a repeat, skips, a measurement broken off; no walk recording. stage-2 was written by the desktop program and `fwhost`: "garden" (`plan.csv`) with a finished scan, the map made from it, a route, a refresh route and four walks (001 refresh walk without a map, 002 only the header, 003 with map, same, skip and undo, 004 cut by a power failure, without `end`); "yard" (`plan-yard.csv`) with a scan that goes on at 5 1; `station.txt`; in `.new` the map corrected by walk 001. stage-3 was made with the buttons and USB events of `fwhost receiver`: "garden" (`plan.csv`, 2 3 skipped, 4 1 repeated), "meadow" (`plan łąki.csv`, switched off in 4 2, goes on at 3 3), "yard" (`plan podwórka.csv`, never scanned); `map.bin` is the corrected map, `mapa bez poprawki.bin` the first; walks 002 to 005 (001 was deleted over USB); in `.new` a copy cut by a power failure. The signals of the garden come from the program's virtual receiver. stage-4 and stage-4-station were played on the whole devices with `--chips`: "orchard" (`plan.csv`, SF 8, 250 kHz, 413 ms, 12 bytes; 2 3 skipped, 4 1 repeated; `map.bin` is the corrected map in use, `mapa bez poprawki.bin` the first; walks 002 to 005, 001 was deleted over USB), "meadow" (`plan łąki.csv`, switched off in 4 2, goes on at 3 3), a note that came by the serial port, in `.new` a copy cut by a power failure; the station got the files of the orchard (number 4) over those of the meadow (number 2) by USB, then the number 3 by the serial port. `make_old_data.py` puts every recording together itself and compares it with the flash; only the numbers of the `live` rows are taken from what `fwhost walk` shows. Its `fill_flash` always describes the newest set: the next stage rewrites it, and the older sets are never made again. `fwhost get-internal` reads names with a dot, for tests only.

## Stations
- **No master.** Every station listens when it does not send, and takes cycle and counter from any station of the same site it hears. So any station may be switched off and on.
- **Which cycle wins:** the higher counter; with equal counters the lower station number. So groups that meet become one, and drift is corrected by the lowest station heard.
- **Start:** a station listens for one period plus a random part of one, then begins at counter 0 if it heard nobody. Two that started together may send at the same moment and never hear each other: until a station has heard all three others it leaves out its turn at random during its first 32 cycles, one in 4, and listens. It does so later too, as long as it has heard nobody at all within the last 32 cycles (four stations switched on in the same moment needed up to 1400 cycles without that).
- A station never sends earlier than one period after its last frame, also when it changes its cycle (duty cycle).
- **LED (green, GPIO48):** steadily lit while the disk is visible and something is not saved yet, blinking the number when all is well, blinking fast when files are missing or wrong or could not be saved.
- Each station's turn lies at a fixed place in the cycle, in `common`, used by stations and receiver alike.
- **Place of the turns:** the frame of station s ends (2s - 1) / 8 of the period after the cycle begins (station 2 at 4122 ms: 1545.75 ms, the example of the document). So the ends of frames are always a quarter of a period apart, 51.75 ms at the shortest period, 207 ms.
- **In step with nobody:** a station that was in step with nobody for 32 cycles leaves out one turn in 4 (also when it does hear others, out of step), and takes over the next cycle it hears, even one that is behind. Otherwise three overlapping frames need two silent stations at the same time (1 in 2000 starts missed the limit). The first turn after power-up is never left out.
- Consequence, accepted: a station that has long run alone can fall back to counter 0 when a second one is switched on (28 of 200 seeds). It cannot happen once two are in step; it costs at most one restarted measurement with a single station on.
- "Ahead" means that cycle 0 lies earlier (counter and phase together); "in step" means within 2 ms plus 1/1000 of the period.
- **When a station sends** (`firmware/common/station.*`): `run` is called at `wake_at()`, 2 ms before the frame starts; more than 1 ms late, the turn is left out. So the storage task asks `wake_at()` before an erase. The board must start sending exactly at `start` and correct its own delay, or it adds up from station to station.
- `fwhost stations` also has `--capture` (the stronger of two overlapping frames gets through) and the event `late N US` (a station is held up), for the tests.
- **Someone is missing:** as long as a station has not heard all three others within the last 32 cycles, it leaves out one turn in 32 at random and listens. Two pairs that meet half a cycle apart would otherwise send at the same moments and never notice each other. Costs 3 % of the frames, only while a station is missing.
- **Accepted deviations from the document,** which asks for exactly one frame per station and cycle: turns are left out only while a station is missing, as above; and "never earlier than one period" is meant with 1/1000 of the period as tolerance: a station with a slow clock could not follow otherwise. On average nobody sends more often than the station that is followed.
- Which of two groups is ahead is up to the code (their cycles may be half a period apart), as long as they become one. Counters are compared as plain numbers: 2^32 cycles last 28 years.
- Frames of another site or with a wrong checksum change nothing.
- USB never stops a station from sending. After a take-over that changed `plan.csv` or `station.txt` it starts anew like after power-up.

## Real devices (stage 4)
- **RadioLib 7.8.1**, not 8.0.0: 8.0.0 is the first release of a new interface, a few weeks old, and brings nothing for the SX1262 that is needed here. Only what exists in both is used (`begin(ConfigLoRa_t)`), so a later change is small.
- **Clock supply of the radio (TCXO at DIO3): 1.8 V**, one constant. Meshtastic runs this very board with 1.8 V on many devices; the maker's own firmware uses 3.0 V, which leaves too little below a 3.3 V supply when the battery is low. The radio trial of stage 5 can try both. **Antenna switch:** GPIO38 stays high, DIO2 switches to sending, as in the maker's firmware (github.com/Seeed-Studio/one_channel_hub, branch xiao-esp32s3-sx1262-bt-config). Meshtastic and MeshCore set GPIO38 low while sending (`SX126X_RXEN 38`): the first thing to try if signals are weak with good antennas. DC-DC regulator, as the maker's page says.
- **The program of a device is shared code** (`Receiver`, a station with its disk, light and battery) and its drivers go through a thin layer (SPI transfer, pin, time, analogue input), so that the computer runs them too, against played chips. Only that layer, the tasks and TinyUSB are left to the board.
- The time between the command to send and the first symbol is not in the data sheet as a fixed number: the station measures it from the end of its own frames (interrupt TxDone) and corrects it.
- A radio that does not answer is tried again every second. A radio that has lost its settings, e.g. by a dip of the voltage, is noticed and set up again.
- The screen gets only what has changed.
- The program restarts itself when it hangs or meets a fault (watchdog); everything recorded is safe by then.

**The drivers:**
- `Radio` (`radio.*`: `use`, `stop`, `take`, `has_failed`) is shared by station and receiver and stands on the thin layer `hardware.h`; `StationRadio` sends, `StationDevice` is the whole station. The RadioLib objects are made anew at each setting up, because `begin` on the same object leaves out the image calibration.
- The chip waits with its oscillator running (otherwise about 5 ms before each frame). Current limit 140 mA; RadioLib would leave 60 mA, too little for 22 dBm.
- A listening chip is asked every second whether it still has its settings, one that does not answer is tried again every second.
- An erase waits for a pause of the radio of 90 ms, but at the latest goes ahead after the station's own turn. A frame whose time is not known after a long erase is dropped.
- After a failed copy the light stays fast until a used disk is saved or files come by the serial port.
- On the board one lock around `StationRadio` for the tasks of radio and files; `PatientFlash` sits between partition and littlefs.

**The receiver at its pins:**
- `Receiver::radio()` says what to listen with. `Display::show(screen, number)` returns at once; `Receiver::appeared(number, time)` follows when the screen is whole. A press before that counts for the old screen.
- `ReceiverDevice` runs the logic in its own time (events in their order plus the time of the flash), so radio and display never shift a cycle.
- Tasks: `run_radio`, `run` (logic and flash), `ScreenPainter::run`, and the calculation. Radio and painter are locked with `std::mutex`. The task of the display must wake the logic when a screen has become whole.
- `ReceiverFlash` lets the display finish once the flash has held it up for 100 ms, otherwise `SAVING` would never show.
- The painter keeps a copy of the display (115 kB, PSRAM) and sends only what differs.
- Adafruit ST7735 and ST7789 Library 1.12.0 names seesaw and SD for other displays. Two empty libraries in `firmware/stubs/` stand in for them and are installed before `pio run`, so nothing is taken from the registry unpinned; a step of the workflow checks the source of every library. `SD` must never stand in `lib_ignore`: pioarduino then removes FatFs.

**Faults:**
- The chip is asked once a second also in the main menu. `RADIO FAILED` comes after 2 failed attempts in a row, about 2 s; a mere restart gives no message, and a failure that is over before it could be shown is dropped. The fast light of a station follows the same rule.
- The battery is the middle one of 11 values, with at least 5 s between changes; the warning needs 5.5 s of values, so a dip at power-up does not use it up, and a weak battery is told about 6 s after power-up.
- The serial port changes files only in the main menu. An upload under way when a scan opens is given up. Refusal: "the device is not in its main menu, or it is measuring: go back to the menu first".
- A write to the disk that brings no file does not end the notice of a lost copy, in station and receiver.

**The programs for the board:**
- `start_transmitter(Board&)` and `start_receiver(Board&)` take a `Board`; a class derived from it can play radio, buttons and battery on the chip.
- Every task looks for work at least every 10 ms, so none has to wake another. `StationRadio` holds its own lock. The watchdog restarts after 30 s.
- Until 5.5 s of values exist a station sends the highest voltage so far; if that is weak in the first second it sends nothing until the second is over. So a dip at power-up is no weak battery.
- Whether files have come is read from the FAT archive mark, which the device clears when it makes the disk.
- Every 5 s a program writes `alive SECONDS memory N TASK FREE ...` to UART0, read by `firmware/tests/emulator.py` (`run_image`). It steps over the two ADC functions in a copy of the image; the image to flash keeps the real ADC.
- Emulator: Espressif QEMU esp-develop-9.2.2-20261109 with a checksum (GPL-2.0, a tool, not part of the images). The task watchdog does not fire in it.

**The whole devices in the emulator:**
- The display stays on core 0, so the core of the radio and its 50 us are untouched. Before reads, programs and erases the files task lets a waiting display finish: after 100 ms, for at most 100 ms, with sleeps of 5 ms, because `Board::sleep_until` waits awake for the last 1 to 2 ms.
- `emulator.py --devices` runs both devices with the environments `transmitter-emulator` and `receiver-emulator`, in a job `devices` of its own beside the other; they are neither in `default_envs` nor in the artifact. They run with `-icount shift=2,sleep=off`, so they say nothing about real time.
- `emulator.py` judges positions with a limit of 3.5 m, which catches only gross errors: 12 walks of the program's virtual receiver on this route give 2.5 to 3.7 m.
- `fwhost ... --read MS` lets reads cost time.

**Screens and restarts:**
- Each screen is drawn whole before the next one begins. `READING` stands on the screen whenever files or the free space are read, also at power-up and when the main menu opens again; the light of a station stays dark until its files are read.
- An assertion of littlefs restarts the device; files survive it (tried in the emulator). The build for the board fails when assertions or the restart are switched off (`watchdog.cpp`).
- `fwhost transmitter --read` gives the played radio no turn between reads: not for judging what is sent.

## The radio's faults and the two constants (stage 5)
- `Radio::has_failed()`: 2 failed set-ups in a row, or 3 frames in a row whose end was not told; any frame whose end is told clears the second count. `listen()` reads the device errors after SetRx: a dead clock is a failed set-up. After a failed `begin` the same look tells "no clock" from "no answer", because a dead chip answers 0.
- `CLOCK_SUPPLY` and `SCREEN_ROTATION` in `common/pins.h`; `static_assert`s allow only 1.8 or 3.0 and 0 to 3. Tests take them from `conftest.py`.
- The played chip says "command failed" until any next command, reads included, the harder case for the driver.

## The trials (stage 5)
- Shared: `TrialText` (`common/trial_text.*`: `say` never waits, `log` and the words are built in), `serve_terminal` and `start_reason` (`common/board/terminal.*`); on the host `PlayedBoard::expect_trial` and `play` in `trial_player.cpp`. On the board the part under trial and the text are two tasks, because a computer that does not read holds the serial port up for 1 s.
- Radio trial: an answer starts 20 ms after the question was told; questions come every 11 times their time on air. A board that is asking does not answer another one and says so once, and an answer that would come too soon after the last one is left out: otherwise a board would send for more than a tenth of the time. Words during a test wait until it ends; `again` or `sf N` during `ping` stops it. A clock counts as good after 1.1 s of listening, so a chip that does not report a dead clock is found out too, if it stops listening.
- The measured lateness was at most 38 us off with clocks 40 millionths wrong in opposite directions.
- `usb_driver.cpp` registers its listener only when there is a `UsbDriver`: a trial without a disk would follow a null pointer.
- `TrialProgram<Trial>` (`common/board/trial_program.h`): the two tasks, the lock and the text of the three new trials on the board. `Panel` (`common/receiver/panel.*`): the display at its pins, shared by receiver and screen trial.
- The buttons trial switches the light's pin itself: the steps of 100 ms of `Light` can miss a short press. A button counts as let go after 20 ms up, as in the receiver. The screen trial does not use the green light, which is on the radio board.

## Tasks and the flash
- One storage task does everything with the flash (`Store`, `DiskSession`, serial protocol have no locks). The radio has its own task of higher priority, with an interrupt in internal memory that notes the time, and a queue of frames to the logic. Between two flash operations the radio task gets its turn.
- The logic of stations and scan never waits and never reads a clock: it gets events with their time and is asked when it wants to be called next.
- `Writer::write` reaches the flash as well as `commit`: rows are collected in memory, then written and committed at a chosen moment.
- Beside one appended file one replacement at a time is allowed (skip marks during a scan). Internal files are written by a way of their own; names from outside that begin with a dot stay refused.

## Plan
- The receiver refuses what the program never writes: CR LF, a byte order mark, a frequency outside 863 to 870 MHz, a power outside -9 to 22 dBm after rounding down, a period in which four turns do not fit (a frame lasts longer than a quarter of the period), more than 40,000 nodes.

## Known limits
Only a real board can show:
- whether Windows takes the disk well: ejecting, a pulled cable, a sleeping computer, how long it waits while files are saved;
- whether the clock of the radio runs with 1.8 V, whether a dead clock is reported, how strong the signals are with GPIO38 high, how late the end of a frame is told (up to 31 ms at SF 12 is known from other firmware; the radio trial measures it with two boards);
- whether the display is clean at 40 MHz, how the buttons bounce, noise of the battery voltage;
- the real times of erasing, of reading a full flash at power-up, and of one live position.

Known and left so:
- A recording that an editor has saved again (CR LF, byte order mark) is no recording for the receiver. One that was moved into a folder, renamed and changed in its first line is not recognised, so the original is deleted after an eject.
- On an almost full flash the same files can be refused with "not enough space" when they are copied again after a power cut; nothing is lost.
- The marks of skipped nodes of sites no longer used stay in the flash, up to 20 kB each.
- With the same random numbers board and computer can drift apart by decimetres in a walk, through rounding.
- In the main menu the receiver checks only that the radio chip answers, not its clock. With a broken wire at DIO1 it shows all stations as silent.
- A measurement during which stations are silent runs to its end and counts as done; the screen shows `silent` in red.
- The task watchdog and USB cannot be tried in the emulator.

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

### Stage 1
**`fwhost plan FLASH NAME [NODE...]`** prints `site 32a93ba7`, `name example`, `nodes 6`, `frames 2`, `period 4122`, `radio 868100000 7 125000 13 10 off` (frequency, SF, bandwidth, power in whole dBm as given to the chip, payload, low data rate optimisation `on` or `off`), then `node 4 20.0 10.0` for every NODE. A refused plan: exit code 1.

**`fwhost station FLASH`** reads `station.txt` and `plan.csv`: `station 3`, then the lines of `plan`. Missing or wrong: exit code 1.

**`fwhost stations PLAN [--seed N] [--ppm A,B,C,D] [--battery MV]`** plays the four stations with the real station code and a fake radio. PLAN is a file on the computer. `--seed` chooses all random numbers, `--ppm` how much too fast each clock runs, `--battery` the voltage (default 3700). Reads lines `US EVENT`, US in whole microseconds in rising order: `on N`, `off N`, `apart 1,2` (these hear only each other, the others too), `together`, `foreign HEX` and `damaged HEX` (at this moment every station that is not sending has received this frame, the second with a wrong checksum), `end`. A station hears a frame only when it listens during the whole frame and no other audible one overlaps it. Prints `US N HEX` for every frame: when it ended, the station, all its bytes. Limits, in periods: a station alone sends its first frame 1 to 10 after it was switched on; stations switched on one after the other are in step 30 after the last one and all send in every cycle 35 later; one that comes back to three others sends within 5, and 11 after its return all send in every cycle; after `together`, or when all are switched on at once, everything is in order within 600. Three stations without the fourth send in at least 90 % of the cycles, and each of them leaves out a turn now and then. In step means: cycles begin within 2 ms plus 1/10,000 of the period.

**`fwhost [--cut N] [--count] scan FLASH NAME [--ppm P] [--erase MS] [--program MS]`** is the receiver from power-up on, with the plan NAME chosen for a scan. `--ppm`: how much too fast its clock runs. `--erase`, `--program`: how long the chip stands still for one flash operation (default 0). Reads lines `US EVENT`, US in rising order from 0 (power-up):

- `frame HEX RSSI SNR`: a frame was completely received at that moment, with the raw numbers of the chip (`RssiPkt` 0 to 255, `SnrPkt` -128 to 127); `damaged HEX RSSI SNR`: the same with a wrong checksum. While the chip stands still only the time of the frame is noted; when a second frame ends before the first one was fetched, the first one is lost.
- `start`: the person begins the measurement shown. `skip direction`, `skip node`: skips the direction or the node shown, also while it is measured. `repeat N D`: shows this measurement, breaking off a running one; `start` begins it. `finish`: the scan is left. `off`: the power goes (exit code 3). A flash operation that is under way then is not done at all, and none happens afterwards; `--cut` is for operations done in part.

Events after `finish` are ignored. Prints `US WORD...` for what the person sees, US in the time of the events (not the receiver's own clock, which `--ppm` changes), at the moment it is shown:

- `fits K of M` once after power-up, the first line: M measurements are left, neither complete nor skipped; K of them fit into the flash for sure, and at least 0.6 times as many as really fit, minus 3. The largest plan with a full flash of recordings is ready within 20 s on the computer.
- `next N D`: to be measured now; after power-up, after every `done`, `skip` and `repeat` (also of the measurement that was just running), and only when marks and rows before it are safe in the flash.
- `waiting N D` after `start`; `begin N D` when the first cycle begins (the row of the start is safe then); `again N D` when the measurement begins anew by itself (then `begin` once more); `done N D` when all its rows are safe. Limits: `begin` comes within 5 ms of the border of a cycle (60 ms when the flash is slow) and is the next cycle after the start was stored: at most 3.2 periods after `start` (with 45 ms per erase at 207 ms, or 400 ms per erase at 4122 ms), 2.1 when nobody is heard; `done` at most 100 ms after the last cycle when the flash costs no time.
- `finished` when nothing is left, then one line `skipped N D` for every skipped measurement without a complete one, in the order of the plan. `repeat` still works, and after it all this is shown again.
- `full`: the measurement does not fit whole and is not started; also when a measurement that would have to begin again no longer fits (it is broken off), and when a mark of `skip` has no room. The measurement shown stays the same, no `next` follows. When not even the header of a new recording fits, power-up works, with `fits 0 of M`. `refused`: the event makes no sense now, e.g. `start` during a measurement or when the scan is finished.
- `closed` after `finish`. At the end of stdin the program ends like after `finish`, without printing it; only `failed` is shown then, if the flash fails.

An unusable plan: exit code 1. When the site has no recording yet, the new one is created at power-up, before `next`. New recordings are called `scan-001.csv` and so on, one above the highest number there is. Recordings are taken in the order of their numbers, files with other names before them, by name. A recording with CR LF or a byte order mark (changed by an editor on the computer) is no recording for the receiver, as the document says, though the program reads it.

The log of GitHub Actions shows a compile line for every `firmware/common/*.cpp`, `Compiling .pio/build/ENV/.../NAME.cpp.o`, in at least one environment.

### Stage 2
Texts after `error: ` are free unless given here. A press, as a frame, is noted with its time even while the chip stands still or calculates.

**`fwhost map FLASH NAME [--plan NAME] [--memory BYTES]`** loads and checks a map as before a walk. Prints `site 32a93ba7`, `map b180432f`, `cells NX NY`, `particles N`, `frames F`, `period MS`, `radio HZ SF BANDWIDTH PAYLOAD`, `refreshed yes` or `no`, `usable 1 2 3 4` (the usable stations only). Refused: exit code 1 and exactly `error: ` with the text from the table under "Duties when a map is loaded", e.g. `error: the map is damaged`, the checks in the order of that table. `--plan`: the plan in use, for the site id. `--memory` (default: enough for any map): what there is for particles, `count` and grids; needed are 66 N + 16 nx ny bytes, up to 1000 more may be asked for.

**`fwhost route FLASH NAME --site ID`** prints `points N` and `point 1 0.0 0.0` for each, as they stand in the file. Refused (exit code 1): what the document says, also more than 999 checkpoints, coordinates that are no numbers, CR LF and a byte order mark.

**`fwhost position MAPFILE [--seed N] [--numbers FILE] [--particles FILE] [--dump FILE]`** is the live position alone. MAPFILE lies on the computer. Reads one line per update, the mean RSSI of stations 1 to 4 in dBm, `-` for one not heard, and prints `X Y H` with at least 4 decimals: the position in m and the number of usable stations heard; `none H` when the position is no finite number.

- `--seed`: chooses the random numbers of the firmware's own generator.
- `--numbers`: takes them from a file instead, 32-bit floats, lowest byte first, `U()` and `Z()` in one row in the order in which the document draws them: step 0 for one particle after the other (x, y, direction, standing, speed only if it does not stand, turn, offset, half); in an update for one particle after the other the steps 1 to 3 (per step of dt: if it walks direction and speed; u; when a leg or stop ends part, then for a walking one the number compared with STAND_SHARE, then if it goes on tx, ty, speed; if it now walks x and y); in step 5 u, then for one particle after the other offset, half, turn. Every number is drawn only when it is used. Too few numbers: exit code 1.
- `--particles`: the particles instead of step 0, 16 floats each in the order of the table "What a particle holds"; their number replaces that of the map, and the first line is then not the first update. `--dump`: writes the particles after the last update in the same form.

With the same numbers every position agrees with the desktop program within 0.01 m.

**`fwhost [--cut N] [--count] walk FLASH [--map NAME] [--plan NAME] [--route NAME] [--seed N] [--ppm P] [--erase MS] [--program MS] [--calculate MS]`** is the receiver from power-up on, with map, plan and route chosen for a walk or refresh walk. At least one of `--map` and `--plan`; the map is used if there is one. `--seed`: walk number n of a session, counted from 1, draws the same random numbers as `position --seed N+n-1`. `--calculate`: how long the calculation of one update takes (default 0); meanwhile frames and presses are taken, and the flash is written. The rest as for `scan`. A file that is refused: exit code 1, nothing shown but the error, no new file. Reads lines `US EVENT`:

- `frame`, `damaged`, `off` as for `scan`. A frame counts only with the right site id, station 1 to 4 and the length of the payload.
- `start`: the person starts the walk. `next`, `same`, `skip`, `undo`: the four commands of the document. `finish`: ends the walk (or the waiting for cycle 0).
- After a walk has ended a new `start` begins the next one, with a new file; the receiver has kept the time of the cycles.

Prints `US WORD...`:

- `fits S` once after power-up, the first line: a walk of S seconds in which all four stations are heard in every cycle, with a live position per update when there is a map, and with up to 100 presses, fits for sure; at least 0.6 times as long as really fits, minus the time in which 12 kB are written. It is not limited to 24 hours.
- `waiting` after `start`. Cycle 0 is the next cycle that begins after the header is in the flash and a station of the site was heard since power-up: at most 2.2 periods after `start` if one was heard (or 1.2 s, if that is longer, for a slow flash). `begin` within 5 ms of the moment when it begins (60 ms when the flash is slow).
- `other site`: once per walk, when after `start` only frames of another site are heard and none of the right one since power-up; at most 5 periods after `start` or after the first such frame.
- `checkpoint N` (the next one) or `route finished`: with a route after `begin` and after every press. Before it `pressed N` (`next`, `same`), `skipped N`, `undone N` for what the press did. `next` and `skip` without a next checkpoint: only `route finished`.
- Every press is answered within 5 ms, also while a position is calculated; with a slow flash within 8 times `--erase` plus 100 ms.
- `refused`: a press before cycle 0 has begun, after the walk or without a route; `same` and `undo` when no press counts; `start` during a walk; `finish` without one.
- `position X Y H`: the numbers of the `live` row of the update, when it has been calculated: within 5 ms after its end plus `--calculate`; with a slow flash up to 8 times `--erase` plus 100 ms later. The limits hold as long as the calculation and the flash together take less than every update; an update is shorter when the counter jumps. Nothing when there is no such row.
- `saved` when `end` is in the flash. `too short` before it when not even the first update is over. `too short` and `closed` when cycle 0 had not begun; the file with only the header stays.
- `full`: after `start`, when there is no room for a header, one update and the end: nothing is started, no file. During a walk: the receiver ends it, then `saved`; every frame before the time of the `end` row is there.
- `time over` when 86,400,000 ms are reached, then `saved`.

The rows: a frame of cycle n has the time n · period + the place of its turn, in whole ms rounded down. A second frame of the same station in a cycle gets no row. A press has the time of the press, within 3 ms by the receiver's clock. Rows are safe in the flash as the document wants it, when the flash costs no time within 5 ms, with `--erase 45` within 250 ms after the end of the update. The same events, options and flash give the same file. At the end of stdin a walk under way ends as after `finish`, without printing it, except `failed`; one that `finish` has ended already still prints its last `position` and `saved`. The file of a walk appears only with its whole header, also after a power cut. Recordings are called `walk-001.csv` and so on, for walks and refresh walks alike, one above the highest number there is.

### Stage 3
**`fwhost [--cut N] [--count] receiver FLASH [--seed N] [--ppm P] [--erase MS] [--program MS] [--calculate MS] [--shots DIR]`** is the whole receiver from power-up on, as the person holds it. The options mean the same as for `scan` and `walk`; walk number n since power-up has the random numbers of `--seed` N+n-1. Reads lines `US EVENT`, US in rising order from 0 (power-up):

- `frame`, `damaged`, `off`, and for tests `break`: as for `scan`. After `break` every flash operation fails.
- `low B`, `high B`: the pin of button B (`up`, `middle`, `down`) changes its level; low is pressed, high at power-up unless an event at 0 says otherwise. A contact that bounces gives several of them. Like a frame, a change is noted with its time even while the chip stands still.
- `battery MV`: what the receiver measures at its own battery from now on (3900 at power-up).
- `connect`, `eject`, `suspend`, `resume`: the USB bus, as for `disk-session`. `copy NAME FILE`: the computer writes the file FILE of this computer (a path without spaces) to the visible disk as NAME (may have some); `delete NAME`. Without a visible disk: exit code 1.
- `shot NAME`: saves the picture as `DIR/NAME.ppm` (P6, 240 x 240) and its description `DIR/NAME.txt`, see below.
- `look`: prints `US look SCREEN`, what the screen shows now, and flushes stdout. Everything that has happened until then is printed before. So a program can look and then decide which button to press.

Prints `US screen SCREEN` whenever something on the screen has changed. SCREEN is every text on it with `|` between them. The first is the title, the second the voltage of the receiver (`3.90V`), wherever they stand in the top line, then all others from top to bottom and from left to right (so the time of a walk, in the top line too, is the third); the last three say what the buttons up, middle and down do now, `-` for nothing. The chosen line of a list stands in brackets, `[Scan]`; the brackets need not be drawn. A label with its number is one text, also when they are drawn in two sizes, one below the other: `node 51`. So is a station with its signal, `1 -71` or `4 silent`; with a weak battery `!` behind the signal, `1 -71 !` (never behind `silent`). A reason or another long text may be broken into lines, that is into several texts, between words. Fixed texts stand in the table with capital and small letters as there; `N`, `X` and so on are numbers. More texts may stand on a screen, but none that could be taken for one of the table. At the end of stdin the power goes off (exit code 0).

**Buttons.** A press begins with the first `low` after the pin was high for 20 ms or more, and has the time of that `low`; what follows within the bouncing changes nothing, and a press may be as short as 5 ms. A button that is low at power-up counts only after it was let go. Every press is answered on the screen within 100 ms; with a slow flash or right after power-up as `scan` and `walk` allow. A press acts on what the screen showed at its first contact, also when the receiver comes to it later: pressed when that button said `-`, it does nothing. Messages (below) ignore every press in the first second. Holding `up` or `down` repeats it in every list and in `REPEAT`, first after 500 ms, then faster and faster, in the first second of repeating 2 to 50 steps: all measurements of 40,000 nodes pass within 40 s; after letting go nothing moves any more. Only a step in a list repeats: the press that opened a menu does not move in it. The middle button never repeats. A list stops at its ends.

| Title | Texts | up | middle | down |
|---|---|---|---|---|
| `RECEIVER` | the list `Scan`, `Refresh walk`, `Walk`, `Information`; `free X.X MB` | `up` | `choose` | `down` |
| `WHICH PLAN?`, `WHICH MAP?`, `WHICH ROUTE?` | the list of the files, the last lines `no map` or `no route`, and `Back` | `up` | `choose` | `down` |
| `SCAN` before it begins | name of the site, `site ID`, `nodes N`, `left N`, `room for all` or `ROOM FOR N` | `back` | `start` | `other plan` if there are several |
| `SCAN` ready | `node N`, `direction D`, `x X.X`, `y Y.Y`, the four stations; the picture of the site with the arrow | `-` | `START measuring` | `menu` |
| `SCAN` started, before the first cycle | the same measurement, `GET READY` | `-` | `-` | `menu` |
| `SCAN` measuring | the same measurement, `STAND STILL`, `K of F` (the running cycle), from the second cycle on `silent S S` (stations without a frame in this measurement so far) or `all heard` | `-` | `-` | `menu` |
| `SCAN` finished | `ALL MEASURED`; `skipped N` when there are any, at most three `N direction D`, `and N more` | `-` | `-` | `menu` |
| `SCAN MENU` | the list `Skip direction`, `Skip whole node`, `Repeat`, `Go to next`, `Finish scan`, `Back`; `N direction D`; `left N` | `up` | `choose` | `down` |
| `REPEAT` | `node N`, `direction D`, and `done` (there is a complete one), `skipped` or `open` | `one back` | `repeat this` | `one forward` |
| `FINISH SCAN?` | `left N` | `no, go on` | `-` | `yes, finish` |
| `WALK`, `REFRESH WALK` before it begins | `site ID`, `map ID` or `NO MAP` (never on a refresh walk), `route N points` or `NO ROUTE`, `room for N h` (`room for N min` below 2 h, both rounded down), `OTHER PERIOD` | `back` | `start`, or `walk anyway` with `NO MAP`, `NO ROUTE` or `OTHER PERIOD` | `other files` if a list of files was shown on the way here (several of a kind, or after a refusal); `no map` or `no route` alone is no choice |
| `WALK`, `REFRESH` waiting for cycle 0 | `WAITING`, or `OTHER SITE` | `-` | `-` | `menu` |
| `WALK`, `REFRESH` running | the time `M:SS` or `H:MM:SS`; `next N`, `of N`, or `ROUTE FINISHED`; with a map `heard N`, `x X.X`, `y Y.Y` and the picture with the position, without one `x`, `y` of the next checkpoint; the four stations; for 3 s after a press `pressed N`, `skipped N` or `undone N` | `LEAVING N now` | `CHECKPOINT N` | `menu` |
| `WALK MENU` | the list `Skip checkpoint N`, `Undo press N`, `Finish walk`, `Back` | `up` | `choose` | `down` |
| `FINISH WALK?` | the time; with a route `N checkpoints left` | `no, go on` | `-` | `yes, finish` |
| `INFORMATION` | several pages: `nodes N`, `recordings N`, `free X.X MB`, site; `battery` of the stations, `1 3.92V` or `4 unknown` | `-` | `back` | `more` |
| `USB DISK` | `copy your files`, after a take-over `SAVED` or `NOT SAVED`, until the computer writes again; `kept NAME`; `an earlier copy`, `was not saved` on a disk that comes back after an interrupted copy, until the next `SAVED` | `-` | `-` | `-` |

**Messages** have `ok` on the middle button, `-` on the others and one of these texts, as the title or below another one: `NO PLAN`; `PLAN REFUSED`, `MAP REFUSED`, `ROUTE REFUSED` with the name of the file and the reason (of a map word for word that of the document); `SAVED` after a walk, with the name of the file, and `too short`, `MEMORY FULL`, `24 HOURS OVER` or `TOO SLOW` with it when that is why it ended, `no frames` when none was recorded; `NOTHING SAVED` for a walk ended before cycle 0; `MEMORY FULL` when a measurement or a walk has no room; `MEMORY FAILED`; `NO NEW FILE` when no number is left for a recording, with the file to rename; `BATTERY WEAK`; and, when the disk has gone, `SAVED` or `NOT SAVED`. `SAVING` (no button) may come before `SAVED`. After `ok` comes the main menu; after `BATTERY WEAK` the screen it covered; after `MEMORY FULL` during a scan the `SCAN` screen or the main menu; after a refused file as below. Another message that waits comes first, and in place of the main menu `USB DISK` when the cable is in.

- **Choosing files.** Plans, maps and routes are told by their first bytes, not by their names. `Scan` and `Refresh walk` need a plan, `Refresh walk` a route too, `Walk` a map and a route, or without a map a plan (with a map and several plans it asks for the plan too, because the map is checked against it). Is there exactly one of a kind, it is taken. Of several the person chooses, in the order plan, map, route; the last choice since power-up is offered first. A refused file stays refused until the person chooses another one: after `ok` comes the main menu, or the list when there is another choice (always for a map or route: `no map`, `no route`). A route must be of the site in use. The plan in use is the only plan, or the one chosen last since power-up; a map is checked against its site, and `OTHER PERIOD` warns when both have the same site and different periods. A name longer than 18 characters is shortened in the middle, and a character that is no ASCII is shown as `?`.
- **From the main menu to the main menu.** The recordings are opened when `SCAN`, `WALK` or `REFRESH WALK` appears before the beginning, and from then on the receiver hears the stations of that site, until it is back in the main menu. The signal of a station is that of its last frame, in whole dBm (halves to the weaker side), `silent` when that is more than 3 periods ago or none has come since the recordings were opened. During this time no disk appears; it does as soon as the main menu is back. While the disk is there, nothing but `USB DISK` is shown. When it has gone, by an eject or after 3 s of sleep, a message says `SAVED` or `NOT SAVED`.
- **Scan.** `Skip` concerns the measurement that the menu names, the one shown when it was opened. When it is over in the meantime, nothing is skipped. `Go to next` stands there only when another measurement than the next one is shown and none is running, also when none is left: then it leads to `ALL MEASURED`. After the last measurement the menu has only `Repeat`, `Finish scan`, `Back`. `REPEAT` begins at the measurement completed last (by the recordings, so also after a power-up), or at the first of the plan, and goes through the plan in its order; `repeat this` shows that measurement, ready to start, and breaks off a running one. A measurement goes on behind every menu.
- **Walks.** Receiving and recording go on behind every menu. A press on `CHECKPOINT N`, `LEAVING N now`, or a line of the menu has the time of its first contact in the file. Lines that make no sense now (nothing to undo, no next checkpoint) are not in the menu. The time on the screen is that since cycle 0, at most 1 s late.
- **Battery.** Below 3.50 V a device is weak, by the voltage in the last frame of a station. Each one is reported once since power-up with `receiver 3.44V` or `station 3 3.44V`, only over `RECEIVER`, `SCAN` before it begins or ready, and the walks before they begin; what comes up during a walk or measurement waits.
- **Same files.** With the same frames, options and commands at the same times the recordings are those of `fwhost scan` and `fwhost walk`; only the order of rows within one update may differ.
- **Speed.** From `start` or a list to the next screen at most 1 s on this computer, also with 40,000 nodes; reading a flash full of recordings may take longer, then a screen says `READING`.

**The description of a picture**, one line each: `text X Y SIZE RRGGBB TEXT`, the upper left corner, the size as for `setTextSize` of Adafruit GFX (at least 2) and the colour as in the picture, for every text on the screen, one per piece drawn (the small numbers of the stations inside the picture of the site belong to that picture and have no line). All texts are drawn with the built-in font of the library (`glcdfont.c` of version 1.13.0, which `setup.sh` puts into `firmware/.deps/`) and printable ASCII. Every character has a background of one colour, and its contrast is at least 4.5 (WCAG), except for `-`. With a picture of the site: `picture X0 Y0 X1 Y1`, the part of the screen it takes, `area X0 Y0 X1 Y1`, where the corners of the area lie (y of the site upwards, both directions in the same scale, the longer side at least 40 pixels), `dot RRGGBB`, the colour of the dot of the node or the position, which nothing else in the picture has, and before a measurement `arrow RRGGBB`, the same for the arrow, at least 12 pixels long, that begins at the dot and points where the person has to face.

### Stage 4
**`fwhost receiver ... --chips LOG`** is the receiver of stage 3 together with the drivers for the parts around it: radio (RadioLib), screen (Adafruit ST7789), buttons, battery and serial port. Played is what lies behind the pins: the SX1262, the ST7789, the battery. Events, options and output are the same as without `--chips`; transfers take their time. Additional rules:

- The first screen is there, whole, at most 1 s after power-up; before that `look` prints an empty SCREEN. An event at 0 holds from power-up, `battery` too.
- Drawing holds nothing up: a press is handled while the screen is still being drawn, and at most a fifth of the time goes into drawing, and a measurement begins with the same cycle as without `--chips`, so the recordings are the same as those of `fwhost scan` and `fwhost walk`.
- `frame` and `damaged` give the moment when the frame has ended. The chip receives it only when it has been listening since the frame began (its time on air before) with the settings of the plan or map in use, and raises DIO1 at that moment, for `damaged` with the interrupt for a wrong checksum too. The receiver listens at most 1 s after the screen before a scan or walk has appeared.
- `battery MV` is the true voltage of the cell; at GPIO1 half of it arrives. On the screen it stands at most 10 s later within 0.02 V. A dip of 100 ms does not make the battery weak, a voltage that stays below 3.45 V does within 60 s. A jitter of 10 mV up and down changes the screen at most every 5 s.
- `radio off`: from now on the chip does not answer (BUSY stays high, MISO low, DIO1 low), at power-up when it stands at 0. `radio on`: it works again, as after its own power-up. `radio restart`: it has lost all settings and waits in standby. After the last two the receiver listens again within 10 s. When the chip does not answer, the message `RADIO FAILED` comes (with `ok`, as `BATTERY WEAK` over the screens named there, once per failure, at most 5 s after the chip has gone or that screen has come); a mere restart needs no message. Buttons, files and recordings go on meanwhile.
- `serial HEX`: these bytes arrive at the serial port of the cable. Every answer is printed as `US serial HEX`, in one or more lines; with a flash that costs no time the last of them within 0.5 s, and the screen is right 0.2 s later. The protocol is that of stage 0. During `SCAN`, `WALK`, `REFRESH WALK` and before they begin nothing is changed (`error`), reading works. In the main menu files arrive and count at once: the free space on the screen, the plan for the next scan. While the USB disk is there, a `put` or `delete` first takes the disk over and lets it go; then the screen shows the main menu, or `SAVED` with `ok` before it.
- A map whose radio settings are impossible (SF not 7 to 12, a bandwidth that is not 125000, 250000 or 500000, a frequency outside 863 to 870 MHz, a payload below 10 bytes, a period that is no whole number of ms above 0 or shorter than four frames) is refused with `MAP REFUSED` and a reason of its own, by `fwhost map` too, after the checks of the document.

**`fwhost [--cut N] [--count] transmitter FLASH [--seed N] [--ppm P] [--erase MS] [--program MS] [--send-delay US] --chips LOG`** is a station from power-up on, in the same way. `--send-delay` (0 to 1000, default 300): from the end of the command SetTx to the first symbol; the program does not know it. Events: `frame`, `damaged`, `battery`, `radio ...`, `connect`, `copy NAME FILE`, `delete NAME`, `eject`, `suspend`, `resume`, `serial HEX`, `off`, as for the receiver. Prints `US sent HEX` when the last symbol of a frame has left the antenna, `US serial HEX`, and `US disk-on`, `US disk-off`, `US saved`, `US failed` as `disk-session`. At the end of stdin the power goes off (exit code 0). Limits:

- When it hears the three others in step, it sends in every cycle from the 8th period on, and from its third frame on every frame ends within 0.15 ms of its place (plus what its clock is off in one period); also while a computer copies files to it and they are saved with `--erase 45`, at the shortest period.
- 12 periods after `saved` with a new `plan.csv` or `station.txt` it sends in step with the stations of the new site, with its radio settings. Frames of the old plan end with `saved`.
- The light: as many blinks as its number, a pause at least 1.5 times as long as from blink to blink, again and again, blinks and pause together at most 4 s (a single blink at least every 3 s); steadily lit while the disk holds something unsaved; fast and evenly blinking, at least 3 times a second, while files are missing or wrong or could not be saved or the radio does not answer. Right within 5 s after every change. A station without good files or without radio does not send.
- `radio on` or `radio restart`: it sends again within 10 s plus 12 periods, and never with wrong settings.

**LOG** has one line for everything the program does at the pins, US as in the output, when it has ended, in the order in which it happened:

- `US bus radio HZ MODE SCK MISO MOSI NSS` and `US bus screen HZ MODE SCL SDA`: speed, SPI mode and pins (GPIO numbers), before the first transfer. The radio at most 16 MHz, the screen at most 40 MHz.
- `US radio OUT IN`: one transfer, NSS low to high: the bytes to the chip and those from it, as hex digits, equally many.
- `US pin N LEVEL`: an output pin has got another level, `0` or `1`; also its first level. The lines of a bus, NSS and DC may be left out.
- `US input N pullup` (or `none`): the program has made this pin an input. The buttons GPIO2, 3 and 4 need `pullup`; GPIO21 is never an output.
- `US command HEX` and `US data HEX`: bytes to the screen with DC (GPIO5) low and high; many may stand in one line.

At every begin of sending (SetTx) or listening (SetRx) the chip has, since its last reset by GPIO42, been given: packet type LoRa; the frequency within 100 Hz; SF, bandwidth, coding rate 4/5, low data rate optimisation as the document says; a preamble of 8, explicit header, the length of the payload (for listening at least that), checksum on, IQ not inverted; sync word 0x12 (registers 0x0740: 14 24); the image calibration for the band 863 to 870 MHz; the DC-DC regulator; DIO2 as antenna switch; the clock supply of 1.8 V at DIO3 with at most 20 ms to start; the interrupt for the end of a frame on DIO1; for sending also the amplifier settings for the power, either 04 07 00 01 with the power itself or those of the table of RadioLib for the SX1262. GPIO38 is high. Listening is without end (SetRx FF FF FF), without breaks (no 0x94, no 0xC5), and no carrier is ever sent (0xD1, 0xD2). Within 10 s after `radio on` or `radio restart` all this holds again; until then the settings do not count. A trap: RadioLib leaves the image calibration out when `begin` is called again on the same object.

**GitHub Actions:** the environments `transmitter`, `receiver` and `usb-disk` give the three images of the artifact; whatever is only for the emulator is not in it. The download that checks the artifact may be tried several times, with steps in between whose whole script is `sleep N`; no other step comes between upload and description. A step runs `firmware/tests/emulator.py`, which starts Espressif's QEMU (a pinned release, checked by its SHA-256) and prints to the log:

- `emulator image NAME.bin SECONDS STARTS FAULTS` for each of the three images of the artifact: for how long its main loop has run, by what the program itself tells (e.g. on UART0, whose output goes to no pin on the receiver once the screen has taken GPIO43), how often the boot loader started (1), how many faults (panic, watchdog, abort, stack overflow) were reported (0). SECONDS at least 30. The emulator has no ADC: every image that contains the driver of the ADC hangs in its calibration before `setup`, and every conversion (`adc_oneshot_hal_convert`) hangs too. `emulator.py` may step over these two functions in a copy of the image, or the program sets a limit to it; it then says so in the log.
- For builds of `transmitter` and `receiver` with the real tasks, flash and memory, but played radio, screen, buttons and battery:
  - `emulator file DEVICE NAME OFFSET BASE64` for every file in the flash at the end, in parts of at most 3000 bytes;
  - `emulator sent HEX` for every frame of the station;
  - `emulator stack DEVICE TASK FREE`: the bytes of its stack that each task of the program has never used, at least 800;
  - `emulator memory DEVICE FREE`: the least free internal memory so far, at least 30,000 bytes;
  - `emulator end DEVICE STARTS FAULTS`: 1 and 0.
- The receiver holds `plan.csv` of the site "emulator" of the program (10 x 10 m, spacing 10 m, 5 frames per direction, sub-band 869.4-869.65, 250 kHz, the rest as by default), a map of it (the only file of its kind) and a route. It does, by its buttons, a complete scan, in which at least 98 % of the frames are recorded, then one walk with map and route of at least 10 updates and 2 checkpoints, ended by `Finish walk`. The station has the same plan, the played radio brings it the frames of the three others in step, and it sends at least 50 frames, hardly a cycle left out (at most 1 in 11).

### Stage 5
**The trials** `radio-trial`, `screen-trial` and `buttons-trial` use the drivers and pins of the devices, need no other part than their own, and never touch the partition `files`. Each talks through the serial port of the USB cable and understands words that end with Enter (CR, LF or both): `log` shows all lines since the start again (at least the last 100), each trial has more. Lines are plain ASCII. On the board each begins with its time.

`fwhost radio-trial|screen-trial|buttons-trial [options] --chips LOG` plays them, with events on stdin and the LOG as in stage 4; exit code 0 after `off` or the end of stdin (`transmitter` ends with 3 after `off`). Events for all: `serial HEX`, `off`. The program prints `US text LINE` for every line, without the time that stands before it on the board, and for the radio `US sent HEX` as `transmitter`. The first line is `start: ` and the reason for the start.

**New faults of the played radio**, as events for the radio trial, `transmitter ... --chips` and `receiver ... --chips`, allowed at 0:
- `clock MV`: from now on the oscillator needs at least this supply at DIO3 (at the beginning 1700). With less it does not start: the chip answers, but reports it in its device errors (command 0x17, bit 5) after a calibration and after SetTx or SetRx, and goes back to standby instead of sending or listening; as long as it is so, the status byte of the following transfers says "command failed" (bits 3 to 1 = 5) until the next command that succeeds. With `clock 5000` it never runs.
- As with the real chip, bit 5 of the errors stands after every reset and power-up too, because DIO3 gives no supply then, and stays until the errors are cleared (0x07), also when the clock is good. So a program has to clear them before it judges. After every reset the devices and the radio trial read them (0x17) once before they clear them, as RadioLib does by itself.
- These two are what RadioLib 7.8.1 expects of the chip (SX126x.cpp, `begin` and `setTCXO`); no real chip has been asked.
- `dio1 off`, `dio1 on`: the wire of DIO1 is broken (always low), or whole again.

**Radio trial.** `[--seed N] [--ppm P] [--send-delay US] [--late US]`, further events `frame HEX RSSI SNR` (it arrives with the settings and spreading factor the program uses then), `radio off`, `radio on`, `radio restart` as in stage 4. `--late` (0 to 100000, default 0): so much later than its last symbol the chip tells that a frame has arrived; the end of its own frames it tells at once. 869.525 MHz, 125 kHz, SF 9, 14 dBm, frames of 10 bytes of its own format, the rest as in the devices.
- It begins by itself, and again after the word `again`, and ends at most 15 s later. Lines: `chip: ok` or `chip: no answer`; `clock 1.8 V: ok` or `clock 1.8 V: FAILED...`, the same for `3.0 V`, both always tried when the chip answers, 1.8 V first, by a calibration or by listening or sending with that supply; `end of sending: ok` or `end of sending: FAILED...`; `send delay: N us`, from the command to the first symbol, within 50 us; last `RESULT: ok` or `RESULT: FAILED, ` and what is wrong. A test that makes no sense after a fault may be left out. If the clock runs only with 3.0 V while `CLOCK_SUPPLY` is 1.8, `RESULT: FAILED, ` says so and names `3.0 V`. `RESULT: ok` means that everything works with the voltage `CLOCK_SUPPLY`; the other one is only told.
- After `RESULT: ok` it listens, with `CLOCK_SUPPLY`, and the green light is lit; after `RESULT: FAILED` the light blinks fast, as in a station.
- Every board that listens answers a question of another one. `ping` sends 10 questions, one every 10 to 12 times their time on air, and tells for each `ping N: here R dBm, S dB, there R dBm, S dB` (`here`: the answer as this board received it, `there`: the question as the other one did; R whole and rounded down, S with one decimal) or `ping N: no answer`, and at the end `PING: N of 10 answered, a frame is told L us late`, without the last part when none was answered. L is half of the round trip less everything known, within 100 us: so much later than its true end a frame is told. Text and times of the questions do not depend on whether answers come. For that an answer leaves at a fixed time after the question was told.
- `sf 7` to `sf 12` changes the spreading factor, until the power goes off. Both boards need the same.
- A test sends at most 3 frames. Otherwise a board sends only questions and answers.

**Screen trial.** Shows six pictures, again and again, and tells when one is whole, 3 to 8 s after the one before: `picture N NAME, T ms` (T: how long drawing it took). The first is whole at most 1.5 s after power-up. As the person sees it, 240 x 240, dots counted from 0:
1. `edges`: black, a white line 1 dot wide all around at the outermost dots, black inside of it; squares of 40 x 40 dots at 10 to 49 or 190 to 229: upper left red, upper right green, lower left blue, lower right yellow; a white arrow up in rows 60 to 139 and columns 60 to 179, where nothing else is: at least 40 rows high, every row one piece, the middle of the screen in its middle within a dot; its tip on top at most 9 dots wide, its widest row at least 40 dots wide and in the upper half of its height, its lowest row at most half as wide as that. Below it the word `up` in white on black, in the built-in font at size 3, its upper left corner at column 103, row 148.
2. to 5. `red`, `green`, `blue`, `white`: the whole screen in that full colour (565: F800, 07E0, 001F, FFFF).
6. `dots`: every second dot white, the others black, like a chessboard.

`rotation 0` to `rotation 3` turns the picture so many times by 90 degrees to the right as against `rotation 0`, and begins again with picture 1, which is whole at most 0.5 s after the word. It begins with `SCREEN_ROTATION`, the constant in `common/pins.h` that the receiver uses. Bus and pins as in stage 4.

**Buttons trial.** Events `low B`, `high B`, `battery MV` as in stage 4. Lines:
- `up pressed` (`middle`, `down`) at most 100 ms after the first contact; `up released after N ms, C changes` at most 200 ms after letting go: N from the first contact to the last change, within 2 ms; C counts every change of the pin during that press, bounces included, so 2 for a clean one.
- `up is held down since the start` within 4 s, when that is so; it counts as pressed only after it was let go.
- `RESULT: ok`, once, as soon as each of the three was pressed and let go.
- `battery V.VV V`, the voltage of the cell, within 8 s of the start, then after a change of at least 0.02 V, at most every 5 s.
- The green light is lit while any button is pressed: at most 100 ms after the first contact, dark at most 200 ms after letting go. A button that is down since the start does not light it.

**Station and receiver with a radio that cannot work.** A station whose chip answers but does not get its frames away or does not tell their end (`clock 3000`, `dio1 off`) blinks fast at most 10 s plus 12 periods later and as long as that lasts; at most so long after the repair it sends and blinks its number again. The receiver shows `RADIO FAILED` when its clock stands still: at most 10 s after power-up in the main menu, or otherwise at most 10 s after the screen before a scan or walk has come. A chip that restarts every 15 s is no fault for the light, and neither is a station that hears no other one. The played chip behaves here as described under "New faults".

**Images.** The artifact and the emulator run have also `radio-trial.bin`, `screen-trial.bin` and `buttons-trial.bin`, from environments of these names; everything said under stage 4 about the three images holds for all six.

**`firmware/README.md`** holds in tables: every image in backticks in the first column and what it is for; the wiring, a row for each of `SCL`, `SDA`, `RES`, `DC`, `up`, `middle`, `down`, `battery` with the name on the XIAO (`D7`) and `GPIO44` in columns of their own; the licences. It explains, each in backticks:
- these messages of the receiver: `RADIO FAILED`, `MEMORY FAILED`, `MEMORY FULL`, `BATTERY WEAK`, `NOT SAVED`, `NOTHING SAVED`, `NO NEW FILE`, `OTHER SITE`, `OTHER PERIOD`, `PLAN REFUSED`, `MAP REFUSED`, `ROUTE REFUSED`, `NO PLAN`, `NO MAP`, `NO ROUTE`, `NO DISK`, `TOO SLOW`, `24 HOURS OVER`, `READING`, `SAVING`, `PLEASE WAIT`, `STAND STILL`, `GET READY`;
- the words for the trials: `log`, `again`, `ping`, `sf 7` (to 12), `rotation 1` (0 to 3);
- the answers `RESULT: ok`, `RESULT: FAILED`, `chip: no answer`, `clock 1.8 V: FAILED`, `end of sending: FAILED`, `no answer`, `is held down since the start`;
- what to do when the picture is turned or the clock needs 3.0 V: `SCREEN_ROTATION` and `CLOCK_SUPPLY`, two constants. In `common/pins.h` stand the lines `constexpr int SCREEN_ROTATION = 0;` (0 to 3) and `constexpr float CLOCK_SUPPLY = 1.8;` (or 3.0), each once and exactly so, with or without a comment behind it. Receiver, stations, trials and all tests in `firmware/tests` follow them, so a change of such a line alone gives new images in GitHub Actions. `rotation N` in the screen trial counts from 0, whatever the constant says, so the N that looks right is the new value.

It also mentions `station.txt.txt` (endings hidden by Windows), `plan.csv`, `map.bin`, `route.csv`, the antenna (never send without it), `bringup/serial_files.py`, and the command `esptool.exe --chip esp32s3 --port COM5 write-flash 0x0 NAME.bin`. Links, also to titles, lead to something that exists.

### Images
**GitHub Actions:** `.github/workflows/firmware.yml` runs on every push: `pytest firmware/tests` (its closing line `N passed in ...` stands in the log), then the images. `firmware/platformio.ini` pins the platform by its release address; every line of `lib_deps` ends with `#` and a commit (40 digits) or a version tag. `firmware/partitions.csv` has one app partition and the data partition `files`. The artifact `firmware-images` holds one merged image per environment, to be flashed at address 0, here `usb-disk.bin`. It holds boot loader, partition table and app and ends before the partition `files`, so flashing keeps the files. The log tells what was uploaded (both the upload and the download print the digest of the artifact, no other step comes between except a repeated download and a `sleep`, the script of the describing step is fixed, see below, and the word `uploaded` appears nowhere else in the workflow): right after `actions/upload-artifact` (with `path: images/`) the job fetches the artifact `firmware-images` with `actions/download-artifact` into the fresh folder `uploaded`, and the next step, "Describe the images", prints facts about each file in `uploaded/`: `image NAME SIZE`, and `bytes NAME OFFSET HEX` for 16 bytes at 0, 3072 at 32768 (the partition table) and 16 at 65536 (the app).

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
