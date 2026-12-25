> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: repository root
Branch: claude/eager-rubin-72mxgf
Push: yes
Conversation language: Polish
Phase: stage contract
Stage: 4 / 5, contract 9 is a draft, not approved yet
Iteration: 4 / 12
No progress: 0 / 2
Passing: all of E0; all of E1; all of E2; all of E3
Running: none
Lock: cse_01YBX8EeGLkXehdB18gRbnXh, since 2026-12-25 23:51
Waiting for: approval of contract 9 (stage 4), see QUESTIONS.md

## Now
Stage 3 is done. Contract 9 (stage 4) went through 2 check reviews; the one blocking finding of the second is put in with the text and the check the reviewer had tried. It waits for the user's approval (QUESTIONS.md). Then: `contract --number 9` and the tasks.
- The user has asked for a clearer way in the picture of a walk and agreed to: way yellow, other checkpoints white, next one larger with its number. It is built and tested (WIP commit, all tests and `--stage 3` pass), but no reviewer has seen it: it belongs to the first iteration of stage 4.
- At the end of the stage show the user the pictures of all screens made by the finished code.
- The look for the builder of the pictures: scratchpad sketch/receiver-screens-draft-3.png.
- The user has no devices yet: trials on a board are postponed, not a condition for going on (NOTES.md).
- No branch but this one may be pushed. Agents are agreed to by the user. Slow commands: run independent ones at the same time.
- `pio run` cannot work in the container (api.registry.platformio.org is blocked by the user's decision); do not get round that. The storage of GitHub's artifacts is not reachable either.
- The reference program of the check review (scratchpad check7, c7 and check8) is never shown to builders nor copied into the project.

## Tasks
- [x] what the receiver needs from the shared code: read-only getters on `Scan` and `Walk`, commands that carry the measurement the person saw, telling plans, maps and routes by their first bytes; the buttons with their bounce, first contact and repetition
- [x] the receiver as a program without board: main menu, choosing files, information, messages; `fwhost receiver` (E3.K1, K2)
- [x] scan by hand (E3.K3)
- [x] refresh walk and walk by hand (E3.K4)
- [x] BLOCKING: after a disk has gone, the message of an EARLIER disk that was never confirmed is shown (`SAVED`) although this copy was not saved, and the other way round (usb_disk_by_hand.cpp:106 `show_result`). Connect, copy, eject, no `ok`, connect, copy 200,000 bytes on a 128 kB flash, eject: must say `NOT SAVED` at once
- [x] BLOCKING: names of one list can still look the same (screen.cpp:75 `shown_names`): garden-2025-plan-north.csv, garden-2026-plan-north.csv, garden-2025-plan-south.csv, garden-2026-plan-south.csv; also plán.csv, plàn.csv, `plän.csv 1`
- [x] USB disk, batteries, full and broken flash (E3.K5)
- [x] the pictures with Adafruit GFX (E3.K6)
- [x] power cuts over a whole day and old flashes (E3.K7, K8)
- [x] small repairs from the notes of the reviews 1 to 3 of this stage
- [x] cleanup
- [x] closing: old data, full check (31 of 31)

## What failed
