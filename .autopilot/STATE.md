> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: repository root
Branch: claude/eager-rubin-72mxgf
Push: yes
Conversation language: Polish
Phase: loop
Stage: 1 / 5, contract 6 approved by the user on 2026-12-24
Iteration: 2 / 12
No progress: 0 / 2
Passing: all of E0; E1.K2, E1.K8
Running: builder, iteration 2
Lock: cse_01YBX8EeGLkXehdB18gRbnXh, since 2026-12-24 21:54
Waiting for: none

## Now
Iteration 1 done (review OK). Iteration 2: task "stations", builder at work. Check the runs of the commit of iteration 1 in GitHub Actions.
- The user has no devices yet: trials on a board are postponed, not a condition for going on (NOTES.md).
- No branch but this one may be pushed. Agents are agreed to by the user. Slow commands: run independent ones at the same time.
- `pio run` cannot work in the container (api.registry.platformio.org is blocked by the user's decision); do not get round that. The storage of GitHub's artifacts is not reachable either.

## Tasks
- [x] plan and frame: reading and refusing plans, station.txt, frame, time on air, radio settings; `fwhost plan` and `station` (E1.K2)
- [ ] stations: the logic of a transmitter and the fake radio; `fwhost stations` (E1.K1)
- [ ] storage for a scan: internal files, one replacement beside an appended file, time of flash operations in the simulated flash (part of E1.K5, E1.K7)
- [ ] scan: clock, measurements, order, repeat, skip, power-up; `fwhost scan` (E1.K3, E1.K4, E1.K5)
- [ ] full flash and stalls (E1.K6, E1.K7), the largest plan
- [ ] cleanup

## What failed
