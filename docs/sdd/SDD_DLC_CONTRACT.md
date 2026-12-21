---
doc_id: spec.sdd_dlc.exploreit-dev.n8n
version: "1.0.0"
status: Active
kind: spec
owned_by: program.sdd_lifecycle
derives_from:
  - program.sdd_lifecycle
  - program.git_lifecycle
---

# SDD-DLC Contract — `exploreit-dev/n8n`

Spec-Driven Development Lifecycle (**SDD-DLC**) machine-enforced contract
distributed via signed Feature `F5-sdd-dlc` (`depends_on: ["F4-gdlc-local-ci"]`).

## Problem

Prevent unreviewed `Structural+` mutations, silent spec-to-code drift, and self-certified delivery claims.

## Acceptance Criteria

- `AC-SDD-01`: `.sdd/contract.json` (`gh.sdd_tenant_contract.v1`) and all
  `docs/sdd/**/*.md` specs pass
  `python .sdd/sdd_dlc_runner.py --repo . --check-contract` (acyclic
  `derives_from` DAG, no downward derivation, falsifiable `AC-*` and `SURF-*`).
- `AC-SDD-02`: Every `Structural+` diff maps to an active
  `Spec-ID -> AC-* -> existing Test-ID` entry in `.sdd/traceability-matrix.json`
  (`--check-trace`).
- `AC-SDD-03`: Independent second-opinion attestation
  (`generator_may_not_self_pass: true`, `reviewer != author`, matching
  `spec_sha256` & `head_sha`) passes `--check-review`.

## Contract Surface

- `SURF-SDD-01`: `.sdd/contract.json` (`gh.sdd_tenant_contract.v1`)
- `SURF-SDD-02`: `.sdd/traceability-matrix.json` (`gh.sdd_traceability_matrix.v1`)
- `SURF-SDD-03`: `.sdd/review-receipt.json` (`gh.sdd_review_receipt.v1`) + `refs/notes/sdd-review`

## Verification

- `python .sdd/sdd_dlc_runner.py --repo . --check-contract --check-trace`
- `green`, `settles_goal`, and `admits_stage_gate` stay `false` until mechanically verified and operator-confirmed.
