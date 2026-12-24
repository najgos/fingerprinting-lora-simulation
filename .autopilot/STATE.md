> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: repository root
Branch: claude/eager-rubin-72mxgf
Push: yes
Conversation language: Polish
Phase: loop
Stage: 0 / 5, contract 5 approved (1 to 4 belong to the earlier project)
Iteration: 8 / 12
No progress: 0 / 2
Passing: E0.K1, E0.K2, E0.K3, E0.K4, E0.K5, E0.K6
Running: builder, iteration 8, BLOCKING of review 7 and the workflow part of the task CONTRACT
Lock: cse_01YBX8EeGLkXehdB18gRbnXh, since 2026-12-24 15:58
Waiting for: none

## Now
Iteration 7 done (BLOCKING of review 6 fixed). Iteration 8: BLOCKING of review 7, and the technical repair of E0.K7 (wording unchanged, network unchanged): the workflow describes the downloaded artifact, verify.py judges it from the log. A draft of verify.py is in the scratchpad, facts/verify.py; its rules are in the task CONTRACT below. After the builder: verify.py and Interface, check review 2 and iteration review, contract --number 5.
- No branch but this one may be pushed. Agents are agreed to by the user. Slow commands: run independent ones at the same time.

## Tasks
- [x] storage: setup.sh, build_host.py, littlefs on a simulated flash with power cuts, fwhost format/list/put/get/append (E0.K3)
- [x] USB disk: FAT image from the files, taking over changes (E0.K4)
- [x] BLOCKING (review 2): a recording moved into a folder on the disk is deleted from the flash after an eject, and the device answers "Saved". Flash with scan-001.csv, walk-001.csv, plan.csv; disk-export; mmd ::/garden; mmove ::/scan-001.csv ::/walk-001.csv ::/garden; disk-import --eject prints only `Saved`, the flash holds only plan.csv. Expected: a recording whose content is still in a file in any folder of the disk stays and is reported as `kept`. With a test. (usb_disk.cpp add_missing, fat_volume.cpp check_folder)
- [x] BLOCKING (review 3): a recording moved into a folder and edited in the same session is lost, without a `kept` line. Flash with scan-001.csv, scan-002.csv, plan.csv; disk-export; mmd ::/garden; mmove ::/scan-001.csv ::/garden; overwrite ::/garden/scan-001.csv with its content and one more line; disk-import --eject prints only `Saved`, the flash holds plan.csv and scan-002.csv. Also with an --unplug pass in between, and when edited first and then moved. Expected: the original stays and is reported as `kept` (new rule in DECISIONS.md). With a test. (usb_disk.cpp, Changes::add_missing; scripts rev3/b.py and c.py)
- [x] disk session: when the disk appears, saves and goes (E0.K5)
- [x] BLOCKING (review 4): a write reported after `suspend` cancels the sleep for good: the disk never goes and no measurement can start. disk-session with `0 connect, 1000 write IMG, 14000 suspend, 16000 write IMG, 60000 measure` prints `refused` at 60000 and later. Expected: while asleep a write only restarts the 3 s, so the disk leaves at 19000 and the measurement is accepted. With a test (suspend, write, nothing more). (disk_session.cpp, written(); script rev4/stuck.py)
- [x] serial fallback: protocol, fwhost serial, serial_files.py (E0.K6)
- [x] BLOCKING (review 5): on Windows `serial_files.py get --to` a folder without write permission hangs practically for ever: tempfile.mkstemp retries on PermissionError up to TMP_MAX times (Python 3.11 to 3.14.3). Expected: at once `error: ... cannot be written: ...`, exit code 1. Possible fix: an own temporary name opened with mode "xb". Test that does not depend on the Python version (os.name "nt", opening raises PermissionError, large TMP_MAX). (serial_files.py, save(); script rev5/w/access.py)
- [ ] trial image usb-disk for the board: platformio.ini, partitions.csv, firmware.yml, short firmware/README.md with flashing and trial steps, licences (E0.K7); also compile here
- [x] BLOCKING (review 6): firmware/README.md "Download" step 3 tells the user to choose "Re-run all jobs" when the artifact is gone after 90 days, but GitHub allows a re-run only for 30 days, so there is no way to an image. Expected: a way that works after 90 days: `workflow_dispatch` in firmware.yml and a "Run workflow" step (the button exists only when the file is on the default branch), and the advice to keep usb-disk.bin.
- [ ] BLOCKING (review 7): firmware/README.md, trial point 17 and the serial tool: nothing says where to get serial_files.py; `main` has no firmware/ folder, so the README's command ends with "No such file". Expected: open the linked file on GitHub, "Download raw file", save it in C:\lora and use that path; works before and after the merge.
- [ ] CONTRACT (check review 1 of the repair of E0.K7): the log must describe what was uploaded, not what lay in images/. After the upload the workflow downloads the artifact with actions/download-artifact into a fresh folder `uploaded` and describes the files there; verify.py requires that order and folder, refuses an expired artifact, and wants the partition table whole (3072 bytes). Builder changes the workflow after the reviewer of iteration 7 is done, the manager verify.py and "Interface"; then check review 2.
- [ ] cleanup

## What failed
- `pio run` in the container: needs api.registry.platformio.org (blocked by the user's decision). Not to be tried again.
