# Files between the program and the receiver

This document describes the files a real site needs, exactly enough to write the firmware from it:

| File | Written by | Read by | Content |
|---|---|---|---|
| `plan.csv` | the program, `field plan` | the receiver | the site, the radio settings and the points to measure, in walking order |
| `scan.csv` | the receiver | the program, `field scan` | every frame received at those points |

**The firmware does not exist yet**, neither for the stations nor for the receiver. Until then `field simulate-scan` writes the scan of a virtual receiver. What this document demands of the firmware is marked as a **duty**; what it leaves open is listed under [Left to the firmware](#left-to-the-firmware). The files for the device map and for the walks are not defined yet.

The facts about the radio chip SX1262 are from memory and marked with **(datasheet)**. Compare them with its datasheet before relying on them.

The files travel as on a USB drive: the receiver shows up on the computer as a disk, and the user copies them.

Words used here: a **node** is a point of the grid where the person stands and measures. A **station** is one of the four transmitters, numbered 1 to 4. A **cycle** is the time in which every station sends one frame. A **measurement** is one node in one body direction.

## Rules for both files

- Plain ASCII text. Every line ends with LF (byte `0A`). The program also reads CR LF.
- Columns are separated by a comma, without spaces and without quotes.
- Numbers have a decimal point, no exponent, no plus sign and no thousands separator: `-61.5`, `9.0`, `12`.
- The first line gives the kind of the file and the version of its format, now 1. A file of another kind or version is refused.
- The second line gives the **site id**, 8 lowercase hex digits. The receiver copies it from the plan. The program refuses a scan with another site id.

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
- If the cycle counter jumps during a measurement, because the stations were switched off and on, the receiver begins the measurement again.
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

## Left to the firmware

- How the four stations keep their turns and share the cycle counter, also after one of them was switched off and on.
- How a station gets the site id, the radio settings, the period and its number, e.g. from a copy of the plan. When the site id changes, the stations need the new one.
- The sync word of the radio, the same in all five devices.
- The buttons and the screen: choosing the plan, showing the node and the direction, starting, repeating and skipping a measurement, warning about a weak battery of a station.
- The names and folders of the files, and the form of the file with the skip marks.
- How the receiver keeps track of the complete measurements, as long as the result is the one under [Duties between measurements](#duties-between-measurements), e.g. by reading all recordings of the site at power-up into a table with one bit per node and direction. For the largest plan that table takes 20 kB.
- That the receiver and the computer never write to the disk at the same time, which would damage its file system.
- What to do when the memory is full. A row takes about 20 bytes: the default site of 100 m x 100 m, 121 nodes with 5 frames per direction, gives a scan of about 220 kB.
