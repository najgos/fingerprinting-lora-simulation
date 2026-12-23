> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: the repository root (cloud session)
Branch: claude/eager-bell-tli4ux
Push: yes
Conversation language: Polish
Phase: loop
Stage: 3 / 4, contract 3 approved
Iteration: 3 / 8
No progress: 0 / 2
Passing: all of E0, E1 and E2; E3.K1 to K6
Running: builder, iteration 4
Lock: cse_01YBX8EenNXh2GxAu7rfpej2, since 2026-12-23 18:49
Waiting for: none

## Now
Iteration 3: task 3 built, with the reviewer.

## Tasks
- [x] 1. left over from stage 2 (entries of NOTES.md "first task(s) of stage 3" and "Stage 2, stage review"); `field route`; walk.csv written
      and read; `field simulate-walk` (E3.K2 but for its last part, which needs `field walk`; the plan and route commands of E3.K6)
- [x] 2. `field map --refresh`: the corrected map (E3.K4); no command of the program overwrites a recording; `simulate-walk` refuses a walk
      without a whole update
- [x] 3. `field walk`: known, live and corrected route, errors, CSV, pictures (E3.K1, K2, K3, K5, K6)
- [ ] BLOCKING: the corrected route gives positions farther from every frame than 30 s or one update (corrected_route.py:89 rounds up: 57.8 s
      with updates of 28.88 s, 33 s with 4.122 s), and they count in the mean error; at most max(1, floor(30 / interval)) updates. The test
      tests/test_corrected_route.py:84 expects the wrong number
- [ ] with it: the misleading texts and pictures of `field walk` in NOTES.md ("Stage 3, field walk")
- [ ] 4. docs/device-files.md: route.csv, walk.csv, replaced passages; README (E3.K7)
- [ ] 5. cleanup: entries of NOTES.md about code changed on this branch

## What failed

## Remember
- The platform allows pushing only to claude/eager-bell-tli4ux, so there is no autopilot/... branch. A new session may
  not find this branch by itself: it has to be opened on it. No pull request unless the user asks.
