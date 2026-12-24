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
- For the final report: the existing tracking probably assumes too little noise; 16 dB2 lowered the error further (8.9 m).
- For the final report: the memory of the XIAO ESP32-S3 (512 kB internal, 8 MB external) is from memory, compare the data sheet.
- Large sites gain a little from more particles: 200 x 200 m, 12 worlds, 20 streams: 15.2 m with 2000, 13.9 m with 5000.
- Stage 2: with fewer than 10 nodes and none heard in 4 directions the guessed noise is still a share of the fitted, too small
  terrain variance. Contrived.
- Stage 2: `simulate-live` with 50 walks of 60 min takes 52 s without showing progress.
- Stage 3 decision: a corrected map is built from site, scan and refresh walk together; the raised terrain variance of few nodes and the
  noise from raw frames must still apply afterwards (`RadioMap.refresh` works from its own numbers).
- Stage 3 contract: E3.K5 alone does not notice recordings without straying or with a larger change since the refresh walk; E3.K2 checks
  that the options act.
- Stage 3: `RadioMap._correct` (used by `track`) leaves the variance too small for a station never heard on the refresh walk; handled only in
  `device_map`, so that `track` stays the same. For the final report.
- Stage 3: the virtual receiver writes an SNR of 31.75 dB near a station (explained in the document); real values have to show. Final report.
- Stage 3: a 24 h recording took 418 s and 0.69 GB in `field walk` (300 x 300 m, 870,000 rows); reading now needs 0.49 GB, the time is as before.
- Stage 3: `field route`, `simulate-walk` and `simulate-live` print long durations in minutes only.
- Stage 3: `simulate-walk` for hours on fast radio settings still takes noticeable time without a progress message (3.3 h: 36 s).
- Stage 3, stage review: on areas of 300 x 300 m and more the corrected route can be worse than the live one (as with the existing tracking):
  one sentence in the README.
- Stage 4: `field simulate-live` still shows no progress; a virtual walk of 23.5 h took 108 s.
- Stage 4, for the reviews: E4.K5 does not measure the look of the files of `field walk --figures`, the size of the map without its legend,
  text over text, other site shapes, or `site_highlight` on "Walk: over time": project tests and screenshots have to.
- Stage 4: small white notches at right-angled corners of the known route, as in Tracking. Cosmetic.
- Stage 4: where both routes lie close (300 x 300 m, lines 10 m apart) even the first and last checkpoint numbers are missing in the window.
- Stage 4: `_checkpoint_labels`: a last checkpoint about 1 m from the first, but not equal to it, hides both numbers on a small canvas.
- Stage 4: the module list in the README lacks field_steps, site_figures, figure_layout, site_tab, site_dialog, widgets (task 4).
- Stage 4: File > Save figures (Ctrl+S) saves only the simulator's pictures, also while "Real site" is shown.
- Stage 4: one station name of 413 random sites still wrong (two stations 5 m apart on a 300 m site, 400 x 300 pixels).
- Stage 4, tab review: site_dialog.py:95: the node count goes stale when a number box holds unreadable text (connect `lineEdit().textChanged`).
- Stage 4, tab review: site_tab.py:708: status "The report has the errors." also when no error could be computed.
- Stage 4, tab review: `field_steps._no_map`: too few updates in "Read refresh walk..." speaks of a map and two paths, and the short status line cuts
  out the reason; name only the walk and the reason.
- Stage 4, tab review: field_steps.py:120: "Making the map: making the map: 818 steps done" is doubled.
- Stage 4, tab review: site_tab `_read_points`: "(1,2),(3,4)" is refused with "got '1,2,3,4'"; accept it or say what was typed.
- Stage 4, tab review: site_tab `_record`: a refused value of the hidden panel, e.g. a standard deviation of -1, lacks "(in the panel of the other tabs)".
- Stage 4, tab review: site_dialog: "Width (m)", "Height (m)" could be read as a height above ground: "Area width", "Area height".
- Stage 4, tab review: on 1000 x 4 m the y labels of the four maps lie over each other. Extreme.
- Stage 4, for the final report: the window was never started on Windows; a walk of 22.8 h takes about 100 s to read.
