# Files between the program and the receiver

This document describes the files a real site needs, exactly enough to write the firmware from it:

| File | Written by | Read by | Content |
|---|---|---|---|
| `plan.csv` | the program, `field plan` | the receiver | the site, the radio settings and the points to measure, in walking order |
| `scan.csv` | the receiver | the program, `field scan` and `field map` | every frame received at those points |
| `map.bin` | the program, `field map` | the receiver | everything the receiver needs to show the position during a walk |
| `route.csv` | the program, `field route` | the receiver | the checkpoints of a walk, in walking order |
| `walk.csv` | the receiver | the program, `field walk` and `field map --refresh` | one walk: every frame received, the button presses at the checkpoints and the positions shown |

**The firmware is in the folder [firmware/](../firmware/README.md)**, for the stations and for the receiver. Nobody has tried it on real devices yet. `field simulate-scan` and `field simulate-walk` write the recordings of a virtual receiver, and `field simulate-live` follows simulated walks with a map. What this document demands of the firmware is marked as a **duty** or stands in a section with that word in its title; what it leaves open is listed under [Left to the firmware](#left-to-the-firmware).

Not every number here is equally certain. These marks tell where a number comes from:

- **(datasheet)**: a fact about the radio chip SX1262 or the board XIAO ESP32-S3, written from memory. Compare it with the data sheet before relying on it.
- **(simulated)**: measured in simulations only, never with real devices.
- **(estimated)**: worked out by counting, not measured.

What people do on a walk is assumed, and the text says so there. Everything else is a definition.

The files travel as on a USB drive: the receiver shows up on the computer as a disk, and the user copies them. A whole site takes these steps:

1. `plan.csv` goes to the receiver. The person scans the site, and `scan.csv` goes to the computer.
2. `map.bin` goes to the receiver.
3. Optional, shortly before the actual walk, the [refresh walk](#the-refresh-walk): a `route.csv` with lines across the area goes to the receiver, the person walks along them, and that `walk.csv` goes to the computer. The program corrects the map with it, and the new `map.bin` goes to the receiver. The refresh walk needs no map, so step 2 can wait until then.
4. The `route.csv` of the actual walk goes to the receiver. The person walks, and `walk.csv` goes to the computer.

The program never writes over a recording: `scan.csv` and `walk.csv` are safe from it on both sides. It does write over an older plan, route or map when the user names it as the output.

Words used here: a **node** is a point of the grid where the person stands and measures. A **station** is one of the four transmitters, numbered 1 to 4. A **cycle** is the time in which every station sends one frame. A **measurement** is one node in one body direction. A **checkpoint** is a known point on the way of a walk, where the person presses a button. An **update** is one or a few cycles in a row, after which the receiver shows a new position.

## Rules for the text files

They hold for `plan.csv`, `scan.csv`, `route.csv` and `walk.csv`.

- Plain ASCII text. Every line ends with LF (byte `0A`). The program also reads CR LF.
- Columns are separated by a comma, without spaces and without quotes.
- Numbers have a decimal point, no exponent, no plus sign and no thousands separator: `-61.5`, `9.0`, `12`.
- The first line gives the kind of the file and the version of its format, now 1. A file of another kind or version is refused.
- The second line gives the **site id**, 8 lowercase hex digits. The receiver copies it from the plan, or for a walk with a map from the map. The program refuses a recording with another site id.

## plan.csv

The plan of a site of 20 m x 10 m with a node every 10 m and 2 frames per direction:

```csv plan
#lorasim-plan,1
#site,32a93ba7
#name,example
#area,20.0,10.0
#station,1,0.0,0.0
#station,2,20.0,0.0
#station,3,0.0,10.0
#station,4,20.0,10.0
#radio,868100000,7,125000,13.0,10
#period,4122
#frames,2
node,x_m,y_m
1,0.0,0.0
2,10.0,0.0
3,20.0,0.0
4,20.0,10.0
5,10.0,10.0
6,0.0,10.0
```

The commands that write it:

```
python -m lorasim field new example.json --name example --width 20 --height 10 --spacing 10 --frames-per-direction 2
python -m lorasim field plan example.json --out plan.csv
```

All lines are always there, in this order:

| Line | Values |
|---|---|
| `#lorasim-plan,1` | kind and version |
| `#site` | site id |
| `#name` | name of the site, 1 to 40 of the characters A-Z a-z 0-9 space - _ |
| `#area` | width (along x) and height (along y) in m |
| `#station`, four lines | station number 1 to 4, x and y in m. A station may stand outside the area, so the values may be negative |
| `#radio` | frequency in Hz, spreading factor (7 to 12), bandwidth in Hz (125000, 250000 or 500000), Tx power in dBm, payload in bytes (10 to 255) |
| `#period` | length of a cycle in ms: the time between two frames of one station |
| `#frames` | cycles in one measurement (1 to 1000): the frames every station sends during it |
| `node,x_m,y_m` | the names of the columns below |
| the rest | one line per node: its number, x and y in m |

- The point (0, 0) is a corner of the area. x runs along the width, y along the height, 90 degrees to the left of x.
- Coordinates are rounded to 0.001 m.
- The nodes are numbered 1, 2, 3, ... in walking order: line by line, every other line backwards. There are at most 40 000.
- **Duty:** the receiver leads the person through the nodes in this order, at every node through the directions 1 to 4. The program also accepts another order.
- **Duty:** the receiver refuses a plan whose first line is not exactly `#lorasim-plan,1`.
- **Duty:** the receiver refuses a plan that was cut while it was copied: one that lacks a line of the table above, whose last line does not end with LF, or whose nodes do not run 1, 2, 3, ... without a gap.
- **Duty:** a plan cut exactly at the end of a line passes those checks. The receiver therefore shows the number of nodes, and the person compares it with the one `field plan` printed.

### Which changes need a new scan

The site id is computed from the name, the area, the `#radio` line and the nodes. When one of them changes, the id changes, and older scans no longer fit. The positions of the stations, the period and the number of frames do **not** count, so there are two rules the program cannot check:

- **Every site needs a name of its own.** Two sites with the same name, area, radio and nodes have the same id, and their scans could be mixed.
- **A station that has moved needs a new scan.** The old scan describes the old place, but the id stays the same. Describe the site again with `field new` under a new name, e.g. `example 2`: the old scans are then refused.

If a station stands where it always stood and only its coordinates were typed wrongly, write a new site file with the same name, the same options and the right `--stations`. The id stays the same, so the scan stays usable and the stations need no change. Write the plan again too, so that the receiver has the right positions.

## The four directions

The body of the person weakens the signal of a station behind them. Every node is therefore measured four times, a quarter turn apart, and the program takes the mean of the directions.

| Direction | The person faces | In the example, towards |
|---|---|---|
| 1 | +x | the side with stations 2 and 4 |
| 2 | +y | the side with stations 3 and 4 |
| 3 | -x | the side with stations 1 and 3 |
| 4 | -y | the side with stations 1 and 2 |

From one direction to the next it is a quarter turn to the left, seen from above. The person stays at the node, holds the receiver in front of the body, always at the same height, and stands still during a measurement. The receiver has no compass: it shows which way to face, and the person has to turn that way.

## scan.csv

A recording for the plan above, with node 1 in the directions 1 and 2 (the values are made up):

```csv scan
#lorasim-scan,1
#site,32a93ba7
node,direction,station,seq,rssi_dbm,snr_db
1,1,0,0,,
1,1,1,1,-21.0,12.25
1,1,2,1,-53.5,11.0
1,1,3,1,-58.0,10.75
1,1,4,1,-61.5,9.25
1,1,1,2,-21.5,12.5
1,1,2,2,-54.0,11.25
1,1,4,2,-62.0,9.0
1,1,0,2,,
1,2,0,0,,
1,2,1,1,-20.5,12.25
1,2,2,1,-60.0,10.0
1,2,3,1,-51.0,11.5
1,2,4,1,-60.5,9.5
1,2,1,2,-20.5,12.0
1,2,2,2,-59.5,10.25
1,2,3,2,-51.5,11.25
1,2,4,2,-61.0,9.25
1,2,0,2,,
```

In direction 1 the second frame of station 3 was not received: it has no row.

The file starts with three lines: the kind and version, the site id, and the names of the columns. Every row below has six columns:

| Column | Start of a measurement | Received frame | End of a measurement |
|---|---|---|---|
| `node` | the node | the same | the same |
| `direction` | 1 to 4 | the same | the same |
| `station` | 0 | 1 to 4 | 0 |
| `seq` | 0 | number of the frame, from 1 | number of frames every station has sent, 1 to 1000 |
| `rssi_dbm` | empty | RSSI, -200 to 20 | empty |
| `snr_db` | empty | SNR, -50 to 50 | empty |

- `seq` = cycle counter of the frame - cycle counter of the first cycle of the measurement + 1. All frames of one cycle have the same `seq`, and a lost frame leaves a gap.
- The frame rows of a measurement may come in any order. Each station has each `seq` at most once, and none above the `seq` of the end.
- RSSI and SNR are those the radio chip reports for the frame, not corrected and not averaged. For the SX1262 they are `RssiPkt` / -2 and `SnrPkt` / 4 (signed) of the command GetPacketStatus **(datasheet)**.

### Duties during a measurement

1. A measurement covers whole cycles. The receiver keeps the time of the cycles from every frame it hears, also between measurements. When the person has pressed the button, it waits for the next cycle to begin; that is the first cycle of the measurement.
2. While it waits for that cycle, it writes the row of the start and makes sure that it is really in the flash memory (the file is synchronized). This takes time, so it must be done before the cycle begins, or frames could be missed. If it is not done in time, the cycle after that is the first one of the measurement. After a power cut this row tells which measurement was interrupted.
3. It writes one row for every frame received, for as many cycles as `#frames` says. A frame of another site, with a wrong checksum or with a `seq` outside 1 to `#frames` gets no row.
4. After the last cycle it writes the row of the end, with `#frames` as its `seq`. The clock decides when that is, `#frames` x `#period` after the first cycle began: the measurement also ends when nothing is heard. A frame not received gets no row and is not waited for.

- If the receiver has not heard any station since it was switched on, it first listens for one whole cycle. If it still hears nothing, it measures by its own clock. When a frame arrives after all during such a measurement, it begins that measurement again, now in step with the stations.
- If the cycle counter jumps during a measurement, i.e. differs by more than one cycle from the clock of the receiver ([When the counter jumps](#when-the-counter-jumps)), because the stations were switched off and on, the receiver begins the measurement again.
- To begin a measurement again, or to repeat an older one, it writes a new start, and all rows follow anew. Nothing is deleted. The latest complete measurement of a node and direction counts.
- At the end of every measurement at the latest, all its rows are in the flash memory too, so that a power cut costs no more than the running measurement.

### Duties between measurements

**What comes next.** The next measurement is the first node and direction, in the order of the plan, that

- has no complete measurement in **any** recording of this site on the receiver, and
- is not marked as skipped.

This holds after every measurement, also after a repeated one, and after a power-up. It does not depend on which measurement was the last one in the file. When none is left, the scan is finished, and the receiver shows what was skipped.

- A recording of this site is a file whose first two lines are whole: `#lorasim-scan,1`, and `#site,` with the site id of the plan. The receiver ignores all other files here, as the program refuses them.
- A measurement is complete when the row of its start is followed by the row of its end, with no other start between them. The row of a start or an end is whole when it has all five commas. A cut one does not count.
- The recordings stay on the receiver until the scan is finished, also after they were copied to the computer. Without them it would begin at node 1 again. To scan the whole site anew, move all of them off the receiver.

**Skipping.** The person can skip a node or a single direction, e.g. where a tree stands, also while it is being measured. A skip has to survive a power cut, and `scan.csv` has no row for it:

- The receiver keeps the marks, each with node and direction, in a file of its own, together with the site id. The mark is in the flash memory before the receiver goes on to the next measurement.
- The person can still measure a skipped node and direction later, like repeating an older one. The receiver then first removes the mark and after that writes the start.
- A skip deletes nothing: a complete measurement made before still counts. The program does not know the marks. It reports a node without a measurement as not measured.
- Marks left from an earlier scan of the site must not count in a new one. When there is no recording of this site on the receiver, it therefore does three things in this order: it removes all marks of the site, it creates the new file and synchronizes its three header lines, and only then does it accept a skip. If a power cut comes before the header is whole, there is still no recording, and it begins with the first of the three again.

### Duties after a power cut

The battery may run out, or the switch may be turned, in the middle of a line. After **every** power-up the receiver either begins a new file or goes on with the last one.

To go on with a file:

1. It checks that the first two lines of the file are whole: `#lorasim-scan,1`, and `#site,` with the site id of the plan. If not, it begins a new file: the program refuses a file whose first two lines are damaged, all measurements in it included.
2. Before anything else it writes a **line end** (LF). The last line may be cut, and the next row must not be glued to it. If the last line was whole, this gives a blank line, which does no harm.

A new file gets a new name and all three header lines. An existing recording is never overwritten. The program reads several files as one scan, in the order the user names them, so the names should show the order: `scan-001.csv`, `scan-002.csv`, ...

Where the scan goes on is the same in both cases:

1. **The interrupted measurement first.** The receiver looks for the last whole row of a start in all recordings of this site, taken in their order. If no row of its end follows, that measurement was interrupted. The receiver repeats it from its start, unless it is marked as skipped. It does so also when an older complete measurement of that node and direction exists, because the person was repeating it.
2. **Then what comes next**, as described above. If no measurement was interrupted, it begins with this.

Three examples, each with the nodes 1 to 50 measured in all directions:

| What happened | Last start | The receiver goes on with |
|---|---|---|
| The person repeats node 3 in direction 2 and goes on. The battery is cut at node 51, direction 1. | 51, direction 1, no end | node 51, direction 1 |
| The battery is cut while node 3 is being repeated in direction 2. | 3, direction 2, no end | node 3, direction 2, then node 51, direction 1 |
| The battery is cut at node 51, direction 1. The receiver begins a new file, and a second cut comes in its first measurement. | 51, direction 1, no end | node 51, direction 1: the nodes 1 to 50 are complete in the older file |

If the cut comes while the row of a start is being written, that start is lost. A measurement of the plan comes next all the same. A repeat comes back only if it had been started before: then its earlier start is the last whole one, without an end, and the receiver resumes it. This happens when the receiver was just beginning the repeat again, e.g. because the cycle counter had jumped. Otherwise the earlier measurement still counts, and the person asks for the repeat again.

A power cut in the third row of a measurement, and how the file goes on:

```csv cut
2,1,0,0,,
2,1,1,1,-48.5,11.75
2,1,2,1,-4
2,1,0,0,,
2,1,1,1,-49.0,11.5
```

### What the program does with a recording

- Only a measurement with both its start and its end counts. A start before the end of the one before leaves out the unfinished one, all its frames included.
- A line that breaks a rule spoils its measurement: a wrong number of columns, something that is not a number, a value out of range, an unknown node, another node or direction than the start said, a frame that comes twice. Everything up to the next start is left out.
- After an end only a start or a blank line may follow. Anything else is left out in the same way, up to the next start. Blank lines are ignored everywhere.
- The third line, with the names of the columns, may be missing. If it is cut, it is left out like any other faulty line.
- The same node and direction measured again, later in the file or in a later file, replaces the earlier measurement. An unfinished one replaces nothing. One in which no station was heard does not replace one with frames.
- Everything left out is reported with the name of the file, the number of the line and the reason. Nodes that were not measured, or not in all four directions, stations never received and nodes where no station was heard in any direction are reported too. A node without any frame still counts as measured.
- A file given twice in one command is read once, in its first place, and reported.
- A UTF-8 byte order mark at the start of the file (`EF BB BF`) is ignored: some editors on Windows add one when the file is saved. The receiver never writes one.
- Refused as a whole: a file that cannot be read, one of another kind, version or site, and recordings that hold no complete measurement at all. One refused file stops the whole command.
- A file whose first two lines were cut by a power cut is refused too. It holds no measurement, because the receiver goes on in a new file. The user leaves it out of the command.

From the frames of one node and one station the program takes the mean RSSI in every direction, and then the mean of those directions. In the example, station 3 at node 1 has -58.0 dBm in direction 1 and (-51.0 - 51.5) / 2 = -51.25 dBm in direction 2, together -54.625 dBm.

## The radio frame

The stations send, the receiver only listens. A frame holds 10 bytes:

| Bytes | Content |
|---|---|
| 0 to 3 | site id, in the order of its hex digits: `32a93ba7` is `32 A9 3B A7` |
| 4 | station number, 1 to 4 |
| 5 to 8 | cycle counter, a whole number without sign, highest byte first |
| 9 | battery voltage in steps of 20 mV, rounded: 3.70 V is 185 |

Station 3 of the example in cycle 1000 with 3.70 V: `32 A9 3B A7 03 00 00 03 E8 B9`.

- If the `#radio` line gives a payload above 10 bytes, zeros follow up to that length. The receiver ignores them. The period was computed for this length.
- Frequency, spreading factor, bandwidth and Tx power are those of the `#radio` line. The period also assumes: coding rate 4/5, a preamble of 8 symbols, explicit header, checksum (CRC) on, and low data rate optimisation on for symbols longer than 16 ms (SF11 and SF12 at 125 kHz, SF12 at 250 kHz) and off otherwise.
- The IQ setting is the standard one, not inverted, in all five devices. It does not change the period.
- The Tx power may have a fraction, and the chip takes whole dBm **(datasheet)**: round down, never up. If it is outside the range of the chip, refuse the plan. `field new` and `field plan` warn when the power, with the antenna gain of the site file, exceeds the legal limit of the sub-band.

**Duties of the stations**

- In every cycle each station sends exactly one frame, and the frames of two stations never overlap.
- The **cycle counter** goes up by 1 from cycle to cycle, and all four stations send the same number in the same cycle. The receiver counts the frames with it, also those it did not receive.
- A cycle lasts `#period` ms. No station sends more often: the period keeps the legal duty cycle of the sub-band.

## map.bin

The map holds everything the receiver needs to show the position during a walk: the area, the stations, the radio settings, the expected RSSI of every station anywhere in the area, how uncertain it is, and the numbers of the calculation. For a walk with a map the receiver needs no plan and no scan. The commands that write the map:

```
python -m lorasim field scan example.json scan-001.csv scan-002.csv
python -m lorasim field map example.json scan-001.csv scan-002.csv --out map.bin
```

With `--refresh walk-001.csv` the second command also corrects the map by a [refresh walk](#the-refresh-walk).

The file may have any name; it is called `map.bin` here. It is binary: a header of 128 bytes, two groups of grids, and a checksum. All numbers are little-endian (lowest byte first). `u8`, `u16` and `u32` are whole numbers without sign of 1, 2 and 4 bytes, `i16` is one with sign of 2 bytes (two's complement), `f32` is a 32-bit IEEE 754 float.

| Offset | Type | Content |
|---|---|---|
| 0 | char x 4 | `LMAP`, the bytes `4C 4D 41 50` |
| 4 | u16 | version of the format, 1 |
| 6 | u16 | size of the header in bytes, 128 |
| 8 | u32 | size of the whole file in bytes, 132 + 16 nx ny |
| 12 | u32 | site id. As 8 lowercase hex digits it is the one of the plan: `32a93ba7` is the number 0x32A93BA7, in the file the bytes `A7 3B A9 32`. In the radio frame the order is the other way round |
| 16 | f32 | width of the area, along x, m |
| 20 | f32 | height of the area, along y, m |
| 24 | f32 x 8 | x and y of station 1, x and y of station 2, then 3 and 4, m |
| 56 | u16 | nx, columns of the grids, at least 2 |
| 58 | u16 | ny, rows of the grids, at least 2 |
| 60 | u8 | usable stations: bit 0 (the lowest) is station 1, bit 3 is station 4. A station whose bit is 0 was never received in the scan. At least one of the four is usable. Ignore the bits 4 to 7 |
| 61 | u8 | bit 0: 1 when the map was corrected by a refresh walk, else 0. The bit changes the meaning of the body loss at offset 96. The other bits are 0; ignore them |
| 62 | u16 | number of particles, 100 to 10,000 |
| 64 | u32 | radio: frequency, Hz |
| 68 | u32 | radio: bandwidth, Hz |
| 72 | u8 | radio: spreading factor |
| 73 | u8 | radio: payload, bytes |
| 74 | u16 | frames of a station averaged in one update, at least 1 |
| 76 | u32 | period: time between two frames of one station (a cycle), ms, at least 1 |
| 80 | f32 | correlation distance of the errors of the map, m |
| 84 | f32 | noise variance of one update, dB², to be used as it is |
| 88 | f32 | receiver offset, what the receiver reports too much: mean, dB |
| 92 | f32 | receiver offset: standard deviation, dB |
| 96 | f32 | body loss, dB: the lowest value, or the mean when the bit at offset 61 is 1 |
| 100 | f32 | body loss, dB: the highest value, or the standard deviation when the bit at offset 61 is 1 |
| 104 | f32 | mean duration of a straight leg of a walk, s |
| 108 | 20 bytes | zero; ignore them |
| 128 | i16 x 4 nx ny | expected RSSI in steps of 0.01 dBm, the grid of station 1, then those of 2, 3 and 4 |
| 128 + 8 nx ny | u16 x 4 nx ny | variance of the expected RSSI in steps of 0.01 dB², in the same order. 65535 means 655.35 dB² or more |
| 128 + 16 nx ny | u32 | CRC-32 of all bytes before it |

- Every number of the header lies at a multiple of its own size, so a C structure without added gaps can be laid over it.
- **Grids.** A grid goes row by row, the row at y = 0 first, and in a row from x = 0 on. The cell in column i (0 to nx - 1) and row j (0 to ny - 1) lies at x = i · width / (nx - 1), y = j · height / (ny - 1), so the outer cells lie on the edges of the area. Its number is c = j · nx + i. For station s (1 to 4) its RSSI stands at offset 128 + 2 · ((s - 1) · nx · ny + c), its variance at 128 + 8 · nx · ny + 2 · ((s - 1) · nx · ny + c).
- An RSSI of -6325 is -63.25 dBm, a variance of 900 is 9 dB², which is a standard deviation of 3 dB. The grids of a station that is not usable hold 0 everywhere and mean nothing.
- The expected RSSI is the mean over all body directions, for a receiver without an offset. The variance holds the uncertainty of the map and an allowance for changes of the site since the scan.
- **Size.** The format allows 2500 to 10,000 cells, 40,132 to 160,132 bytes. The program writes at most 5000 cells, so at most 80,132 bytes.
- **CRC-32** is the one of ZIP and PNG files: polynomial 0x04C11DB7, computed lowest bit first (0xEDB88320), start value and final XOR 0xFFFFFFFF. The nine characters `123456789` give 0xCBF43926.
- The **map id** is this checksum as 8 lowercase hex digits. `field map` prints it. Any change to the map gives another map id, also one that leaves the site id as it is, such as a corrected station position, a further scan or a refresh walk.

### Duties when a map is loaded

The receiver checks the map every time it loads it, at the latest when a walk starts. It checks in this order and stops at the first check that fails.

| Check | If it fails, the receiver says |
|---|---|
| The first 4 bytes are `LMAP` | this is not a map |
| The version is 1, if the file has at least 6 bytes. This comes before the checks below, because another version may be laid out differently | the map has a newer format, the firmware is too old for it |
| The file has at least 132 bytes, and exactly as many as the number at offset 8 says | the map is damaged: it was cut or is too long |
| The CRC-32 is right | the map is damaged |
| The size of the header is 128; nx and ny are at least 2; nx · ny is 2500 to 10,000; the size of the file is 132 + 16 nx ny; at least one of the four stations is usable, whatever the bits 4 to 7 at offset 60 say; the particles, frames and period are in the ranges of the table; no `f32` is infinite or not a number; width, height, correlation distance, noise variance and duration of a leg are above 0; the standard deviation of the offset and both numbers of the body loss are not below 0 | the map holds numbers that are not allowed |
| The site id is the one of the plan in use, if the receiver has one | the map is of another site |
| The memory is enough for the particles and the grids, see [Memory](#memory-and-computing-time) | the map is too large for this receiver |

- **Duty:** the receiver does not use a map that fails a check, not even in part, and shows no position with it. It says so, and does not go back to an older map without asking. It does not delete or change the file. The remedy is to copy the map again, for a newer format also new firmware.
- **Duty:** the receiver shows the site id and the map id of the map it uses. An older map of the same site passes all checks, so only the person can tell it: the map id must be the one `field map` printed last.
- **Duty:** it checks the bytes that it then uses, i.e. it reads the file into the memory first and checks it there.
- Without a plan the receiver cannot see that a map is of another site. No wrong position comes from it, because frames with another site id than that of the map are never used. If it receives only such frames, it says that the map and the stations are of different sites.

## route.csv

A walk leads along a route of numbered checkpoints: known points that the person walks to one after the other, straight from each to the next. At every checkpoint they press a button. From the presses the program knows where the person really was. A route for the example site with three checkpoints:

```csv route
#lorasim-route,1
#site,32a93ba7
point,x_m,y_m
1,0.0,0.0
2,20.0,0.0
3,20.0,10.0
```

The command that writes it. The second form writes a route for a [refresh walk](#the-refresh-walk): parallel lines over the whole area, here at most 2 m apart, with a checkpoint at both ends of each:

```
python -m lorasim field route example.json --points 0,0 20,0 20,10 --out route.csv
python -m lorasim field route example.json --lines 2 --out refresh-route.csv
```

The file starts with three lines: the kind and version, the site id, and the names of the columns. Then comes one line per checkpoint: its number, x and y in m, rounded to 0.001 m.

- The checkpoints are numbered 1, 2, 3, ... in walking order. There are 2 to 999.
- They lie inside the area, its edges included. Two that follow each other are at least 1 m apart. The same place may come again later in the route.
- **Duty:** the receiver refuses a route whose first line is not exactly `#lorasim-route,1`, and one of another site: its site id must be the one of the map in use, or without a map the one of the plan.
- **Duty:** it refuses a route that was cut while it was copied: one that lacks one of the first three lines, whose last line does not end with LF, whose checkpoints do not run 1, 2, 3, ... without a gap, or that has fewer than 2 of them.
- **Duty:** a route cut exactly at the end of a line passes those checks. The receiver therefore shows the number of checkpoints, and the person compares it with the one `field route` printed.
- The receiver may hold several routes; the person chooses one before the walk.
- A walk without a route is allowed too. It has no presses, so the program shows where the person went but cannot say how far that is from the truth.

## walk.csv

One file is one walk. The recording of a walk along the route above, with the map of the example site:

```csv walk
#lorasim-walk,1
#site,32a93ba7
#map,b180432f
#period,4122
#update,1
time_ms,event,number,x_m,y_m,rssi_dbm,snr_db
0,point,1,0.0,0.0,,
515,frame,1,,,-10.5,31.75
1545,frame,2,,,-35.5,31.75
2576,frame,3,,,-32.5,31.75
3606,frame,4,,,-28.5,31.75
4122,live,4,2.575,2.06,,
4637,frame,1,,,-29.5,31.75
5667,frame,2,,,-36.0,31.75
6698,frame,3,,,-31.5,31.75
7728,frame,4,,,-29.0,31.75
8244,live,4,4.085,2.387,,
8759,frame,1,,,-28.5,31.75
9789,frame,2,,,-29.5,31.75
10820,frame,3,,,-38.5,31.75
11850,frame,4,,,-24.0,31.75
12366,live,4,7.009,2.705,,
12881,frame,1,,,-34.0,31.75
13911,frame,2,,,-23.5,31.75
14942,frame,3,,,-36.0,31.75
15972,frame,4,,,-31.5,31.75
16488,live,4,9.599,2.891,,
17003,frame,1,,,-35.0,31.75
18033,frame,2,,,-17.5,31.75
19064,frame,3,,,-36.0,31.75
20094,frame,4,,,-31.5,31.75
20096,point,2,20.0,0.0,,
20610,live,4,12.494,2.48,,
21125,frame,1,,,-45.5,31.75
22155,frame,2,,,-18.0,31.75
23186,frame,3,,,-29.5,31.75
24216,frame,4,,,-30.0,31.75
24732,live,4,14.891,2.461,,
25247,frame,1,,,-46.0,31.75
26277,frame,2,,,-15.0,31.75
27308,frame,3,,,-28.5,31.75
28338,frame,4,,,-28.0,31.75
28854,live,4,16.189,2.156,,
29369,frame,1,,,-47.5,31.75
29453,point,2,20.0,0.0,,
30399,frame,2,,,-18.0,31.75
31430,frame,3,,,-34.0,31.75
32460,frame,4,,,-31.5,31.75
32976,live,4,16.388,1.977,,
33491,frame,1,,,-44.5,31.75
34521,frame,2,,,-31.0,31.75
35552,frame,3,,,-33.0,31.75
36582,frame,4,,,-24.5,31.75
36816,point,3,20.0,10.0,,
36816,end,,,,,
```

It is the walk of a virtual receiver, written by these commands:

```
python -m lorasim field simulate-scan example.json --out scan.csv
python -m lorasim field map example.json scan.csv --out map.bin
python -m lorasim field simulate-walk example.json route.csv --map map.bin --walk 13 --out walk.csv
```

On another computer the last digits may differ, and with them the map id. What it shows:

- The person stands at checkpoint 1 at the very beginning, reaches checkpoint 2 after 20.096 s, waits there until 29.453 s, and ends the walk at checkpoint 3.
- A cycle lasts 4122 ms, and an update is one cycle. The walk has 8 whole updates; the ninth is cut short by the end, so it has frames but no live position.
- The virtual stations send in the order of their numbers, each in the middle of its own quarter of the cycle: 515, 1545, 2576 and 3606 ms after the cycle began.
- Every frame was received here. A frame not received has no row, and the live position of its update then counts one station less.
- The SNR is always 31.75 dB because the stations are near: it is the largest value that fits into the byte in which the chip reports it **(datasheet)**.

### Header

The file starts with six lines, always all of them and in this order:

| Line | Values |
|---|---|
| `#lorasim-walk,1` | kind and version |
| `#site` | site id |
| `#map` | [map id](#mapbin) of the map in use, 8 lowercase hex digits, or `none` for a walk without a map |
| `#period` | length of a cycle in ms: the number at offset 76 of the map, without a map `#period` of the plan |
| `#update` | F, the cycles in one update: the number at offset 74 of the map. Without a map see below |
| `time_ms,event,number,x_m,y_m,rssi_dbm,snr_db` | the names of the columns below |

Without a map the receiver works out F from the period: 2000 divided by the period in ms, rounded to a whole number, but at least 1. A half is rounded to the even number. In C++ that is `max(1L, lrintf(2000.0f / period))`. An update then lasts about 2 s, or one cycle if a cycle is longer:

| Period, ms | 2000 / period | F |
|---|---|---|
| 4122 | 0.49 | 1 |
| 1000 | 2 | 2 |
| 800 | 2.5 | 2 |
| 445 | 4.49 | 4 |

A map holds F worked out before the period was rounded to whole ms, which in rare cases is one more or less. With a map the receiver therefore always takes F from it.

### Rows

Every row below the header has seven columns: the time, the event, and five that depend on it. A cell not named here is empty, but its comma is there.

| Event | `number` | `x_m`, `y_m` | `rssi_dbm`, `snr_db` | When |
|---|---|---|---|---|
| `frame` | station, 1 to 4 | empty | RSSI, -200 to 20, and SNR, -50 to 50 | a frame was received |
| `point` | checkpoint, 1 to 999 | those of the checkpoint | empty | the person pressed the button at a checkpoint |
| `undo` | checkpoint whose press is taken back | empty | empty | the person took back the latest press |
| `live` | stations heard in the update, 0 to 4 | the position shown, m | empty | an update has been calculated |
| `end` | empty | empty | empty | the person ended the walk |

- `time_ms` is a whole number of ms since cycle 0 of the walk began, 0 to 86,400,000 (24 hours). [The clock of a walk](#the-clock-of-a-walk) says how to work it out.
- **frame:** RSSI and SNR are those of `scan.csv`, as the chip reports them. Every station has at most one row per cycle. A frame gets a row when its checksum is right, its site id is the one in the header and its station number is 1 to 4, also when the map cannot use that station. Every frame has a row of its own, also when an update averages several.
- **point:** number, x and y are copied from the route exactly as they stand there, so all presses of a checkpoint have the same coordinates.
- **live:** `time_ms` is the end of the update, (k + 1) · F · period for update k, not the time when the calculation was ready. `number` counts only stations that are usable according to the map. The position is written in m with up to 3 decimals. It lies inside the area, also after rounding: with fewer decimals than the area has, limit it once more. There is one row for every update, from the first one on in which a usable station was heard; later updates without any have a row with the number 0. Without a map there are no `live` rows. If the position is not a finite number, the update has none either.
- The rows may stand in any order, except that `end` is the last line, and that `point` and `undo` rows of the same time stand in the order in which they happened. A `live` row may therefore come below frames of the next update.

### The clock of a walk

The receiver keeps two things during a walk: the number c of the running **cycle**, and the moment of its own clock when that cycle began. The time now, for every row but `frame` and `live`, is

time_ms = c · period + p, where p is the time since the cycle began, at least 0 and at most period - 1.

When the cycle has lasted `period` ms, the next one begins: c goes up by 1, and the moment by `period`. So the cycles go on when nothing is heard.

**Cycle 0** is the first whole cycle that begins after the person started the walk and after the receiver has heard a station of the site since it was switched on. A station heard before counts, e.g. on an earlier walk, if the receiver has kept the time of the cycles since. The receiver remembers the cycle counter that belongs to cycle 0. While it waits for cycle 0, frames get no row, but every one it hears tells it anew when that cycle begins and which counter it has.

**Every frame corrects the clock.** Its cycle is n = its cycle counter - the counter of cycle 0. The turn of its station ends a known time after the beginning of a cycle, call it D, so its cycle began D before the frame was completely received.

| n is | Meaning | What the receiver does |
|---|---|---|
| c | nothing special | |
| c + 1 | its clock is a little slow, cycle n has begun already | it goes on to cycle n first. If this ends an update, the update is calculated without this frame |
| c - 1 | its clock is a little fast, cycle n is still running | c stays: it never goes down. If n is -1, the walk had not begun, and the frame gets no row |
| anything else | the counter has jumped, see below | |

Then it corrects the moment when cycle c began. After a frame with n = c - 1 this moment is still to come, and p stays 0 until then. The row of the frame gets the time

n · period + the time from the beginning of cycle n to the end of its reception, at least 0 and at most period - 1.

So the row always says the cycle of the stations, whatever the clock of the receiver did, and the clock never drifts away from the stations. If the update of cycle n has already been calculated, the frame still gets its row, but the position does not use it.

The program sorts presses by their time. A correction can set the clock back by some ms, so a `point`, `undo` or `end` row whose time would be smaller than that of an earlier `point`, `undo` or `live` row gets that time instead. The time of `end` must also not be smaller than that of any `frame` row.

#### When the counter jumps

A difference of more than one cycle is no error of the clock: even one that is wrong by 100 ms in 1000 s needs 10,000 cycles without any frame to be off by one. The stations were switched off and on, and their counter began anew. The walk goes on:

1. The receiver works out when the cycle of that frame began: t = c · period + the time since cycle c began - D, still by its old clock.
2. This cycle gets the next whole number after t / period, that is floor(t / period) + 1. It is c or c + 1.
3. If it is c + 1, the receiver goes on to it as after any other cycle, and calculates the update that this may end.
4. From now on n is counted from the new counter: the counter of cycle 0 becomes the counter of the frame minus the number from step 2. It can be negative or wrap around, which does no harm in 32 bits. The frame gets its row and corrects the clock as above.

Example with a period of 4122 ms: cycle 10 has lasted 2780 ms when a frame of station 2 with a new counter arrives, and D is 1545 ms. Its cycle began at t = 41,220 + 2780 - 1545 = 42,455, which is 10.3 cycles. It becomes cycle 11, and the row of the frame gets the time 11 · 4122 + 1545 = 46,887.

No cycle number is left out or used twice, no frame is discarded, and the updates keep their borders. While the stations were off, the clock went on and calculated the updates without any station heard. Only `time_ms` gains less than one cycle at every jump.

### Buttons

The receiver shows the number of the next checkpoint. At the beginning of a walk it is checkpoint 1. The person needs four commands:

| Command | When the person uses it | Row | Next checkpoint afterwards |
|---|---|---|---|
| next checkpoint | on reaching it | `point` with its number | the one after it |
| same checkpoint, I walk on | on leaving a checkpoint after a pause there | `point` with the number of the latest press that counts | stays |
| skip the next checkpoint | it cannot be reached | none: its number is missing in the file | the one after it |
| undo | the latest press was a mistake | `undo` with the number of that press | the one after the latest press that still counts, or checkpoint 1 when none does |

- A press **counts** until it is taken back. Every undo takes back the latest press that still counts, so several in a row take back several presses. Taking back the second press at a checkpoint leaves the first one.
- After an undo, checkpoints skipped since the latest press that still counts have to be skipped again.
- When no press counts, "same checkpoint" and "undo" do nothing and write no row. When there is no next checkpoint, "next" and "skip" do nothing, and the receiver says that the route is finished. The walk goes on until the person ends it.
- The numbers of the presses that count therefore never go down. The receiver has to remember all of them, because the person may take back one after the other.
- **Duty:** the receiver accepts these commands only after cycle 0 has begun, and shows that it has.
- **Duty:** it shows what every press did: the checkpoint pressed, skipped or taken back, and the next one.
- A checkpoint pressed three times or more means that the person stood there from the first press to the last.

A press by mistake halfway to checkpoint 2, taken back and repeated in the right place:

```csv undo
0,point,1,0.0,0.0,,
11200,point,2,20.0,0.0,,
12900,undo,2,,,,
20096,point,2,20.0,0.0,,
```

### When a row is written

| Row | Written | In the flash memory (the file is synchronized) |
|---|---|---|
| the six lines of the header | when the person starts the walk | before cycle 0 begins. If it is not done in time, the cycle after that is cycle 0 |
| `frame`, `point`, `undo` | when it happens | at the end of its update at the latest |
| `live` | when the update has been calculated | at the end of the next update at the latest |
| `end` | when the person ends the walk, after all other rows | at once |

- **Duty:** every walk gets a new file with a new name. An existing recording is never overwritten. The names should show the order: `walk-001.csv`, `walk-002.csv`, ...
- **Duty:** the receiver goes on receiving while it writes, synchronizes and calculates.
- **Duty:** when the person ends the walk, the receiver finishes the calculation that is running and writes its `live` row. Then it writes `end`, with the time of the button, or the time of the latest row if that is larger. Only when `end` is in the flash memory does it say that the walk is saved. An update that is not over is not calculated; its frames stay in the file.
- **Duty:** a walk ends at 86,400,000 ms at the latest. The receiver then ends it by itself, with an `end` row of this time.
- If the person ends the walk before the first update is over, the receiver says that the walk is too short: the program refuses the file. Before cycle 0 has begun there is no time yet that `end` could have, so the receiver then writes no `end`.

### After a power cut in a walk

A walk is over when the power is cut, because the clock of the receiver is lost. This is unlike a scan. **Duty:** after a power-up the receiver never goes on with the file of a walk and writes nothing into it. It keeps the file: everything up to the last synchronized row is good, and the program reads it.

To walk on, the person starts a new walk with a new file. It begins with new particles and with checkpoint 1; they skip the checkpoints that are behind them. If the power was cut before the whole header was in the flash memory, the file holds nothing, and the program refuses it. The user leaves it out.

### The refresh walk

After the scan the site changes, and the receiver offset and the body loss of the person are not known. The refresh walk finds all this: shortly before the actual walk the person walks once along known lines across the area. The program corrects the map with that recording:

```
python -m lorasim field map example.json scan.csv --refresh walk-001.csv --out map.bin
```

The recording has the same form, and every duty above holds. What differs from the actual walk:

| | Refresh walk | Actual walk |
|---|---|---|
| Purpose | corrects the map | shows the position; the program improves and checks it afterwards |
| Route | lines over the whole area, `field route --lines` | any, `field route --points` |
| Map | not needed. Without one the receiver takes the site id, the radio settings and the period from the plan, and the file has `#map,none` and no `live` rows | the latest one, with the site id, the radio settings, the period and F |
| Read by | `field map --refresh` | `field walk` |

- The refresh walk may also be recorded with an older map of the site. The program then ignores the live positions.
- The same person carries the same receiver as on the actual walk, in front of the body and at the same height. They look where they walk: the program takes the direction of the line for the direction of the body.
- The program uses the updates whose middle lies on the way between two checkpoints pressed one after the other and in which a station known from the scan was heard. Pauses at a checkpoint do not count. It needs at least 20 such updates and refuses the recording otherwise.
- So the person has to walk for at least 20 · T, T being the duration of an update: 82 s in the example, where T is 4.122 s. On a small site the lines must be close enough for that. At 1 m/s the lines 2 m apart from [route.csv](#routecsv) take 108 s; lines 5 m apart would take only 45 s.
- The corrected map has a new map id, and bit 0 at offset 61 is 1. The receiver uses it like any other map.
- An actual walk without a map is possible too: the receiver then shows no position, and `field walk` works out the route afterwards. The file must have the F of the map given to `field walk`, or the program refuses it. F worked out from the period can differ from it by one, e.g. with a period of 445 ms, so the actual walk should be recorded with the map.

### What the program does with a walk

**The known position.** Between two presses that count and follow each other in time, the position of the person is taken as follows:

- both at the same checkpoint: the person stood there,
- at a checkpoint and the one with the next number: the person walked the straight line between them at **even pace**,
- anything else, e.g. because a checkpoint was skipped: unknown.

Before the first press and after the last one it is unknown too. The program never guesses it. This is why the person must press on arriving, press again before walking on after a pause, walk straight, and not stop between two checkpoints.

For every update the program takes the known position in its middle, (k + 0.5) · F · period, and compares with it the live position of that update and the corrected one. In the example the middle of update 7 is at 7.5 · 4122 = 30,915 ms. It lies between the presses at 29,453 ms (checkpoint 2, second press) and 36,816 ms (checkpoint 3). The share of the way is (30,915 - 29,453) / (36,816 - 29,453) = 1462 / 7363 = 0.1986, so the known position is x = 20 m, y = 0.1986 · 10 m = 1.986 m. The live position of this update stands in the row with the time 8 · 4122 = 32,976: it is 3.61 m away.

**The corrected route.** `field walk` works out the route anew from the map and all `frame` rows, with the later frames helping the earlier positions. It uses neither the presses nor the live positions.

**The end of a walk.** The walk has as many updates as fit whole before its `end`. Without an `end` it ends with the cycle of its last frame.

**Faulty rows.** A row that breaks a rule is left out alone, and the others count. The program reports the name of the file, the number of the line and the reason. Each of these rows would be faulty in the example:

| Row added to the example | Fault |
|---|---|
| `5000,frame,1,,,-60.0` | not seven columns |
| `5000.5,frame,1,,,-60.0,9.5` | the time is not a whole number from 0 to 86,400,000 |
| `5000,pause,,,,,` | an unknown event |
| `9000,frame,5,,,-60.0,9.5` | the number is out of its range |
| `36000,point,1000,20.0,10.0,,` | the number is out of its range |
| `35000,frame,4,,,-200.5,9.5` | the RSSI is out of its range, or the SNR |
| `35000,frame,4,20.0,5.0,-60.0,9.5` | a cell is filled that must be empty |
| `36000,point,3,20.0,10.1,,` | the position is outside the area |
| `5000,frame,1,,,-60.0,9.5` | a second frame of the station in the cycle |
| `35000,live,4,18.0,3.0,,` | the time is not the end of an update |
| `32976,live,4,18.0,3.0,,` | a second position of the update |
| `36000,point,1,0.0,0.0,,` | a smaller number than an earlier press that counts |
| `25000,point,2,19.0,0.0,,` | other coordinates than the press before at the same checkpoint |
| `30000,undo,3,,,,` | the latest press before it that counts has another number, or there is none |
| `36817,frame,1,,,-60.0,9.5` | later than the end |

Also left out: every row below `end`, `live` rows in a file with `#map,none`, and a last line without a line end, because the battery was cut in it. Of two rows of which only one may stand there, the first line counts. Blank lines and a byte order mark are ignored, as in a scan.

**Warnings.** The program reads the walk, but also reports a walk without an `end`, checkpoints not pressed between the first and the last pressed one, and in `field walk` a recording made with another map than the one given.

**Refused as a whole:** a file that cannot be read, one of another kind, version or site, one whose header lacks a line or has a faulty one, and a walk without any good `frame` row, without a whole update, or without a frame in a whole update. The period must be the one of the map given to `field walk`, or for `field map --refresh` the one of the site; so must F, where `field map --refresh` accepts both the F of a map of the site and the one worked out from the period.

## Live position

This section gives the whole calculation of the position on the receiver, from the frames to the coordinates. It needs `map.bin`, the RSSI of the frames, random numbers and a clock, nothing else: no compass, no step counter, no GPS and no start position.

The method is a particle filter. A **particle** is one guess of everything the receiver does not know: where the person is, how they walk, how they hold their body, and what the map says wrongly there. The receiver keeps a few thousand of them. All of them walk about at random as people walk; those that fit the RSSI get a larger weight and are copied, the others die out. The position is the weighted mean.

### Updates

An **update** covers F whole cycles in a row, F being the frames per update at offset 74. It lasts

T = F · period / 1000 seconds.

1. For the walk the receiver sets the radio as the map says, with the further settings listed in [The radio frame](#the-radio-frame). It numbers the cycles as described under [The clock of a walk](#the-clock-of-a-walk). Update k, from 0, covers the cycles k · F to (k + 1) · F - 1.
2. It uses a frame when its checksum is right, its site id is the one of the map and its station number is 1 to 4. These are the frames with a row in `walk.csv`, except those whose update has already been calculated, as described in [The clock of a walk](#the-clock-of-a-walk).
3. For every station it takes the mean of the RSSI, in dBm, of the frames received in the update: their sum divided by the number received, not by F. The RSSI is the one the chip reports, as in `scan.csv`, without any correction. Example with F = 2: -60.0 and -61.0 give -60.5; with only -62.0 received it is -62.0.
4. A station without any frame in the update is **not heard**. It gets no replacement value, neither the last RSSI nor a very low one.
5. At the end of the F cycles, by the clock, the calculation below runs once and gives one position. It must be finished before the next update ends, and meanwhile the receiver keeps receiving the frames of the next one.

**Duty:** every update stands for the time T, so each is calculated exactly once and in order, also when no station was heard in it. The clock ends the updates, not the frames, so there is never an update to make up, and none is calculated for the time before cycle 0.

That holds when the cycle counter jumps too, because the stations were switched off and on. The receiver then discards no frame and begins no new series of updates: the new cycles go on with the next cycle number of the walk, as described under [When the counter jumps](#when-the-counter-jumps), and the running update ends after its last cycle as always.

The position belongs to the middle of the update. It is therefore T/2 old when the update ends.

### The start of a walk

The receiver draws all particles anew at the start of every walk, as described under [Step 0](#step-0-new-particles). The first update covers the cycles 0 to F - 1. Cycle 0 is the first whole cycle after a station was heard. Unlike a scan, a walk never starts by the clock of the receiver alone: until a station is heard, it waits.

The particles start all over the area, so nobody has to say where the walk begins. It takes a while until they have found the person: the errors given below leave out the first 60 s. Before any station was heard the position is just about the middle of the area. **Duty:** the receiver shows no position before the end of the first update in which a station was heard, and shows with every position how many stations were heard in the update. For both, only stations that are usable according to the map count: the calculation ignores the others. If the first updates have none, they are calculated all the same.

The person carries the same receiver as in the scan, in front of the body, at the same height, and looks where they walk. The calculation relies on it.

### Numbers from the map

s is the number of a station, 1 to 4, and c that of a cell, from 0, as in the section on [map.bin](#mapbin).

| Name here | Offset in map.bin | Meaning |
|---|---|---|
| W, H | 16, 20 | width and height of the area, m |
| sx[s], sy[s] | 24 to 52 | position of station s, m |
| nx, ny | 56, 58 | columns and rows of the grids |
| usable[s] | 60 | whether the map knows station s: bit s - 1 |
| refreshed | 61 | bit 0: which meaning body1 and body2 have |
| N | 62 | number of particles |
| F, period | 74, 76 | frames per update; length of a cycle, ms |
| L | 80 | correlation distance, m: how far one has to walk until the map errs differently |
| R | 84 | noise variance of one update, dB². The program has added everything the calculation needs. Do not divide it by the number of frames received |
| offset_mean, offset_sd | 88, 92 | receiver offset, dB |
| body1, body2 | 96, 100 | body loss, dB |
| leg | 104 | mean duration of a straight leg, s |
| rssi[s][c] | from 128 | expected RSSI of station s in cell c, dBm: the i16 / 100 |
| variance[s][c] | from 128 + 8 nx ny | its variance, dB²: the u16 / 100 |

The program computes L, R, the RSSI and its variance from the scan. The leg (now 0.25 s for every metre of W + H, at most 120 s) is an assumption of the program. So are the receiver offset (now the mean 0 and the standard deviation 5 dB) and the body loss (now 0 to 15 dB) without a refresh walk; with one, the program finds both on that walk. The receiver takes them from the map all the same and does not build them in: a later version of the program may write others.

### Constants of the firmware

These are the same for every site, so they are not in the map. Those down to WANDER_SPEED describe how people walk. **They are assumptions**: they come from no measurement of real people. STEP_MAX, STEPS_MAX, RESAMPLE and the JITTER values are settings of the method.

| Name here | Value | Unit | Meaning |
|---|---|---|---|
| V_MIN, V_MAX | 0.5, 1.5 | m/s | slowest and fastest walking speed |
| STAND_START | 0.1 | | share of the particles that stand still at the start |
| TURN_SD | 0.349066 (20 degrees) | rad | standard deviation of the angle between the body and the walking direction |
| STAND_SHARE | 0.3 | | share of the straight legs that end with a stop |
| STAND | 17 | s | mean length of a stop |
| WANDER_POS | 0.15 | m | standard deviation of the straying after one second, in x and in y |
| WANDER_DIR | 0.03 | rad | the same for the walking direction |
| WANDER_SPEED | 0.03 | m/s | the same for the speed |
| STEP_MAX | 5 | s | a longer update is walked in several steps |
| STEPS_MAX | 60 | | at most so many steps per update |
| RESAMPLE | 0.5 | | below this share of effective particles they are drawn anew |
| JITTER_OFFSET | 0.1 | dB | standard deviation of the change of the offset when particles are copied |
| JITTER_BODY | 0.1 | dB | the same for half the body loss |
| JITTER_TURN | 0.02 | rad | the same for the turn of the body |

### What a particle holds

16 floats of 32 bits, 64 bytes:

| Name here | Unit | Meaning |
|---|---|---|
| x, y | m | position |
| direction | rad | walking direction: 0 along +x, π/2 along +y |
| speed | m/s | 0 while standing |
| turn | rad | the body against the walking direction |
| offset | dB | receiver offset |
| half | dB | half the body loss |
| logw | | natural logarithm of the weight, up to a constant that is the same for all particles |
| error[4] | dB | per station: how much more is received at this place than the map says |
| var[4] | dB² | per station: the variance of that error, i.e. how uncertain it still is |

All calculations are made with 32-bit floats. With 64 bits the positions are not measurably better **(simulated)**, and the chip computes them much more slowly **(datasheet)**: in C++ write `expf`, `sqrtf`, `0.5f`.

### Random numbers

- `U()` is uniform from 0 up to, but not including, 1. From a random `uint32_t r` take `(r >> 8) * (1.0f / 16777216.0f)`; `r / 4294967296.0f` can be rounded up to 1.
- `Z()` is normal with the mean 0 and the standard deviation 1. For example, two new numbers u and v of `U()` give two independent ones: √(-2 ln(1 - u)) · cos(2πv) and √(-2 ln(1 - u)) · sin(2πv).

Every `U()` and `Z()` below is a **new** number, for every particle and every place where it stands; the one exception is marked in step 5. Any good generator of 32-bit numbers will do, and any start value, but not the same one before every update. The order in which the numbers are drawn does not matter.

### Prepared once per walk

```
T        = F * period / 1000                  seconds, as a float
steps    = min(STEPS_MAX, ceil(T / STEP_MAX))
dt       = min(T / steps, STEP_MAX)           seconds of one step
p_leg    = 1 - exp(-dt / leg)                 probability that a straight leg ends in one step
p_stand  = 1 - exp(-dt / STAND)               probability that a stop ends in one step
w_pos    = WANDER_POS   * sqrt(dt)
w_dir    = WANDER_DIR   * sqrt(dt)
w_speed  = WANDER_SPEED * sqrt(dt)
```

With T = 4.122 s there is one step of 4.122 s, with T = 12 s there are three of 4 s. Only an update of more than 300 s is walked for less than its time.

### Step 0: new particles

Once at the start of a walk, for every particle:

```
x         = W * U()
y         = H * U()
direction = (2 * U() - 1) * π
speed     = 0                                 if U() < STAND_START
            V_MIN + (V_MAX - V_MIN) * U()     otherwise
turn      = TURN_SD * Z()
offset    = offset_mean + offset_sd * Z()
half      = 0.5 * (body1 + (body2 - body1) * U())     if refreshed is 0
            0.5 * |body1 + body2 * Z()|               if refreshed is 1
logw      = 0
error[s]  = 0                                 for all four stations
```

`var` gets its value in the first update.

### The steps of one update

Steps 1 to 3 need no other particle, so they can be done for one particle after the other. Steps 4 and 5 need the results of all of them.

| Step | What | Random numbers per particle |
|---|---|---|
| 1 | the particle walks on for the time T; **not in the first update** of a walk | per step of dt: walking 2 `Z()`, everybody 1 `U()`; when a leg or a stop ends 2 to 5 `U()` more; walking at the end 2 `Z()` |
| 2 | its map error is partly forgotten; **in the first update** its variance is set instead | none |
| 3 | every station heard changes its weight and its map error | none |
| 4 | the position is the weighted mean | none |
| 5 | if few particles carry the weight, copy the heavy ones over the light ones | 1 `U()` for all together, 3 `Z()` for every particle |

#### Step 1: walk

`clip(v, a, b)` is v, but at least a and at most b. In every update but the first:

```
x0 = x;  y0 = y                               the place at the last update, needed in step 2
repeat steps times:
    walks = speed > 0
    if walks:                                 direction and speed change a little
        direction = direction + w_dir * Z()
        speed     = clip(speed + w_speed * Z(), V_MIN, V_MAX)
    vx = speed * cos(direction);  vy = speed * sin(direction)
    x1 = x + dt * vx;  y1 = y + dt * vy
    outside = x1 < 0 or x1 > W or y1 < 0 or y1 > H
    u = U()
    if (walks and (u < p_leg or outside)) or (not walks and u < p_stand):
        part = dt * U()                       until then the particle goes on as before
        cx = clip(x + part * vx, 0, W)
        cy = clip(y + part * vy, 0, H)
        if not walks or U() >= STAND_SHARE:   then it walks towards a random point of the area
            tx = W * U();  ty = H * U()
            direction = atan2(ty - cy, tx - cx)
            speed     = V_MIN + (V_MAX - V_MIN) * U()
        else:                                 or stands still; direction stays
            speed = 0
        x1 = cx + (dt - part) * speed * cos(direction)
        y1 = cy + (dt - part) * speed * sin(direction)
    if speed > 0:                             it does not walk quite straight
        x1 = x1 + w_pos * Z()
        y1 = y1 + w_pos * Z()
    x = clip(x1, 0, W);  y = clip(y1, 0, H)
```

A particle that stands still and goes on standing keeps its x, y and direction exactly.

#### Step 2: the cell, and the map error after the way walked

The nearest cell of the grids, with the place after step 1:

```
i = floor(x / W * (nx - 1) + 0.5)
j = floor(y / H * (ny - 1) + 0.5)
c = j * nx + i
```

In the first update: `var[s] = variance[s][c]` for all four stations.

In every other update the error at the new place is only partly the one at the place of the last update. Once per update, not per step of dt:

```
d = sqrt((x - x0)² + (y - y0)²)               m, straight from place to place
a = exp(-d / L)
for all four stations, heard or not:
    error[s] = a * error[s]
    var[s]   = a² * var[s] + (1 - a²) * variance[s][c]
```

#### Step 3: compare with the RSSI

```
facing = direction + turn
for every station s that was heard and is usable:
    dx = sx[s] - x;  dy = sy[s] - y
    dist = sqrt(dx² + dy²)
    body = half * (dx * cos(facing) + dy * sin(facing)) / dist       0 if dist is 0
    expected = rssi[s][c] + offset + body + error[s]
    surprise = (mean RSSI of station s) - expected
    total    = var[s] + R
    gain     = var[s] / total
    error[s] = error[s] + gain * surprise
    var[s]   = var[s] * (1 - gain)
    logw     = logw - 0.5 * (surprise² / total + ln(total))
```

`body` is +half while facing the station and -half with the back to it. `ln` is the natural logarithm. Take one logarithm per station, not one of a product: the product of large variances can leave the range of a float.

**Stations not heard.** For a station that was not heard, or that is not usable, step 3 does nothing: its `error` and `var` stay as step 2 left them, and `logw` does not change. If **no** station was heard, step 3 does nothing at all. The particles then only walk on, spread, and the position drifts slowly towards the middle of the area. The calculation goes on by itself when a station is heard again; it needs no new start. A missing frame is on purpose not taken as a sign of a weak signal.

#### Step 4: the position

```
m = largest logw of all particles
for every particle:  logw = logw - m;  w = exp(logw)
sum  = Σ w
sum2 = Σ w²
position x = min(Σ (w * x) / sum, W)
position y = min(Σ (w * y) / sum, H)
```

The largest weight is then 1. Very small ones become 0, which is right. `logw` keeps its new value for the next update. The position is the one before step 5. If it is not a finite number, which only a map with absurd numbers can cause, the receiver shows no position.

#### Step 5: copy the heavy particles

Only if `sum * sum < RESAMPLE * N * sum2`; otherwise the update ends here and `logw` stays. (sum² / sum2 is the number of particles that effectively carry the weight.)

First count how many copies every particle gets. N marks stand at equal distances on a line of the length `sum`, the first at a random place, and every particle owns a stretch of the line as long as its weight. `u` is **one** random number for all marks:

```
u = U()
k = 0;  reach = 0                             k: marks used so far
for n = 0 to N - 1:
    reach = reach + exp(logw of particle n)
    count[n] = 0
    while k < N and (k + u) * (sum / N) < reach:
        count[n] = count[n] + 1;  k = k + 1
count[N - 1] = count[N - 1] + (N - k)         marks left over by rounding
```

Then copy in place, all 64 bytes of a particle. No second array of particles is needed:

```
free = 0
for n = 0 to N - 1:
    while count[n] > 1:
        while count[free] != 0:  free = free + 1
        particle[free] = particle[n]
        count[free] = 1
        count[n] = count[n] - 1
```

Last, for **every** particle, so that copies differ and the guesses do not run out:

```
logw   = 0
offset = offset + JITTER_OFFSET * Z()
half   = |half + JITTER_BODY * Z()|
turn   = turn + JITTER_TURN * Z()
```

### Memory and computing time

1 kB is 1000 bytes here.

| What | Bytes | With 2000 particles and 5000 cells |
|---|---|---|
| particles | 64 N | 128 kB |
| `count` of step 5, u16 | 2 N | 4 kB |
| both grids, left in 16 bits as in the file | 16 nx ny | 80 kB |
| together | 66 N + 16 nx ny | 212 kB |

- The program writes 2000 particles and at most 5000 cells. The largest map the format allows, 10,000 of both, takes 820 kB.
- Everything else, the header included, takes less than 1 kB. The size does not grow during a walk.
- The receiver has a XIAO ESP32-S3 with 512 kB of internal memory (SRAM), 8 MB of external memory (PSRAM) and 8 MB of flash **(datasheet)**. The internal memory is shared with the program, the screen and the disk, so how much of the 212 kB fits there has to be tried. The external memory is large enough for any map, but slower.
- One update takes about 160 additions and multiplications and 20 to 25 functions such as `expf` or `cosf` per particle, altogether about 55 ms for 2000 particles **(estimated)**. An update lasts seconds: 4.1 s with the default radio settings. Measure the time on the board.

### How good the positions are

All of these are **(simulated)**: 12 simulated sites of 100 m x 100 m with a node every 10 m, 4 walks of 10 minutes on each, no refresh walk, the first 60 s left out. Nothing was measured on a real site, and real errors will probably be larger.

| Particles | Mean error | Memory of the particles |
|---|---|---|
| 1000 | 10.3 m | 66 kB |
| 2000 | 9.7 m | 132 kB |
| 3000 | 9.5 m | 198 kB |

On 12 simulated sites of 200 m x 200 m, with the same grid and walks, it was 15.2 m with 2000 particles and 13.9 m with 5000. Both are means over 20 runs of every walk, each with other random numbers for the particles; chance still moves such a mean by about 0.3 m. Between 2500 and 10,000 cells there was no measurable difference.

A refresh walk lowers the error: along lines 20 m apart, on 12 simulated sites of 100 m x 100 m with 2 walks of about 10 minutes each, the mean error was 7.7 m with 2000 particles.

### Worked example

This example checks a port of the calculation without random numbers: **every `U()` is 0.5 and every `Z()` is 0.** It is one update of two particles, not the first one of a walk. The values are rounded to 4 decimals; a port with 32-bit floats should meet them within 0.001.

The map: W = 100 m, H = 50 m, nx = 101, ny = 51. Stations 1 to 4 at (0, 0), (100, 0), (0, 50) and (100, 50). Station 4 is not usable. L = 20 m, R = 6 dB², leg = 50 s, F = 2, period = 2000 ms. The example needs two cells:

| Cell | rssi[1] | rssi[2] | rssi[3] | variance[1] | variance[2] | variance[3] |
|---|---|---|---|---|---|---|
| 1209 | -66.25 | -57 | -72 | 12 | 7.5 | 11 |
| 2054 | -63 | -64.5 | -70 | 9 | 8 | 10 |

The frames of the update: station 1 with -60.0 and -61.0 dBm, station 2 with -62.0 dBm once, station 3 none, station 4 with -70.0 dBm twice. The mean RSSI is -60.5 and -62.0 dBm; station 3 was not heard, and station 4 is not used.

Prepared: T = 4 s, steps = 1, dt = 4 s, p_leg = 0.0769, p_stand = 0.2097.

| Before the update | Particle 1 | Particle 2 |
|---|---|---|
| x | 30 | 98.5 |
| y | 20 | 10 |
| direction | 0 | 0 |
| speed | 1 | 1.5 |
| turn | 0.2 | -0.3 |
| offset | 2 | -1 |
| half | 3 | 5 |
| logw | 0 | -0.5 |
| error[1] | 1 | 0 |
| error[2] | -2 | 1 |
| error[3] | 0.5 | -1 |
| var[1] | 3 | 2 |
| var[2] | 4 | 3 |
| var[3] | 5 | 4 |

Step 1: u = 0.5 is above p_leg, so particle 1 walks straight on. Particle 2 would get to x = 104.5, outside the area. Its leg therefore ends after part = 2 s, at (100, 10) after clipping. It does not stop, because 0.5 is above STAND_SHARE, and walks at 1 m/s for the other 2 s towards the point (50, 25).

| After step 1 | Particle 1 | Particle 2 |
|---|---|---|
| x | 34 | 98.0843 |
| y | 20 | 10.5747 |
| direction | 0 | 2.8501 |
| speed | 1 | 1 |

| After step 2 | Particle 1 | Particle 2 |
|---|---|---|
| c | 2054 | 1209 |
| d | 4 | 0.7093 |
| a | 0.8187 | 0.9652 |
| error[1] | 0.8187 | 0 |
| error[2] | -1.6375 | 0.9652 |
| error[3] | 0.4094 | -0.9652 |
| var[1] | 4.9781 | 2.6847 |
| var[2] | 5.3187 | 3.3081 |
| var[3] | 6.6484 | 4.4793 |

| Step 3, station 1 | Particle 1 | Particle 2 |
|---|---|---|
| dist | 39.4462 | 98.6527 |
| body | -2.8364 | 3.8279 |
| expected | -63.0177 | -63.4221 |
| surprise | 2.5177 | 2.9221 |
| total | 10.9781 | 8.6847 |
| gain | 0.4535 | 0.3091 |
| error[1] | 1.9604 | 0.9033 |
| var[1] | 2.7207 | 1.8548 |
| logw | -1.4867 | -2.0724 |

| Step 3, station 2 | Particle 1 | Particle 2 |
|---|---|---|
| dist | 68.9638 | 10.7468 |
| body | 2.6410 | -3.4831 |
| expected | -61.4965 | -60.5179 |
| surprise | -0.5035 | -1.4821 |
| total | 11.3187 | 9.3081 |
| gain | 0.4699 | 0.3554 |
| error[2] | -1.8741 | 0.4384 |
| var[2] | 2.8194 | 2.1324 |
| logw | -2.7111 | -3.3058 |

| Step 4 | Particle 1 | Particle 2 |
|---|---|---|
| logw | 0 | -0.5947 |
| w | 1 | 0.5517 |

sum = 1.5517, sum2 = 1.3044, position = (56.7853, 16.6488). Step 5 does nothing, because sum² = 2.4078 is not below 0.5 · 2 · 1.3044.

A separate example for step 5, with five particles: the weights are 0.1, 1, 0, 0.3 and 0.1. sum = 1.5, sum² = 2.25 and sum2 = 1.11, so 2.25 is below 0.5 · 5 · 1.11 = 2.775 and the particles are copied. The marks stand at 0.15, 0.45, 0.75, 1.05 and 1.35.

| Step 5 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| w | 0.1 | 1 | 0 | 0.3 | 0.1 |
| count | 0 | 4 | 0 | 1 | 0 |
| afterwards a copy of particle | 2 | 2 | 2 | 4 | 2 |

## Left to the firmware

- How the four stations keep their turns and share the cycle counter, also after one of them was switched off and on. The turn of a station must lie at a fixed place in the cycle that the receiver knows, because the receiver works out from it when a cycle began. The last turn should end well before the cycle does, e.g. 20 ms: if the clock of the receiver is ahead by more than that, the update is over before the frame has arrived, and the live position misses it.
- How a station gets the site id, the radio settings, the period and its number, e.g. from a copy of the plan. When the site id changes, the stations need the new one.
- The sync word of the radio, the same in all five devices.
- The buttons and the screen: choosing the plan or the map, showing the node and the direction, starting, repeating and skipping a measurement, choosing the route, starting and ending a walk, which button does what on a walk, ignoring the bouncing of a button, drawing the position, warning about a weak battery of a station.
- The names and folders of the files, and the form of the file with the skip marks.
- How the receiver keeps track of the complete measurements, as long as the result is the one under [Duties between measurements](#duties-between-measurements), e.g. by reading all recordings of the site at power-up into a table with one bit per node and direction. For the largest plan that table takes 20 kB.
- The generator of the random numbers, and how the receiver goes on receiving frames during the calculation of the live position.
- That the receiver and the computer never write to the disk at the same time, which would damage its file system.
- What to do when the memory is full. A row takes about 20 bytes: the default site of 100 m x 100 m, 121 nodes with 5 frames per direction, gives a scan of about 220 kB. An hour of a walk with the default radio settings gives about 140 kB.
