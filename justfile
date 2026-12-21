# Shared Project Lifecycle Controls — exploreit-dev/n8n
# Rendered by pdm-liz (Feature F4 — pdm.bootstrap_project.v1)
# Standard: ADR-0002 (POSIX Shell / Bash, LF, fail-closed, worktree-safe)
# Architecture: pdm-liz models which PROGRAMs apply to this tenant and bootstraps
# versioned, provenance-driven PROGRAM substrate locally; this justfile exposes
# tenant-local 90% functional-path controls for developers and autonomous agents.
set shell := ["bash", "-euo", "pipefail", "-c"]
set windows-shell := ["C:/Program Files/Git/bin/bash.exe", "-euo", "pipefail", "-c"]

pdm_root := env_var_or_default("PDM_LIZ_ROOT", "../pdm-liz")

# List all tenant-local lifecycle controls
default:
    @just --list

# [1/10] Pre-flight health check (Git version floor, durable config, hooks, sync, CI, bd)
doctor:
    @echo "==> [1/5] Git version floor (>= 2.45.0) & durable config"
    @git --version
    @python -c "import re, subprocess, sys; v=re.search(r'(\d+\.\d+\.\d+)', subprocess.check_output(['git','--version'], text=True)); t=tuple(int(x) for x in v.group(1).split('.')) if v else (0,0,0); sys.exit(0 if t >= (2,45,0) else 1)" || { echo "FAIL: host git < 2.45.0 (upgrade via: winget upgrade Git.Git)"; exit 1; }
    @git config --get core.autocrlf | grep -qx 'false' || { echo "FAIL: core.autocrlf != false (run: just git-config-apply)"; exit 1; }
    @git config --get transfer.fsckObjects | grep -qx 'true' || echo "WARN: transfer.fsckObjects not enabled"
    @if git config --get-all credential.helper 2>/dev/null | grep -qx 'store'; then echo "WARN: plaintext credential.helper=store detected; prefer OS keychain or credential-cache"; fi
    @echo "==> [2/5] Hook installation"
    @test -f "$(git rev-parse --git-path hooks/pre-commit)" || { echo "FAIL: pre-commit hook missing (run: just hooks-install)"; exit 1; }
    @echo "==> [3/5] Surface sync check"
    @python .gdlc/sync_tenant_surfaces.py --check
    @echo "==> [4/5] Local CI (staged)"
    @python .gdlc/local_ci_agent.py --staged-only >/dev/null
    @echo "==> [5/5] Work queue (bd)"
    @command -v bd >/dev/null 2>&1 && bd ready || echo "INFO: bd not installed"
    @echo "PASS: tenant doctor green"

# [2/10] Non-destructive pre-commit & pre-push hook installation + durable .gdlc/gitconfig binding
hooks-install: git-config-apply
    if [ -f .pre-commit-config.yaml ]; then pre-commit install && (pre-commit install --hook-type pre-push || true); else pre-commit install -c .gdlc/pre-commit-local-ci.yaml && (pre-commit install --hook-type pre-push -c .gdlc/pre-commit-local-ci.yaml || true); fi

# [3/10] Safe sync with default branch & prune merged/gone local branches
sync-main:
    default_branch="$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's@^origin/@@' || echo main)"; git fetch --prune --prune-tags origin; if [ "$(git rev-parse --abbrev-ref HEAD)" = "${default_branch}" ]; then git merge --ff-only "origin/${default_branch}"; else git fetch origin "${default_branch}:${default_branch}" || true; fi; git for-each-ref --format '%(refname:short) %(upstream:track)' refs/heads | awk '$2 == "[gone]" {print $1}' | while IFS= read -r br; do [ -n "${br}" ] && git branch -d "${br}"; done

# [4/10] Start a clean feature/fix branch from latest default branch
branch-start name:
    test -z "$(git status --porcelain)" || { echo "FAIL: working tree dirty; stash or commit first"; exit 1; }; default_branch="$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's@^origin/@@' || echo main)"; git fetch --prune origin; git switch -c "{{name}}" "origin/${default_branch}"

# [5/10] Atomic pre-commit checkpoint: sync surfaces -> DATA-DLC -> staged local CI
checkpoint:
    python .gdlc/sync_tenant_surfaces.py --write
    if [ -f .gdlc/data_dlc_runner.py ]; then python .gdlc/data_dlc_runner.py verify; fi
    python .gdlc/local_ci_agent.py --staged-only

# [6/10] Isolated parallel worktree for concurrent agent/feature work
worktree-add branch dir="":
    target="{{dir}}"; if [ -z "${target}" ]; then repo_name="$(basename "$(git rev-parse --show-toplevel)")"; safe_branch="$(echo "{{branch}}" | tr '/' '-')"; target="../${repo_name}--${safe_branch}"; fi; git worktree add -b "{{branch}}" "${target}"; echo "PASS: created worktree at ${target}"

worktree-prune:
    git worktree prune -v

# [7/10] Deep local storage hygiene & integrity check (fsck, refs verify, commit-graph, MIDX+bitmaps, rerere gc, maintenance, cruft gc)
repo-maintain:
    git fsck --connectivity-only --strict
    git refs verify || true
    git commit-graph write --reachable --changed-paths
    git multi-pack-index write --bitmap || true
    git multi-pack-index expire || true
    git rerere gc || true
    git maintenance run --task=incremental-repack --task=loose-objects --task=pack-refs || true
    git gc --cruft --auto || git gc --auto

# [8/10] Executable DATA-DLC contract verification (Check #14)
data-dlc-verify:
    python .gdlc/data_dlc_runner.py verify

# [9/10] Safe Draft PR opener gated by local CI & non-default branch check
pr-draft title="" body="":
    branch="$(git rev-parse --abbrev-ref HEAD)"; case "${branch}" in main|master) echo "FAIL: refuse PR from ${branch}"; exit 1 ;; esac; python .gdlc/local_ci_agent.py --staged-only; git push -u origin "${branch}"; if [ -n "{{title}}" ]; then gh pr create --draft --title "{{title}}" --body "{{body}}"; else gh pr create --draft --fill; fi

# [Wave 1] Zero-checkout in-memory 3-way conflict pre-flight (git merge-tree --write-tree)
merge-check target="origin/main":
    git merge-tree --write-tree HEAD "{{target}}"

# [Wave 1] Semantic inter-revision patch diff for rebased/ratcheted PR branches
range-diff base="origin/main" old="HEAD@{1}":
    git range-diff "{{base}}..{{old}}" "{{base}}..HEAD"

# [Wave 1] Automated O(log N) regression isolation using local CI or test command
bisect-ci good_ref cmd="just ci":
    git bisect start HEAD "{{good_ref}}" && git bisect run bash -c "{{cmd}}"; echo "INFO: run 'git bisect reset' when finished inspecting"

# [Wave 1] Sovereign air-gapped repository snapshot & cryptographic bundle verification
bundle-snapshot out="gdlc-snapshot.bundle":
    git bundle create "{{out}}" --all && git bundle verify "{{out}}"

# [Wave 2] Run FULL-TREE local CI and attach immutable JSON attestation note to HEAD (refs/notes/gdlc)
ci-attest:
    python .gdlc/local_ci_agent.py --attach-note
    git notes --ref=gdlc show HEAD

# [Wave 2] Commit with machine-readable GDLC trailers (GDLC-Contract, optional BD-Task)
commit-gdlc msg task="":
    ver="$(python -c "import json; print(json.load(open('.gdlc/contract.json', encoding='utf-8')).get('contract_version','UNKNOWN'))")"; if [ -n "{{task}}" ]; then printf '%s\n' "{{msg}}" | git interpret-trailers --trailer "GDLC-Contract: ${ver}" --trailer "BD-Task: {{task}}" | git commit -F -; else printf '%s\n' "{{msg}}" | git interpret-trailers --trailer "GDLC-Contract: ${ver}" | git commit -F -; fi

# [Wave 2] Enable zero-GPG SSH commit/tag signing locally and register public key in .gdlc/allowed_signers
ssh-sign-enable key="~/.ssh/id_ed25519.pub":
    kpath="{{key}}"; kpath="${kpath/#\~/$HOME}"; test -f "${kpath}" || { echo "FAIL: SSH public key not found at ${kpath}"; exit 1; }; email="$(git config --get user.email)"; pub="$(cat "${kpath}")"; git config --local gpg.format ssh; git config --local user.signingkey "${kpath}"; git config --local commit.gpgsign true; git config --local tag.gpgsign true; line="${email} namespaces=\"git\" ${pub}"; grep -Fq "${pub}" .gdlc/allowed_signers 2>/dev/null || printf '%s\n' "${line}" >> .gdlc/allowed_signers; echo "PASS: enabled SSH signing with ${kpath}"

# [Wave 2] Verify commit signatures against .gdlc/allowed_signers
verify-signatures count="10":
    git log -n "{{count}}" --show-signature

# [Wave 3] Migrate local ref storage to LSM reftable backend (Git >= 2.45) & verify refs
refs-migrate:
    git refs migrate --ref-format=reftable && git refs verify

refs-verify:
    git refs verify

# [Wave 3] Worktree-free in-memory history replay preview (pipe to git update-ref --stdin to apply)
replay-onto base="origin/main" range="origin/main..HEAD":
    git replay --onto "{{base}}" "{{range}}"

# [Wave 3] Cone sparse-checkout + sparse-index for monorepo velocity
sparse-cone +dirs:
    git sparse-checkout set --cone {{dirs}} && git config --local index.sparse true

sparse-disable:
    git sparse-checkout disable

# [Wave 3] Partial clone (blobless) & on-demand blob backfill
clone-partial url dir:
    git clone --filter=blob:none "{{url}}" "{{dir}}"

backfill-blobs:
    git backfill

# [Wave 3] Structured GIT_TRACE2_EVENT JSON telemetry capture to .gdlc/trace2-events.jsonl
trace-events:
    GIT_TRACE2_EVENT="$(pwd)/.gdlc/trace2-events.jsonl" python .gdlc/local_ci_agent.py --staged-only --no-write-receipt && echo "PASS: wrote .gdlc/trace2-events.jsonl"

# [Wave 3] Storage sizing & pack/object forensics (worktree-safe)
repo-stats:
    git count-objects -vH
    git rev-list --all --objects --disk-usage=human || true
    common_dir="$(git rev-parse --git-common-dir)"; for idx in "${common_dir}"/objects/pack/*.idx; do [ -f "$idx" ] && git verify-pack --stat-only "$idx" || true; done

# [Wave 4] Native C whitespace & conflict-marker diff check
diff-check:
    git diff --cached --check

# [Wave 4] Deterministic .gitignore & .gitattributes path diagnostics
path-debug path:
    git check-ignore -v "{{path}}" || true
    git check-attr -a "{{path}}"

# [Wave 4] Rerere conflict-memory lifecycle inspection & selective reset
rerere-status:
    git rerere status

rerere-forget path:
    git rerere forget "{{path}}"

# [Wave 4] Parallel worktree listing & lock protection for active concurrent agents
worktree-list:
    git worktree list --porcelain

worktree-lock dir reason="active-agent":
    git worktree lock --reason "{{reason}}" "{{dir}}"

worktree-unlock dir:
    git worktree unlock "{{dir}}"

# [Wave 5] Day-0 greenfield SHA-256 + reftable repository scaffold
init-sha256 dir:
    git init --object-format=sha256 --ref-format=reftable "{{dir}}"

# [Wave 5] Sovereign offline bundle verification & restore
bundle-restore bundle dir:
    git bundle verify "{{bundle}}" && git clone "{{bundle}}" "{{dir}}"

# [Wave 5] Native git hook execution & non-destructive prune audit
hook-run name:
    git hook run "{{name}}"

prune-audit:
    git prune --dry-run -v

# Run local pre-commit governance checks on staged files (zero cloud CI cost)
ci:
    python .gdlc/local_ci_agent.py --staged-only

# Run local pre-commit governance checks across tracked repo files
ci-all:
    python .gdlc/local_ci_agent.py

# Observe / refresh this tenant's modeled PROGRAM substrate via pdm-liz
model:
    uv run --project "{{pdm_root}}" pdm-liz design-model --tenant "{{justfile_directory()}}"

# Run pdm-liz tenant bootstrap against this repo's modeled PROGRAM specs
bootstrap:
    uv run --project "{{pdm_root}}" pdm-liz bootstrap --tenant "{{justfile_directory()}}"

# Progressive lifecycle stage disclosure for bootstrapped agents
disclose stage="research":
    uv run --project "{{pdm_root}}" pdm-liz disclose --tenant "{{justfile_directory()}}" --stage "{{stage}}"

# Show ready work items from bd (named work management surface & database)
work:
    bd ready

# Pour a structured PROGRAM delivery molecule (v2: bind -> deliver -> test/env -> review/security -> [sunset] -> merge-closure)
bd-pour-delivery title program_id contract_path branch="" is_enhancement="false" review_by="":
    bd mol pour mol-program-delivery --var title="{{title}}" --var program_id="{{program_id}}" --var contract_path="{{contract_path}}" --var feature_branch="{{branch}}" --var is_enhancement="{{is_enhancement}}" --var review_by="{{review_by}}"

# Pour a post-merge WS3 release/deploy molecule (build-sbom -> stage -> smoke -> prod/rollback)
bd-pour-release title release_version artifact_ref:
    bd mol pour mol-release-deploy --var title="{{title}}" --var release_version="{{release_version}}" --var artifact_ref="{{artifact_ref}}"

# [WS5] Run real security scanners (gitleaks, SAST semgrep/bandit/gosec, SCA trivy/osv-scanner)
security-gate:
    if command -v gitleaks >/dev/null 2>&1; then gitleaks protect --staged --redact --no-banner; else echo "INFO: gitleaks not installed (regex fallback active)"; fi
    if command -v semgrep >/dev/null 2>&1; then semgrep --config auto --error .; elif command -v bandit >/dev/null 2>&1; then bandit -q -r .; elif command -v gosec >/dev/null 2>&1; then gosec ./...; else echo "INFO: no SAST scanner (semgrep/bandit/gosec) on PATH"; fi
    if command -v trivy >/dev/null 2>&1; then trivy fs --exit-code 1 --severity HIGH,CRITICAL .; elif command -v osv-scanner >/dev/null 2>&1; then osv-scanner scan -r .; else echo "INFO: no SCA scanner (trivy/osv-scanner) on PATH"; fi

# [WS5] Generate CycloneDX SBOM via syft & optional container image scan via trivy
sbom-generate out=".gdlc/sbom.cdx.json":
    command -v syft >/dev/null 2>&1 || { echo "FAIL: syft not installed"; exit 1; }; syft dir:. -o cyclonedx-json="{{out}}" && echo "PASS: wrote {{out}}"

# [WS5] Run automated diff-risk classifier & attach review attestation under refs/notes/gdlc-review
review-risk reviewer="":
    if [ -n "{{reviewer}}" ]; then python .gdlc/diff_risk_gate.py --staged-only --reviewer "{{reviewer}}" --attach-note; else python .gdlc/diff_risk_gate.py --staged-only; fi

# [WS2] Build pinned rootless hermetic GDLC test/CI container
env-build:
    docker compose -f .gdlc/docker-compose.gdlc-env.yml build

# [WS2] Run ephemeral per-change clean test environment with guaranteed teardown
env-test:
    proj="gdlc-$(basename "$(git rev-parse --show-toplevel)")-$(git rev-parse --short HEAD 2>/dev/null || echo init)"; COMPOSE_PROJECT_NAME="${proj}" docker compose -f .gdlc/docker-compose.gdlc-env.yml run --rm test; rc=$?; COMPOSE_PROJECT_NAME="${proj}" docker compose -f .gdlc/docker-compose.gdlc-env.yml down -v --remove-orphans; exit $rc

# [WS2] Run hermetic 21-check CI with GDLC_REQUIRE_SCANNERS=1 inside clean container
env-ci:
    proj="gdlc-ci-$(git rev-parse --short HEAD 2>/dev/null || echo init)"; COMPOSE_PROJECT_NAME="${proj}" docker compose -f .gdlc/docker-compose.gdlc-env.yml run --rm ci; rc=$?; COMPOSE_PROJECT_NAME="${proj}" docker compose -f .gdlc/docker-compose.gdlc-env.yml down -v --remove-orphans; exit $rc

# [WS2] Guaranteed cleanup of any dangling ephemeral GDLC containers/volumes
env-destroy:
    docker compose -f .gdlc/docker-compose.gdlc-env.yml down -v --remove-orphans

# [WS1] Run tenant test pyramid & diff-coverage check
test-all:
    if [ -f pyproject.toml ]; then uv run pytest -q; elif [ -f Cargo.toml ]; then cargo test; elif [ -f package.json ]; then npm test; elif [ -f go.mod ]; then go test ./...; else echo "INFO: no stack test runner detected"; fi

# [WS3] Unified commit-to-deployed 6-stage pipeline state machine
pipeline stage="all":
    python .gdlc/pipeline_runner.py --repo . --stage "{{stage}}"

# [bd] Verify zero residual worktrees/containers & valid attestation before bd close
bd-verify-close id reason:
    test -z "$(docker ps -q --filter name=gdlc- 2>/dev/null || true)" || { echo "FAIL: dangling gdlc-* containers running"; exit 1; }
    git notes --ref=gdlc show HEAD >/dev/null 2>&1 || echo "WARN: no refs/notes/gdlc attestation on HEAD"
    bd close "{{id}}" --reason "{{reason}}"

# BEGIN GDLC-AUTOGEN (managed by .gdlc/sync_tenant_surfaces.py — do not edit inside)
# Synchronize tenant-local autogenerated surfaces (.gdlc/capabilities.json, justfile, FILETREE, API, KB, WBS, CHANGES)
sync:
    python .gdlc/sync_tenant_surfaces.py --write

# Verify tenant-local autogenerated surfaces have zero drift
sync-check:
    python .gdlc/sync_tenant_surfaces.py --check

# Audit 100% 5-phase lifecycle coverage of all pdm-liz bootstrapped assets (ADR-0005)
lifecycle-audit:
    python .gdlc/local_ci_agent.py --no-write-receipt

# Retire a managed asset under Article V Sunset Law (records .gdlc/sunset-ledger.json + anti-resurrection)
sunset path reason:
    python .gdlc/sync_tenant_surfaces.py --sunset "{{path}}" --reason "{{reason}}"

# Bind durable .gdlc/gitconfig into local .git/config (worktree-safe, autogen)
git-config-apply:
    top="$(git rev-parse --show-toplevel)" && gcfg="${top}/.gdlc/gitconfig" && (git config --local --get-all include.path 2>/dev/null | grep -Fxq "${gcfg}" || git config --local --add include.path "${gcfg}")
# END GDLC-AUTOGEN
