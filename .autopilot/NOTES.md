# Notes

- Hardware, for the user: the 330 + 330 ohm divider draws about 6 mA all the time; 100k + 100k would do.
- Hardware, for the user to confirm: the header-pin version of Wio-SX1262 uses D1-D5, which the buttons and the screen
  occupy; the version with the board-to-board connector uses IO38-IO42 and fits the diagram. From memory, not verified.
- Scan time: the default grid of 5 m takes about 10 h at 1 % duty cycle; the real procedure needs a coarser grid.
- From the plan review, simulated live error with a 4-direction scan, 12 seeds x 4 walks, without / with refresh walk:
  5000 particles 7.9 / 5.4 m, 2000 8.4 / 5.7, 1000 8.8 / 6.2, 500 9.8 / 7.0; 5000 need about 340 kB as 32-bit floats.
- For the final report: three SX1262 facts in the document are from memory, to be compared with the datasheet.
- Stage 1: no project test covers the resume rule (prose for firmware that does not exist); the review simulated 400 scans
  with 1138 power cuts instead, none lost a measurement.
- Stage 1: a site name that contains a settings field name is shown wrongly in two refusals (`--name "tx_dbm "`). Rare, cosmetic.
- Stage 1: `_check_output_file` stays in `__main__` as an alias only for the tests of a7eb699 (E0.K1).
- Older code, for the final report: `evaluate --csv q --figures q/fig` with `q` missing writes the CSV and then fails.
- Stage 1: `field scan --csv a --figures a/../b/fig` does the same; contrived.
- Manager: `check-contract` also undoes a new contract that is not approved yet; before the approval run only `strays`.
- Stage 2: E2.K4 does not catch a receiver that replaces the variances of a station by their mean (accuracy hardly changes). The
  reviewer of `simulate-live` has to look in the code whether the variance of the cell is used. If verify.py changes for another
  reason: write the variances of each station sorted instead of constant (tried by the check reviewer).
- At the contract of stage 3: take the question about the particles off "Open questions" in PLAN.md (settled in DECISIONS.md).
- For the final report: the existing tracking probably assumes too little noise; 16 dB2 lowered the error further (8.9 m).
- For the final report: the memory of the XIAO ESP32-S3 (512 kB internal, 8 MB external) is from memory, compare the data sheet.
- Large sites gain a little from more particles: 200 x 200 m, 12 worlds, 20 streams: 15.2 m with 2000, 13.9 m with 5000.
- Stage 2: with fewer than 10 nodes and none heard in 4 directions the guessed noise is still a share of the fitted, too small
  terrain variance. Contrived.
- Stage 2: `simulate-live` with 50 walks of 60 min takes 52 s without showing progress.
- Stage 2, wording, first tasks of stage 3: `RadioMap` docstring (radiomap.py:121): "for each station in inverse proportion to it; the
  factor differs between stations (s2) and between groups (mean weight)". docs/device-files.md, "Updates", step 3: before the
  first finished update of a walk nothing is made up.
- Stage 2: tests/old-data/stage-2 also holds map.bin with expected-map.txt; no project test reads them yet (first task of stage 3).
- Stage 2, stage review: `simulate-live` accepts an outdated map of the same site (other station positions, period) without a warning.
- Stage 2, stage review: `--csv` of `field scan` and `simulate-live` overwrites a recording that is not an input; refuse files that start
  with `#lorasim-`.
- Stage 3 decision: a corrected map is built from site, scan and refresh walk together; the raised terrain variance of few nodes and the
  noise from raw frames must still apply afterwards (`RadioMap.refresh` works from its own numbers).
