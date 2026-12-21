---
doc_id: spec.git_lifecycle.exploreit-dev.n8n
version: "2026.11.26.3"
status: Active
kind: spec
protocol_id: P-GIT-LIFECYCLE
derives_from:
  - program.git_lifecycle
---

# SDD Procedure — Git Lifecycle & Local Pre-Commit CI (`exploreit-dev/n8n`)

Rendered by `pdm-liz` (`pdm.bootstrap_project.v1`, Feature `F4`) to satisfy `pdm-liz` dual-lane
PROGRAM wiring (`_DISCIPLINES['git_lifecycle'].procedure_globs: docs/sdd/*git*`).

## Problem

Prevent unverified commits, secret leaks, CRLF drift, and unapproved mutations
across `exploreit-dev/n8n` with zero cloud CI cost.

## Acceptance Criteria

- `AC-GDLC-01`: `python .gdlc/local_ci_agent.py --staged-only` exits `0` and
  writes `.gdlc/ci-receipt.json` with `status == "PASS"` and
  `cost_layer == "local_pre_commit"`.

## Contract Surface

- `SURF-GDLC-01`: `.gdlc/contract.json` (`gh.gdlc_health_contract.v1`),
  `.gdlc/local_ci_agent.py`, and `.gdlc/ci-receipt.json`.

## Verification

- **Local CI Command:** `python .gdlc/local_ci_agent.py --staged-only`
- **Receipt Path:** `.gdlc/ci-receipt.json`
- **Honesty Invariant:** `green`, `settles_goal`, and `admits_stage_gate` stay `false` until
  measured and operator-confirmed.
