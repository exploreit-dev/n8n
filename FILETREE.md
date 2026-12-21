---
doc_id: index.filetree.exploreit-dev.n8n
version: "2026.11.21.1"
status: Active
kind: index
derives_from:
  - program.git_lifecycle
---

# FILETREE — `exploreit-dev/n8n`

Canonical repository structure map (stack-agnostic root cohort, Feature `F4`).

- `README.md` — Project overview and operator entrypoints
- `AGENTS.md` — Agent operating rules and boundaries
- `GOAL.md` — Operator-declared goal (never rewritten by agents)
- `WBS.md` — Work Breakdown Structure bound to `bd` (`.beads/`) and PROGRAM slices
- `KB.md` — Project-local knowledge base index (points to `gh` cold spine)
- `CHANGES.md` — Append-only change log
- `justfile` — Optional Bash-backed lifecycle controls (`ADR-0002`)
- `.beads/` — Named work management surface & git-backed task database (`bd`)
- `.gdlc/` — Local pre-commit CI agent, contract binding, and CI receipts
- `docs/programs/*/PROGRAM.md` — `pdm-liz`-modeled PROGRAM specs
- `docs/sdd/` — SDD-DLC contracts and falsifiable specifications
- `docs/sdlc/` — SDLC build/test/release stage order
- `docs/adlc/` — AI Lifecycle & TEVV (NIST AI RMF 1.0) controls
- `docs/api/` — Runtime API / MCP / telemetry surface contract
