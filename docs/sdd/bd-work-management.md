---
doc_id: contract.bd_work_management.exploreit-dev.n8n
version: "2026.11.26.3"
status: Active
kind: contract
owned_by: program.git_lifecycle
derives_from:
  - program.git_lifecycle
---

# `bd` (Beads) Work & Issue Management Contract — exploreit-dev/n8n

This repository uses __`bd` (Beads, `.beads/`)__ as its sole, git-backed work, issue, and
project management surface. Stale GitHub Issue templates (`.github/ISSUE_TEMPLATE/*.yml`) and
GitHub Projects v2 JSON/shell scaffolding are __sunsetted under Article V__ (enforced by
`.gdlc/sunset-ledger.json` and Local CI Check #8 `sunset_anti_resurrection`).

## Quick Reference

```bash
bd init                                        # Initialize .beads/ Dolt store (once per repo)
bd ready                                       # List unblocked ready work
bd list                                        # List open and in-progress items
bd show <id>                                   # Inspect item details and dependencies
bd update <id> --claim                         # Claim work item
bd close <id> --reason "<evidence>"            # Close with verifiable evidence
bd remember "<durable learning>"               # Persist durable project memory
bd formula list                                # Estate/repo workflow formulas
bd mol pour mol-program-delivery               # Pour PROGRAM-delivery molecule (when formula present)
```

## Standardized Templates (`.gdlc/bd-templates.json`)

Use `.gdlc/bd-templates.json` instead of `.github/ISSUE_TEMPLATE/*.yml`.

Machine SoT for template ids, required fields, and checklist bindings:
[`.gdlc/bd-templates.json`](.gdlc/bd-templates.json) (schema `gh.gdlc_bd_templates.v1.2`).

| Template id | Use when |
|---|---|
| `bug` | Defect with repro / expected / actual |
| `feature` | User-facing change — must name PROGRAM contract checklist |
| `initiative` | Epic — milestones map to contract items |
| `gdlc_defect` | GDLC / program defect with verifier |
| `program_delivery` | Delivery tracked against a PROGRAM contract (binds WS1/WS2/WS5 + merge closure) |
| `enhancement` | Improvement that also requires Article V sunset rigor |
| `merge_closure` | Post-merge hygiene: worktree + ephemeral container + branch cleanup |
| `test_coverage_debt` | WS1 missing test tier, coverage ratchet debt, or flake quarantine |
| `env_drift` | WS2 host/container toolchain drift (e.g., Git runtime floor mismatch) |
| `release_deploy` | WS3 post-merge release, SBOM, staging smoke, and prod promotion/rollback |
| `agent_context_sync` | WS4 canonical agent instructions, skills, plugins, and pattern sync |
| `security_finding` | WS5 secret/SAST/SCA/CVE finding with SLA horizon |
| `risk_waiver` | WS5 temporary compensating-control waiver with mandatory Article V `review_by` |

Pourable formulas distributed via Feature `F4` (`.beads/formulas/`):

- `mol-program-delivery` (`v2`):
  `bind-contract → deliver-items → verify-test-env → review-security-gate → [sunset-rigor] → merge-closure`
  (`just bd-pour-delivery`).
- `mol-release-deploy` (`v1`):
  `build-sbom → deploy-stage → post-deploy-smoke → promote-prod → [rollback-incident]`
  (`just bd-pour-release`).

### PROGRAM contracts as delivery checklists (fail-closed)

Delivery acceptance is __not__ a vague prose TODO list. Copy checklist items from the
bound PROGRAM contract (and its gate/WBS companions):

1. Resolve `program_id` from `_projects/PROGRAM_REGISTER.md` or the pack `PROGRAM.md`.
2. Set `contract_path` to the pack contract file (examples):
   - `_workspace_distribution/programs/git-lifecycle/GDLC_HEALTH_CONTRACT_v1.json`
   - `_workspace_distribution/programs/catalogue-observability-refresh/STATE_ARTEFACT_CONTRACT_v1.json`
   - tenant `docs/contracts/<id>-*.md` when that is the `binds_contract` surface
3. Paste each contract / `GATE_MATRIX` / `WBS` item into the issue acceptance checklist.
4. Close only when named items have evidence paths or verifier commands.

**Fail-closed:** missing `program_id` or `contract_path`, or acceptance that does not
cite contract items → do not `bd close` as delivered.

Estate runbook (gh vault): `_runbooks/bd-program-contract-delivery.md`.
Pourable formula (when present): `.beads/formulas/mol-program-delivery.formula.json`.

### Sunset rigor for enhancements (Article V — bind, do not invent)

Enhancements that touch templates, contracts, or replace a surface __must__ carry:

- `review_by` horizon (ISO date; silence sunsets — law-spec Article V)
- no resurrection of retired surfaces (`.gdlc/sunset-ledger.json` / scattered retired paths;
  GDLC Check `sunset_anti_resurrection`; ADR-0005)
- named renewal __or__ sunset decision when the horizon is reached
- citation of the existing sunset ADR/SOP path — **no parallel sunset law**

### Merge-complete closure (worktree + branch cleanup)

When the PR is merged, closure is incomplete until:

1. Confirm merge on the base branch.
2. `git worktree list` → remove related linked worktrees
   (`git worktree remove <path>`; or `pdm-liz` reclaim when `mutation_gate` binds).
   Never `--force`. Never leave linked worktrees for merged feature branches.
3. Delete the local feature branch (after switching off it): `git branch -d <branch>`.
4. Delete the remote feature branch when policy allows:
   `git push origin --delete <branch>` — never force-push; never skip hooks.
5. Record cleanup evidence on `bd close`.

Use template id `merge_closure` or the closure section embedded in `program_delivery` /
`enhancement`.

## Synchronization & Rules

- Run `just sync` (`.gdlc/sync_tenant_surfaces.py --write`) to sync live `.beads/` counts and
  ready items into `WBS.md`.
- Do NOT create markdown TODO lists or resurrect `.github/ISSUE_TEMPLATE/*.yml`.
- Prefer `bd create --validate` / `--acceptance` so required sections stay enforceable.
