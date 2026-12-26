# Firmware

Programs for the real devices: a Seeed Studio XIAO ESP32S3 with a Wio-SX1262 radio board. There are three images:

| Image | For |
|---|---|
| `transmitter.bin` | the four stations, the same for all |
| `receiver.bin` | the receiver with its screen and three buttons |
| `usb-disk.bin` | a trial: does the board work as a USB disk with your computer? |

**Nobody has tried any of them on a real board yet.** Begin with `usb-disk`. It needs no radio, screen or buttons, only the XIAO and a USB cable that carries data. The rest of this page is about it.

- [Download](#download)
- [Flash it on Windows](#flash-it-on-windows)
- [See what it does](#see-what-it-does)
- [What to try](#what-to-try)
- [Rules for use](#rules-for-use)
- [Versions and licences](#versions-and-licences)
- [For developers](#for-developers)

## Download

1. Sign in to GitHub. Without that, the download is not offered.
2. On the page of this project open **Actions**, on the left **Firmware**, and then the newest run with a green tick.
3. At the bottom, under **Artifacts**, click **firmware-images**. GitHub deletes it after 90 days at the latest.
4. Unpack the ZIP file, for example into `C:\lora`. It contains `transmitter.bin`, `receiver.bin` and `usb-disk.bin`. **Keep these files**, also when everything works: with them you can flash the boards again at any time, also after GitHub has deleted them.

If the image is no longer there, a new one has to be made. That takes a few minutes; then begin again with step 2.

- Once `firmware/` is on the branch `main`: open **Actions**, **Firmware**, click **Run workflow** above the list of runs, leave the branch `main` and click the green **Run workflow**.
- Before that, GitHub does not show this button. A new image is then made only by a push to GitHub, on any branch. Ask whoever writes the code for one, for example Claude in a session of this project; an empty commit is enough.

## Flash it on Windows

You need `esptool`, a program by the maker of the chip. It does not have to be installed.

1. Download [esptool-v5.6.0-windows-amd64.zip](https://github.com/espressif/esptool/releases/download/v5.6.0/esptool-v5.6.0-windows-amd64.zip), unpack it and copy `esptool.exe` into the folder with `usb-disk.bin`.
2. Get the board ready to be flashed: unplug it (also a battery), hold its small button **B** (BOOT), plug in the USB cable, and let go of the button after a second.
3. Find its port: right-click the Start button, choose **Device Manager** and open **Ports (COM & LPT)**. The new entry is the board, for example `USB Serial Device (COM5)`. If you are not sure which one it is, unplug the board and see which one goes, then repeat step 2.
4. Open the folder in the Explorer, type `cmd` in the address bar and press Enter. Type this, with your number instead of 5:

   ```
   esptool.exe --chip esp32s3 --port COM5 write-flash 0x0 usb-disk.bin
   ```

   Near the end it must say `Hash of data verified.`
5. Unplug the board and plug it in again, this time without holding a button.

To flash a newer image, do the same again; the files on the board stay. If `esptool` cannot connect, repeat step 2: the board has to be started with the button held each time.

**If neither a disk nor a port appears** within half a minute after step 5:

1. Try another cable, one with which you have already copied files from a phone or a camera: many cables only charge. Plug it straight into the computer, not into a hub, and try another socket.
2. Unplug the board and do step 2, with the button **B** held. This port comes from the chip itself, not from the program.
   - If a port appears now, cable and board are good. Flash `usb-disk.bin` again; the files on the board stay.
   - If none appears here either, try another computer, then another board.

The first start prepares the part of the flash that is for files. **If another program with its own files was on the board before, they are lost.**

## See what it does

**Text.** The running program has a serial port too, often with **another COM number** than for flashing: look it up again in the Device Manager. Any terminal program will do. With the Python of the main program: open a terminal and prepare it with steps 1 and 2 of [In the terminal](../README.md#in-the-terminal), then type, with your number:

```
python -m pip install pyserial==3.5
python -m serial.tools.miniterm COM6 115200
```

It first shows what has happened since the start. Every line begins with the seconds since then. Close it with Ctrl and `]`, or close the window. Type a word and press Enter:

| Word | What it does |
|---|---|
| `start`, `finish` | begins and ends a pretended measurement, which writes ten rows per second into a new `scan-001.csv`, `scan-002.csv`, … The button **B** does the same |
| `state` | faults, memory and the files in the flash |
| `log` | the last 100 lines again |
| `format` | deletes all files; works only when they cannot be read |

When the cable is pulled, the terminal loses the port and must be started again. With a battery you can then still read the last 100 lines. **Without a battery the board forgets its text when you unplug it.**

**The green light** of the radio board, if it is there:

| Light | Meaning |
|---|---|
| one flash, pause | the disk is visible, everything on it is saved |
| on all the time | something is being saved, or will be in a few seconds: **do not pull the cable** |
| two flashes, pause | there is no disk, ready for a measurement |
| three flashes, pause | the pretended measurement is running |
| quick flicker | a fault, or the last change could not be saved: read the text |

## What to try

Please write down for each point whether it was as described. If not, copy the text of the terminal, and note the version of Windows. Use copies of files, nothing that exists only once.

Points 4 to 7: the terminal may lose the port as soon as you eject, so that you cannot read `SAVED`. Unplug when the green light gives two flashes and a pause; if there is no such light, after 10 seconds. With a battery the lines are there after plugging in again; without one they are lost, and only the files on the disk show whether it was saved.

| | Do this | This should happen | Write down |
|---|---|---|---|
| 1 | Open the terminal and type `state` | No line with `FAULT`; `PSRAM: 8388608 bytes`; about 7,000,000 bytes for files | the whole text |
| 2 | Look into the Explorer | A new disk of about 7 MB. The text says `DISK VISIBLE` | seconds from plugging in until the disk appears |
| 3 | Copy a small file onto the disk and wait | After 5 seconds `SAVED`; the disk stays | the milliseconds behind `SAVED` |
| 4 | Right-click the disk, **Eject** | The disk goes and does not come back; `Computer: has ejected the disk`, `SAVED` | |
| 5 | Unplug, plug in again | The file is still there | |
| 6 | Click **Safely remove hardware** near the clock instead | The same as with **Eject**. It is not certain that Windows tells the board | which lines appear |
| 7 | Delete the file on the disk, then **Eject**, unplug, plug in | The file is gone | |
| 8 | Delete a file and pull the cable without **Eject** | The file is there again: files are deleted only after **Eject** | |
| 9 | Copy about 5 MB at once, some of it in many small files. While it is being saved, copy one more file | Everything arrives, Windows shows no error | the milliseconds behind `SAVED`; how long Windows seemed to hang |
| 10 | *With a battery on the board:* copy a file and pull the cable after 2 seconds, plug in again after 20 | `Computer: silent`, 3 seconds later `SAVED`; the file is there | |
| 11 | Pull the cable in the middle of a large copy | With a battery `NOT SAVED: the computer was still copying`. The older files are unharmed | |
| 12 | With the disk visible, let the computer sleep for a minute, then wake it | The disk is there again with all files. The computer must not wake up by itself | whether it woke up; which lines appear |
| 13 | Leave the disk alone for 10 minutes with the computer on | Nothing. The disk must not go and come back | any line `Computer: silent` |
| 14 | Type `start` while the disk is visible | `REFUSED` | |
| 15 | **Eject**, type `start`, wait a minute, type `finish`, unplug, plug in | The disk stays away while it measures. Afterwards there is a new `scan-….csv` with about 600 rows | the number behind `the slowest took` |
| 16 | *With a battery:* start with the button **B** without a cable, plug the cable in, wait, press **B** again | The disk appears only after the end of the measurement | |
| 17 | Close the terminal. Use the serial tool below ten times in a row, `list`, `get` and `put` mixed | It works each time, and the board does not restart | any error message |
| 18 | Finally type `state` | | the line `Memory` |

The serial tool copies files when the USB disk does not work. Open [`bringup/serial_files.py`](bringup/serial_files.py) on GitHub, click **Download raw file** (the arrow at the top right of the text) and put the file into `C:\lora`. Its description is at its top. In a terminal prepared as above, with pyserial installed:

```
python C:\lora\serial_files.py --port COM6 list
python C:\lora\serial_files.py --port COM6 get scan-001.csv --to C:\lora
python C:\lora\serial_files.py --port COM6 put C:\lora\plan.csv
python C:\lora\serial_files.py --port COM6 delete plan.csv
```

For the trial you can `put` any file, for example a copy of a photo. Later it will be the files the devices need, like the `plan.csv` that the main program writes with `field plan`. `put` replaces a file of the same name, but never a recording. `delete` takes the name as `list` shows it, without a folder, and deletes at once, also a recording: `get` it first.

Write out the name of each file: Windows does not expand `*.csv`. `put` and `delete` make the USB disk go; it comes back when you unplug the board and plug it in again.

## Rules for use

- Put files directly on the disk. Those in folders are not taken over.
- Pull the cable only after `SAVED`, better after **Eject**.
- Files you delete on the disk are deleted in the flash only by **Eject**.
- Recordings (`scan-….csv`) cannot be changed on the disk; the board keeps its own and says `NOT TAKEN OVER`. If copying one **onto** the disk broke off, delete the half one before you copy it again.
- A recording in the recycle bin of the disk, or moved into a folder there, does not count as deleted. Empty the bin before **Eject**.
- **Never format the disk.** Followed by **Eject**, that deletes all recordings, also with a quick format.

## Versions and licences

Everything has a fixed version, with one exception: PlatformIO takes its build tool `tool-scons` from its own registry, the newest one of a range (`~4.41101.0`). It is not part of the image.

| Part | Version | Licence |
|---|---|---|
| [pioarduino platform](https://github.com/pioarduino/platform-espressif32), which brings the compiler, the Arduino core, ESP-IDF, TinyUSB and FatFs | 55.03.313 | Apache-2.0 |
| [Arduino core for ESP32](https://github.com/espressif/arduino-esp32) | 3.3.13 | LGPL-2.1-or-later |
| [ESP-IDF](https://github.com/espressif/esp-idf) | 5.5.6 (`a45de8ccca1`) | Apache-2.0 |
| [TinyUSB](https://github.com/hathach/tinyusb) | `ad7c83db8` | MIT |
| [littlefs](https://github.com/littlefs-project/littlefs), not the copy of the Arduino core | 2.11.3 with [one change](common/littlefs/README.md) | BSD-3-Clause |
| [Adafruit GFX Library](https://github.com/adafruit/Adafruit-GFX-Library), which draws the screens; only in the image `receiver` | 1.13.0 (`85ce269b2`) | BSD-2-Clause |
| [Adafruit ST7735 and ST7789 Library](https://github.com/adafruit/Adafruit-ST7735-Library), which sends them to the display; only in the image `receiver` | 1.12.0 (`d568339f9`) | MIT |
| [Adafruit BusIO](https://github.com/adafruit/Adafruit_BusIO), which Adafruit GFX needs; only in the image `receiver` | 1.17.4 (`3b8364267`) | MIT |
| [RadioLib](https://github.com/jgromes/RadioLib), which talks to the radio chip; in the images `transmitter` and `receiver` | 7.8.1 (`2325a38a8`) | MIT |
| [FatFs](http://elm-chan.org/fsw/ff/) by ChaN, changed by Espressif | R0.15 | its own, like BSD with one clause |

The library of the display also names the libraries seesaw and SD, for other displays. They are neither fetched nor compiled: empty ones in `stubs/` take their place.

Only used as tools, not part of the image: [PlatformIO Core](https://github.com/platformio/platformio-core) 6.2.0 (Apache-2.0), [esptool](https://github.com/espressif/esptool) 5.6.0 (GPL-2.0-or-later), [pyserial](https://github.com/pyserial/pyserial) 3.5 (BSD-3-Clause), [QEMU of Espressif](https://github.com/espressif/qemu) esp-develop-9.2.2-20261109 (GPL-2.0).

## For developers

`sh firmware/tests/setup.sh` and `.venv/bin/python -m pytest -q firmware/tests` run the tests on Debian or Ubuntu, without a board. With PlatformIO Core 6.2.0, `pio pkg install -d firmware --no-save -l file://stubs/SD -l file://stubs/seesaw` and then `pio run -d firmware` compile. Without the first command PlatformIO would take the newest SD library from its registry and compile it; it is needed again when `firmware/.pio` was deleted. The merged images are `firmware/.pio/build/NAME/firmware.factory.bin`.

- `common/`: what all programs share; `common/board/` needs the board, the rest also runs in the tests. `common/receiver/` is what the person sees on the receiver and what its buttons do, without the hardware: `layout.*` puts a screen in its place, `draw.*` paints it with Adafruit GFX. `radio.*` is the driver of the radio chip for stations and receiver, `station_device.*` and `station_radio.*` are the whole station, `receiver/receiver_device.*` with `receiver_radio.*`, `receiver_flash.*` and `screen_painter.*` the whole receiver. They reach pins, bus and clock only through `hardware.h`, the display through its library. `common/littlefs/` is littlefs with a change that keeps files from being overwritten: do not replace it without reading its README
- `PYTHONPATH=. .venv/bin/python firmware/tests/draw_screens.py --out DIR` draws all kinds of screens of the receiver into `DIR/sheet.png`
- `firmware/docs/receiver-screens.png` is such a sheet; draw it again when a screen changes
- `transmitter/`, `receiver/`: the programs for the board. They bring together the device from `common/`, the real parts from `common/board/` and the tasks. A task never waits for another one: it looks at least every 10 ms what there is to do. The task of the radio has the highest priority, then come files and logic, display, and the calculation of the positions of a walk. A task that hangs for 30 s restarts the device, and so does a failed assertion, for example of littlefs; the files are then as after a power cut. When the flash is full of recordings, reading it at power-up takes seconds: meanwhile the receiver shows `READING`, and the light of a station stays dark. Every 5 s a line on UART0 tells that the program is alive, and how much memory and stack are left, see `common/board/tasks.h`
- `tests/emulator.py` starts the images in Espressif's emulator of the chip, as the last step of the images in GitHub Actions. That shows that memory, tasks and drivers begin and go on, not that radio, display, battery or USB work. A second job there runs it with `--devices`: the whole station and the whole receiver from `tests/chip/`, with the tasks, the flash and the memory of the chip, but a played radio chip, buttons and battery. The station sends, and a played person does a scan and a walk; `tests/whole_devices.py` says what must come out. The programs for that, `pio run -d firmware -e transmitter-emulator -e receiver-emulator`, are not for a board. The emulator needs the packages `libslirp0 libpixman-1-0 libgcrypt20 libsdl2-2.0-0`
- `bringup/`: the trial program and the serial tool
- `tests/`: the tests, in Python. `tests/build_host.py --out DIR` compiles `tests/host/` together with `common/` for the computer, with a simulated flash, radio, display and USB. `fwhost transmitter FLASH --chips LOG` plays a whole station with its radio chip and writes down everything that happens at its pins; `fwhost receiver FLASH --chips LOG` does the same with the receiver, its display, buttons, battery and serial port. `tests/old-data/` holds the flash of older versions, which newer ones must be able to read
- `stubs/`: empty libraries in place of two that nothing here uses, see `platformio.ini`
- `partitions.csv`: 1.25 MB for the program, 6.7 MB for files. All programs must keep it, so that the files survive a change of the program
- The disk is announced when the program starts, in the constructor of `UsbDriver`. The class `USBMSC` of the Arduino core must not be used beside it
- GPIO21, the yellow light of the XIAO, must never be an output: a button of the radio board connects it to ground
