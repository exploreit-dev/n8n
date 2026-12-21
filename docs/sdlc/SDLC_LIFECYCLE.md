---
doc_id: std.sdlc.exploreit-dev.n8n
version: "2026.11.21.1"
status: Active
kind: std
derives_from:
  - program.git_lifecycle
---

# SDLC Lifecycle — `exploreit-dev/n8n`

Software Development Life Cycle (`stage-order`: `tenant_git` → `contribution_design_model` →
`pr_adversarial_pass` → `drafted_delivery`).

- Local pre-commit CI (`just ci`) replaces exhausted cloud CI minutes at `$0` cost.
- Behavioral regression gating runs via `pdm-liz hydrate-project --action gate`.
- Releases follow semantic versioning and append to `CHANGES.md`.
