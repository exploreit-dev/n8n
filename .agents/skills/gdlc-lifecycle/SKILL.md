---
name: gdlc-lifecycle
description: Canonical GDLC operational skill for exploreit-dev/n8n covering 21-check local CI, hermetic WS2 environments, unified WS3 pipeline, WS4 agent context, WS5 security/review gates, and bd work management.
---

# GDLC Lifecycle Skill — exploreit-dev/n8n

## Mandatory Agent Workflow

1. **Pre-flight:** Run `just doctor` and `bd ready` before modifying files.
2. **Work Tracking (`bd`):** Claim or pour work via `just bd-pour-delivery`
   (never create markdown TODO lists). Bind `BD-Task` commit trailers via
   `just commit-gdlc "<msg>" "<bd-id>"`.
3. **Code Patterns & Hygiene:** Conform to `.gdlc/semgrep-patterns.yml`
   (no `shell=True`, no `eval`/`exec`, no `:latest` base images, strict Unix LF).
4. **Verification Before PR:**
   - `just checkpoint` (sync surfaces + DATA-DLC + 21-check local CI)
   - `just env-ci` (hermetic clean container CI with `GDLC_REQUIRE_SCANNERS=1`)
   - `just security-gate` & `just review-risk <independent-reviewer>`
   - `just pipeline` (unified 6-stage verification)
5. **Merge & Release Closure:** Verify zero residual worktrees/containers
   (`just bd-verify-close <id> "<evidence>"`), then pour `just bd-pour-release`
   for post-merge deployment and smoke verification.
