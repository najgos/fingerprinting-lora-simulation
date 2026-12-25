> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: repository root
Branch: claude/eager-rubin-72mxgf
Push: yes
Conversation language: Polish
Phase: contract of stage 2
Stage: 1 / 5, contract 6 approved by the user on 2026-12-24
Iteration: 5 / 12
No progress: 0 / 2
Passing: all of E0; E1.K1 to E1.K8
Running: none
Lock: none
Waiting for: approval of contract 7 (stage 2: walks, map and live position)

## Now
Stage 1 closed: 15/15, stage review OK; the user has not seen the result yet. Contract 7 (stage 2) is drafted in PLAN.md, verify.py and DECISIONS.md "Stage 2"; NOT approved, committed only as a draft (do not run check-contract before the approval: it would restore contract 6). Round 1 of the check review: FIX, all findings built in, a right reference program passes E2.K1 to K7 in 77 s; 112 of 123 deliberate changes are noticed, 7 of the others are only other ways of writing the formulas. Round 2: OK, its minor points built in and tried with the reference program (E2.K1 to K7 pass). Shown to the user on 2026-12-25 for approval (QUESTIONS.md): stage 1 and contract 7 together (points for the user: walks and refresh walks share one numbering; the battery limit of 3.5 V belongs to stage 3).
- The user has no devices yet: trials on a board are postponed, not a condition for going on (NOTES.md).
- No branch but this one may be pushed. Agents are agreed to by the user. Slow commands: run independent ones at the same time.
- `pio run` cannot work in the container (api.registry.platformio.org is blocked by the user's decision); do not get round that. The storage of GitHub's artifacts is not reachable either.

## Tasks
- [x] plan and frame: reading and refusing plans, station.txt, frame, time on air, radio settings; `fwhost plan` and `station` (E1.K2)
- [x] stations: the logic of a transmitter and the fake radio; `fwhost stations` (E1.K1)
- [x] scan with its storage: internal files, one replacement beside an appended file, time of flash operations; clock, measurements, order, repeat, skip, power-up; `fwhost scan` (E1.K3, E1.K4, E1.K5)
- [x] BLOCKING: replacing or renaming a file (also creating a recording) can silently overwrite another file: while littlefs moves `.new` to another directory pair it hides the file after it, and its blocks count as free (review 3, scripts in scratchpad s1r3: damage.py, damage7.py, real1.py, ren.cpp)
- [x] BLOCKING: `fits K` promises too much with a few small files, when the folder grows during the scan (s1r3: repro.py, full2.py)
- [x] BLOCKING: `fits` is 0 with one free block beyond the reserve, though 8 measurements follow (s1r3: misc.py)
- [x] cleanup

## What failed
