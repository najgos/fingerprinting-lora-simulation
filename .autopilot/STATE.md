> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: the repository root (cloud session)
Branch: claude/eager-bell-tli4ux
Push: yes
Conversation language: Polish
Phase: closing
Stage: 4 / 4 (the last), contract 4 approved
Iteration: 8 / 8
No progress: 0 / 2
Passing: all of E0 to E4
Running: none
Lock: cse_01YBX8EenNXh2GxAu7rfpej2, since 2026-12-23 22:42
Waiting for: none

## Now
Closing the stage: slow criteria E0.K1, E2.K5, E3.K5 passed at iteration 7; next the full check and the review in stage mode, then the final report. The checks of E4.K5 for the look of the pictures (after review round 3) had no review of their own: the iteration reviews judge them too.

## Tasks
- [x] 1. module without user interface for "make the map" and "read the walk", `stop` and `progress` also in the virtual recordings; E4.K6; project
      test that reads tests/old-data/stage-3
- [x] 2. pictures of a walk as in the tab Tracking, "over time", files of `field walk --figures`; picture "Site"; sizes for a canvas (E4.K5)
- [x] BLOCKING: start and stop marks at a wrong checkpoint (FIXED in iteration 3)
- [x] BLOCKING: misleading checkpoint numbers on a canvas (FIXED in iteration 3)
- [x] BLOCKING: station names in figure_site on a canvas (FIXED in iteration 4)
- [x] 3. the tab "Real site": site, plan, scan, map, routes, refresh walk, walk, virtual receiver, saving, Cancel (E4.K1 to E4.K5)
- [x] 4. cleanup: entries of NOTES.md about code still in use (before the README, because labels and messages change)
- [x] 5. README: "In the window", "In the field", screenshots, module list, the sentence on large sites (E4.K7)
- [x] 6. README corrections from review 6: grey/dark violet in "Scan: coverage"; which Python and folder for the commands; refresh lines 10 m or 20 m
      behind the accuracy; period and station number for the stations; refresh walk when coming back later; tab-site.png as at step 10
- [x] BLOCKING (FIXED in iteration 8): with the usual font (DejaVu Sans) test_pictures_fill_a_canvas...[100-100] and [20-60] fail: "Walk: over time" is not the same after
      resizing and back. GitHub Actions shows it on Linux and Windows since e1440b51c (iteration 2); this machine draws with Inter

## What failed

## Remember
- The platform allows pushing only to claude/eager-bell-tli4ux, so there is no autopilot/... branch. A new session may
  not find this branch by itself: it has to be opened on it. No pull request unless the user asks.
