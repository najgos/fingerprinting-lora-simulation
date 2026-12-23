> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: the repository root (cloud session)
Branch: claude/eager-bell-tli4ux
Push: yes
Conversation language: Polish
Phase: loop
Stage: 4 / 4 (the last), contract 4 approved
Iteration: 2 / 8
No progress: 1 / 2
Passing: all of E0 to E3; E4.K6
Running: none
Lock: cse_01YBX8EenNXh2GxAu7rfpej2, since 2026-12-23 22:42
Waiting for: none

## Now
Task 2 (pictures). The checks of E4.K5 for the look of the pictures (after review round 3) had no review of their own: the iteration reviews judge them too.

## Tasks
- [x] 1. module without user interface for "make the map" and "read the walk", `stop` and `progress` also in the virtual recordings; E4.K6; project
      test that reads tests/old-data/stage-3
- [x] 2. pictures of a walk as in the tab Tracking, "over time", files of `field walk --figures`; picture "Site"; sizes for a canvas (E4.K5)
- [ ] BLOCKING: figure_walk: the start and stop marks of the known route stand at a wrong checkpoint when the press next to the first or last one is
      missing (figures.py draw_paths); ring at the first, square at the last press or last known place; test with a gap next to an end
- [ ] BLOCKING: on a canvas checkpoint numbers stand nearer to another checkpoint than to their own, or so close that "4" and "1" read "41"
      (figure_layout.place_labels, site_figures._checkpoint_labels); leave out what has no room; test with make_lines(site, 10) at both sizes
- [ ] 3. the tab "Real site": site, plan, scan, map, routes, refresh walk, walk, virtual receiver, saving, Cancel (E4.K1 to E4.K5)
- [ ] 4. README: "In the window", "In the field", screenshots, the sentence on large sites (E4.K7)
- [ ] 5. cleanup: entries of NOTES.md about code still in use

## What failed

## Remember
- The platform allows pushing only to claude/eager-bell-tli4ux, so there is no autopilot/... branch. A new session may
  not find this branch by itself: it has to be opened on it. No pull request unless the user asks.
