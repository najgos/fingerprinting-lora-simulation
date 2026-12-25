> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: repository root
Branch: claude/eager-rubin-72mxgf
Push: yes
Conversation language: Polish
Phase: contract
Stage: 2 / 5, contract 7 approved by the user on 2026-12-25
Iteration: 4 / 12
No progress: 0 / 2
Passing: all of E0; all of E1; all of E2
Running: none
Lock: cse_01YBX8EeGLkXehdB18gRbnXh, since 2026-12-25 18:19
Waiting for: approve the conditions of stage 3 (contract 8)

## Now
Stage 2 is closed (full verify.py 23 criteria, stage review OK). The contract of stage 3 (number 8, a draft, committed as State) is shown to the user with the result of stage 2 and a picture of 20 screens (scratchpad sketch/receiver-screens-draft-3.png). Two rounds of the check review; the repairs of the second round were written and tried by the reviewer, taken over by the manager and run again against the reviewer's reference program: all of E3 pass there, all fail in the project because `receiver` is missing. Do not run `check-contract` before the approval is committed: it restores contract 7.
After the approval: `contract --number 8`, tasks (first read-only getters on Scan and Walk, last `cleanup`), loop.
- The user has no devices yet: trials on a board are postponed, not a condition for going on (NOTES.md).
- No branch but this one may be pushed. Agents are agreed to by the user. Slow commands: run independent ones at the same time.
- `pio run` cannot work in the container (api.registry.platformio.org is blocked by the user's decision); do not get round that. The storage of GitHub's artifacts is not reachable either.
- The reference program of the check review (scratchpad check7, c7 and check8) is never shown to builders nor copied into the project.

## Tasks

## What failed
