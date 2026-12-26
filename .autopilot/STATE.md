> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: repository root
Branch: claude/eager-rubin-72mxgf
Push: yes
Conversation language: Polish
Phase: stage loop
Stage: 4 / 5, contract 9 approved by the user on 2026-12-26
Iteration: 1 / 12
No progress: 0 / 2
Passing: all of E0; all of E1; all of E2; all of E3
Running: reviewer, iteration 1
Lock: cse_01YBX8EeGLkXehdB18gRbnXh, since 2026-12-25 23:51
Waiting for: none

## Now
Iteration 1 is built (WIP commit), `--stage 4` 16/22 with E4.K2 OK; it waits for its review: the radio driver with the played SX1262, and the whole station (E4.K2, its part of K1 and K5).
- The user has asked for a clearer way in the picture of a walk and agreed to: way yellow, other checkpoints white, next one larger with its number. It is built and tested (WIP commit), but no reviewer has seen it: it belongs to iteration 1 of stage 4.
- At the end of the stage show the user the pictures of all screens made by the finished code.
- The look for the builder of the pictures: scratchpad sketch/receiver-screens-draft-3.png.
- The user has no devices yet: trials on a board are postponed, not a condition for going on (NOTES.md).
- No branch but this one may be pushed. Agents are agreed to by the user. Slow commands: run independent ones at the same time.
- `pio run` cannot work in the container (api.registry.platformio.org is blocked by the user's decision); do not get round that. The storage of GitHub's artifacts is not reachable either.
- The reference program of the check review (scratchpad check7, c7 and check8) is never shown to builders nor copied into the project.

## Tasks
- [ ] the way in the picture of a walk (built, waits for the review)
- [ ] the radio driver (RadioLib) with the played SX1262 and the LOG, and the whole station: `fwhost transmitter`, its light, battery, files, new plan at once (E4.K2, the station's part of K1 and K5)
- [ ] the receiver at its pins: radio with the settings of plan or map (`Receiver` tells what to listen to), buttons, screen with changed parts only, battery; `fwhost receiver --chips` (E4.K1, K3)
- [ ] faults and side paths of the receiver: `RADIO FAILED`, a chip that restarts, smoothing of the battery, files by the serial port; old flashes in both devices (E4.K4, K5)
- [ ] the programs for the board: environments `transmitter` and `receiver` with tasks, watchdog and pinned libraries, the three images from GitHub Actions, a second try of the download, start in the emulator (E4.K6)
- [ ] scan, walk and station in the emulator with real tasks and flash (E4.K7)
- [ ] small repairs: the notice of an earlier copy goes too early; `WalkNames` and `read_walk_files` only for the test host; littlefs assertions after a failed operation; reading times at power-up
- [ ] cleanup

## What failed
