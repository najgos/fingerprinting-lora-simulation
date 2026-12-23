# Notes

- Hardware, for the user: the 330 + 330 ohm divider draws about 6 mA all the time; 100k + 100k would do.
- Hardware, for the user to confirm: the header-pin version of Wio-SX1262 uses D1-D5, which the buttons and the screen
  occupy; the version with the board-to-board connector uses IO38-IO42 and fits the diagram. From memory, not verified.
- Scan time: the default grid of 5 m takes about 10 h at 1 % duty cycle; the real procedure needs a coarser grid.
- From the plan review, simulated live error with a 4-direction scan, 12 seeds x 4 walks, without / with refresh walk:
  5000 particles 7.9 / 5.4 m, 2000 8.4 / 5.7, 1000 8.8 / 6.2, 500 9.8 / 7.0; 5000 need about 340 kB as 32-bit floats.
- Stage 1, cleanup: `field new --help` shows `--payload` as 0-255, but values below 10 are refused.
- Stage 1, cleanup: `__main__` imports the functions of `outputs` under their old private names; use the new names there and
  in tests/test_cli.py. The tests of commit a7eb699 (E0.K1) must keep passing: they may use the private names.
- Stage 1, cleanup: `--csv out --figures out/fig` with `out` missing writes the CSV and then fails; `evaluate` does the
  same (older code, only the field commands are ours to change).
- Stage 1, cleanup, document: at power-up without a recording of the site: first remove old skip marks, then create the file
  and synchronize its header, only then accept skips (now order and moment are open, and old marks could survive).
- Stage 1, cleanup, document: write and synchronize the start row while waiting for the cycle, not after it has begun.
- Stage 1, cleanup, document and README: a file with a cut header holds no measurement and is left out, otherwise
  `field scan` refuses the whole command.
- Stage 1, cleanup, document: "A repeat does not" is too general: an earlier whole start of the same repeat is resumed.
- For the final report: three SX1262 facts in the document are from memory, to be compared with the datasheet.
- Stage 1: no project test covers the resume rule (prose for firmware that does not exist); the review simulated 400 scans
  with 1138 power cuts instead, none lost a measurement.
