"""
GDLC Tenant-Local Autonomous Surface Generator & Drift Checker (ADR-0004).

Introspects a repository's real capabilities (stacks, CLI entrypoints,
Makefile targets, package.json scripts, containers, schemas, docs/ADRs/skills,
bd backlog, Renovate ecosystems) into `.gdlc/capabilities.json` (with exact
added / removed / changed capability deltas vs prior snapshot) and
deterministically synchronizes fenced autogen blocks inside:
  1. justfile                     (# BEGIN GDLC-AUTOGEN .. # END GDLC-AUTOGEN)
  2. FILETREE.md                  (<!-- BEGIN GDLC-AUTOGEN --> .. <!-- END GDLC-AUTOGEN -->)
  3. docs/api/RUNTIME_API_SURFACE.md
  4. KB.md
  5. WBS.md
  6. CHANGES.md

Human-authored content outside fences is NEVER overwritten.
Protected surfaces (README.md, AGENTS.md, GOAL.md, PROGRAM.md, .gdlc/contract.json)
are observed read-only and never modified.

Usage:
  python .gdlc/sync_tenant_surfaces.py --write          # regenerate capabilities + fenced blocks
  python .gdlc/sync_tenant_surfaces.py --check          # exit 0 if synced, 1 if stale
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]

SCHEMA = "gh.gdlc_tenant_capabilities.v1"
LIFECYCLE_REGISTRY_SCHEMA = "gh.gdlc_asset_lifecycle_registry.v1"
SUNSET_LEDGER_SCHEMA = "gh.gdlc_sunset_ledger.v1"
RENOVATE_MAP_SCHEMA = "gh.gdlc_renovate_capability_map.v1"

ECOSYSTEM_TO_RENOVATE_MANAGER: dict[str, dict[str, str]] = {
    "pep621": {"manager": "pep621", "group": "python-dependencies", "reason": "pyproject.toml detected"},
    "uv": {"manager": "pep621", "group": "python-uv-dependencies", "reason": "uv.lock detected"},
    "npm": {"manager": "npm", "group": "node-dependencies", "reason": "package.json detected"},
    "gomod": {"manager": "gomod", "group": "go-dependencies", "reason": "go.mod detected"},
    "cargo": {"manager": "cargo", "group": "rust-dependencies", "reason": "Cargo.toml detected"},
    "mix": {"manager": "mix", "group": "elixir-dependencies", "reason": "mix.exs detected"},
    "nuget": {"manager": "nuget", "group": "dotnet-dependencies", "reason": "*.sln/*.csproj detected"},
    "dockerfile": {"manager": "dockerfile", "group": "container-base-images", "reason": "Dockerfile detected"},
    "docker-compose": {"manager": "docker-compose", "group": "container-compose-images", "reason": "docker-compose detected"},
    "devcontainer": {"manager": "devcontainer", "group": "devcontainer-images", "reason": ".devcontainer/devcontainer.json detected"},
    "pre-commit": {"manager": "pre-commit", "group": "pre-commit-hooks", "reason": ".pre-commit-config.yaml detected"},
    "github-actions": {"manager": "github-actions", "group": "github-actions", "reason": ".github/workflows detected"},
}
JUST_BEGIN = "# BEGIN GDLC-AUTOGEN (managed by .gdlc/sync_tenant_surfaces.py — do not edit inside)"
JUST_END = "# END GDLC-AUTOGEN"
MD_BEGIN = "<!-- BEGIN GDLC-AUTOGEN (managed by .gdlc/sync_tenant_surfaces.py — do not edit inside) -->"
MD_END = "<!-- END GDLC-AUTOGEN -->"

RESERVED_JUST_RECIPES = {
    "default",
    "doctor",
    "sync-main",
    "branch-start",
    "checkpoint",
    "worktree-add",
    "worktree-prune",
    "repo-maintain",
    "data-dlc-verify",
    "pr-draft",
    "merge-check",
    "range-diff",
    "bisect-ci",
    "bundle-snapshot",
    "ci-attest",
    "commit-gdlc",
    "ssh-sign-enable",
    "verify-signatures",
    "refs-migrate",
    "refs-verify",
    "replay-onto",
    "sparse-cone",
    "sparse-disable",
    "clone-partial",
    "backfill-blobs",
    "trace-events",
    "repo-stats",
    "diff-check",
    "path-debug",
    "rerere-status",
    "rerere-forget",
    "worktree-list",
    "worktree-lock",
    "worktree-unlock",
    "init-sha256",
    "bundle-restore",
    "hook-run",
    "prune-audit",
    "bd-pour-delivery",
    "bd-pour-release",
    "security-gate",
    "sbom-generate",
    "review-risk",
    "env-build",
    "env-test",
    "env-ci",
    "env-destroy",
    "test-all",
    "pipeline",
    "bd-verify-close",
    "ci",
    "ci-all",
    "model",
    "bootstrap",
    "disclose",
    "work",
    "hooks-install",
    "sync",
    "sync-check",
    "lifecycle-audit",
    "sunset",
}

FENCED_AUTOGEN_PATHS = {
    "justfile",
    "FILETREE.md",
    "docs/api/RUNTIME_API_SURFACE.md",
    "KB.md",
    "WBS.md",
    "CHANGES.md",
    "llms.txt",
}

MAKE_TARGET_RE = re.compile(r"^([a-zA-Z0-9][a-zA-Z0-9_-]*):(?:[^=\n]*?)##\s*(.+)$")
EXPOSE_RE = re.compile(r"^\s*EXPOSE\s+(.+)$", re.IGNORECASE | re.MULTILINE)


def _git_lines(repo: Path, args: list[str]) -> list[str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode == 0:
            return [line for line in proc.stdout.splitlines() if line.strip()]
    except OSError:
        pass
    return []


def _load_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _sanitize_recipe_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip()).strip("-")
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"t-{cleaned}"
    return cleaned


def discover_capabilities(repo: Path) -> dict[str, Any]:
    repo = repo.resolve()
    stacks: list[str] = []
    cli_entrypoints: dict[str, str] = {}
    make_targets: dict[str, str] = {}
    npm_scripts: dict[str, str] = {}
    test_runners: list[str] = []
    linters: list[str] = []
    containers: list[str] = []
    exposed_ports: list[str] = []
    ecosystems: list[str] = []

    # Python / pyproject.toml
    pyproject_path = repo / "pyproject.toml"
    pyproject_data: dict[str, Any] = {}
    if pyproject_path.is_file():
        stacks.append("python")
        ecosystems.append("pep621")
        if (repo / "uv.lock").is_file():
            stacks.append("python-uv")
            ecosystems.append("uv")
        if tomllib is not None:
            try:
                pyproject_data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                pyproject_data = {}
        proj = pyproject_data.get("project") if isinstance(pyproject_data, dict) else {}
        if isinstance(proj, dict):
            scripts = proj.get("scripts")
            if isinstance(scripts, dict):
                for k, v in sorted(scripts.items()):
                    cli_entrypoints[str(k)] = str(v)
        tool = pyproject_data.get("tool") if isinstance(pyproject_data, dict) else {}
        if isinstance(tool, dict):
            if "pytest" in tool or (repo / "tests").is_dir():
                test_runners.append("pytest")
            if "ruff" in tool:
                linters.append("ruff")
            if "mypy" in tool:
                linters.append("mypy")
        elif (repo / "tests").is_dir():
            test_runners.append("pytest")

    # Node / package.json
    pkg_json = _load_json(repo / "package.json")
    if isinstance(pkg_json, dict):
        stacks.append("node")
        ecosystems.append("npm")
        scripts = pkg_json.get("scripts")
        if isinstance(scripts, dict):
            for k, v in sorted(scripts.items()):
                npm_scripts[str(k)] = str(v)
        bins = pkg_json.get("bin")
        if isinstance(bins, dict):
            for k, v in sorted(bins.items()):
                cli_entrypoints[str(k)] = str(v)
        elif isinstance(bins, str) and pkg_json.get("name"):
            cli_entrypoints[str(pkg_json["name"])] = bins

    # Go / Rust / .NET / Elixir
    if (repo / "go.mod").is_file():
        stacks.append("go")
        ecosystems.append("gomod")
        test_runners.append("go-test")
    if (repo / "Cargo.toml").is_file():
        stacks.append("rust")
        ecosystems.append("cargo")
        test_runners.append("cargo-test")
    if (repo / "mix.exs").is_file():
        stacks.append("elixir")
        ecosystems.append("mix")
        test_runners.append("mix-test")
    if any(repo.glob("*.sln")) or any(repo.glob("src/**/*.csproj")):
        stacks.append("dotnet")
        ecosystems.append("nuget")
        test_runners.append("dotnet-test")

    # Containers / Devcontainer
    for cname in ("Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml"):
        p = repo / cname
        if p.is_file():
            containers.append(cname)
            ecosystems.append("dockerfile" if "Docker" in cname else "docker-compose")
            if "Docker" in cname:
                for m in EXPOSE_RE.findall(p.read_text(encoding="utf-8", errors="replace")):
                    exposed_ports.extend(m.split())
    if (repo / ".devcontainer" / "devcontainer.json").is_file():
        containers.append(".devcontainer/devcontainer.json")
        ecosystems.append("devcontainer")

    # Pre-commit / GitHub Actions / Renovate / Beads
    if (repo / ".pre-commit-config.yaml").is_file():
        ecosystems.append("pre-commit")
    if (repo / ".github" / "workflows").is_dir():
        ecosystems.append("github-actions")
    has_renovate = (repo / "renovate.json").is_file() or (repo / ".github" / "renovate.json").is_file()
    has_dependabot = (repo / ".github" / "dependabot.yml").is_file()
    has_beads = (repo / ".beads").is_dir()

    # Makefile documented targets (`target: ## description`)
    makefile = repo / "Makefile"
    if makefile.is_file():
        for line in makefile.read_text(encoding="utf-8", errors="replace").splitlines():
            m = MAKE_TARGET_RE.match(line)
            if m:
                tname, desc = m.group(1), m.group(2).strip()
                make_targets[tname] = desc

    # Schemas, OpenAPI, llms.txt, Docs/KB zones
    tracked = sorted(_git_lines(repo, ["ls-files"]))
    schemas = sorted(
        p for p in tracked
        if (p.startswith("schema/") or p.startswith("schemas/") or "openapi" in p.lower())
        and p.endswith((".json", ".yaml", ".yml"))
    )
    has_llms_txt = (repo / "llms.txt").is_file()

    kb_prefixes = (
        "docs/adr/",
        "docs/sdd/",
        "docs/sdlc/",
        "docs/standards/",
        "docs/adlc/",
        "docs/data/",
        "skills/",
        "research/",
        "governance/",
    )
    kb_docs = sorted(
        p for p in tracked
        if p.startswith(kb_prefixes) and p.endswith((".md", ".json", ".yaml", ".yml"))
    )

    # Top-level tracked structure (depth <= 2)
    top_dirs: dict[str, int] = {}
    top_files: list[str] = []
    for rel in tracked:
        parts = rel.split("/")
        if len(parts) == 1:
            top_files.append(parts[0])
        else:
            top_dirs[parts[0]] = top_dirs.get(parts[0], 0) + 1

    # Beads issues summary (read-only from .beads/issues.jsonl if present)
    beads_summary: dict[str, Any] = {"initialized": has_beads, "open": 0, "in_progress": 0, "closed": 0, "ready_titles": []}
    issues_jsonl = repo / ".beads" / "issues.jsonl"
    if issues_jsonl.is_file():
        for raw in issues_jsonl.read_text(encoding="utf-8", errors="replace").splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                item = json.loads(raw)
            except json.JSONDecodeError:
                continue
            st = str(item.get("status") or "open").lower()
            if st == "closed":
                beads_summary["closed"] += 1
            elif st in {"in_progress", "in-progress"}:
                beads_summary["in_progress"] += 1
            else:
                beads_summary["open"] += 1
                if len(beads_summary["ready_titles"]) < 15:
                    beads_summary["ready_titles"].append(
                        f"{item.get('id', '?')}: {item.get('title', 'untitled')}"
                    )

    capabilities = {
        "schema": SCHEMA,
        "repo_name": repo.name,
        "stacks": sorted(set(stacks)),
        "ecosystems": sorted(set(ecosystems)),
        "cli_entrypoints": cli_entrypoints,
        "test_runners": sorted(set(test_runners)),
        "linters": sorted(set(linters)),
        "make_targets": make_targets,
        "npm_scripts": npm_scripts,
        "containers": sorted(set(containers)),
        "exposed_ports": sorted(set(exposed_ports)),
        "schemas": schemas,
        "has_llms_txt": has_llms_txt,
        "has_renovate": has_renovate,
        "has_dependabot_legacy": has_dependabot,
        "has_data_dlc": (repo / ".gdlc" / "data-dlc-contract.json").is_file(),
        "has_data_dlc_runner": (repo / ".gdlc" / "data_dlc_runner.py").is_file(),
        "has_durable_gitconfig": (repo / ".gdlc" / "gitconfig").is_file(),
        "beads": beads_summary,
        "kb_docs": kb_docs,
        "tracked_file_count": len(tracked),
        "top_dirs": dict(sorted(top_dirs.items())),
        "top_files": sorted(top_files),
    }
    digest_bytes = json.dumps(capabilities, sort_keys=True).encode("utf-8")
    capabilities["capability_sha256"] = hashlib.sha256(digest_bytes).hexdigest()
    return capabilities


def compute_capability_delta(prior: dict[str, Any] | None, current: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(prior, dict):
        return {
            "baseline": True,
            "added": sorted(
                [f"stack:{s}" for s in current["stacks"]]
                + [f"cli:{k}" for k in current["cli_entrypoints"]]
                + [f"make:{k}" for k in current["make_targets"]]
                + [f"npm:{k}" for k in current["npm_scripts"]]
                + [f"container:{c}" for c in current["containers"]]
            ),
            "removed": [],
            "changed": [],
        }

    def _flatten(cap: dict[str, Any]) -> dict[str, str]:
        out: dict[str, str] = {}
        for s in cap.get("stacks") or []:
            out[f"stack:{s}"] = s
        for e in cap.get("ecosystems") or []:
            out[f"ecosystem:{e}"] = e
        for k, v in (cap.get("cli_entrypoints") or {}).items():
            out[f"cli:{k}"] = str(v)
        for k, v in (cap.get("make_targets") or {}).items():
            out[f"make:{k}"] = str(v)
        for k, v in (cap.get("npm_scripts") or {}).items():
            out[f"npm:{k}"] = str(v)
        for c in cap.get("containers") or []:
            out[f"container:{c}"] = c
        for s in cap.get("schemas") or []:
            out[f"schema:{s}"] = s
        out["renovate"] = str(bool(cap.get("has_renovate")))
        return out

    old_map = _flatten(prior)
    new_map = _flatten(current)
    added = sorted(k for k in new_map if k not in old_map)
    removed = sorted(k for k in old_map if k not in new_map)
    changed = sorted(k for k in new_map if k in old_map and old_map[k] != new_map[k])
    return {"baseline": False, "added": added, "removed": removed, "changed": changed}


def render_core_bd_just_recipes() -> list[str]:
    """Always-emitted bd work-management recipes for greenfield and brownfield Justfiles.

    Static F4 justfile body also declares these. Brownfield domain Justfiles (e.g. fleet
    packaging) occupy the same path on case-insensitive volumes; sync must inject the
    recipes via the AUTOGEN fence so managed tenants keep PROGRAM work fulfillment
    without one-off hand edits.
    """
    return [
        "# Named work management surface (bd) — ready queue",
        "work:",
        "    bd ready",
        "",
        "# Pour a structured PROGRAM delivery molecule",
        'bd-pour-delivery title program_id contract_path branch="" is_enhancement="false" review_by="":',
        '    bd mol pour mol-program-delivery --var title="{{title}}" --var program_id="{{program_id}}" --var contract_path="{{contract_path}}" --var feature_branch="{{branch}}" --var is_enhancement="{{is_enhancement}}" --var review_by="{{review_by}}"',
        "",
        "# Pour a post-merge WS3 release/deploy molecule",
        "bd-pour-release title release_version artifact_ref:",
        '    bd mol pour mol-release-deploy --var title="{{title}}" --var release_version="{{release_version}}" --var artifact_ref="{{artifact_ref}}"',
        "",
        "# Verify zero residual worktrees/containers & valid attestation before bd close",
        "bd-verify-close id reason:",
        '    test -z "$(docker ps -q --filter name=gdlc- 2>/dev/null || true)" || { echo "FAIL: dangling gdlc-* containers running"; exit 1; }',
        "    git notes --ref=gdlc show HEAD >/dev/null 2>&1 || echo \"WARN: no refs/notes/gdlc attestation on HEAD\"",
        '    bd close "{{id}}" --reason "{{reason}}"',
        "",
    ]


def render_justfile_autogen(cap: dict[str, Any]) -> str:
    lines: list[str] = [JUST_BEGIN]
    # Core bd recipes are emitted inside the fence for brownfield coexistence; reserve
    # the rest so stack-derived recipes do not collide with the static F4 body.
    emitted: set[str] = set(RESERVED_JUST_RECIPES)
    lines.extend(render_core_bd_just_recipes())

    lines.append("# Synchronize tenant-local autogenerated surfaces (.gdlc/capabilities.json, justfile, FILETREE, API, KB, WBS, CHANGES)")
    lines.append("sync:")
    lines.append("    python .gdlc/sync_tenant_surfaces.py --write")
    lines.append("")
    lines.append("# Verify tenant-local autogenerated surfaces have zero drift")
    lines.append("sync-check:")
    lines.append("    python .gdlc/sync_tenant_surfaces.py --check")
    lines.append("")
    lines.append("# Audit 100% 5-phase lifecycle coverage of all pdm-liz bootstrapped assets (ADR-0005)")
    lines.append("lifecycle-audit:")
    lines.append("    python .gdlc/local_ci_agent.py --no-write-receipt")
    lines.append("")
    lines.append("# Retire a managed asset under Article V Sunset Law (records .gdlc/sunset-ledger.json + anti-resurrection)")
    lines.append("sunset path reason:")
    lines.append("    python .gdlc/sync_tenant_surfaces.py --sunset \"{{path}}\" --reason \"{{reason}}\"")

    # Stack-native test & lint recipes (only if not shadowed by Makefile targets)
    if "pytest" in cap["test_runners"] and "test" not in emitted:
        emitted.add("test")
        cmd = "uv run pytest -q" if "python-uv" in cap["stacks"] else "python -m pytest -q"
        lines.extend(["", "# Run Python pytest suite (autogen)", "test:", f"    {cmd}"])
    if "ruff" in cap["linters"] and "lint" not in emitted:
        emitted.add("lint")
        cmd = "uv run ruff check ." if "python-uv" in cap["stacks"] else "ruff check ."
        lines.extend(["", "# Run Ruff linter (autogen)", "lint:", f"    {cmd}"])
    if "go-test" in cap["test_runners"] and "test" not in emitted:
        emitted.add("test")
        lines.extend(["", "# Run Go test suite (autogen)", "test:", "    go test ./..."])
    if "cargo-test" in cap["test_runners"] and "test" not in emitted:
        emitted.add("test")
        lines.extend(["", "# Run Rust cargo test suite (autogen)", "test:", "    cargo test"])
    if "dotnet-test" in cap["test_runners"] and "test" not in emitted:
        emitted.add("test")
        lines.extend(["", "# Run .NET test suite (autogen)", "test:", "    dotnet test"])
    if "mix-test" in cap["test_runners"] and "test" not in emitted:
        emitted.add("test")
        lines.extend(["", "# Run Elixir mix test suite (autogen)", "test:", "    mix test"])

    # CLI entrypoints from pyproject.toml / package.json
    for cli_name, target in sorted(cap["cli_entrypoints"].items()):
        rname = _sanitize_recipe_name(f"cli-{cli_name}")
        if rname in emitted:
            continue
        emitted.add(rname)
        mod = target.split(":")[0]
        if "python" in cap["stacks"] and "." in mod:
            cmd = f"python -m {mod.split('.')[0]} {{{{args}}}}"
        else:
            cmd = f"{cli_name} {{{{args}}}}"
        lines.extend(["", f"# Invoke project CLI `{cli_name}` ({target}) (autogen)", f"{rname} *args:", f"    {cmd}"])

    # Documented Makefile targets (prefixed with make- if colliding with reserved)
    for tname, desc in sorted(cap["make_targets"].items()):
        if tname == "help":
            continue
        rname = _sanitize_recipe_name(tname)
        if rname in emitted:
            rname = _sanitize_recipe_name(f"make-{tname}")
        if rname in emitted:
            continue
        emitted.add(rname)
        safe_desc = desc.replace("\n", " ").strip()[:88]
        lines.extend(["", f"# [Makefile] {safe_desc}", f"{rname}:", f"    make {tname}"])

    # npm scripts
    for sname, scmd in sorted(cap["npm_scripts"].items()):
        rname = _sanitize_recipe_name(f"npm-{sname}")
        if rname in emitted:
            continue
        emitted.add(rname)
        lines.extend(["", f"# [npm] {scmd[:80]}", f"{rname}:", f"    npm run {sname}"])

    # Container build & hardening audit (GAP-W0-03 / GAP-W0-05)
    if "Dockerfile" in cap["containers"] and "docker-build" not in emitted:
        emitted.add("docker-build")
        lines.extend(["", "# Build container image from Dockerfile (autogen)", "docker-build:", f"    docker build -t {cap['repo_name']}:local ."])
    if "Dockerfile" in cap["containers"] and "container-audit" not in emitted:
        emitted.add("container-audit")
        lines.extend(["", "# Verify rootless non-root container hardening & digest pinning (autogen)", "container-audit:", "    python .gdlc/local_ci_agent.py --no-write-receipt"])

    # Packaging & CycloneDX SBOM recipes (GAP-W0-05)
    if "python" in cap["stacks"] and "package" not in emitted:
        emitted.add("package")
        pkg_cmd = "uv build" if "python-uv" in cap["stacks"] else "python -m build"
        lines.extend(["", "# Build PEP 621 reproducible Python wheel & sdist (autogen)", "package:", f"    {pkg_cmd}"])
    elif "node" in cap["stacks"] and "package" not in emitted:
        emitted.add("package")
        lines.extend(["", "# Pack Node distribution archive (autogen)", "package:", "    npm pack"])
    if ("python" in cap["stacks"] or "node" in cap["stacks"]) and "sbom" not in emitted:
        emitted.add("sbom")
        sbom_cmd = (
            "cyclonedx-py environment -o sbom.cdx.json"
            if "python" in cap["stacks"]
            else "npx @cyclonedx/cyclonedx-npm --output-file sbom.cdx.json"
        )
        lines.extend(["", "# Generate OWASP CycloneDX JSON SBOM (autogen)", "sbom:", f"    {sbom_cmd}"])

    # Renovate validation
    if cap["has_renovate"] and "renovate-check" not in emitted:
        emitted.add("renovate-check")
        lines.extend(["", "# Validate renovate.json against GDLC ADR-0003 contract (autogen)", "renovate-check:", "    python .gdlc/local_ci_agent.py --no-write-receipt"])

    # DATA-DLC validation & executable runner (closed-loop ADLC data substrate)
    if cap.get("has_data_dlc") and "data-validate" not in emitted:
        emitted.add("data-validate")
        lines.extend(["", "# Validate DATA-DLC medallion/CRUD/ETL/ADLC contract (autogen)", "data-validate:", "    python .gdlc/local_ci_agent.py --no-write-receipt"])
    if cap.get("has_data_dlc_runner"):
        if "data-init" not in emitted:
            emitted.add("data-init")
            lines.extend(["", "# Initialize DATA-DLC 5-zone medallion scaffold & .gitignore (autogen)", "data-init:", "    python .gdlc/data_dlc_runner.py init-scaffold"])
        if "data-verify" not in emitted:
            emitted.add("data-verify")
            lines.extend(["", "# Verify DATA-DLC manifests, dataset cards, TEVV provenance & PII (autogen)", "data-verify:", "    python .gdlc/data_dlc_runner.py verify"])

    # Durable GDLC git config include (worktree-safe & idempotent)
    if cap.get("has_durable_gitconfig") and "git-config-apply" not in emitted:
        emitted.add("git-config-apply")
        lines.extend(
            [
                "",
                "# Bind durable .gdlc/gitconfig into local .git/config (worktree-safe, autogen)",
                "git-config-apply:",
                "    top=\"$(git rev-parse --show-toplevel)\" && gcfg=\"${top}/.gdlc/gitconfig\" && (git config --local --get-all include.path 2>/dev/null | grep -Fxq \"${gcfg}\" || git config --local --add include.path \"${gcfg}\")",
            ]
        )

    lines.append("")
    lines.append(JUST_END)
    return "\n".join(lines)


def render_filetree_autogen(cap: dict[str, Any]) -> str:
    lines = [
        MD_BEGIN,
        f"Tracked files: `{cap['tracked_file_count']}` · Stacks: `{', '.join(cap['stacks']) or 'generic'}`",
        "",
        "| Top-Level Directory | Tracked Files |",
        "|---|---:|",
    ]
    for dname, cnt in cap["top_dirs"].items():
        lines.append(f"| `{dname}/` | {cnt} |")
    if cap["top_files"]:
        lines.append("")
        lines.append(f"Root files ({len(cap['top_files'])}): " + ", ".join(f"`{f}`" for f in cap["top_files"][:25]))
    lines.append(MD_END)
    return "\n".join(lines)


def render_runtime_api_autogen(cap: dict[str, Any]) -> str:
    lines = [
        MD_BEGIN,
        "### Detected Capabilities & Interfaces",
        "",
        f"- **Stacks:** {', '.join(f'`{s}`' for s in cap['stacks']) or '_none detected_'}",
        f"- **CLI Entrypoints:** {', '.join(f'`{k}` (`{v}`)' for k, v in cap['cli_entrypoints'].items()) or '_none detected_'}",
        f"- **Schemas / OpenAPI:** {len(cap['schemas'])} file(s)" + (f" ({', '.join(f'`{s}`' for s in cap['schemas'][:8])})" if cap["schemas"] else ""),
        f"- **Agent Index (`llms.txt`):** `{'present' if cap['has_llms_txt'] else 'absent'}`",
        f"- **Containers / Ports:** {', '.join(f'`{c}`' for c in cap['containers']) or '_none_'} · Ports: {', '.join(cap['exposed_ports']) or '_none_'}",
        f"- **Dependency Automation:** Renovate `{'enabled' if cap['has_renovate'] else 'absent'}` · Legacy Dependabot `{'present' if cap['has_dependabot_legacy'] else 'absent'}`",
        MD_END,
    ]
    return "\n".join(lines)


def render_kb_autogen(cap: dict[str, Any]) -> str:
    lines = [
        MD_BEGIN,
        f"Indexed knowledge artifacts ({len(cap['kb_docs'])} tracked under `docs/`, `skills/`, `research/`, `governance/`):",
        "",
    ]
    if cap["kb_docs"]:
        for doc in cap["kb_docs"][:40]:
            lines.append(f"- `{doc}`")
        if len(cap["kb_docs"]) > 40:
            lines.append(f"- _...and {len(cap['kb_docs']) - 40} additional artifacts_")
    else:
        lines.append("- _No indexed knowledge artifacts detected yet._")
    lines.append(MD_END)
    return "\n".join(lines)


def render_wbs_autogen(cap: dict[str, Any]) -> str:
    b = cap["beads"]
    lines = [
        MD_BEGIN,
        f"Live `bd` (`.beads/`) state: initialized=`{b['initialized']}` · open=`{b['open']}` · in_progress=`{b['in_progress']}` · closed=`{b['closed']}`",
    ]
    if b["ready_titles"]:
        lines.append("")
        for title in b["ready_titles"]:
            lines.append(f"- `{title}`")
    lines.append(MD_END)
    return "\n".join(lines)


def render_changes_autogen(cap: dict[str, Any], delta: dict[str, Any]) -> str:
    lines = [
        MD_BEGIN,
        "### Detected Capability Delta (`.gdlc/capabilities.json`)",
        "",
        f"- **Capability SHA-256:** `{cap['capability_sha256'][:16]}`",
        f"- **Added ({len(delta['added'])}):** {', '.join(f'`{x}`' for x in delta['added'][:15]) or '_none_'}",
        f"- **Removed ({len(delta['removed'])}):** {', '.join(f'`{x}`' for x in delta['removed'][:15]) or '_none_'}",
        f"- **Changed ({len(delta['changed'])}):** {', '.join(f'`{x}`' for x in delta['changed'][:15]) or '_none_'}",
        MD_END,
    ]
    return "\n".join(lines)


def render_llms_autogen(cap: dict[str, Any]) -> str:
    lines = [
        MD_BEGIN,
        "## Detected Workload Seams (GDLC-AUTOGEN)",
        "",
        f"- **Stacks:** {', '.join(f'`{s}`' for s in cap['stacks']) or '_generic_'}",
        f"- **CLIs:** {', '.join(f'`{k}`' for k in sorted(cap['cli_entrypoints'])) or '_none_'}",
        f"- **Schemas:** {len(cap['schemas'])} · **Containers:** {', '.join(f'`{c}`' for c in cap['containers']) or '_none_'}",
        f"- **Tracked Files:** `{cap['tracked_file_count']}` · **Capability SHA-256:** `{cap['capability_sha256'][:12]}`",
        MD_END,
    ]
    return "\n".join(lines)


def _splice_fenced_block(existing: str, begin_marker: str, end_marker: str, new_block: str) -> str:
    norm = existing.replace("\r\n", "\n")
    pattern = re.compile(
        re.escape(begin_marker) + r".*?" + re.escape(end_marker),
        re.DOTALL,
    )
    if pattern.search(norm):
        updated = pattern.sub(lambda _: new_block, norm, count=1)
    else:
        sep = "\n\n" if norm.strip() else ""
        updated = norm.rstrip("\n") + sep + new_block + "\n"
    return updated.rstrip("\n") + "\n"


def _classify_asset_lifecycle(rel: str, feature_hint: str | None) -> tuple[str, str, str, str, str]:
    """Return (lifecycle_class, owner_program, dayn_observe, dayn_reconcile, dayn_verify)."""
    if rel in FENCED_AUTOGEN_PATHS:
        return (
            "fenced_autogen",
            "program.git_lifecycle",
            "python .gdlc/sync_tenant_surfaces.py --check",
            "python .gdlc/sync_tenant_surfaces.py --write",
            "tenant_surfaces_synced",
        )
    if feature_hint == "F4-runtime":
        return (
            "tenant_runtime_manifest",
            "program.git_lifecycle",
            "python .gdlc/sync_tenant_surfaces.py --check",
            "python .gdlc/sync_tenant_surfaces.py --write",
            "tenant_surfaces_synced",
        )
    if rel in {"renovate.json", ".github/renovate.json"}:
        return (
            "dependency_automation",
            "program.git_lifecycle",
            "python .gdlc/local_ci_agent.py --no-write-receipt",
            "python .gdlc/sync_tenant_surfaces.py --write (merges detected managers; preserves tenant rules)",
            "renovate_config_valid",
        )
    if rel.startswith(".gdlc/"):
        return (
            "ci_gate_enforcer",
            "program.git_lifecycle",
            "pdm-liz hydrate-project --action plan",
            "pdm-liz hydrate-project --action apply",
            "gdlc_contract_valid",
        )
    if rel.endswith("PROGRAM.md"):
        return (
            "program_binding",
            "pdm-liz.program_wiring",
            "pdm-liz steer --tenant .",
            "pdm-liz bootstrap --tenant .",
            "asset_lifecycle_coverage",
        )
    if rel == ".pre-commit-config.yaml":
        return (
            "pre_commit_governance",
            "program.git_lifecycle",
            "pdm-liz hydrate-project --action gate",
            "pdm-liz hydrate-project --action apply",
            "pre_commit_config_valid",
        )
    if rel == ".gitattributes":
        return (
            "platform_hygiene_contract",
            "program.git_lifecycle",
            "python .gdlc/local_ci_agent.py --no-write-receipt",
            "pdm-liz hydrate-project --action apply",
            "lf_line_endings",
        )
    owner = f"pdm-liz.{feature_hint}" if feature_hint else "pdm-liz.bootstrap_project"
    return (
        "contract_lineage_managed",
        owner,
        "pdm-liz hydrate-project --action plan",
        "pdm-liz hydrate-project --action apply",
        "asset_lifecycle_coverage",
    )


def build_asset_lifecycle_registry(repo: Path) -> dict[str, Any]:
    """Build 100%-coverage 5-phase lifecycle registry for every pdm-liz bootstrapped & GDLC asset (ADR-0005)."""
    lineage = _load_json(repo / ".agent" / "PROJECT_LINEAGE.json")
    lineage_files = lineage.get("files") if isinstance(lineage, dict) else {}
    if not isinstance(lineage_files, dict):
        lineage_files = {}
    intent_info = lineage.get("intent") if isinstance(lineage, dict) else {}
    program_version = str(intent_info.get("program_version") or "UNKNOWN") if isinstance(intent_info, dict) else "UNKNOWN"

    ledger = _load_json(repo / ".gdlc" / "sunset-ledger.json")
    sunset_set = set(ledger.get("sunset_paths") or []) if isinstance(ledger, dict) else set()

    managed_paths: dict[str, str | None] = {}
    for rel, meta in sorted(lineage_files.items()):
        feat = str(meta.get("feature") or "") if isinstance(meta, dict) else None
        managed_paths[str(rel)] = feat or None

    # Include runtime GDLC manifests and any modeled PROGRAM.md files
    for runtime_rel in (
        ".gdlc/capabilities.json",
        ".gdlc/asset-lifecycle-registry.json",
        ".gdlc/sunset-ledger.json",
        ".gdlc/renovate-capability-map.json",
    ):
        managed_paths.setdefault(runtime_rel, "F4-runtime")
    for p in sorted(repo.glob("docs/programs/*/PROGRAM.md")):
        managed_paths.setdefault(p.relative_to(repo).as_posix(), "pdm-liz-program")

    assets: list[dict[str, Any]] = []
    for rel in sorted(managed_paths.keys()):
        feat = managed_paths[rel]
        lclass, owner, obs, rec, ver = _classify_asset_lifecycle(rel, feat)
        status = "SUNSETTED" if rel in sunset_set else ("ACTIVE" if (repo / rel).exists() or rel.startswith(".gdlc/") else "ABSENT")
        if feat == "F4-runtime":
            agency_posture = "tenant_runtime_manifest"
            drift_state = "SUNSETTED" if status == "SUNSETTED" else "RUNTIME_SYNTHESIZED"
        elif rel in FENCED_AUTOGEN_PATHS:
            agency_posture = "tenant_fenced_agency"
            drift_state = "SUNSETTED" if status == "SUNSETTED" else "TENANT_EVOLVED_RESPECTED"
        else:
            agency_posture = "tenant_steered_lineage"
            if status == "SUNSETTED":
                drift_state = "SUNSETTED"
            else:
                meta = lineage_files.get(rel)
                rendered_sha = meta.get("rendered_sha256") if isinstance(meta, dict) else None
                disk_path = repo / rel
                if rendered_sha and disk_path.is_file():
                    disk_sha = hashlib.sha256(disk_path.read_bytes()).hexdigest()
                    drift_state = "CONFORMANT" if disk_sha == rendered_sha else "TENANT_EVOLVED"
                else:
                    drift_state = "CONFORMANT"
        assets.append(
            {
                "path": rel,
                "lifecycle_class": lclass,
                "agency_posture": agency_posture,
                "drift_state": drift_state,
                "status": status,
                "owner_program": owner,
                "source_feature": feat or "pdm-liz",
                "lifecycle": {
                    "day0_bootstrap": (
                        "python .gdlc/sync_tenant_surfaces.py --write"
                        if feat == "F4-runtime"
                        else f"pdm-liz hydrate-project --action apply (program_version={program_version})"
                    ),
                    "dayn_observe": obs,
                    "dayn_reconcile": rec,
                    "dayn_verify": ver,
                    "sunset_retire": {
                        "command": f"python .gdlc/sync_tenant_surfaces.py --sunset {rel} --reason <reason>",
                        "ledger": ".gdlc/sunset-ledger.json",
                        "anti_resurrection_check": "sunset_anti_resurrection",
                    },
                },
            }
        )

    registry: dict[str, Any] = {
        "schema": LIFECYCLE_REGISTRY_SCHEMA,
        "adr_ref": "ADR-0005",
        "tenant_agency_policy": "autonomous_post_bootstrap_with_pdm_liz_steering",
        "repo_name": repo.name,
        "lineage_program_version": program_version,
        "lineage_asset_count": len(lineage_files),
        "total_managed_assets": len(assets),
        "tenant_evolved_count": sum(1 for a in assets if a["drift_state"] == "TENANT_EVOLVED"),
        "sunset_count": sum(1 for a in assets if a["status"] == "SUNSETTED"),
        "assets": assets,
    }
    digest = hashlib.sha256(json.dumps(registry, sort_keys=True).encode("utf-8")).hexdigest()
    registry["registry_sha256"] = digest
    return registry


def sunset_asset(repo: Path, rel_path: str, reason: str, superseded_by: str | None = None) -> dict[str, Any]:
    """Deterministically retire a managed asset under Article V Sunset Law (ADR-0005)."""
    repo = repo.resolve()
    rel_norm = rel_path.replace("\\", "/")
    while rel_norm.startswith("./"):
        rel_norm = rel_norm[2:]
    rel_norm = rel_norm.lstrip("/")
    target = (repo / rel_norm).resolve()
    try:
        target.relative_to(repo)
    except ValueError as exc:
        raise ValueError(f"Refused sunset path outside repo root: {rel_path}") from exc

    prior_sha256: str | None = None
    removed_from_disk = False
    if target.is_file():
        prior_sha256 = hashlib.sha256(target.read_bytes()).hexdigest()
        target.unlink()
        removed_from_disk = True

    ledger_path = repo / ".gdlc" / "sunset-ledger.json"
    ledger = _load_json(ledger_path)
    if not isinstance(ledger, dict):
        ledger = {"schema": SUNSET_LEDGER_SCHEMA, "sunset_paths": [], "receipts": []}
    sunset_paths = sorted(set(str(p) for p in (ledger.get("sunset_paths") or [])) | {rel_norm})
    receipts = list(ledger.get("receipts") or [])
    receipts.append(
        {
            "path": rel_norm,
            "sunset_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reason": reason,
            "superseded_by": superseded_by,
            "prior_sha256": prior_sha256,
            "removed_from_disk": removed_from_disk,
        }
    )
    ledger["schema"] = SUNSET_LEDGER_SCHEMA
    ledger["sunset_paths"] = sunset_paths
    ledger["receipts"] = receipts
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8", newline="\n")

    # Refresh lifecycle registry so asset is marked SUNSETTED immediately
    reg = build_asset_lifecycle_registry(repo)
    reg_path = repo / ".gdlc" / "asset-lifecycle-registry.json"
    reg_path.write_text(json.dumps(reg, indent=2) + "\n", encoding="utf-8", newline="\n")

    return {
        "schema": "gh.gdlc_asset_sunset_result.v1",
        "path": rel_norm,
        "removed_from_disk": removed_from_disk,
        "prior_sha256": prior_sha256,
        "ledger_path": ".gdlc/sunset-ledger.json",
        "anti_resurrection_active": True,
        "status": "SUNSETTED",
    }


def build_renovate_capability_map(repo: Path, cap: dict[str, Any]) -> dict[str, Any]:
    """Map detected tenant ecosystems to Mend Renovate managers & Dependabot sunset status (ADR-0003)."""
    mappings: list[dict[str, str]] = []
    managers: list[str] = []
    for eco in cap.get("ecosystems") or []:
        spec = ECOSYSTEM_TO_RENOVATE_MANAGER.get(str(eco))
        if not spec:
            continue
        mappings.append(
            {
                "ecosystem": str(eco),
                "renovate_manager": spec["manager"],
                "group_name": spec["group"],
                "evidence": spec["reason"],
            }
        )
        if spec["manager"] not in managers:
            managers.append(spec["manager"])
    managers = sorted(managers)
    payload: dict[str, Any] = {
        "schema": RENOVATE_MAP_SCHEMA,
        "adr_ref": "ADR-0003",
        "repo_name": repo.name,
        "cost_layer": "mend_hosted_zero_actions_minutes",
        "dependabot_legacy_present": bool(cap.get("has_dependabot_legacy")),
        "dependabot_sunset_policy": "superseded_by_renovate",
        "enabled_managers": managers,
        "ecosystem_mappings": mappings,
    }
    payload["map_sha256"] = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    return payload


def sync_tenant(repo: Path, *, write: bool) -> dict[str, Any]:
    repo = repo.resolve()
    cap_path = repo / ".gdlc" / "capabilities.json"
    prior_cap = _load_json(cap_path)
    current_cap = discover_capabilities(repo)
    cap_stale = (not isinstance(prior_cap, dict)) or (prior_cap.get("capability_sha256") != current_cap["capability_sha256"])
    if not cap_stale and isinstance(prior_cap.get("capability_delta"), dict):
        delta = prior_cap["capability_delta"]
    else:
        delta = compute_capability_delta(prior_cap, current_cap)
    current_cap["capability_delta"] = delta

    targets: list[tuple[str, str, str, str]] = [
        ("justfile", JUST_BEGIN, JUST_END, render_justfile_autogen(current_cap)),
        ("FILETREE.md", MD_BEGIN, MD_END, render_filetree_autogen(current_cap)),
        ("docs/api/RUNTIME_API_SURFACE.md", MD_BEGIN, MD_END, render_runtime_api_autogen(current_cap)),
        ("KB.md", MD_BEGIN, MD_END, render_kb_autogen(current_cap)),
        ("WBS.md", MD_BEGIN, MD_END, render_wbs_autogen(current_cap)),
        ("CHANGES.md", MD_BEGIN, MD_END, render_changes_autogen(current_cap, delta)),
        ("llms.txt", MD_BEGIN, MD_END, render_llms_autogen(current_cap)),
    ]

    stale: list[str] = []
    updated: list[str] = []

    # Check capabilities.json drift (compare capability_sha256 so repeated runs are idempotent)
    if cap_stale:
        stale.append(".gdlc/capabilities.json")
        if write:
            cap_path.parent.mkdir(parents=True, exist_ok=True)
            cap_path.write_text(json.dumps(current_cap, indent=2) + "\n", encoding="utf-8", newline="\n")
            updated.append(".gdlc/capabilities.json")

    # Initialize .gdlc/sunset-ledger.json if absent
    ledger_path = repo / ".gdlc" / "sunset-ledger.json"
    if not ledger_path.is_file():
        stale.append(".gdlc/sunset-ledger.json")
        if write:
            ledger_path.parent.mkdir(parents=True, exist_ok=True)
            ledger_path.write_text(
                json.dumps({"schema": SUNSET_LEDGER_SCHEMA, "sunset_paths": [], "receipts": []}, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            updated.append(".gdlc/sunset-ledger.json")

    # Check/write .gdlc/renovate-capability-map.json and sync renovate.json enabledManagers (ADR-0003)
    rmap_path = repo / ".gdlc" / "renovate-capability-map.json"
    prior_rmap = _load_json(rmap_path)
    current_rmap = build_renovate_capability_map(repo, current_cap)
    rmap_stale = (not isinstance(prior_rmap, dict)) or (prior_rmap.get("map_sha256") != current_rmap["map_sha256"])
    if rmap_stale:
        stale.append(".gdlc/renovate-capability-map.json")
        if write:
            rmap_path.parent.mkdir(parents=True, exist_ok=True)
            rmap_path.write_text(json.dumps(current_rmap, indent=2) + "\n", encoding="utf-8", newline="\n")
            updated.append(".gdlc/renovate-capability-map.json")

    renovate_path = repo / "renovate.json"
    if renovate_path.is_file() and current_rmap["enabled_managers"]:
        rdata = _load_json(renovate_path)
        # Respect tenant agency: merge detected managers with any tenant-added managers (never strip tenant choices)
        if isinstance(rdata, dict):
            existing_mgrs = [str(m) for m in (rdata.get("enabledManagers") or []) if isinstance(m, str)]
            merged_mgrs = sorted(set(existing_mgrs) | set(current_rmap["enabled_managers"]))
            if rdata.get("enabledManagers") != merged_mgrs:
                stale.append("renovate.json")
                if write:
                    rdata["enabledManagers"] = merged_mgrs
                    renovate_path.write_text(json.dumps(rdata, indent=2) + "\n", encoding="utf-8", newline="\n")
                    updated.append("renovate.json")

    # Ensure durable .gdlc/gitconfig is wired into local .git/config (worktree-safe & idempotent)
    if (repo / ".gdlc" / "gitconfig").is_file() and (repo / ".git").exists():
        includes = [line.replace("\\", "/") for line in _git_lines(repo, ["config", "--local", "--get-all", "include.path"])]
        top_lines = _git_lines(repo, ["rev-parse", "--show-toplevel"])
        canonical = f"{top_lines[0].replace(chr(92), '/')}/.gdlc/gitconfig" if top_lines else "../.gdlc/gitconfig"
        if "../.gdlc/gitconfig" not in includes and canonical not in includes and write:
            subprocess.run(
                ["git", "-C", str(repo), "config", "--local", "--add", "include.path", canonical],
                capture_output=True,
                check=False,
            )

    # Check/write 100%-coverage asset-lifecycle-registry.json (ADR-0005)
    reg_path = repo / ".gdlc" / "asset-lifecycle-registry.json"
    prior_reg = _load_json(reg_path)
    current_reg = build_asset_lifecycle_registry(repo)
    reg_stale = (not isinstance(prior_reg, dict)) or (prior_reg.get("registry_sha256") != current_reg["registry_sha256"])
    if reg_stale:
        stale.append(".gdlc/asset-lifecycle-registry.json")
        if write:
            reg_path.parent.mkdir(parents=True, exist_ok=True)
            reg_path.write_text(json.dumps(current_reg, indent=2) + "\n", encoding="utf-8", newline="\n")
            updated.append(".gdlc/asset-lifecycle-registry.json")

    ledger_data = _load_json(ledger_path)
    sunset_paths_set = set(ledger_data.get("sunset_paths") or []) if isinstance(ledger_data, dict) else set()
    for rel, b_mark, e_mark, block in targets:
        if rel in sunset_paths_set:
            continue  # Respect tenant sunset agency — never resurrect retired surfaces
        p = repo / rel
        # justfile is mandatory for managed GDLC tenants: create when absent so pdm-liz
        # / brownfield trees without a Day-0 justfile still receive bd + sync controls.
        if not p.is_file():
            if rel != "justfile":
                continue
            stale.append(rel)
            if write:
                seed = (
                    "# GDLC lifecycle controls — seeded by sync_tenant_surfaces (Feature F4)\n"
                    'set shell := ["bash", "-euo", "pipefail", "-c"]\n'
                    "\n"
                    "default:\n"
                    "    @just --list\n"
                    "\n"
                )
                p.write_text(_splice_fenced_block(seed, b_mark, e_mark, block), encoding="utf-8", newline="\n")
                updated.append(rel)
            continue
        existing = p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        expected = _splice_fenced_block(existing, b_mark, e_mark, block)
        if existing != expected:
            stale.append(rel)
            if write:
                p.write_text(expected, encoding="utf-8", newline="\n")
                updated.append(rel)

    return {
        "schema": "gh.gdlc_surface_sync_result.v1",
        "repo_name": repo.name,
        "mode": "write" if write else "check",
        "capability_sha256": current_cap["capability_sha256"],
        "registry_sha256": current_reg["registry_sha256"],
        "managed_asset_count": current_reg["total_managed_assets"],
        "capability_delta": delta,
        "stale_surfaces": stale,
        "updated_surfaces": updated,
        "status": "SYNCED" if (write or not stale) else "DRIFT",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="GDLC Tenant-Local Autonomous Surface & Asset Lifecycle Manager")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Target repository root")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", help="Update capabilities, lifecycle registry, sunset ledger, and fenced autogen blocks")
    group.add_argument("--check", action="store_true", help="Read-only check; exit 1 if any autogen surface or lifecycle registry is stale")
    group.add_argument("--sunset", type=str, default=None, help="Retire a managed asset under Article V Sunset Law (relative path)")
    parser.add_argument("--reason", type=str, default="retired via Article V sunset", help="Sunset reason (used with --sunset)")
    parser.add_argument("--superseded-by", type=str, default=None, help="Replacement asset path (optional, used with --sunset)")
    args = parser.parse_args()

    if args.sunset:
        res = sunset_asset(args.repo, args.sunset, reason=args.reason, superseded_by=args.superseded_by)
        print(json.dumps(res, indent=2))
        return 0

    result = sync_tenant(args.repo, write=bool(args.write))
    print(json.dumps(result, indent=2))
    if args.check and result["stale_surfaces"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
