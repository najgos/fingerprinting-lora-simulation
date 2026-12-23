> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: the repository root (cloud session)
Branch: claude/eager-bell-tli4ux
Push: yes
Conversation language: Polish
Phase: contract
Stage: 1 closed; writing contract 2 (stage 2 / 4)
Iteration: 0 / 8
No progress: 0 / 2
Passing: all of E0 and E1
Running: none
Lock: cse_01YBX8EenNXh2GxAu7rfpej2, since 2026-12-23 15:11
Waiting for: Approve the result of stage 1 and the contract of stage 2 (QUESTIONS.md)

## Now
Contract 2 written. Three check reviews; the findings of the third (oblong sites, ranges, equal variance, report numbers) are
fixed and tried on its trial receivers, but not reviewed again. Waiting for the approval, see QUESTIONS.md.

## Tasks
Minor findings of the stage review, first tasks of stage 2:
- [ ] warn about measurements in which no station was heard; they must not replace good ones
- [ ] skip a byte order mark; refuse a period that is not finite in `field new`; a project test that reads tests/old-data
- [ ] the same recording given twice: warn

## What failed

## Remember
- The platform allows pushing only to claude/eager-bell-tli4ux, so there is no autopilot/... branch. A new session may
  not find this branch by itself: it has to be opened on it. No pull request unless the user asks.
