> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: repository root
Branch: claude/eager-rubin-72mxgf
Push: yes
Conversation language: Polish
Phase: loop
Stage: 3 / 5, contract 8 approved by the user on 2026-12-25
Iteration: 2 / 12
No progress: 0 / 2
Passing: all of E0; all of E1; all of E2; E3.K1, K2, K3
Running: builder, iteration 2
Lock: cse_01YBX8EeGLkXehdB18gRbnXh, since 2026-12-25 18:19
Waiting for: none

## Now
Iteration 1 is done (review OK). Iteration 2: walks by hand, long names, USB disk, batteries and full flash together. Then check with `--stage 3` (E2.K1 and E2.K7 are slow now, so also `--only` for these and E1.K3, K4, K6, K7 when their code is touched), then the reviewer.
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
- [ ] refresh walk and walk by hand (E3.K4)
- [ ] two long file names of a list must not look the same (`site-north-old-plan.csv`, `site-north-new-plan.csv`)
- [ ] USB disk, batteries, full and broken flash (E3.K5)
- [ ] the pictures with Adafruit GFX (E3.K6)
- [ ] power cuts over a whole day and old flashes (E3.K7, K8)
- [ ] cleanup

## What failed
