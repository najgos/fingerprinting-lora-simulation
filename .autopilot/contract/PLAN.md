# Plan

## Stage 0: safety net and the USB disk
The existing program is protected. The riskiest part comes first: the storage that survives power cuts, the USB disk made from it and the serial fallback work on a simulated flash, also when the cable is pulled, the computer sleeps or the flash is full, and a trial image for the real board compiles in GitHub Actions and can be downloaded.

- **E0.K1** No file of the desktop program, its tests, documents and workflow has changed.
- **E0.K2** All tests of the desktop program pass. (both guard what exists, so they pass from the start; with `--stage` the result comes from GitHub Actions, without it they also run here, 3 minutes)
- **E0.K3** Files in the flash survive a power cut at any flash operation: every synchronized row is there, other files are untouched, a replaced file is the old or the new one, and writing goes on afterwards.
- **E0.K4** The USB disk shows exactly the files of the flash, with 512-byte sectors and without file system errors. New, replaced and deleted files come back, also after a power cut in the middle. An existing recording is never replaced. A damaged or too full disk changes nothing.
- **E0.K5** The disk appears, saves and goes at the right time: 5 s after copying, after an eject, after a pulled cable, not during a measurement; no measurement starts while it is visible.
- **E0.K6** The serial fallback lists, copies both ways and deletes. A transfer damaged on the way is never taken over.
- **E0.K7** GitHub Actions, with reading rights only, runs the tests of the firmware, compiles the USB disk trial with pinned versions and at least 6 MB for files, and leaves an image to flash.

For the user to check, once a board is there: flash `usb-disk.bin` as described in `firmware/README.md` and follow its short list (disk visible in Windows, copy a file, eject, pull the cable, let the computer sleep, serial fallback).

## Stage 1: messages, stations, plan and scan
The radio frame, four simulated stations that find one common cycle: all switched on at once, two groups that meet, one station off and on, two that send at the same moment; reading and refusing plans, and the whole scan on the computer with the fake radio: order of the measurements, skip and repeat, free space, power cuts at any moment, a full flash, reception while the flash is being erased. The program reads the resulting `scan.csv`.

## Stage 2: walks, map and live position
Route, the clock of a walk, presses with undo and skip, `walk.csv` for refresh walk and walk, all checks of `map.bin`, and the live position: equal to the worked example of the document and to the program's numbers with the same random numbers, and as good as the program's on whole walks. Receiving goes on while the position is calculated and the flash is written. A walk is ended regularly when the flash is full.

## Stage 3: buttons, menus and screen
The whole receiver as the person uses it, on the computer: debounced buttons, main menu, scan, both walks, information, USB and battery messages, drawn into pictures of the real size. The user sees the pictures before the stage closes.

## Stage 4: code for the real devices
Transmitter and receiver images: radio, screen, buttons, battery, LED, USB, tasks and memory on the ESP32-S3. They compile in GitHub Actions, with ready images as artifacts. Logic is the tested one; only the thin hardware layer is new.

## Stage 5: trial programs and instructions
Short trial programs for the first start: radio alone, screen alone, buttons alone, USB disk alone (from stage 0). `firmware/README.md`: wiring, flashing on Windows without PlatformIO, copying files, the first start step by step, what to do when a trial fails, licences.

## Open questions
- Which TCXO voltage and which antenna switch levels does the maker state (1.8 V and "GPIO38 high to receive, DIO2 to send" come from Meshtastic only)? | before stage 4 | the user attaches the module data sheet, whose site is blocked here
- RadioLib 7.8.1 or 8.0.0 (new interface)? | before stage 4 | read its release notes and compile both in GitHub Actions
- What exactly do the screens show? | before stage 3 | the user chooses from sketches in the contract of stage 3
- May the root README and docs/device-files.md, which say that no firmware exists, be updated? | before stage 5 | ask the user with the exact new text
