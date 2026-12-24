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
The code that the four stations and the receiver share, and the whole scan, on the computer with a fake radio and a simulated flash: what the devices do in the field, alone and without a computer. Screen and buttons come in stage 3, the real radio in stage 4.

- **E1.K1** The four stations find one common cycle by themselves: switched on one after the other, all at once, one switched off and on, two pairs that meet later. Then every station sends one frame per cycle, at its fixed place, never two at once and never more often than the period allows, with the bytes of the document.
- **E1.K2** Plan and `station.txt` are read as the program writes them, up to 40,000 nodes. A plan that is cut, has a gap or holds impossible values is refused, and so is a wrong station number.
- **E1.K3** A scan records exactly the frames of its cycles: with lost, foreign and damaged frames, with a clock that is slightly off, with stations silent at first or switched off and on. The program accepts a whole scan of simulated stations without a remark.
- **E1.K4** The receiver always shows the right next measurement: in the order of the plan, after a repeat, a skipped direction or node, over several recordings, cut and foreign ones too, and after switching off and on. Skip marks of an older scan do not count in a new one.
- **E1.K5** A power cut at any flash operation or any moment costs at most the running measurement. The receiver goes on with it, and the finished scan is complete for the program.
- **E1.K6** Before the scan the receiver tells how many measurements still fit. On a full flash it starts none that does not fit whole, loses nothing, and files can still be deleted.
- **E1.K7** No frame is lost while the flash is erased (45 ms per block), even at the shortest period of 207 ms. The start of a measurement is safely stored before its first cycle begins.
- **E1.K8** A flash of stage 0 still opens with every file, and all shared code compiles for the real board in GitHub Actions. (guards what exists, so it passes from the start)

For the user to check: nothing on a board yet. The devices do not exist, so the trials of stage 0 wait too; nothing in this stage depends on them.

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
