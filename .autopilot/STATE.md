> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: repository root
Branch: claude/eager-rubin-72mxgf
Push: yes
Conversation language: Polish
Phase: loop
Stage: 2 / 5, contract 7 approved by the user on 2026-12-25
Iteration: 1 / 12
No progress: 0 / 2
Passing: all of E0; all of E1; E2.K8
Running: builder, iteration 1
Lock: cse_01YBX8EeGLkXehdB18gRbnXh, since 2026-12-25 10:16
Waiting for: none

## Now
Iteration 1: the first two tasks together. Then check (`--stage 2`, and `--only` E1.K3, E1.K4, E1.K6, E1.K7, which are slow and touched by the first task), then the reviewer.
- The user has no devices yet: trials on a board are postponed, not a condition for going on (NOTES.md).
- No branch but this one may be pushed. Agents are agreed to by the user. Slow commands: run independent ones at the same time.
- `pio run` cannot work in the container (api.registry.platformio.org is blocked by the user's decision); do not get round that. The storage of GitHub's artifacts is not reachable either.
- The reference program of the check review (scratchpad check7 and c7) is never shown to builders nor copied into the project.

## Tasks
- [ ] shared recording: opening, writing, committing, recovery, room and numbering of a recording out of `Scan`, for scan and walk (guards E1.K3, K4, K5, K6, K7)
- [ ] map and routes: reading and refusing; `fwhost map` and `route` (E2.K1)
- [ ] live position: the particle filter; `fwhost position` (E2.K2, E2.K3)
- [ ] walk: clock, rows, presses, position while receiving, power cuts; `fwhost walk` (E2.K4, E2.K5, E2.K6)
- [ ] ends of a walk: button, full flash, 24 hours, too short; `fits` (E2.K7)
- [ ] cleanup

## What failed
