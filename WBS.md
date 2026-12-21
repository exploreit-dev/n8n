---
doc_id: index.wbs.exploreit-dev.n8n
version: "2026.11.21.1"
status: Active
kind: index
derives_from:
  - program.git_lifecycle
---

# WBS — Work Breakdown Structure (`exploreit-dev/n8n`)

**Work Management Surface & Database:** `bd` (`.beads/` — run `bd ready` or `just work`). Backlog
lives in `bd`, never in parallel `TODO.md`/`DEFECT.md` files.

| WBS ID | Workstream | Lifecycle Surface | Verification Gate | Status |
|---|---|---|---|---|
| `WBS-01` | Root Cohort, `.gitattributes` (LF) & `justfile` Controls | `FILETREE`, `GOAL`, `KB`, `CHANGES`, `justfile`, `.beads/` | `just --list && bd ready` | `PENDING` |
| `WBS-02` | Local Pre-Commit CI & GDLC Binding | `.gdlc/*`, `docs/sdd/git-lifecycle-contract.md` | `just ci` | `PENDING` |
| `WBS-03` | SDD-DLC / SDLC / ADLC-TEVV / Runtime API | `docs/sdd/`, `docs/sdlc/`, `docs/adlc/`, `docs/api/` | `pdm-liz hydrate-project --action gate` | `PENDING` |
