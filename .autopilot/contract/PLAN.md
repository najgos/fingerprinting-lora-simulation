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
Everything the receiver does on a refresh walk and on a walk with the live position, on the computer with a fake radio and a simulated flash. Before that the writing of a recording is taken out of the scan, so that scan and walk share it. Screen, menus and real buttons come in stage 3.

- **E2.K1** Map and routes are read as the program writes them, up to 10,000 cells, 10,000 particles and 999 checkpoints. A wrong map is refused with exactly the reason the document gives, a cut route and one of another site too. A walk does not begin with them.
- **E2.K2** The live position is that of the worked example of the document, and with the same random numbers that of the program within 1 cm: with silent stations, long updates, a map corrected by a refresh walk.
- **E2.K3** On whole simulated walks the live position is on average as good as the program's (at most 0.3 m worse, which is chance), with and without a refresh walk.
- **E2.K4** A walk records every frame, press, undo and position by the rules of its clock: with lost, foreign and doubled frames, a clock that is off, stations switched off and on in the middle. The program reads it without a remark, and a refresh walk corrects a map.
- **E2.K5** Receiving and buttons go on while the position is calculated (up to 90 % of the time) and the flash is erased, even at the shortest period. At a power failure everything the document wants in the flash by then is there.
- **E2.K6** After a power cut at any flash operation the walk is whole up to there and never touched again. The next walk gets a new file; no other file changes.
- **E2.K7** Every walk ends regularly: by the button, when the flash is full, after 24 hours, and when it is ended too early. Before a walk the receiver tells for how long the flash is enough.
- **E2.K8** Flashes of the stages 0 and 1 open with every file, and a scan begun there goes on. (guards what exists, so it passes from the start)

For the user to check: nothing on a board yet. How the calculation, the radio and the flash share the chip in real time shows only there.

## Stage 3: buttons, menus and screen
The whole receiver as the person holds it, on the computer: three buttons that bounce, main menu, choice of files, scan, refresh walk, walk, information, USB disk, messages, drawn into pictures of the real size, 240 x 240. It uses the scan, the walks and the disk of the stages 0 to 2. Real radio, real pins and the real screen come in stage 4.

- **E3.K1** One press of a button acts once, however much the contact bounces, and at the moment of the first contact. It acts on what the screen showed then. Holding up or down runs through lists, faster and faster. A message that comes by itself cannot be pressed away by accident.
- **E3.K2** Menu and files: one plan, map or route is taken by itself, of several the person chooses. The screen shows what the person has to compare (number of nodes and checkpoints, site id, map id). A file that is refused is named with the reason, and no other one takes its place by itself. A walk without a map or route needs a clear "walk anyway".
- **E3.K3** A whole scan with the three buttons, by someone who does only what the screen says: measuring, skipping, repeating, finishing, switching off and on. The recordings are those of the scan of stage 1, and the program accepts them.
- **E3.K4** Refresh walk and walk with the three buttons: the presses stand in the file with the right number and time, also while a menu is open or a position is calculated. Position, next checkpoint and time on the screen are right. A refresh walk never uses a map.
- **E3.K5** USB disk, battery, full and broken flash: the disk appears only in the main menu, "SAVED" comes only when everything is safe, a weak battery of the receiver or a station is reported once and never covers a walk or a measurement, a full flash ends a walk with a clear message.
- **E3.K6** The pictures: every text lies whole on the screen, none over another, with enough contrast, also with 40,000 nodes, 999 checkpoints and long names. The arrow points the right way, the dot of the position is at the right place. The lowest three lines always say what each button does.
- **E3.K7** After a power cut at any flash operation of a whole day (scan, walk, copying) the receiver starts again, no file is lost, and scan and walks go on by the buttons as they should.
- **E3.K8** Flashes of the stages 0, 1 and 2 open with every file, and by the buttons the scan goes on at the right measurement and a walk begins with the map of then.

For the user to check: the pictures of all screens, made by the finished code. Whether they can be read outdoors and whether the buttons feel right shows only on a device.

## Stage 4: code for the real devices
The whole program of a station and of the receiver, with the code for the parts around the chip: radio, screen, buttons, battery, light, USB cable. The logic is the tested one of the stages 0 to 3. On the computer the same program and drivers run, and only the chips at the pins are played; the check reads every byte the program sends to them and compares it with the data sheets. In GitHub Actions the images are compiled and started in Espressif's emulator of the ESP32-S3, because no board exists yet.

- **E4.K1** Stations and receiver set the radio alike and as the plan says: frequency, spreading factor, bandwidth, power, coding rate, preamble, header, checksum, sync word, antenna switch and clock supply, judged by the bytes that reach the chip. In a walk with a map its settings count. A map with impossible radio settings is refused.
- **E4.K2** A station as a whole device: it sends in every cycle, at its moment within a fraction of a millisecond, however long the radio takes to begin, also while files are copied to it and saved. New files count at once. The light tells its number, that something is not saved yet, or a fault.
- **E4.K3** The receiver as a whole device: scans and walks by hand as in stage 3, now through radio, buttons and screen at the pins, give the same recordings. The real screen gets exactly the pictures of stage 3, in at most a fifth of the time at the shortest period.
- **E4.K4** Faults and side paths of the receiver: a radio that does not answer or has restarted, a battery voltage that jitters, dips for a moment or is really low, files through the serial port in place of the USB disk, also at a bad moment.
- **E4.K5** After a power cut while a station saves its new files it goes on with the old or the new plan. Flashes of the stages 0 to 3 open in the whole devices with every file.
- **E4.K6** GitHub Actions leaves the images `transmitter.bin`, `receiver.bin` and `usb-disk.bin`, with pinned libraries. Each one starts in the emulator and runs for half a minute without a fault or restart.
- **E4.K7** In the emulator, with the real tasks, memory and flash of the ESP32-S3 and with a played radio, a station keeps sending, and the receiver does a whole scan and a walk with the live position by its buttons. The program accepts the recordings. Enough memory stays free.

For the user to check: nothing before the boards are there. Only they show the real radio and its range, the picture and its direction, the true voltage, the speed of the chip and of its flash, Windows with the USB disk. Stage 5 makes the trial programs for that.

## Stage 5: trial programs and instructions
Three more programs for the first start, each for one part alone, with the same drivers as station and receiver, and the instructions for everything. First the devices learn to tell a radio that starts but never sends.

- **E5.K1** The radio trial on one board: does the chip answer, does its clock run with 1.8 V and with 3.0 V, does sending work, how long it takes to begin. Every fault is named in the text at the USB port, and the green light tells good from bad without a computer.
- **E5.K2** Two boards with the radio trial: one asks, the other answers. The signal in both directions, lost answers, and how much too late the chip tells that a frame has arrived, for SF 7, 9 and 12. It asks so seldom that it sends a tenth of the time at most.
- **E5.K3** The screen trial: a line at the outermost dots, coloured corners, an arrow up, full colours, fine dots. The picture can be turned by a word, to find the right way up for the receiver.
- **E5.K4** The buttons trial: names each button, tells how long it was pressed and how often its contact bounced, and shows the battery voltage for a comparison with a multimeter. A button that is always down is named.
- **E5.K5** GitHub Actions leaves all six images, and each starts in the emulator. This needs a change of E4.K6, which allowed exactly three.
- **E5.K6** A station whose radio starts but never sends, or whose clock stands still, blinks fast instead of its number, and the receiver shows `RADIO FAILED`. A chip that merely restarts now and then is no fault.
- **E5.K7** `firmware/README.md` names every image, wire, message, library and answer of the trials exactly as the code does, and its links lead somewhere.
- **E5.K8** `README.md` and `docs/device-files.md` say where the firmware is, in the words the user has approved, and nothing else in them has changed. This needs a change of E0.K1, which allowed no change there.
- **E5.K9** The voltage of the radio's clock and the way up of the picture are two lines in `common/pins.h`. After a change of both, station, receiver, trials and all tests of the firmware follow, so GitHub Actions gives new images without further work.

For the user to check: `firmware/README.md`, whether every step can be followed. The trials themselves wait for the boards.

## Open questions
none
