---
doc_id: std.adlc_tevv.exploreit-dev.n8n
version: "2026.11.21.1"
status: Active
kind: std
derives_from:
  - program.git_lifecycle
---

# AI Lifecycle & TEVV (ADLC) — `exploreit-dev/n8n`

Aligned with NIST AI RMF 1.0 (*AI lifecycle* and *TEVV* — Test, Evaluation, Verification, and
Validation; per `pdm-liz` terminology honesty).

- **Scope:** Any agent, prompt, skill, or model-assisted workflow operating on `exploreit-dev/n8n`.
- **Mandatory Controls:**
  1. `AGENTS.md` defines hard boundaries; `GOAL.md` is operator-owned.
  2. Independent verification (`generator_may_not_self_pass: true`) is required before
certification claims.
  3. Provenance receipts (`.gdlc/ci-receipt.json`, `pdm-liz` `model_hash`,
`.agent/PROJECT_LINEAGE.json`) record every automated mutation.
