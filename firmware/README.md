# Firmware

Firmware is the program that runs on a board. This folder holds the programs for five boards of the type Seeed Studio XIAO ESP32S3, each with a Wio-SX1262 radio board: four stations and one receiver. This page leads from the parts to the first scan. You need a computer with Windows, and you do not have to know anything about programming.

A file that is written onto a board as a whole is called an **image**. There are six:

| Image | For |
|---|---|
| `usb-disk.bin` | a trial: does the board work as a USB disk with your computer? |
| `radio-trial.bin` | a trial: does the radio work, and do two boards hear each other? |
| `screen-trial.bin` | a trial: is the screen connected rightly, and which way up is the picture? |
| `buttons-trial.bin` | a trial: the three buttons and the battery voltage |
| `transmitter.bin` | the four stations, the same image for all |
| `receiver.bin` | the receiver with its screen and three buttons |

**Nobody has tried any of them on a real board yet.** They were only tested on a computer, with played parts. So begin with the trials, in the order of this page. Each tries one part alone, and what goes wrong is easier to find. Write down what you see, also when all is well.

What the receiver shows on its screen:

![Six screens of the receiver: the main menu, a scan before, during and after measuring, a walk with the position on the map, and files saved over USB](docs/receiver-main-screens.png)

The program of the receiver has drawn these pictures on a computer, with made-up signals. They are no photos of a real screen. [All kinds of screens](docs/receiver-screens.png)

1. [Wiring](#wiring)
2. [Download the images](#download-the-images)
3. [Flash a board](#flash-a-board)
4. [Read what a board says](#read-what-a-board-says)
5. [The first start](#the-first-start): the trials, the stations, the receiver, the first scan
6. [Change a setting](#change-a-setting), if a trial says so

To look things up: [Files on the devices](#files-on-the-devices), [The light of a station](#the-light-of-a-station), [The receiver](#the-receiver), [Versions and licences](#versions-and-licences), [For developers](#for-developers)

## Wiring

For steps 1 to 3 of the first start you need no wires, only the XIAO, the radio board, its antenna and a USB cable that carries data.

**Before you press on, wire or solder anything, pull out the USB cable and the plug of the battery.**

**The radio board** is joined to the XIAO by the small connector between the two. Press them together all the way. It needs no wires.

**The antenna goes on the radio board before the board gets power, always.** The radio trial and the stations send by themselves a few seconds after the start, and sending without an antenna can destroy the radio chip. Take the 868 MHz antenna and the connector on the radio board. The one on the XIAO is for Wi-Fi, which is not used.

**The wires:**

| Part | Name on the XIAO | Pin of the chip | How | Devices |
|---|---|---|---|---|
| battery + | `BAT+`, a pad on the underside | | through the switch | all five |
| battery - | `BAT-`, the pad beside it | | direct | all five |
| capacitor 470 µF | between `BAT+` and `BAT-` | | its plus to `BAT+` | all five |
| red light, always lit | `3V3` | | `3V3`, 330 ohm, long leg of the light; its short leg to ground | all five |
| battery voltage | `D0` | GPIO1 | from the middle of the divider: 330 ohm to `BAT+`, 330 ohm to ground, so that half of the voltage arrives | all five |
| button up | `D1` | GPIO2 | through 220 ohm to ground | receiver |
| button middle | `D2` | GPIO3 | through 220 ohm to ground | receiver |
| button down | `D3` | GPIO4 | through 220 ohm to ground | receiver |
| screen `DC` | `D4` | GPIO5 | direct | receiver |
| screen `RES` | `D5` | GPIO6 | direct | receiver |
| screen `SDA` | `D6` | GPIO43 | direct | receiver |
| screen `SCL` | `D7` | GPIO44 | direct | receiver |
| screen `VCC` and `BLK` | `3V3` | | direct | receiver |
| screen `GND` | `GND` | | direct | receiver |

- Ground is the pin `GND`. `BAT-` is joined to it on the board.
- The battery is one LiPo cell (3.7 V, full 4.2 V). Check with a multimeter which wire of its plug is plus: that differs between makers, and the wrong way round destroys the board.
- `BAT+` in this table is the side of the switch that belongs to the XIAO, so the divider takes current only while the device is on: about 6 mA. The battery charges over the USB cable, but **only while the switch is on**.
- Before you connect `D0`, switch the battery on and measure the middle of the divider with a multimeter: it must have half of the battery voltage, never more than 2.1 V. Then take the battery off again.
- The screen is an ST7789 with 240 x 240 dots and without a pin CS. `BLK` is its backlight, which is always on.
- Leave `D8`, `D9` and `D10` free: the radio board uses them.

## Download the images

1. Sign in to GitHub. Without that, the download is not offered.
2. On the page of this project open **Actions**, on the left **Firmware**, and then the newest run with a green tick.
3. At the bottom, under **Artifacts**, click **firmware-images**. GitHub deletes it after 90 days at the latest.
4. Unpack the ZIP file, for example into `C:\lora`. It contains the six images. **Keep these files**, also when everything works: with them you can flash the boards again at any time.

If the images are no longer there, new ones have to be made. That takes about a quarter of an hour; then begin again with point 2.

- Once `firmware/` is on `main`, the main branch (version) of the project: open **Actions**, **Firmware**, click **Run workflow** above the list of runs, leave the branch `main` and click the green **Run workflow**.
- Before that, GitHub does not show this button. New images are then made only by a push, that is by any change that is sent to GitHub. Ask whoever writes the code for one; an empty commit is enough.

## Flash a board

To flash means to write an image onto a board. You need `esptool`, a program by the maker of the chip. It does not have to be installed.

1. Only the first time: download [esptool-v5.6.0-windows-amd64.zip](https://github.com/espressif/esptool/releases/download/v5.6.0/esptool-v5.6.0-windows-amd64.zip), unpack it and copy `esptool.exe` into the folder with the images.
2. Get the board ready: unplug it and switch its battery off, hold its small button **B** (BOOT), plug in the USB cable, and let go of the button after a second. Leave the antenna on.
3. Find its port: right-click the Start button, choose **Device Manager** and open **Ports (COM & LPT)**. The new entry is the board, for example `USB Serial Device (COM5)`. If you are not sure which one it is, unplug the board and see which one goes, then repeat point 2.
4. Open the folder in the Explorer, type `cmd` in the address bar and press Enter. Type this, with your number instead of 5 and with the image you want:

   ```
   esptool.exe --chip esp32s3 --port COM5 write-flash 0x0 usb-disk.bin
   ```

   Near the end it must say `Hash of data verified.`
5. Unplug the board and plug it in again, this time without holding a button. If it has a battery, **switch the battery on again now**: without it the board goes dark as soon as you pull the cable.

**From a trial to the final image**, or to a newer one: do points 2 to 5 again with the other image. It takes the place of the one before. The files on the board stay.

If `esptool` cannot connect, repeat point 2: the board has to be started with the button held each time. If no port appears, see [Neither disk nor port](#neither-disk-nor-port).

The first start of `usb-disk`, `transmitter` or `receiver` prepares the part of the memory that is for files. **If a program from elsewhere with files of its own was on the board, they are lost.**

## Read what a board says

The four trials tell in words what they find, over the USB cable. A program that shows this text and sends what you type is called a terminal. Any one will do. With the Python of the main program: open a terminal window and prepare it with steps 1 and 2 of [In the terminal](../README.md#in-the-terminal), then type, with your number:

```
python -m pip install pyserial==3.5
python -m serial.tools.miniterm COM6 115200
```

The first line is needed only once. The running program often has **another COM number** than the board had for flashing: look it up again in the Device Manager.

- All lines since the start appear, also when you open the terminal later. Each begins with the seconds since the start.
- Type a word and press Enter. If you have mistyped, the backspace key does not help: press Enter and type the word again.
- `log` shows the last 100 lines once more. Every trial knows this word.
- Close the terminal with Ctrl and `]`, or close the window. Only one program at a time can use the port.
- When the cable is pulled, the terminal loses the port and must be started again. **Without a battery the board then forgets its text.**

The first line of the radio, screen and buttons trial tells why the board has started: `start: the power came on` or `start: a reset` is normal. `THE VOLTAGE WAS TOO LOW` means a weak battery, cable or socket. `A FAULT IN THE PROGRAM` or `THE PROGRAM HUNG` is a mistake in the firmware: copy the whole text for whoever writes the code. The disk trial says the same behind `Reason of the last start:`.

`transmitter` and `receiver` say nothing here: a station has its light, the receiver its screen.

## The first start

| Step | Boards | Image | Shows |
|---|---|---|---|
| [1](#step-1-the-usb-disk) | one, without anything | `usb-disk` | Windows and the board exchange files |
| [2](#step-2-the-radio-of-one-board) | one after the other, all five, with antenna | `radio-trial` | the radio works |
| [3](#step-3-two-radios) | two at a time, with antennas | `radio-trial` | they hear each other |
| [4](#step-4-the-screen) | the receiver | `screen-trial` | wires, colours and way up |
| [5](#step-5-buttons-and-battery) | the receiver | `buttons-trial` | buttons and battery voltage |
| [6](#step-6-the-four-stations) | four | `transmitter` | |
| [7](#step-7-the-receiver-and-the-first-scan) | the fifth | `receiver` | the first scan |

If a step fails and the page does not help, copy the whole text of the terminal (`log`), and note the image, the board and the version of Windows. That is what whoever writes the code needs.

### Step 1: the USB disk

Connect: only the XIAO and the cable. If the radio board is on, its green light helps. A battery is needed only for points 10 and 16: without one leave them out. Flash `usb-disk.bin` and open the terminal.

| Word | What it does |
|---|---|
| `start`, `finish` | begins and ends a pretended measurement, which writes ten rows per second into a new `scan-001.csv`, `scan-002.csv`, … The button **B** does the same |
| `state` | faults, memory and the files on the board |
| `format` | deletes all files; works only when they cannot be read |

| Green light | Meaning |
|---|---|
| one flash, pause | the disk is visible, everything on it is saved |
| on all the time | something is being saved, or will be in a few seconds: **do not pull the cable** |
| two flashes, pause | there is no disk, ready for a measurement |
| three flashes, pause | the pretended measurement is running |
| quick flicker | a fault, or the disk could not be made (`NO DISK`), or the last change not saved (`NOT SAVED`): read the text |

Go through this list and note for each point whether it was as described. Use copies of files, nothing that exists only once.

After each **Eject** the terminal may lose the port, so that you cannot read `SAVED`. In points 4 to 7 unplug when the green light gives two flashes and a pause; if there is no such light, after 10 seconds. With a battery the lines are there after plugging in again; without one only the files on the disk show whether it was saved.

| | Do this | This should happen | Write down |
|---|---|---|---|
| 1 | Open the terminal and type `state` | No line with `FAULT`; `PSRAM: 8388608 bytes`; about 7,000,000 bytes for files | the whole text |
| 2 | Look into the Explorer | A new disk of about 7 MB. The text says `DISK VISIBLE` | seconds from plugging in until the disk appears |
| 3 | Copy a small file onto the disk and wait | After 5 seconds `SAVED`; the disk stays | the milliseconds behind `SAVED` |
| 4 | Right-click the disk, **Eject** | The disk goes and does not come back; `Computer: has ejected the disk`, `SAVED` | |
| 5 | Unplug, plug in again | The file is still there | |
| 6 | Click **Safely remove hardware** near the clock instead | The same as with **Eject**. It is not certain that Windows tells the board. Then unplug, plug in | which lines appear |
| 7 | Delete the file on the disk, then **Eject**, unplug, plug in | The file is gone | |
| 8 | Copy a file and wait for `SAVED`. Delete it, pull the cable without **Eject**, plug in again after 10 seconds | The file is there again: files are deleted only after **Eject** | |
| 9 | Copy about 5 MB at once, some of it in many small files. While it is being saved, copy one more file | Everything arrives, Windows shows no error | the milliseconds behind `SAVED`; how long Windows seemed to hang |
| 10 | *With a battery on the board:* copy a file and pull the cable after 2 seconds, plug in again after 20 | `Computer: silent`, 3 seconds later `SAVED`; the file is there | |
| 11 | Pull the cable in the middle of a large copy, plug in again after 10 seconds | With a battery `NOT SAVED: the computer was still copying`. The older files are unharmed | |
| 12 | With the disk visible, let the computer sleep for a minute, then wake it | The disk is there again with all files. The computer must not wake up by itself | whether it woke up; which lines appear |
| 13 | Leave the disk alone for 10 minutes with the computer on | Nothing. The disk must not go and come back | any line `Computer: silent` |
| 14 | Type `start` while the disk is visible | `REFUSED` | |
| 15 | **Eject**, type `start`, wait a minute, type `finish`, unplug, plug in. If the terminal has lost the port, press the button **B** instead of `start` and `finish` | The disk stays away while it measures. Afterwards there is a new `scan-….csv` with about 600 rows | the number behind `the slowest took`. Without a battery it is gone if the terminal had lost the port: then leave it out |
| 16 | *With a battery:* pull the cable, wait 5 seconds, press the button **B**, plug the cable in, wait, press **B** again | The disk appears only after the end of the measurement | |
| 17 | Close the terminal. Use the [serial tool](#when-the-disk-does-not-work) ten times in a row, `list`, `get` and `put` mixed, with any files | It works each time, and the board does not restart | any error message |
| 18 | Open the terminal again and type `state` | | the line `Memory` |

At the end unplug the board and plug it in again, so that the disk is there. Delete all files on it, click **Eject** and unplug. The pretended recordings would only take up room on the finished device.

#### Neither disk nor port

If nothing new appears in the Device Manager within half a minute after flashing:

1. Try another cable, one with which you have already copied files from a phone or a camera: many cables only charge. Plug it straight into the computer, not into a hub, and try another socket.
2. Unplug the board and get it ready as for flashing, with the button **B** held. The port that appears now comes from the chip itself, not from the program.
   - If a port appears, cable and board are good. Flash the image again; the files on the board stay.
   - If none appears here either, try another computer, then another board.

### Step 2: the radio of one board

Connect: the radio board **with its antenna**, and the cable. Flash `radio-trial.bin`. The test begins by itself, sends three short frames (radio messages) and is over after a few seconds. The green light is dark meanwhile. Then it stays **on: all is well**, or it **blinks fast: something failed**. If it stays **dark** for more than 10 seconds, the radio board has no contact at all: unplug, press it on all the way and try again. So you can test all five boards without reading, and open the terminal only for a bad one. Unplug each board before you take the next.

| The text says | Meaning | What to do |
|---|---|---|
| `chip: ok` | the radio chip answers | |
| `chip: no answer` | it does not | Unplug, press the radio board on all the way, try again. Then try this radio board on another XIAO: so you find out which of the two is bad |
| `clock 1.8 V: ok` | the clock inside the radio chip runs with 1.8 volts, as the devices supply it | |
| `clock 1.8 V: FAILED`, but `clock 3.0 V: ok` | it needs 3.0 volts | Type `again` a few times. If it stays so, [change](#change-a-setting) `CLOCK_SUPPLY` to `3.0` and go on with the new images on all boards |
| only `clock 3.0 V: FAILED` | it does not run with 3.0 volts, which the devices do not use | Nothing |
| both `FAILED` | the clock does not run at all | Unplug, plug in, try again. Then this radio board is bad |
| `end of sending: ok` | the board sends and notices when a frame is out | |
| `end of sending: FAILED` | the chip does not send, or its pin DIO1, one of the contacts between the two boards, has no contact | Press the radio board on again. Then try it on another XIAO |
| `send delay: 309 us` | how long the chip takes to begin, in millionths of a second. The stations correct it by themselves | Write it down |
| `RESULT: ok` | everything works; the board now listens and answers other boards | Go on |
| `RESULT: FAILED`, and what is wrong | the light blinks fast | See the lines above it |
| `radio: FAILED since the test` | the radio has stopped later; `radio: works again` may follow | Check contact and supply, then type `again` |

`again` repeats the test.

### Step 3: two radios

Take two boards, both **with antennas**; `radio-trial.bin` is on them since step 2. Put them a few metres apart, at least 1 m. One is on the computer, the other on a second cable, a power bank or a battery that is switched on. Both lights must be on. **Switch on only two boards with this trial**: a third one answers too, and the answers disturb each other.

Type `ping` in the terminal. Your board asks the other one 10 questions, and one line comes for each:

| The text says | Meaning | What to do |
|---|---|---|
| `ping 1: here -48 dBm, 9.5 dB, there -50 dBm, 9.2 dB` | It was answered. `here`: how strongly your board heard the answer. `there`: how strongly the other one heard the question. The closer to 0, the stronger: -60 dBm is strong, -110 weak. The second number is the distance to the noise, more is better | Both should be strong in one room, and differ by a few dB only. By calculation it is about -20 dBm at 3 m, in a real room less. If they are weaker than about -80, look at both antennas. If it stays so with good antennas and with other boards too, tell the numbers to whoever writes the code: the antenna switch of the radio board (GPIO38) may need another setting |
| `ping 4: no answer` | the question or the answer was lost | In one room this should not happen. Is the other board on, is its light on, has it the same `sf`, is it not asking itself, is there no third board? Then look at the antennas |
| `PING: 10 of 10 answered, a frame is told 120 us late` | the result, and how much too late the chip tells that a frame has arrived | Write both numbers down |

`sf 7` to `sf 12` sets the spreading factor: how slowly a frame is sent. Higher is slower and reaches further. Both boards need the same, and each forgets it without power; then it is 9 again. Please do `ping` with `sf 7`, `sf 9` and `sf 12`. For that, connect both boards to the computer and open a terminal for each, with its own COM number. `ping` takes 5 seconds, 16 seconds and 2 minutes. The three numbers behind `a frame is told` are for whoever writes the code; you need not change anything because of them.

- Then exchange one of the two boards for the next, until all five have been tried. Before that type `sf 9` on the one that stays: the next one begins with 9. At the end unplug both.
- Type `ping` on one board only. A board that asks does not answer.
- Do not type `again` over and over with `sf 12`: that test sends for 3 seconds, and only a tenth of the time is allowed. Wait half a minute in between.

### Step 4: the screen

Connect: the screen to the XIAO that will be the receiver, with the cable pulled out. Radio, buttons and battery are not needed. Flash `screen-trial.bin`. Six pictures follow each other every 5 seconds, again and again: `edges`, `red`, `green`, `blue`, `white`, `dots`. In the first round the terminal says what is to be seen. **The screen cannot answer: the text comes also when it is not connected.** Only your eyes tell.

| You see | What to do |
|---|---|
| In `edges`: a thin white line all around at the very edge; a red square at the upper left, green at the upper right, blue at the lower left, yellow at the lower right; an arrow and the word `up` that point up as you will hold the receiver. Then four plain colours, then an even grey without stripes | All is well |
| The same, but turned | Type `rotation 1`, `rotation 2`, `rotation 3` or `rotation 0`, until the arrow points up. Write down this number, then [change](#change-a-setting) `SCREEN_ROTATION` to it |
| Nothing, and the screen is dark | The backlight has no power: check supply and ground |
| Nothing, but the screen is lit | Check the four wires `SCL`, `SDA`, `RES`, `DC`, above all whether two of them are swapped. If they are right, tell whoever writes the code: the data may come too fast for this screen (40 MHz) |
| Flicker, stripes or wrong dots | Make the wires shorter and the contacts firm. If that does not help, tell whoever writes the code, as in the line above |
| The white line is missing on a side, the picture is a mirror image, or the colours are others than the text says | Your screen is of another kind. Take a photo of `edges` and of `red`: the code has to be changed |

After about 7 minutes `log` no longer shows the first lines, because it keeps only 100. When you have seen enough, unplug the board.

### Step 5: buttons and battery

Connect: the three buttons and the divider with the battery, with the cable pulled out. The green light is on the radio board, so that must be on, with its antenna. Flash `buttons-trial.bin`, switch the battery on, and open the terminal. Then press up, middle and down once each. The green light is lit while a button is pressed.

| The text says | Meaning | What to do |
|---|---|---|
| `up pressed`, `up released after 300 ms, 2 changes` | the button works. A clean press has 2 changes; every bounce of the contact adds 2 | Some bounces are normal, the receiver ignores them |
| another name than that of the button | two wires are swapped | Swap them |
| nothing when you press | no contact | Check the wire, the resistor and the ground |
| one press gives several lines `pressed` | a bad contact | Check the solder joints, or take another button |
| `up is held down since the start` | the button has been down from the beginning. It counts only after it was let go | If nobody presses it: its pin touches ground, or the button is broken |
| `RESULT: ok` | all three were pressed and let go | Go on |
| `battery 3.90 V` | the voltage of the cell; a new line comes only after a change | Measure the cell with a multimeter at the same moment. Up to 0.1 V of difference is fine. Write both down |
| `battery 0.00 V` or much too little | nothing arrives at `D0` | Is the switch on? Check the divider |
| `battery` with much more than the multimeter | too much arrives at `D0` | Switch off and unplug at once, then check the divider: `D0` must get half of the voltage |

There is no `RESULT: FAILED` here: as long as `RESULT: ok` is missing, one of the buttons has not worked. When all is well, switch the battery off and unplug the board.

### Step 6: the four stations

Make a small site for the trial first. In the main program: tab **Real site**, **New site...**, name `desk`, area width 10, area height 10, grid spacing 10, sub-band 869.4-869.65. Save the site file, then press **Save plan for the receiver...** and save `plan.csv`. That gives 4 nodes (places to measure at), and one measurement takes 2 seconds.

Each station now needs its battery with switch, capacitor, divider and red light, see [Wiring](#wiring). Do this for each of the four boards:

1. Put the antenna on. Flash `transmitter.bin` and switch the battery on. The light blinks fast: there are no files yet. A disk appears.
2. Copy `plan.csv` onto the disk, the same file for all four.
3. Make `station.txt` with Notepad: it holds only the number of this station, `1`, `2`, `3` or `4`, another one for each. Copy it onto the disk too.
4. Wait until the light has been on and blinks again: **as many times as the number of the station, a pause, and so on**.
5. Click **Eject** and unplug the cable. The light goes on blinking the number, now from the battery.
6. Write the number on the device and switch it off until step 7.

If the light goes on blinking fast, see [The light of a station](#the-light-of-a-station).

Two stations with the same number disturb each other, and no device notices it. So count the blinks of all four.

### Step 7: the receiver and the first scan

1. Screen, buttons and battery are connected since steps 4 and 5. If the capacitor and the red light are still missing, add them now, see [Wiring](#wiring). Put the antenna on. Flash `receiver.bin` and switch the battery on. The cable is still in, so `RECEIVER` appears only for a moment, and then `USB DISK`.
2. Copy the same `plan.csv` onto the disk, wait for `SAVED`, click **Eject**, unplug the cable and press `ok`. Now the screen shows `RECEIVER` with the main menu. The bottom of the screen always tells what the three buttons do: here `up` and `down` go to a line, and `choose` takes it.
3. Put the four stations around you, at least 1 m away, and switch them on.
4. Choose `Scan`. The name of the site and `nodes 4` appear. Press `start`.
5. Now the four numbers at the bottom must show a signal, such as `-45`, within about 15 seconds. **If one says `silent`, do not start**: the receiver would measure without this station, and count the place as done. Look at the light of that station.
6. Press `START measuring`. `GET READY` appears, then `STAND STILL` and `1 of 5`. After that comes the next direction, and it waits until you press `START measuring` again: 16 times in all. At a real site you turn or walk to the next node before each press; now you may stay as you are.
7. After the 16th measurement the screen says `ALL MEASURED`. Press `menu`, choose `Finish scan` and press `yes, finish`. The main menu is back.
8. Choose `Information` and press `more`: it shows the battery voltages of the four stations. Compare them with a multimeter, as in step 5. Then press `back`: **the disk comes only in the main menu**. The stations may be switched off now.
9. Plug in the cable. The screen says `USB DISK`. Copy `scan-001.csv` from the disk to the computer. In the main program, with the site `desk` open, press **Read scan...** and choose the copy. The report must say `4 of 4 measured`.
10. Delete `scan-001.csv` on the disk, click **Eject**, unplug the cable, press `ok` and switch the receiver off.

**That was the first scan.** For a real site go on with [In the field](../README.md#in-the-field). The stations and the receiver then need the new `plan.csv`.

## Change a setting

Two settings may have to be changed after the trials. Both are a line in [`common/pins.h`](common/pins.h):

| Setting | Line | When |
|---|---|---|
| `SCREEN_ROTATION` | `constexpr int SCREEN_ROTATION = 0;` | The picture was turned in the screen trial. The new value is the number N of the word `rotation N` with which the arrow pointed up: 0, 1, 2 or 3 |
| `CLOCK_SUPPLY` | `constexpr float CLOCK_SUPPLY = 1.8;` | The radio trial says that the clock runs only with 3.0 V. The new value is `3.0`. No other one is possible |

You can do that on the web page of GitHub:

1. Sign in and open the file with the link above. At the top left choose the branch, usually `main`.
2. Click the pencil at the top right of the text (**Edit this file**).
3. Change only the number. The semicolon behind it stays.
4. Click **Commit changes...**, leave **Commit directly to the `main` branch** as it is, and click **Commit changes**.
5. GitHub now tests the code and makes new images by itself. That takes about a quarter of an hour. Open **Actions**, **Firmware** and wait for the green tick at the newest run. With a red cross there are no new images: look whether only the number has changed.
6. [Download](#download-the-images) the new images and [flash](#flash-a-board) them: after `SCREEN_ROTATION` the receiver, after `CLOCK_SUPPLY` all five boards. Run the trial again with its new image first. After `SCREEN_ROTATION` the arrow must point up from the start. After `CLOCK_SUPPLY` the line `clock 1.8 V: FAILED` stays, and that is all right: only `RESULT: ok` counts.

## Files on the devices

| File | Stations | Receiver | What it is |
|---|---|---|---|
| `plan.csv` | yes | yes, the same one | the site, written by the main program |
| `station.txt` | yes, another one for each | | only the number of the station, 1 to 4 |
| `map.bin` | | for a walk that shows the position | written by the main program after the scan |
| `route.csv` | | for a walk with checkpoints | written by the main program. The refresh walk has its own: `refresh-route.csv` |
| `scan-001.csv`, `walk-001.csv`, … | | written by the receiver | the recordings |

Which button of the main program makes which file: [With the real receiver](../README.md#with-the-real-receiver). A new site needs only new files, no new image. The receiver may hold several plans, maps and routes, and then asks which one you want. On a station the names must be exactly `plan.csv` and `station.txt`.

**`station.txt`:** open Notepad, type the number, choose **Save as**, type the name `station.txt` and leave the encoding `UTF-8`, not `UTF-8 with BOM`. If the station does not take it, the file is perhaps called `station.txt.txt`: Windows hides the endings of names. To see them, in the Explorer of Windows 11 choose **View**, **Show**, **File name extensions**, in Windows 10 the tab **View** and there **File name extensions**.

### The USB disk

1. Plug in the cable. A disk with the files of the device appears. On the receiver it comes only in the main menu: finish the scan or walk, leave any other page with `back`, and close every message with `ok`.
2. Copy the files. 5 seconds after the last one they are saved, which takes longer with many files. Then the receiver says `SAVED`, and the light of a station, which was on until then, blinks its number again.
3. Click **Eject** on the disk, then pull the cable. To see the disk again, plug the cable in again.

- Put files directly on the disk. Those in folders are not taken over.
- Pull the cable only after `SAVED`, better after **Eject**. Otherwise the copy may be lost and has to be made again. The older files stay whole.
- Files you delete on the disk are deleted on the device only by **Eject**.
- The device never lets the computer change a recording: it keeps its own, and the receiver says `kept` with the name. If copying one **onto** the disk broke off, delete the half one before you copy it again.
- A recording in the recycle bin of the disk, or moved into a folder there, does not count as deleted. Empty the bin before **Eject**.
- **Never format the disk.** Followed by **Eject**, that deletes all recordings, also with a quick format.
- A station goes on sending while the cable is in. With new files it starts anew by itself. But do not switch it on with the cable in when it holds many files: it then begins to send later.
- A charger without a computer changes nothing.

### When the disk does not work

The serial tool copies files through the same cable without the disk. It works with `usb-disk`, `transmitter` and `receiver`. Open [`bringup/serial_files.py`](bringup/serial_files.py) on GitHub, click **Download raw file** (the arrow at the top right of the text) and put the file into `C:\lora`. In a terminal prepared as under [Read what a board says](#read-what-a-board-says), with pyserial installed:

```
python C:\lora\serial_files.py --port COM6 list
python C:\lora\serial_files.py --port COM6 get scan-001.csv --to C:\lora
python C:\lora\serial_files.py --port COM6 put C:\lora\plan.csv
python C:\lora\serial_files.py --port COM6 delete plan.csv
```

- `list` shows the files, `get` copies from the device, `put` onto it. `put` replaces a file of the same name, but never a recording.
- `delete` takes the name as `list` shows it and deletes at once, also a recording: `get` it first.
- Write out the name of each file: Windows does not expand `*.csv`.
- `put` and `delete` make the USB disk go; it comes back when you plug the cable in again. At the receiver they work only in the main menu, with no message open.
- No other program may use the port: close the terminal of a trial first.

## The light of a station

| Green light | Meaning | What to do |
|---|---|---|
| blinks 1 to 4 times, pause | all is well; this is the number of the station | |
| on all the time | files on the disk are not saved yet | Wait, do not pull the cable |
| blinks fast and evenly | `plan.csv` or `station.txt` is missing or wrong, or could not be saved, or the radio has failed | Copy both files again and **Eject**. Look for `station.txt.txt`. If that does not help, flash `radio-trial`. If no disk appears on the computer, try another cable first: many only charge. If there is still none, flash `usb-disk` and type `state`. If it says `THE FILES IN THE FLASH CANNOT BE READ`, type `format`, which deletes all files, then flash `transmitter` again and copy both files again |
| dark | right after the start: it reads its files, which takes seconds when there are many. Longer: no power, or the radio board has no contact | Check switch, battery and radio board |

- Until it has heard the others, a station listens first: it begins to send after a few seconds, with the default radio settings after about 12 at the latest.
- A radio that fails later is noticed only after some frames, at the latest after about a minute with the default radio settings. If only the contact of the pin DIO1 is broken, the station goes on sending while its light blinks fast, but it no longer hears the others and may disturb them. Do not use it.

## The receiver

The bottom of the screen shows what each button does now: triangle up, dot for the middle, triangle down. `-` means nothing. [A picture with all kinds of screens](docs/receiver-screens.png)

How to scan and walk: [In the field](../README.md#in-the-field). The buttons that it names are these:

| In the main README | On the receiver |
|---|---|
| start a measurement | middle: `START measuring` |
| skip, repeat, end the scan | down: `menu` |
| **next checkpoint** | middle: `CHECKPOINT 3`, with its number |
| **same checkpoint, I walk on** | up: `LEAVING 2 now` |
| **skip the next checkpoint**, **undo**, end the walk | down: `menu` |

To end a scan or walk, choose `Finish` in the menu with the middle button and confirm with the lower one.

**The four stations** stand at the bottom with their signal in dBm, or `silent`: nothing heard for three rounds. `!` behind the signal means a weak battery. **Do not measure while a station is `silent`.** The measurement would run to its end and count as done. If it has happened: `menu`, `Repeat`. All four silent, without a message, can also mean that the pin DIO1 of the receiver has no contact: flash `radio-trial`.

**Messages while it works**

| Text | Meaning | What to do |
|---|---|---|
| `READING` | it reads its files; with a full memory that takes seconds | Wait |
| `SAVING` | it writes files | Wait, do not switch off, do not pull the cable |
| `PLEASE WAIT` | the last position of a walk is still being calculated | Wait |
| `GET READY` | the measurement begins with the next round of the stations | Stand still |
| `STAND STILL` | it measures; `2 of 5` is the round. `all heard`, or `silent 3`: station 3 was not heard in this measurement | Stand still until the next direction comes |
| `WAITING` | the walk begins soon after a station is heard | Wait at checkpoint 1. Are the stations on? |
| `SAVED` | all is saved | `ok`. With `too short` or `no frames` the walk is of no use: walk again, after a look at the stations |

**Messages about files and memory**

| Text | Meaning | What to do |
|---|---|---|
| `NO PLAN` | there is no plan on the receiver | Copy `plan.csv` |
| `NO MAP` | there is no map, or you chose `no map`. The walk is recorded, but no position is shown | Copy `map.bin`, or `walk anyway` |
| `NO ROUTE` | there is no route, or you chose `no route`. There are no checkpoints, so the walk cannot be compared with the true way. A refresh walk without them is of no use | Copy the route, or `walk anyway` |
| `PLAN REFUSED`, `MAP REFUSED`, `ROUTE REFUSED` | the file cannot be used; its name and the reason stand below | `cut off` or `damaged`: copy it again. `an editor has changed` it: never open and save it in an editor, take the one the program has written. `of another site`: make it again from the site file that the plan comes from. `the firmware is too old`: flash newer images. Any other reason: make the file again with the main program |
| `OTHER SITE` | the walk waits, but only stations with the plan of another site are heard | Copy the same `plan.csv` onto all stations and the receiver |
| `OTHER PERIOD` | map and plan are of the same site, but with another time between two frames of a station | Copy the present plan onto all five devices, make the map again, copy it too |
| `ROOM FOR 44` | so many more measurements fit, fewer than are left | Make room as for `MEMORY FULL`, or measure so many |
| `MEMORY FULL` | there is no room for a measurement or a walk, or the walk was ended for that reason. Everything recorded is saved | Copy the recordings to the computer, delete on the disk what is not needed any more, **Eject**. The files of an unfinished scan must stay |
| `NO NEW FILE` | the highest number, 999999999, is taken, so a new recording can have none | Rename the file it names on the disk, **Eject** |
| `kept` with a name | this file on the disk was not taken over, or a recording was not deleted | See the rules of [the USB disk](#the-usb-disk) |
| `NOT SAVED` | the changes on the disk were not taken over; the reason stands below | `the copying was interrupted` or `the disk is damaged`: plug in, copy again. `there is not enough room`: delete something first. `the memory has failed`: see `MEMORY FAILED` |
| `an earlier copy was not saved` | the same, told once more | Copy the files again. If you only eject, it says `SAVED`, but there was nothing to save |
| `NO DISK` | the disk could not be made. With `too many small files`: there are hundreds | Use the [serial tool](#when-the-disk-does-not-work) to fetch and delete files. With `MEMORY FAILED`: see there |

**Messages about faults and the end of a walk**

| Text | Meaning | What to do |
|---|---|---|
| `RADIO FAILED` | the radio chip does not answer, or its clock does not run. Files and buttons go on working, and the receiver goes on trying | Switch off and on. If it comes again, flash `radio-trial`. A dead clock is told only when you open a scan or walk |
| `MEMORY FAILED` | the memory for the files cannot be read or written | Switch off and on. If it comes again, flash `usb-disk` and type `state`. If that says `THE FILES IN THE FLASH CANNOT BE READ`, only the word `format` helps, and it deletes all files |
| `BATTERY WEAK` | the battery of the named device is below 3.50 V. It is told once for each device | Charge it soon, with its switch on |
| `NOTHING SAVED` | the walk was ended before it had begun. Nothing is lost | |
| `TOO SLOW` | the receiver could not calculate the positions fast enough and has ended the walk. What was recorded is saved. With the maps of the main program this should not happen | Tell whoever writes the code |
| `24 HOURS OVER` | a walk can last 24 hours. It was ended and saved | Start a new one |

The receiver also restarts by itself when its program hangs. What was recorded is safe: after a restart during a scan choose `Scan` again and go on.

## Versions and licences

Everything has a fixed version, with one exception: PlatformIO takes its build tool `tool-scons` from its own registry, the newest one of a range (`~4.41101.0`). It is not part of the image.

| Part | In the images | Version | Licence |
|---|---|---|---|
| [pioarduino platform](https://github.com/pioarduino/platform-espressif32), which brings the compiler, the Arduino core, ESP-IDF, TinyUSB and FatFs | all six | 55.03.313 | Apache-2.0 |
| [Arduino core for ESP32](https://github.com/espressif/arduino-esp32) | all six | 3.3.13 | LGPL-2.1-or-later |
| [ESP-IDF](https://github.com/espressif/esp-idf) | all six | 5.5.6 (`a45de8ccca1`) | Apache-2.0 |
| [TinyUSB](https://github.com/hathach/tinyusb), for the USB cable | all six | `ad7c83db8` | MIT |
| [littlefs](https://github.com/littlefs-project/littlefs), for the files on the board; not the copy of the Arduino core | `transmitter`, `receiver`, `usb-disk` | 2.11.3 with [one change](common/littlefs/README.md) | BSD-3-Clause |
| [Adafruit GFX Library](https://github.com/adafruit/Adafruit-GFX-Library), which draws the screens | `receiver`, `screen-trial` | 1.13.0 (`85ce269b2`) | BSD-2-Clause |
| [Adafruit ST7735 and ST7789 Library](https://github.com/adafruit/Adafruit-ST7735-Library), which sends them to the display | `receiver`, `screen-trial` | 1.12.0 (`d568339f9`) | MIT |
| [Adafruit BusIO](https://github.com/adafruit/Adafruit_BusIO), which Adafruit GFX needs to be compiled | nothing of it is left in any | 1.17.4 (`3b8364267`) | MIT |
| [RadioLib](https://github.com/jgromes/RadioLib), which talks to the radio chip | `transmitter`, `receiver`, `radio-trial` | 7.8.1 (`2325a38a8`) | MIT |
| [FatFs](http://elm-chan.org/fsw/ff/) by ChaN, changed by Espressif, for the USB disk | `transmitter`, `receiver`, `usb-disk` | R0.15 | its own, like BSD with one clause |

The library of the display also names the libraries seesaw and SD, for other displays. They are neither fetched nor compiled: empty ones in `stubs/` take their place.

Only used as tools, not part of the image: [PlatformIO Core](https://github.com/platformio/platformio-core) 6.2.0 (Apache-2.0), [esptool](https://github.com/espressif/esptool) 5.6.0 (GPL-2.0-or-later), [pyserial](https://github.com/pyserial/pyserial) 3.5 (BSD-3-Clause), [QEMU of Espressif](https://github.com/espressif/qemu) esp-develop-9.2.2-20261109 (GPL-2.0).

## For developers

`sh firmware/tests/setup.sh` and `.venv/bin/python -m pytest -q firmware/tests` run the tests on Debian or Ubuntu, without a board. With PlatformIO Core 6.2.0, `pio pkg install -d firmware --no-save -l file://stubs/SD -l file://stubs/seesaw` and then `pio run -d firmware` compile. Without the first command PlatformIO would take the newest SD library from its registry and compile it; it is needed again when `firmware/.pio` was deleted. The merged images are `firmware/.pio/build/NAME/firmware.factory.bin`.

- `common/`: what all programs share; `common/board/` needs the board, the rest also runs in the tests. `common/receiver/` is what the person sees on the receiver and what its buttons do, without the hardware: `layout.*` puts a screen in its place, `draw.*` paints it with Adafruit GFX. `radio.*` is the driver of the radio chip for stations and receiver, `station_device.*` and `station_radio.*` are the whole station, `receiver/receiver_device.*` with `receiver_radio.*`, `receiver_flash.*` and `screen_painter.*` the whole receiver. They reach pins, bus and clock only through `hardware.h`, the display through its library. `common/littlefs/` is littlefs with a change that keeps files from being overwritten: do not replace it without reading its README
- `PYTHONPATH=. .venv/bin/python firmware/tests/draw_screens.py --out DIR` draws all kinds of screens of the receiver into `DIR/sheet.png`, and the few at the top of this page into `DIR/main.png`
- [`docs/decisions.md`](docs/decisions.md): why the code is as it is, the known limits, and every command of `fwhost`
- `firmware/docs/receiver-screens.png` and `receiver-main-screens.png` are these two; draw them again when a screen changes
- `transmitter/`, `receiver/`: the programs for the board. They bring together the device from `common/`, the real parts from `common/board/` and the tasks. A task never waits for another one: it looks at least every 10 ms what there is to do. The task of the radio has the highest priority, then come files and logic, display, and the calculation of the positions of a walk. A task that hangs for 30 s restarts the device, and so does a failed assertion, for example of littlefs; the files are then as after a power cut. When the flash is full of recordings, reading it at power-up takes seconds: meanwhile the receiver shows `READING`, and the light of a station stays dark. Every 5 s a line on UART0 tells that the program is alive, and how much memory and stack are left, see `common/board/tasks.h`
- `common/pins.h`: every pin, and the two settings for [the voltage of the radio's clock and the way up of the picture](#change-a-setting). Devices, trials and tests follow them
- `tests/emulator.py` starts the images in Espressif's emulator of the chip, as the last step of the images in GitHub Actions. That shows that memory, tasks and drivers begin and go on, not that radio, display, battery or USB work. A second job there runs it with `--devices`: the whole station and the whole receiver from `tests/chip/`, with the tasks, the flash and the memory of the chip, but a played radio chip, buttons and battery. The station sends, and a played person does a scan and a walk; `tests/whole_devices.py` says what must come out. The programs for that, `pio run -d firmware -e transmitter-emulator -e receiver-emulator`, are not for a board. The emulator needs the packages `libslirp0 libpixman-1-0 libgcrypt20 libsdl2-2.0-0`
- `bringup/`: the four trial programs and the serial tool. The trials of radio, screen and buttons use the drivers of the devices and never touch the files; their rules run on the computer too. `common/trial_text.*` is what a trial says and the words it understands, `common/board/trial_program.h` its two tasks on the board
- `tests/`: the tests, in Python. `tests/build_host.py --out DIR` compiles `tests/host/` together with `common/` for the computer, with a simulated flash, radio, display and USB. `fwhost transmitter FLASH --chips LOG` plays a whole station with its radio chip and writes down everything that happens at its pins; `fwhost receiver FLASH --chips LOG` does the same with the receiver, its display, buttons, battery and serial port. `fwhost radio-trial --chips LOG`, and so on, plays a trial. `tests/old-data/` holds the flash of older versions, which newer ones must be able to read
- `stubs/`: empty libraries in place of two that nothing here uses, see `platformio.ini`
- `partitions.csv`: 1.25 MB for the program, 6.7 MB for files. All programs must keep it, so that the files survive a change of the program
- The disk is announced when the program starts, in the constructor of `UsbDriver`. The class `USBMSC` of the Arduino core must not be used beside it
- GPIO21, the yellow light of the XIAO, must never be an output: a button of the radio board connects it to ground
