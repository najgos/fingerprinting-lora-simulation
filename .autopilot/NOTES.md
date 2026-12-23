# Notes

- Hardware, for the user: the 330 + 330 ohm divider draws about 6 mA all the time; 100k + 100k would do.
- Hardware, for the user to confirm: the header-pin version of Wio-SX1262 uses D1-D5, which the buttons and the screen
  occupy; the version with the board-to-board connector uses IO38-IO42 and fits the diagram. From memory, not verified.
- Scan time: the default grid of 5 m takes about 10 h at 1 % duty cycle; the real procedure needs a coarser grid.
- From the plan review, simulated live error with a 4-direction scan, 12 seeds x 4 walks, without / with refresh walk:
  5000 particles 7.9 / 5.4 m, 2000 8.4 / 5.7, 1000 8.8 / 6.2, 500 9.8 / 7.0; 5000 need about 340 kB as 32-bit floats.
- Stage 1, for docs/device-files.md: firmware duty: before going on with a file after a power cut, check that its first two
  lines are whole, otherwise begin a new file (a cut header makes the whole file refused).
- Stage 1, cleanup: `field new --help` shows `--payload` as 0-255, but values below 10 are refused.
- Stage 1, cleanup: `__main__` imports the functions of `outputs` under their old private names; use the new names there and
  in tests/test_cli.py. The tests of commit a7eb699 (E0.K1) must keep passing: they may use the private names.
- Stage 1, iteration 3: the dot of a partial node is drawn over the station triangle; draw the station on top.
- Stage 1, cleanup: `--csv out --figures out/fig` with `out` missing writes the CSV and then fails; `evaluate` does the
  same (older code, only the field commands are ours to change).
- Stage 1, cleanup: docs/device-files.md gives three SX1262 facts from memory (RssiPkt / -2, SnrPkt / 4, whole-dBm power);
  the document must say that they are to be compared with the datasheet.
- Stage 1, iteration 4, document: a plan cut while copying is not noticed. Duties: the last line ends with LF, nodes run
  1, 2, 3 ... without a gap, the receiver shows the number of nodes for comparison with `field plan`.
- Stage 1, iteration 4: absurd accepted values are written with an exponent (`--tx 0.00001`, `--stations 1e17,0 ...`), which
  the document rules out.
- Stage 1, iteration 4, document: the IQ setting is missing in the list of radio settings.
