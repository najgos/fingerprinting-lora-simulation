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
- Stage 3, for the reviewers: E3.K4 checks several frames per update only by the number of updates (`field walk` and `field map --refresh`
  must share the reading code); E3.K7 does not notice when the two replaced passages stay in docs/device-files.md.
- Stage 3: `simulate-walk` is slow for long walks on fast radio settings (3.3 h at one frame per 0.2 s: 79 s).
- For task 4 of stage 3: docs/device-files.md, "Updates", step 3: before the first finished update of a walk nothing is made up.
- Stage 3: `simulate_checkpoint_walk` computes every frame moment for all 4 stations and throws three quarters away (walks.py:404).
- Stage 3: `read_route` accepts a route without its column line and a last line without a line end; refuse both (routes.py:113).
- Stage 3: `simulate-walk --frame-share` has no effect (the share acts only in the scan); its help should say so.
- Stage 3: `RadioMap._correct` (used by `track`) leaves the variance too small for a station never heard on the refresh walk; handled only in
  `device_map`, so that `track` stays the same. For the final report.
- Stage 3: warnings of a scan and a refresh walk with the same file name in different folders look alike.
- Stage 3, cleanup: no test covers the terrain part of the noise in a corrected map (`field = m.scan_variance + m.change_db2` in
  `make_device_map`): an expected value worked out by hand is missing.
- Stage 3, cleanup: `refresh_updates` is computed twice (`_run_map` and `make_device_map`); "has 1 updates".
- Stage 3, cleanup: `--refresh` given twice uses the last walk without a message: refuse it.
- Stage 3, cleanup: the help "existing files are overwritten" (`__main__`, `field_commands`) does not say that files of the receiver are refused.
- Stage 3: a 24 h recording needs 418 s and 0.69 GB (300 x 300 m, 870,000 rows), probably because `read_walk` keeps rows as objects.
- For task 4 of stage 3: README line 172 ("does not read recorded walks yet") is wrong now.
- Stage 3, field walk: the third title line of walk.png and errors.png is cut at both edges with many checkpoints missing; the "not" of "not
  pressed" is lost (figures.py:808).
- Stage 3, field walk: `why_no_error` (reports.py:290) says "no two checkpoints in a row were pressed" also when both presses lie within one
  update before its middle, or both after the last frame of a recording without an end.
- Stage 3, field walk: "missing after the first 60 s, while the person is being found" (reports.py:294) reads the wrong way round.
- Stage 3, field walk: errors.png keeps the title "checkpoint pressed (-)" of the top axis when it has no ticks.
- Stage 3, field walk: a map with a right checksum but absurd numbers gives a route; `simulate-live` refuses the same file.
- Stage 3, cleanup: `duration_text` (reports.py:62) and `format_plan` (:148) have two rules for minutes and hours.
