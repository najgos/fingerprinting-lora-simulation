> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: repository root
Branch: claude/eager-rubin-72mxgf
Push: yes
Conversation language: Polish
Phase: finished building, final report given, waiting for acceptance
Stage: 5 / 5
Iteration: 6 / 12
No progress: 0 / 2
Passing: all of E0; all of E1; all of E2; all of E3; all of E4; all of E5
Running: none
Lock: cse_01YBX8EeGLkXehdB18gRbnXh, since 2026-12-26 23:17
Waiting for: accept the whole result (final report)

## Now
Stage 5 is closed: 47 of 47 criteria, stage review OK, review of iteration 6 OK (its four minor findings are repaired: test of the SPI mode, played lock of the bus, two sentences in firmware/README.md). Next: GitHub runs of this commit, then the final report; the user has to accept the result.
- The look for the builder of the pictures: scratchpad sketch/receiver-screens-draft-3.png.
- The user has no devices yet: trials on a board are postponed, not a condition for going on (NOTES.md).
- No branch but this one may be pushed. Agents are agreed to by the user. Slow commands: run independent ones at the same time.
- `pio run` cannot work in the container (api.registry.platformio.org is blocked by the user's decision); do not get round that. The storage of GitHub's artifacts is not reachable either.
- The reference program of the check review (scratchpad check7, c7 and check8) is never shown to builders nor copied into the project.

## Tasks
- [x] a radio that starts but never sends, or whose clock stands still: the new faults of the played chip, station and receiver tell them (E5.K6); `CLOCK_SUPPLY` and `SCREEN_ROTATION` in common/pins.h, which the devices and all tests follow (their part of E5.K9)
- [x] what the trials share (log, words, reason of the start), taken from usb_disk_trial.cpp, and the radio trial (E5.K1, K2)
- [x] the screen trial and the buttons trial (E5.K3, K4, the rest of K9), the three environments, six images, all in the emulator (E5.K5)
- [x] firmware/README.md for everything (E5.K7), the three approved texts (E5.K8)
- [x] BLOCKING (fixed): firmware/README.md, step 7: point 8 ends on the page `INFORMATION`, where the receiver shows no disk, and point 9 says to copy from the disk; say to press `back` first, and that the disk comes only in the main menu
- [x] cleanup: the entries of NOTES.md about code still in use
- [x] closing: old-data/stage-5 if the format of anything stored has changed, full check, stage review

## What failed
