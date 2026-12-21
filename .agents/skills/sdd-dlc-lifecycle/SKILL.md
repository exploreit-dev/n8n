---
name: sdd-dlc-lifecycle
description: Canonical SDD-DLC operational skill for exploreit-dev/n8n covering spec-before-code (SDD-ORCH-2), derives_from DAG verification, Structural+ traceability, non-self-pass second-opinion attestation, and as-built reconciliation.
---

# SDD-DLC Lifecycle Skill — exploreit-dev/n8n

## Mandatory Agent Workflow (`P-SDD-LIFECYCLE`)

1. **Pre-flight (`G-SDD-01`):** Run
   `python .sdd/sdd_dlc_runner.py --repo . --check-contract` and `bd ready`.
2. **Spec-Before-Code (`SDD-ORCH-2`):** For any `Structural+` change, author a
   spec under `docs/sdd/` from `docs/sdd/templates/SPEC.template.md` with
   `derives_from`, `AC-*`, `SURF-*`, and register the row in
   `.sdd/traceability-matrix.json`. If `--check-contract` fails, **stop**—do not
   implement code.
3. **Traceability (`G-SDD-02`):** Implement code and mapped tests, then run
   `python .sdd/sdd_dlc_runner.py --repo . --check-trace`.
4. **Independent Review (`G-SDD-03`):** Obtain independent second-opinion
   attestation (`reviewer != author`, `generator_may_not_self_pass: true`):

   ```bash
   python .sdd/sdd_dlc_runner.py --repo . --attest-review \
     --reviewer <handle> --spec <path> --verdict APPROVE
   ```

5. **Reconcile & Close (`G-SDD-04`):** Run `--reconcile` and GDLC Local CI before
   PR. Keep `green: false` until operator `CORRECT`.
