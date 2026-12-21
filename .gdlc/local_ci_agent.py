#!/usr/bin/env python3
"""
GDLC Local Pre-Commit CI Agent (canonical PROGRAM-owned script).

Owner: program.git_lifecycle (_workspace_distribution/programs/git-lifecycle/)
Executes deterministic CI checks locally on pre-commit configuration or on-demand
so CI checks are never omitted when GitHub Actions minutes are exhausted.
Emits a signed local receipt to `<repo>/.gdlc/ci-receipt.json`.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None

RECEIPT_SCHEMA = "gh.gdlc_local_ci_receipt.v1"
REQUIRED_CONTRACT_KEYS = ("contract_id", "contract_version", "pr_title", "orchestrator")
CONFLICT_RE = re.compile(rb"^(<{7} |={7}$|>{7} )", re.MULTILINE)
SECRET_PATTERNS = (
    ("private_key_header", re.compile(rb"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("github_pat", re.compile(rb"\bgh[posu]_[A-Za-z0-9]{36,}\b")),
    ("github_fine_grained_pat", re.compile(rb"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("aws_access_key", re.compile(rb"\bAKIA[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
)
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "site-packages",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    "deps",
    "vendor",
    "third_party",
}
EVIDENCE_SNAPSHOT_MARKERS = ("/evidence/", "/packs/intakes/")
JSONC_FILENAMES = {"devcontainer.json", "settings.json", "extensions.json", "launch.json", "tasks.json"}
JSONC_LINE_COMMENT_RE = re.compile(r"^\s*//.*$", re.MULTILINE)
JSONC_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


def _should_skip_file(repo: Path, path: Path) -> bool:
    if path.name.startswith("._"):
        return True
    try:
        rel_parts = path.relative_to(repo).parts
    except ValueError:
        rel_parts = path.parts
    return any(part in SKIP_DIRS for part in rel_parts)


def _strip_jsonc(text: str) -> str:
    text = JSONC_BLOCK_COMMENT_RE.sub("", text)
    text = JSONC_LINE_COMMENT_RE.sub("", text)
    return text


def _git_stdout(repo: Path, args: list[str]) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else None


def _list_repo_files(repo: Path, staged_only: bool) -> list[Path]:
    if staged_only:
        out = _git_stdout(repo, ["diff", "--cached", "--name-only", "--diff-filter=ACMR"])
        if out is not None:
            return [
                repo / line
                for line in out.splitlines()
                if line.strip() and (repo / line).is_file() and not _should_skip_file(repo, repo / line)
            ]
    out = _git_stdout(repo, ["ls-files"])
    if out:
        files = [
            repo / line
            for line in out.splitlines()
            if line.strip() and (repo / line).is_file() and not _should_skip_file(repo, repo / line)
        ]
        gdlc_dir = repo / ".gdlc"
        if gdlc_dir.is_dir():
            seen = {p.resolve() for p in files}
            for p in gdlc_dir.rglob("*"):
                if p.is_file() and p.resolve() not in seen and not _should_skip_file(repo, p):
                    files.append(p)
        return files
    result: list[Path] = []
    for p in repo.rglob("*"):
        if p.is_file() and not _should_skip_file(repo, p):
            result.append(p)
    return result


def check_gdlc_contract(repo: Path) -> tuple[dict[str, Any], str | None]:
    contract_path = repo / ".gdlc" / "contract.json"
    if not contract_path.is_file():
        return {"name": "gdlc_contract_valid", "status": "FAIL", "detail": "missing .gdlc/contract.json"}, None
    try:
        data = json.loads(contract_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"name": "gdlc_contract_valid", "status": "FAIL", "detail": f"invalid json: {exc}"}, None
    missing = [k for k in REQUIRED_CONTRACT_KEYS if not data.get(k)]
    if missing:
        return {
            "name": "gdlc_contract_valid",
            "status": "FAIL",
            "detail": f"missing keys: {', '.join(missing)}",
        }, None
    return {
        "name": "gdlc_contract_valid",
        "status": "PASS",
        "detail": f"contract_id={data['contract_id']} version={data['contract_version']}",
    }, str(data["contract_version"])


def check_pre_commit_config(repo: Path) -> dict[str, Any]:
    gdlc_pc = repo / ".gdlc" / "pre-commit-local-ci.yaml"
    if not gdlc_pc.is_file():
        return {"name": "pre_commit_config_valid", "status": "FAIL", "detail": "missing .gdlc/pre-commit-local-ci.yaml"}
    text = gdlc_pc.read_text(encoding="utf-8", errors="replace")
    if "gdlc-local-ci" not in text:
        return {"name": "pre_commit_config_valid", "status": "FAIL", "detail": "gdlc-local-ci hook id not found"}
    if yaml is None:
        return {"name": "pre_commit_config_valid", "status": "FAIL", "detail": "PyYAML not installed (fail-closed)"}
    try:
        yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001
        return {"name": "pre_commit_config_valid", "status": "FAIL", "detail": f"yaml parse error: {exc}"}
    return {"name": "pre_commit_config_valid", "status": "PASS", "detail": ".gdlc/pre-commit-local-ci.yaml valid"}


def check_json_yaml(repo: Path, files: list[Path]) -> dict[str, Any]:
    checked = 0
    errors: list[str] = []
    for path in files:
        rel_posix = "/" + path.relative_to(repo).as_posix()
        if any(marker in rel_posix for marker in EVIDENCE_SNAPSHOT_MARKERS):
            continue
        suffix = path.suffix.lower()
        if suffix == ".json":
            checked += 1
            try:
                raw_text = path.read_text(encoding="utf-8-sig")
                if path.name.lower() in JSONC_FILENAMES or "/.vscode/" in rel_posix or "/.devcontainer/" in rel_posix:
                    raw_text = _strip_jsonc(raw_text)
                json.loads(raw_text)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{path.relative_to(repo).as_posix()}: {exc}")
        elif suffix in {".yaml", ".yml"}:
            checked += 1
            if yaml is None:
                errors.append(f"{path.relative_to(repo).as_posix()}: PyYAML not installed (fail-closed)")
                continue
            try:
                list(yaml.safe_load_all(path.read_text(encoding="utf-8", errors="replace")))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{path.relative_to(repo).as_posix()}: {exc}")
    if errors:
        return {
            "name": "json_yaml_syntax",
            "status": "FAIL",
            "files_checked": checked,
            "detail": "; ".join(errors[:5]),
        }
    return {"name": "json_yaml_syntax", "status": "PASS", "files_checked": checked, "detail": f"{checked} files valid"}


def check_python_syntax(repo: Path, files: list[Path]) -> dict[str, Any]:
    checked = 0
    errors: list[str] = []
    for path in files:
        if path.suffix.lower() != ".py":
            continue
        checked += 1
        try:
            source = path.read_text(encoding="utf-8-sig", errors="replace")
            ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            errors.append(f"{path.relative_to(repo).as_posix()}:{exc.lineno}: {exc.msg}")
    if errors:
        return {
            "name": "python_syntax_compile",
            "status": "FAIL",
            "files_checked": checked,
            "detail": "; ".join(errors[:5]),
        }
    return {
        "name": "python_syntax_compile",
        "status": "PASS",
        "files_checked": checked,
        "detail": f"{checked} python files parsed cleanly",
    }


def check_conflicts_and_secrets(repo: Path, files: list[Path]) -> tuple[dict[str, Any], dict[str, Any]]:
    conflict_hits: list[str] = []
    secret_hits: list[str] = []
    scanned = 0
    for path in files:
        try:
            size = path.stat().st_size
            if size > 2_000_000:
                continue
            raw = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw[:4096]:
            continue
        scanned += 1
        rel = path.relative_to(repo).as_posix()
        if rel in {
            ".gdlc/local_ci_agent.py",
            ".gdlc/gdlc_local_ci_agent.py",
            "_workspace_distribution/programs/git-lifecycle/scripts/gdlc_local_ci_agent.py",
        }:
            continue
        if CONFLICT_RE.search(raw):
            conflict_hits.append(rel)
        is_test_file = "/tests/" in f"/{rel}" or path.name.startswith("test_") or path.name.endswith("_test.py")
        for label, pattern in SECRET_PATTERNS:
            if label == "private_key_header" and is_test_file:
                continue
            if pattern.search(raw):
                secret_hits.append(f"{rel} ({label})")
                break

    conflict_check = {
        "name": "merge_conflict_markers",
        "status": "FAIL" if conflict_hits else "PASS",
        "files_checked": scanned,
        "detail": ", ".join(conflict_hits[:5]) if conflict_hits else f"{scanned} text files clean",
    }
    secret_check = {
        "name": "secret_pattern_hygiene",
        "status": "FAIL" if secret_hits else "PASS",
        "files_checked": scanned,
        "detail": ", ".join(secret_hits[:5]) if secret_hits else f"{scanned} text files clean",
    }
    return conflict_check, secret_check


LF_ENFORCED_SUFFIXES = {".sh", ".py", ".json", ".yaml", ".yml", ".gitattributes"}
LF_ENFORCED_NAMES = {"justfile", "Justfile", ".gitattributes"}


def check_lf_line_endings(repo: Path, files: list[Path]) -> dict[str, Any]:
    """Enforce ADR-0002 Unix LF platform hygiene across scripts, configs, and justfiles."""
    checked = 0
    crlf_hits: list[str] = []
    for path in files:
        if path.suffix.lower() not in LF_ENFORCED_SUFFIXES and path.name not in LF_ENFORCED_NAMES:
            continue
        rel_posix = "/" + path.relative_to(repo).as_posix()
        if any(marker in rel_posix for marker in EVIDENCE_SNAPSHOT_MARKERS):
            continue
        try:
            if path.stat().st_size > 2_000_000:
                continue
            raw = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw[:4096]:
            continue
        checked += 1
        if b"\r\n" in raw:
            crlf_hits.append(path.relative_to(repo).as_posix())
    if crlf_hits:
        return {
            "name": "lf_line_endings",
            "status": "FAIL",
            "files_checked": checked,
            "detail": f"CRLF detected ({len(crlf_hits)}): {', '.join(crlf_hits[:5])}",
        }
    return {
        "name": "lf_line_endings",
        "status": "PASS",
        "files_checked": checked,
        "detail": f"{checked} files verified LF",
    }


def check_sunset_anti_resurrection(repo: Path) -> dict[str, Any]:
    """Prevent re-adding Article V sunsetted paths (sab26 repo-intel hygiene precedent)."""
    sunset_paths: list[str] = []
    gh_contract = repo / "_workspace_distribution" / "programs" / "git-lifecycle" / "GDLC_HEALTH_CONTRACT_v1.json"
    if gh_contract.is_file():
        try:
            data = json.loads(gh_contract.read_text(encoding="utf-8"))
            sunset_paths.extend(str(p) for p in (data.get("sunset_scattered_paths") or []))
        except Exception:  # noqa: BLE001
            pass
    local_ledger = repo / ".gdlc" / "sunset-ledger.json"
    if local_ledger.is_file():
        try:
            data = json.loads(local_ledger.read_text(encoding="utf-8"))
            sunset_paths.extend(str(p) for p in (data.get("sunset_paths") or []))
        except Exception:  # noqa: BLE001
            pass
    resurrected = sorted({p for p in sunset_paths if (repo / p).exists()})
    if resurrected:
        return {
            "name": "sunset_anti_resurrection",
            "status": "FAIL",
            "files_checked": len(set(sunset_paths)),
            "detail": f"sunsetted paths present: {', '.join(resurrected[:5])}",
        }
    return {
        "name": "sunset_anti_resurrection",
        "status": "PASS",
        "files_checked": len(set(sunset_paths)),
        "detail": f"{len(set(sunset_paths))} sunset paths clean",
    }


def check_renovate_config(repo: Path) -> dict[str, Any]:
    """Validate Mend Renovate dependency & discipline automation contract (ADR-0003)."""
    candidates = [repo / "renovate.json", repo / ".github" / "renovate.json"]
    cfg_path = next((p for p in candidates if p.is_file()), None)
    if cfg_path is None:
        return {
            "name": "renovate_config_valid",
            "status": "PASS",
            "files_checked": 0,
            "detail": "renovate.json not yet present (pending F4 onboarding)",
        }
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {
            "name": "renovate_config_valid",
            "status": "FAIL",
            "files_checked": 1,
            "detail": f"{cfg_path.name} invalid JSON: {exc}",
        }
    if not isinstance(data, dict):
        return {
            "name": "renovate_config_valid",
            "status": "FAIL",
            "files_checked": 1,
            "detail": f"{cfg_path.name} root must be a JSON object",
        }
    errors: list[str] = []
    schema = str(data.get("$schema") or "")
    if "renovate-schema.json" not in schema:
        errors.append("missing $schema pointing to renovate-schema.json")
    extends = data.get("extends")
    if not isinstance(extends, list) or not any(
        isinstance(e, str) and ("config:recommended" in e or e.startswith("github>"))
        for e in extends
    ):
        errors.append("extends must include config:recommended or an org preset")
    pr_limit = data.get("prConcurrentLimit")
    if not isinstance(pr_limit, int) or pr_limit < 1 or pr_limit > 5:
        errors.append("prConcurrentLimit must be an integer between 1 and 5")
    if not data.get("minimumReleaseAge"):
        errors.append("minimumReleaseAge required for supply-chain cool-down")
    if data.get("dependencyDashboard") is False:
        errors.append("dependencyDashboard must not be disabled")
    if errors:
        return {
            "name": "renovate_config_valid",
            "status": "FAIL",
            "files_checked": 1,
            "detail": "; ".join(errors),
        }
    return {
        "name": "renovate_config_valid",
        "status": "PASS",
        "files_checked": 1,
        "detail": f"{cfg_path.relative_to(repo).as_posix()} valid (schema+recommended+limit={pr_limit}+cooldown={data.get('minimumReleaseAge')})",
    }


def check_tenant_surfaces_synced(repo: Path) -> dict[str, Any]:
    """Enforce ADR-0004 tenant-local autogen surface sync (.gdlc/sync_tenant_surfaces.py --check)."""
    sync_script = repo / ".gdlc" / "sync_tenant_surfaces.py"
    if not sync_script.is_file():
        return {
            "name": "tenant_surfaces_synced",
            "status": "PASS",
            "files_checked": 0,
            "detail": "sync_tenant_surfaces.py not yet present (pending F4 2026.11.21.9)",
        }
    try:
        proc = subprocess.run(
            [sys.executable, str(sync_script), "--repo", str(repo), "--check"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        payload = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
        stale = payload.get("stale_surfaces") or []
        if proc.returncode == 0 and not stale:
            return {
                "name": "tenant_surfaces_synced",
                "status": "PASS",
                "files_checked": 7,
                "detail": f"all autogen surfaces synced (sha={str(payload.get('capability_sha256') or '')[:12]})",
            }
        return {
            "name": "tenant_surfaces_synced",
            "status": "FAIL",
            "files_checked": 7,
            "detail": f"stale surfaces ({len(stale)}): {', '.join(stale[:6])} — run `just sync`",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "name": "tenant_surfaces_synced",
            "status": "FAIL",
            "files_checked": 1,
            "detail": f"sync check error: {exc}",
        }


def check_asset_lifecycle_coverage(repo: Path) -> dict[str, Any]:
    """Enforce ADR-0005: 100% of pdm-liz bootstrapped assets have 5-phase lifecycle automation thru sunset."""
    lineage_path = repo / ".agent" / "PROJECT_LINEAGE.json"
    if not lineage_path.is_file():
        return {
            "name": "asset_lifecycle_coverage",
            "status": "PASS",
            "files_checked": 0,
            "detail": "no .agent/PROJECT_LINEAGE.json (not a project-v1 tenant)",
        }
    reg_path = repo / ".gdlc" / "asset-lifecycle-registry.json"
    if not reg_path.is_file():
        return {
            "name": "asset_lifecycle_coverage",
            "status": "FAIL",
            "files_checked": 1,
            "detail": "missing .gdlc/asset-lifecycle-registry.json — run `just sync`",
        }
    try:
        lineage = json.loads(lineage_path.read_text(encoding="utf-8"))
        reg = json.loads(reg_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {
            "name": "asset_lifecycle_coverage",
            "status": "FAIL",
            "files_checked": 2,
            "detail": f"invalid lineage/registry JSON: {exc}",
        }
    lineage_files = set((lineage.get("files") or {}).keys()) if isinstance(lineage, dict) else set()
    reg_assets = {str(a.get("path")): a for a in (reg.get("assets") or []) if isinstance(a, dict)}
    required_phases = ("day0_bootstrap", "dayn_observe", "dayn_reconcile", "dayn_verify", "sunset_retire")

    missing = sorted(p for p in lineage_files if p not in reg_assets)
    incomplete: list[str] = []
    for p in sorted(lineage_files & set(reg_assets.keys())):
        lc = reg_assets[p].get("lifecycle")
        if not isinstance(lc, dict) or not all(lc.get(k) for k in required_phases):
            incomplete.append(p)

    if missing or incomplete:
        parts = []
        if missing:
            parts.append(f"unregistered({len(missing)}): {', '.join(missing[:4])}")
        if incomplete:
            parts.append(f"incomplete_phases({len(incomplete)}): {', '.join(incomplete[:4])}")
        return {
            "name": "asset_lifecycle_coverage",
            "status": "FAIL",
            "files_checked": len(lineage_files),
            "detail": "; ".join(parts),
        }
    return {
        "name": "asset_lifecycle_coverage",
        "status": "PASS",
        "files_checked": len(lineage_files),
        "detail": f"{len(lineage_files)}/{len(lineage_files)} bootstrapped assets bound with 5-phase lifecycle thru sunset",
    }


def check_license_ip_present(repo: Path) -> dict[str, Any]:
    """Enforce GAP-W0-02: LICENSE & THIRD_PARTY_NOTICES.md baseline once cli-api-contract is present."""
    if not (repo / ".gdlc" / "cli-api-contract.json").is_file():
        return {
            "name": "license_ip_present",
            "status": "PASS",
            "files_checked": 0,
            "detail": "cli-api-contract.json not yet present (pending GAP-W0-02 onboarding)",
        }
    missing = [
        name
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md")
        if not ((repo / name).is_file() and (repo / name).stat().st_size > 0)
    ]
    if missing:
        return {
            "name": "license_ip_present",
            "status": "FAIL",
            "files_checked": 2,
            "detail": f"missing or empty IP/licensing files: {', '.join(missing)}",
        }
    return {
        "name": "license_ip_present",
        "status": "PASS",
        "files_checked": 2,
        "detail": "LICENSE and THIRD_PARTY_NOTICES.md present",
    }


def check_container_hardening(repo: Path) -> dict[str, Any]:
    """Enforce GAP-W0-03: non-root USER, no :latest tag, and HEALTHCHECK on root Dockerfile."""
    df = repo / "Dockerfile"
    if not df.is_file():
        return {
            "name": "container_hardening_valid",
            "status": "PASS",
            "files_checked": 0,
            "detail": "no root Dockerfile present",
        }
    text = df.read_text(encoding="utf-8", errors="replace")
    errors: list[str] = []
    if re.search(r"^\s*FROM\s+\S+:latest(?:\s|$)", text, re.IGNORECASE | re.MULTILINE):
        errors.append("unpinned :latest base image prohibited")
    user_matches = re.findall(r"^\s*USER\s+(\S+)", text, re.IGNORECASE | re.MULTILINE)
    if not user_matches or user_matches[-1].lower() in {"root", "0", "0:0"}:
        errors.append("non-root USER directive required")
    if not re.search(r"^\s*HEALTHCHECK\s+", text, re.IGNORECASE | re.MULTILINE):
        errors.append("HEALTHCHECK directive required")
    if errors:
        return {
            "name": "container_hardening_valid",
            "status": "FAIL",
            "files_checked": 1,
            "detail": "; ".join(errors),
        }
    return {
        "name": "container_hardening_valid",
        "status": "PASS",
        "files_checked": 1,
        "detail": f"Dockerfile hardened (USER={user_matches[-1]}, pinned base, HEALTHCHECK)",
    }


def check_data_dlc_contract(repo: Path) -> dict[str, Any]:
    """Validate DATA-DLC medallion/CRUD/ETL/warehouse & closed-loop ADLC contract."""
    cfg = repo / ".gdlc" / "data-dlc-contract.json"
    if not cfg.is_file():
        return {
            "name": "data_dlc_contract_valid",
            "status": "PASS",
            "files_checked": 0,
            "detail": "data-dlc-contract.json not yet present (pending DATA-DLC onboarding)",
        }
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {
            "name": "data_dlc_contract_valid",
            "status": "FAIL",
            "files_checked": 1,
            "detail": f"invalid JSON: {exc}",
        }
    errors: list[str] = []
    if not isinstance(data, dict) or data.get("schema") != "gh.gdlc_data_dlc_contract.v1":
        errors.append("schema must be gh.gdlc_data_dlc_contract.v1")
    zones = data.get("medallion_zones") if isinstance(data, dict) else None
    req_zones = ("raw", "staged", "curated", "datasets", "experiments")
    if not isinstance(zones, dict) or not all(zones.get(z) for z in req_zones):
        errors.append("medallion_zones missing one or more of raw/staged/curated/datasets/experiments")
    adlc = data.get("adlc_closed_loop") if isinstance(data, dict) else None
    if not isinstance(adlc, dict) or adlc.get("enabled") is not True:
        errors.append("adlc_closed_loop.enabled must be true")
    pii = data.get("pii_policy") if isinstance(data, dict) else None
    if not isinstance(pii, dict) or not pii.get("default_classification"):
        errors.append("pii_policy.default_classification required")
    sunset = data.get("sunset_policy") if isinstance(data, dict) else None
    if not isinstance(sunset, dict) or sunset.get("ledger") != ".gdlc/sunset-ledger.json":
        errors.append("sunset_policy.ledger must bind .gdlc/sunset-ledger.json")

    checked = 1
    data_root = repo / "data"
    if data_root.is_dir():
        for cpath in sorted((data_root / "datasets").glob("*.card.json")):
            checked += 1
            try:
                card = json.loads(cpath.read_text(encoding="utf-8"))
                if (
                    card.get("schema") != "gh.gdlc_dataset_card.v1"
                    or card.get("leakage_free") is not True
                    or not card.get("dataset_sha256")
                ):
                    errors.append(f"{cpath.relative_to(repo).as_posix()}: invalid dataset card")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{cpath.relative_to(repo).as_posix()}: invalid JSON ({exc})")

        req_prov = ("dataset_sha256", "schema_version", "model_base_id", "hyperparams_sha256", "tevv_eval_receipt")
        for rpath in sorted((data_root / "experiments").glob("*.tevv.receipt.json")):
            checked += 1
            try:
                rec = json.loads(rpath.read_text(encoding="utf-8"))
                if rec.get("schema") != "gh.gdlc_adlc_tevv_receipt.v1" or any(not rec.get(k) for k in req_prov):
                    errors.append(f"{rpath.relative_to(repo).as_posix()}: incomplete TEVV provenance")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{rpath.relative_to(repo).as_posix()}: invalid JSON ({exc})")

        pii_re = re.compile(r"\b(?:[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\d{3}-\d{2}-\d{4})\b")
        for zone in ("staged", "datasets"):
            zdir = data_root / zone
            if zdir.is_dir():
                for jpath in sorted(zdir.rglob("*.jsonl")):
                    if not jpath.name.endswith(".quarantine.jsonl"):
                        checked += 1
                        if pii_re.search(jpath.read_text(encoding="utf-8")):
                            errors.append(f"{jpath.relative_to(repo).as_posix()}: unscrubbed PII detected")

    if errors:
        return {
            "name": "data_dlc_contract_valid",
            "status": "FAIL",
            "files_checked": checked,
            "detail": "; ".join(errors),
        }
    return {
        "name": "data_dlc_contract_valid",
        "status": "PASS",
        "files_checked": checked,
        "detail": "data-dlc-contract.json valid (5 medallion zones + ADLC closed-loop + PII + sunset)",
    }


def _semver_tuple(ver: str | None) -> tuple[int, ...]:
    if not ver:
        return (0, 0, 0)
    parts = [int(p) for p in ver.split(".") if p.isdigit()]
    return tuple(parts) if parts else (0, 0, 0)


def check_durable_git_config(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Validate durable .gdlc/gitconfig via native git-config and enforce worktree-safe local include."""
    gcfg = repo / ".gdlc" / "gitconfig"
    if not gcfg.is_file():
        if _semver_tuple(contract_version) >= (1, 0, 19):
            return {
                "name": "git_config_durable_valid",
                "status": "FAIL",
                "files_checked": 0,
                "detail": "missing .gdlc/gitconfig (required for contract_version >= 1.0.19)",
            }
        return {
            "name": "git_config_durable_valid",
            "status": "PASS",
            "files_checked": 0,
            "detail": ".gdlc/gitconfig not yet present (legacy contract < 1.0.19)",
        }
    errors: list[str] = []
    required_keys = (
        ("core.autocrlf", "false"),
        ("core.eol", "lf"),
        ("core.longpaths", "true"),
        ("core.protectntfs", "true"),
        ("transfer.fsckobjects", "true"),
    )
    for key, expected in required_keys:
        actual = (_git_stdout(repo, ["config", "--file", str(gcfg), "--get", key]) or "").lower()
        if actual != expected:
            errors.append(f".gdlc/gitconfig requires `{key} = {expected}` (got `{actual or 'unset'}`)")
    unsafe_keys = _git_stdout(
        repo,
        ["config", "--file", str(gcfg), "--get-regexp", r"^(credential\.|include\.|includeif\.|alias\.|core\.(sshcommand|fsmonitor|pager)$)"],
    )
    if unsafe_keys:
        errors.append(".gdlc/gitconfig must not contain credential, include, alias, or command-exec directives")
    if (repo / ".git").exists():
        includes = [
            line.replace("\\", "/")
            for line in (_git_stdout(repo, ["config", "--local", "--get-all", "include.path"]) or "").splitlines()
            if line.strip()
        ]
        top = _git_stdout(repo, ["rev-parse", "--show-toplevel"])
        canonical = f"{top.replace(chr(92), '/')}/.gdlc/gitconfig" if top else ""
        if "../.gdlc/gitconfig" not in includes and (not canonical or canonical not in includes):
            errors.append(
                "local .git/config missing `include.path` for `.gdlc/gitconfig` (run `just git-config-apply` or `just sync`)"
            )
        else:
            for key, expected in required_keys:
                eff = (_git_stdout(repo, ["config", "--get", key]) or "").lower()
                if eff != expected:
                    errors.append(f"effective git config `{key}` is `{eff or 'unset'}` (expected `{expected}`)")
    if errors:
        return {
            "name": "git_config_durable_valid",
            "status": "FAIL",
            "files_checked": 1,
            "detail": "; ".join(errors),
        }
    return {
        "name": "git_config_durable_valid",
        "status": "PASS",
        "files_checked": 1,
        "detail": ".gdlc/gitconfig valid & active (autocrlf=false, eol=lf, longpaths=true, protectNTFS=true, transfer.fsckObjects=true)",
    }


def check_git_runtime_version(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Verify host git runtime meets contract git_min_runtime_version floor (fail-closed >= 1.0.21)."""
    min_ver = ""
    contract_path = repo / ".gdlc" / "contract.json"
    if contract_path.is_file():
        try:
            data = json.loads(contract_path.read_text(encoding="utf-8"))
            min_ver = str(data.get("git_min_runtime_version") or "").strip()
        except Exception:  # noqa: BLE001
            min_ver = ""
    if not min_ver:
        if _semver_tuple(contract_version) >= (1, 0, 21):
            min_ver = "2.45.0"
        else:
            return {
                "name": "git_runtime_version_valid",
                "status": "PASS",
                "files_checked": 0,
                "detail": "git_min_runtime_version not pinned (legacy contract < 1.0.21)",
            }
    raw_ver = _git_stdout(repo, ["--version"]) or ""
    m = re.search(r"(\d+\.\d+\.\d+)", raw_ver)
    if not m:
        return {
            "name": "git_runtime_version_valid",
            "status": "FAIL",
            "files_checked": 0,
            "detail": f"unable to parse `git --version` output: `{raw_ver}`",
        }
    actual_ver = m.group(1)
    if _semver_tuple(actual_ver) < _semver_tuple(min_ver):
        if os.environ.get("GDLC_ALLOW_LEGACY_GIT") == "1":
            return {
                "name": "git_runtime_version_valid",
                "status": "WAIVED",
                "files_checked": 1,
                "detail": f"WAIVED_LEGACY_HOST: host git {actual_ver} < required {min_ver} (GDLC_ALLOW_LEGACY_GIT=1; cannot certify PASS)",
            }
        return {
            "name": "git_runtime_version_valid",
            "status": "FAIL",
            "files_checked": 1,
            "detail": f"host git {actual_ver} < required git_min_runtime_version {min_ver} (upgrade Git, e.g. `winget upgrade Git.Git`)",
        }
    return {
        "name": "git_runtime_version_valid",
        "status": "PASS",
        "files_checked": 1,
        "detail": f"host git {actual_ver} >= required {min_ver}",
    }


def _resolve_bash_executable() -> str | None:
    """Resolve portable GNU Bash executable (prefer Git Bash over WSL shim on Windows)."""
    if os.name == "nt":
        for candidate in (
            Path("C:/Program Files/Git/bin/bash.exe"),
            Path("C:/Program Files/Git/usr/bin/bash.exe"),
        ):
            if candidate.is_file():
                return str(candidate)
    return shutil.which("bash")


def check_bash_runtime_version(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Verify host GNU Bash runtime meets bash_min_runtime_version floor (fail-closed >= 1.0.29)."""
    min_ver = ""
    contract_path = repo / ".gdlc" / "contract.json"
    if contract_path.is_file():
        try:
            data = json.loads(contract_path.read_text(encoding="utf-8"))
            min_ver = str(data.get("bash_min_runtime_version") or "").strip()
        except Exception:  # noqa: BLE001
            min_ver = ""
    if not min_ver:
        if _semver_tuple(contract_version) >= (1, 0, 29):
            min_ver = "4.4"
        else:
            return {
                "name": "bash_runtime_version_valid",
                "status": "PASS",
                "files_checked": 0,
                "detail": "bash_min_runtime_version not pinned (legacy contract < 1.0.29)",
            }
    bash_bin = _resolve_bash_executable()
    if not bash_bin:
        return {
            "name": "bash_runtime_version_valid",
            "status": "FAIL",
            "files_checked": 0,
            "detail": "unable to locate GNU bash executable on host",
        }
    try:
        proc = subprocess.run(
            [bash_bin, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        raw_ver = (proc.stdout or "").splitlines()[0] if proc.stdout else ""
    except Exception as exc:  # noqa: BLE001
        return {
            "name": "bash_runtime_version_valid",
            "status": "FAIL",
            "files_checked": 0,
            "detail": f"failed executing `{bash_bin} --version`: {exc}",
        }
    m = re.search(r"version\s+(\d+\.\d+(?:\.\d+)?)", raw_ver)
    if not m:
        return {
            "name": "bash_runtime_version_valid",
            "status": "FAIL",
            "files_checked": 0,
            "detail": f"unable to parse `{bash_bin} --version` output: `{raw_ver}`",
        }
    actual_ver = m.group(1)
    if _semver_tuple(actual_ver) < _semver_tuple(min_ver):
        if os.environ.get("GDLC_ALLOW_LEGACY_BASH") == "1":
            return {
                "name": "bash_runtime_version_valid",
                "status": "WAIVED",
                "files_checked": 1,
                "detail": f"WAIVED_LEGACY_HOST: host bash {actual_ver} < required {min_ver} (GDLC_ALLOW_LEGACY_BASH=1)",
            }
        return {
            "name": "bash_runtime_version_valid",
            "status": "FAIL",
            "files_checked": 1,
            "detail": f"host bash {actual_ver} < required bash_min_runtime_version {min_ver}",
        }
    return {
        "name": "bash_runtime_version_valid",
        "status": "PASS",
        "files_checked": 1,
        "detail": f"host bash {actual_ver} >= required {min_ver}",
    }


def check_bash_syntax_and_strict_mode(
    repo: Path,
    files: list[Path],
    contract_version: str | None = None,
) -> dict[str, Any]:
    """Verify tracked .sh scripts pass `bash -n` and ADR-0002 portable shebang/strict mode (>= 1.0.29)."""
    if _semver_tuple(contract_version) < (1, 0, 29):
        return {
            "name": "bash_syntax_and_strict_mode",
            "status": "PASS",
            "files_checked": 0,
            "detail": "bash_syntax_and_strict_mode deferred on legacy contract < 1.0.29",
        }
    sh_files = [p for p in files if p.suffix == ".sh" and p.is_file()]
    if not sh_files:
        return {
            "name": "bash_syntax_and_strict_mode",
            "status": "PASS",
            "files_checked": 0,
            "detail": "no .sh scripts in scope",
        }
    bash_bin = _resolve_bash_executable()
    if not bash_bin:
        return {
            "name": "bash_syntax_and_strict_mode",
            "status": "FAIL",
            "files_checked": len(sh_files),
            "detail": "unable to locate GNU bash executable for `bash -n` verification",
        }
    errors: list[str] = []
    for p in sh_files:
        rel = p.relative_to(repo).as_posix()
        proc = subprocess.run(
            [bash_bin, "-n", str(p)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            err_msg = (proc.stderr or "").strip().splitlines()[:1]
            errors.append(f"{rel}: bash -n failed ({err_msg[0] if err_msg else proc.returncode})")
            continue
        try:
            content = p.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{rel}: unreadable ({exc})")
            continue
        first_line = content.splitlines()[0].strip() if content.splitlines() else ""
        if first_line != "#!/usr/bin/env bash":
            errors.append(f"{rel}: missing `#!/usr/bin/env bash` shebang")
        is_library = "/lib/" in f"/{rel}" or rel.startswith("lib/")
        if not is_library and "set -euo pipefail" not in content and "gdlc_enable_strict_mode" not in content:
            errors.append(f"{rel}: missing `set -euo pipefail` or `gdlc_enable_strict_mode`")
    if errors:
        return {
            "name": "bash_syntax_and_strict_mode",
            "status": "FAIL",
            "files_checked": len(sh_files),
            "detail": "; ".join(errors[:5]),
        }
    return {
        "name": "bash_syntax_and_strict_mode",
        "status": "PASS",
        "files_checked": len(sh_files),
        "detail": f"all {len(sh_files)} .sh scripts passed `bash -n` and ADR-0002 strict mode",
    }


def check_whitespace_hygiene(repo: Path, staged_only: bool) -> dict[str, Any]:
    """Verify staged or working-tree diffs contain zero trailing whitespace or conflict markers via native git diff --check."""
    if not (repo / ".git").exists():
        return {
            "name": "whitespace_hygiene",
            "status": "PASS",
            "files_checked": 0,
            "detail": "not a git repository (skipped)",
        }
    if staged_only:
        args = ["diff", "--cached", "--check"]
    elif _git_stdout(repo, ["rev-parse", "--verify", "HEAD"]):
        args = ["diff", "--check", "HEAD"]
    else:
        args = ["diff", "--check"]
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()][:5]
        return {
            "name": "whitespace_hygiene",
            "status": "FAIL",
            "files_checked": len(lines),
            "detail": "; ".join(lines) or "git diff --check reported whitespace violations",
        }
    return {
        "name": "whitespace_hygiene",
        "status": "PASS",
        "files_checked": 1,
        "detail": "git diff --check clean",
    }


def check_security_scanners(repo: Path, staged_only: bool) -> dict[str, Any]:
    """Run real secret scanner (gitleaks) when installed & report SAST/SCA/SBOM scanner availability (WS5)."""
    scanners = ("gitleaks", "semgrep", "trivy", "osv-scanner", "syft", "bandit")
    installed = [s for s in scanners if shutil.which(s)]
    require_scanners = os.environ.get("GDLC_REQUIRE_SCANNERS") == "1"
    if "gitleaks" in installed and (repo / ".git").exists():
        cmd = ["gitleaks", "protect", "--redact", "--no-banner"]
        if staged_only:
            cmd.append("--staged")
        gl_cfg = repo / ".gitleaks.toml"
        if gl_cfg.is_file():
            cmd.extend(["--config", str(gl_cfg)])
        proc = subprocess.run(
            cmd,
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0:
            snippet = (proc.stderr or proc.stdout).strip().splitlines()[:3]
            return {
                "name": "security_scanners_valid",
                "status": "FAIL",
                "files_checked": 1,
                "detail": f"gitleaks detected secret(s): {' | '.join(snippet)}",
            }
        return {
            "name": "security_scanners_valid",
            "status": "PASS",
            "files_checked": 1,
            "detail": f"gitleaks clean; available scanners: {', '.join(installed)}",
        }
    if require_scanners:
        return {
            "name": "security_scanners_valid",
            "status": "FAIL",
            "files_checked": 0,
            "detail": "GDLC_REQUIRE_SCANNERS=1 but `gitleaks` is not installed on PATH",
        }
    return {
        "name": "security_scanners_valid",
        "status": "PASS",
        "files_checked": 0,
        "detail": f"gitleaks not on PATH (regex fallback active); available scanners: {', '.join(installed) or 'none'}",
    }


def check_codeowners_and_review_gate(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Verify CODEOWNERS maps sensitive paths & diff_risk_gate.py is valid for contract >= 1.0.25 (WS5)."""
    co_path = repo / ".github" / "CODEOWNERS"
    if not co_path.is_file():
        co_path = repo / "CODEOWNERS"
    if not co_path.is_file():
        if _semver_tuple(contract_version) >= (1, 0, 25):
            return {
                "name": "codeowners_and_review_gate",
                "status": "FAIL",
                "files_checked": 0,
                "detail": "missing .github/CODEOWNERS (required for contract_version >= 1.0.25)",
            }
        return {
            "name": "codeowners_and_review_gate",
            "status": "PASS",
            "files_checked": 0,
            "detail": "CODEOWNERS not yet present (legacy contract < 1.0.25)",
        }
    text = co_path.read_text(encoding="utf-8", errors="replace")
    missing = [p for p in ("/.gdlc/", "/.github/") if p not in text]
    if missing:
        return {
            "name": "codeowners_and_review_gate",
            "status": "FAIL",
            "files_checked": 1,
            "detail": f"CODEOWNERS missing required sensitive path rules: {', '.join(missing)}",
        }
    dr_path = repo / ".gdlc" / "diff_risk_gate.py"
    if not dr_path.is_file():
        if _semver_tuple(contract_version) >= (1, 0, 25):
            return {
                "name": "codeowners_and_review_gate",
                "status": "FAIL",
                "files_checked": 1,
                "detail": "missing .gdlc/diff_risk_gate.py (required for contract_version >= 1.0.25)",
            }
        return {
            "name": "codeowners_and_review_gate",
            "status": "PASS",
            "files_checked": 1,
            "detail": f"{co_path.relative_to(repo).as_posix()} covers /.gdlc/ and /.github/",
        }
    try:
        ast.parse(dr_path.read_text(encoding="utf-8"), filename=str(dr_path))
    except SyntaxError as exc:
        return {
            "name": "codeowners_and_review_gate",
            "status": "FAIL",
            "files_checked": 2,
            "detail": f".gdlc/diff_risk_gate.py syntax error: {exc}",
        }
    return {
        "name": "codeowners_and_review_gate",
        "status": "PASS",
        "files_checked": 2,
        "detail": f"{co_path.relative_to(repo).as_posix()} + .gdlc/diff_risk_gate.py valid",
    }


def _justfile_path(repo: Path) -> Path | None:
    for name in ("justfile", "Justfile"):
        path = repo / name
        if path.is_file():
            return path
    return None


def _justfile_has_recipe(text: str, recipe: str) -> bool:
    return re.search(rf"(?m)^{re.escape(recipe)}(?:\s[^:]*)?:", text) is not None


def check_bd_work_governance(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Mechanically verify bd work-management bootstrap surfaces (Check #20).

    Coverage (contract >= 1.0.27): formulas, bd-templates, bd-work-management doc,
    .beads/config.yaml (bd init), and just recipes work / bd-pour-delivery /
    bd-pour-release. Formulas-only PASS is insufficient for managed PROGRAM autonomy.
    """
    f_del = repo / ".beads" / "formulas" / "mol-program-delivery.formula.json"
    f_rel = repo / ".beads" / "formulas" / "mol-release-deploy.formula.json"
    if not f_del.is_file() and not f_rel.is_file():
        if _semver_tuple(contract_version) >= (1, 0, 27):
            return {
                "name": "bd_work_governance_valid",
                "status": "FAIL",
                "files_checked": 0,
                "detail": "missing .beads/formulas/mol-program-delivery.formula.json (required >= 1.0.27)",
            }
        return {
            "name": "bd_work_governance_valid",
            "status": "PASS",
            "files_checked": 0,
            "detail": "bd formulas not yet present (legacy contract < 1.0.27)",
        }
    errors: list[str] = []
    checked = 0
    for fpath in (f_del, f_rel):
        if not fpath.is_file():
            errors.append(f"missing {fpath.relative_to(repo).as_posix()}")
            continue
        checked += 1
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not data.get("formula") or not isinstance(data.get("steps"), list):
                errors.append(f"{fpath.name}: invalid formula structure")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{fpath.name}: invalid json ({exc})")

    if _semver_tuple(contract_version) >= (1, 0, 27):
        templates = repo / ".gdlc" / "bd-templates.json"
        if templates.is_file():
            checked += 1
            try:
                tdata = json.loads(templates.read_text(encoding="utf-8"))
                schema = str((tdata or {}).get("schema") or "")
                if "gdlc_bd_templates" not in schema:
                    errors.append(".gdlc/bd-templates.json: missing gdlc_bd_templates schema")
            except Exception as exc:  # noqa: BLE001
                errors.append(f".gdlc/bd-templates.json: invalid json ({exc})")
        else:
            errors.append("missing .gdlc/bd-templates.json")

        work_doc = repo / "docs" / "sdd" / "bd-work-management.md"
        if work_doc.is_file():
            checked += 1
        else:
            errors.append("missing docs/sdd/bd-work-management.md")

        beads_config = repo / ".beads" / "config.yaml"
        if beads_config.is_file():
            checked += 1
        else:
            errors.append("missing .beads/config.yaml (bd init required)")

        just_path = _justfile_path(repo)
        required_recipes = ("work", "bd-pour-delivery", "bd-pour-release")
        if just_path is None:
            errors.append("missing justfile with bd work recipes")
        else:
            checked += 1
            just_text = just_path.read_text(encoding="utf-8", errors="replace")
            missing = [r for r in required_recipes if not _justfile_has_recipe(just_text, r)]
            if missing:
                errors.append(f"justfile missing recipes: {', '.join(missing)}")

        if shutil.which("bd") is None:
            errors.append("bd CLI not on PATH")
        else:
            checked += 1

    if errors:
        return {"name": "bd_work_governance_valid", "status": "FAIL", "files_checked": checked, "detail": "; ".join(errors)}
    return {
        "name": "bd_work_governance_valid",
        "status": "PASS",
        "files_checked": checked,
        "detail": "formulas + templates + bd-work-management + beads config + just bd recipes + bd PATH valid",
    }


def check_test_pyramid(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Validate .gdlc/test-contract.json (WS1 Complete Test Build-Out, Check #21)."""
    tc_path = repo / ".gdlc" / "test-contract.json"
    if not tc_path.is_file():
        if _semver_tuple(contract_version) >= (1, 0, 27):
            return {
                "name": "test_pyramid_valid",
                "status": "FAIL",
                "files_checked": 0,
                "detail": "missing .gdlc/test-contract.json (required >= 1.0.27)",
            }
        return {
            "name": "test_pyramid_valid",
            "status": "PASS",
            "files_checked": 0,
            "detail": "test-contract.json not yet present (legacy contract < 1.0.27)",
        }
    try:
        data = json.loads(tc_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"name": "test_pyramid_valid", "status": "FAIL", "files_checked": 1, "detail": f"invalid json: {exc}"}
    if not isinstance(data, dict) or data.get("schema") != "gh.gdlc_test_contract.v1":
        return {"name": "test_pyramid_valid", "status": "FAIL", "files_checked": 1, "detail": "schema must be gh.gdlc_test_contract.v1"}
    tiers = data.get("required_tiers") or []
    floor = data.get("coverage_floor_pct")
    if not isinstance(tiers, list) or not tiers or not isinstance(floor, (int, float)) or floor < 80:
        return {"name": "test_pyramid_valid", "status": "FAIL", "files_checked": 1, "detail": "required_tiers non-empty and coverage_floor_pct >= 80 required"}
    return {"name": "test_pyramid_valid", "status": "PASS", "files_checked": 1, "detail": f"test-contract valid (tiers={len(tiers)}, floor={floor}%)"}


def check_release_and_changelog(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Validate GDLC v1.1.0 release & changelog automation contract (supersedes sdlc_v1:#2 & #4)."""
    required = _semver_tuple(contract_version) >= (1, 1, 0)
    rc = repo / ".gdlc" / "release-contract.json"
    cg = repo / ".gdlc" / "changelog_gen.py"
    missing = []
    if not rc.is_file():
        missing.append("missing .gdlc/release-contract.json")
    else:
        try:
            data = json.loads(rc.read_text(encoding="utf-8"))
            if data.get("schema") != "gh.gdlc_release_contract.v1":
                missing.append("release-contract.json schema mismatch")
        except Exception as exc:
            missing.append(f"invalid release-contract.json: {exc}")
    if not cg.is_file():
        missing.append("missing .gdlc/changelog_gen.py")
    if missing:
        return {
            "name": "release_and_changelog_valid",
            "status": "FAIL" if required else "NOT_APPLICABLE",
            "files_checked": 2 - len(missing),
            "detail": "; ".join(missing) if required else "v1.1.0 release contract not yet required",
        }
    return {
        "name": "release_and_changelog_valid",
        "status": "PASS",
        "files_checked": 2,
        "detail": ".gdlc/release-contract.json + changelog_gen.py valid",
    }


def check_perf_and_load_contract(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Validate GDLC v1.1.0 performance benchmark & load-smoke contract (supersedes sdlc_v1:#7 & #8)."""
    required = _semver_tuple(contract_version) >= (1, 1, 0)
    pc = repo / ".gdlc" / "perf-load-contract.json"
    br = repo / ".gdlc" / "benchmark_ratchet.py"
    missing = []
    if not pc.is_file():
        missing.append("missing .gdlc/perf-load-contract.json")
    else:
        try:
            data = json.loads(pc.read_text(encoding="utf-8"))
            if data.get("schema") != "gh.gdlc_perf_load_contract.v1":
                missing.append("perf-load-contract.json schema mismatch")
        except Exception as exc:
            missing.append(f"invalid perf-load-contract.json: {exc}")
    if not br.is_file():
        missing.append("missing .gdlc/benchmark_ratchet.py")
    if missing:
        return {
            "name": "perf_and_load_contract_valid",
            "status": "FAIL" if required else "NOT_APPLICABLE",
            "files_checked": 2 - len(missing),
            "detail": "; ".join(missing) if required else "v1.1.0 perf/load contract not yet required",
        }
    return {
        "name": "perf_and_load_contract_valid",
        "status": "PASS",
        "files_checked": 2,
        "detail": ".gdlc/perf-load-contract.json + benchmark_ratchet.py valid",
    }


def check_sbom_contract(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Validate GDLC v1.1.0 offline CycloneDX 1.5 SBOM generator (supersedes sdlc_v1:#10)."""
    required = _semver_tuple(contract_version) >= (1, 1, 0)
    sg = repo / ".gdlc" / "sbom_generator.py"
    if not sg.is_file():
        return {
            "name": "sbom_contract_valid",
            "status": "FAIL" if required else "NOT_APPLICABLE",
            "files_checked": 0,
            "detail": "missing .gdlc/sbom_generator.py" if required else "v1.1.0 SBOM generator not yet required",
        }
    return {
        "name": "sbom_contract_valid",
        "status": "PASS",
        "files_checked": 1,
        "detail": ".gdlc/sbom_generator.py (CycloneDX 1.5) present",
    }


def check_project_metrics_contract(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Validate GDLC v1.1.0 offline DORA project metrics collector (supersedes sdlc_v1:#13)."""
    required = _semver_tuple(contract_version) >= (1, 1, 0)
    pm = repo / ".gdlc" / "project_metrics.py"
    if not pm.is_file():
        return {
            "name": "project_metrics_valid",
            "status": "FAIL" if required else "NOT_APPLICABLE",
            "files_checked": 0,
            "detail": "missing .gdlc/project_metrics.py" if required else "v1.1.0 project_metrics not yet required",
        }
    return {
        "name": "project_metrics_valid",
        "status": "PASS",
        "files_checked": 1,
        "detail": ".gdlc/project_metrics.py (DORA & quality KPIs) present",
    }


def check_k8s_kind_contract(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Validate Kind/K8s cluster config when present; 4-state NOT_APPLICABLE for non-K8s repos (sdlc_v1:#14)."""
    kind_files = [
        p
        for p in (
            repo / "kind-config.yaml",
            repo / "kind-config.yml",
            repo / "kind" / "kind-config.yaml",
            repo / "k8s" / "kind-config.yaml",
        )
        if p.is_file()
    ]
    if not kind_files:
        return {
            "name": "k8s_kind_contract_valid",
            "status": "NOT_APPLICABLE",
            "files_checked": 0,
            "detail": "no Kind/K8s cluster config present",
        }
    bad = []
    for kf in kind_files:
        txt = kf.read_text(encoding="utf-8", errors="replace")
        if "kind: Cluster" not in txt:
            bad.append(f"{kf.name} missing 'kind: Cluster'")
        if ":latest" in txt:
            bad.append(f"{kf.name} uses unpinned :latest node image")
    if bad:
        return {"name": "k8s_kind_contract_valid", "status": "FAIL", "files_checked": len(kind_files), "detail": "; ".join(bad)}
    return {"name": "k8s_kind_contract_valid", "status": "PASS", "files_checked": len(kind_files), "detail": f"{len(kind_files)} Kind config(s) valid"}


def check_main_branch_protection(repo: Path, contract_version: str | None = None) -> dict[str, Any]:
    """Verify GDLC defense-in-depth main branch protection (Check #22, required >= 1.0.28)."""
    pc_path = repo / ".gdlc" / "pre-commit-local-ci.yaml"
    gc_path = repo / ".gdlc" / "gitconfig"
    wf_path = repo / ".github" / "workflows" / "gdlc-main-guard.yml"
    required = _semver_tuple(contract_version) >= (1, 0, 28)
    missing: list[str] = []
    checked = 0
    if pc_path.is_file():
        checked += 1
        if "gdlc-protect-main-branch" not in pc_path.read_text(encoding="utf-8", errors="replace"):
            missing.append(".gdlc/pre-commit-local-ci.yaml missing gdlc-protect-main-branch hook")
    else:
        missing.append("missing .gdlc/pre-commit-local-ci.yaml")
    if gc_path.is_file():
        checked += 1
        gc_txt = gc_path.read_text(encoding="utf-8", errors="replace")
        if "denyNonFastForwards = true" not in gc_txt or "denyDeletes = true" not in gc_txt:
            missing.append(".gdlc/gitconfig missing receive.denyNonFastForwards/denyDeletes")
    else:
        missing.append("missing .gdlc/gitconfig")
    if wf_path.is_file():
        checked += 1
    else:
        missing.append("missing .github/workflows/gdlc-main-guard.yml")
    if missing:
        if required:
            return {
                "name": "main_branch_protection_valid",
                "status": "FAIL",
                "files_checked": checked,
                "detail": "; ".join(missing),
            }
        return {
            "name": "main_branch_protection_valid",
            "status": "PASS",
            "files_checked": checked,
            "detail": f"defense-in-depth main protection pending contract >= 1.0.28 ({len(missing)} items)",
        }
    return {
        "name": "main_branch_protection_valid",
        "status": "PASS",
        "files_checked": checked,
        "detail": "GDLC defense-in-depth main protection active (pre-commit/pre-push hook + receive.denyNonFastForwards/denyDeletes + gdlc-main-guard.yml)",
    }


def check_sdd_dlc_contract(repo: Path) -> dict[str, Any]:
    """Validate SDD-DLC F5 contract & derivation DAG when `.sdd/contract.json` is present."""
    contract_path = repo / ".sdd" / "contract.json"
    if not contract_path.is_file():
        return {
            "name": "sdd_dlc_contract_valid",
            "status": "PASS",
            "files_checked": 0,
            "detail": "Feature F5-sdd-dlc not hydrated (.sdd/contract.json absent); opt-in pass-through",
        }
    runner = repo / ".sdd" / "sdd_dlc_runner.py"
    if not runner.is_file():
        return {
            "name": "sdd_dlc_contract_valid",
            "status": "FAIL",
            "files_checked": 1,
            "detail": "missing .sdd/sdd_dlc_runner.py alongside .sdd/contract.json",
        }
    proc = subprocess.run(
        [sys.executable, str(runner), "--repo", str(repo), "--check-contract"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return {
        "name": "sdd_dlc_contract_valid",
        "status": "PASS" if proc.returncode == 0 else "FAIL",
        "files_checked": 1,
        "detail": "SDD-DLC contract & derivation DAG PASS (G-SDD-01)" if proc.returncode == 0 else (proc.stdout or proc.stderr).strip()[:300],
    }


def check_sdd_traceability_and_review(repo: Path, *, staged_only: bool = False) -> dict[str, Any]:
    """Validate SDD-DLC Structural+ traceability & second-opinion review when F5 is hydrated."""
    contract_path = repo / ".sdd" / "contract.json"
    if not contract_path.is_file():
        return {
            "name": "sdd_traceability_and_review_valid",
            "status": "PASS",
            "files_checked": 0,
            "detail": "Feature F5-sdd-dlc not hydrated (.sdd/contract.json absent); opt-in pass-through",
        }
    runner = repo / ".sdd" / "sdd_dlc_runner.py"
    if not runner.is_file():
        return {
            "name": "sdd_traceability_and_review_valid",
            "status": "FAIL",
            "files_checked": 1,
            "detail": "missing .sdd/sdd_dlc_runner.py alongside .sdd/contract.json",
        }
    cmd = [sys.executable, str(runner), "--repo", str(repo), "--check-trace", "--check-review-structural"]
    if staged_only:
        cmd.append("--staged-only")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return {
        "name": "sdd_traceability_and_review_valid",
        "status": "PASS" if proc.returncode == 0 else "FAIL",
        "files_checked": 1,
        "detail": "SDD-DLC traceability & review gate PASS (G-SDD-02/03)" if proc.returncode == 0 else (proc.stdout or proc.stderr).strip()[:300],
    }


def enforce_protect_main(repo: Path) -> int:
    """Block direct commits/pushes on main/master unless GDLC_ALLOW_MAIN_COMMIT=1."""
    branch = _git_stdout(repo, ["rev-parse", "--abbrev-ref", "HEAD"]) or ""
    if branch in {"main", "master"} and os.environ.get("GDLC_ALLOW_MAIN_COMMIT") != "1":
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "branch": branch,
                    "detail": "Direct commit/push to protected branch blocked by GDLC defense-in-depth. Create a feature branch or set GDLC_ALLOW_MAIN_COMMIT=1 for auditable break-glass.",
                },
                indent=2,
            )
        )
        return 1
    return 0


def attach_ci_note(repo: Path, receipt: dict[str, Any]) -> bool:
    """Attach a compact JSON CI attestation note to HEAD under refs/notes/gdlc (strict PASS + non-empty inspection)."""
    head_sha = str(receipt.get("git_head_sha") or "")
    if not head_sha or head_sha == "UNCOMMITTED":
        return False
    if receipt.get("status") != "PASS":
        return False
    checks = receipt.get("checks") or []
    content_checked = sum(
        int(c.get("files_checked") or 0)
        for c in checks
        if c.get("name") in {"json_yaml_syntax", "python_syntax_compile", "merge_conflict_markers", "secret_pattern_hygiene", "lf_line_endings"}
    )
    if receipt.get("staged_only") and content_checked == 0:
        return False
    canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload = {
        "schema": "gh.gdlc_commit_attestation.v1",
        "executed_at_utc": receipt.get("executed_at_utc"),
        "contract_version": receipt.get("contract_version"),
        "status": receipt.get("status"),
        "checks_passed": sum(1 for c in checks if c.get("status") == "PASS"),
        "checks_total": len(checks),
        "receipt_sha256": hashlib.sha256(canonical).hexdigest(),
    }
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "notes",
            "--ref=gdlc",
            "add",
            "-f",
            "-m",
            json.dumps(payload, sort_keys=True),
            "HEAD",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.returncode == 0


OPTIONAL_SURFACE_CHECKS = frozenset({
    "renovate_config_valid",
    "tenant_surfaces_synced",
    "asset_lifecycle_coverage",
    "license_ip_present",
    "container_hardening_valid",
    "data_dlc_contract_valid",
})


def _list_diff_base_files(repo: Path, diff_base: str) -> list[Path]:
    """Return existing files changed between diff_base...HEAD plus unstaged tracked edits."""
    out1 = _git_stdout(repo, ["diff", "--name-only", "--diff-filter=ACMR", f"{diff_base}...HEAD"])
    out2 = _git_stdout(repo, ["diff", "--name-only", "--diff-filter=ACMR"])
    seen: set[Path] = set()
    files: list[Path] = []
    for raw in (out1 + "\n" + out2).splitlines():
        rel = raw.strip()
        if not rel:
            continue
        p = (repo / rel).resolve()
        if p.is_file() and p not in seen and not _should_skip_file(repo, p):
            seen.add(p)
            files.append(p)
    return files


def _git_clean_blob_oids(repo: Path) -> dict[str, str]:
    """Map tracked repo-relative POSIX paths -> blob OID for unmodified working-tree files."""
    if not (repo / ".git").exists():
        return {}
    ls_out = _git_stdout(repo, ["ls-files", "-s"])
    if not ls_out:
        return {}
    dirty_out = _git_stdout(repo, ["status", "--porcelain"])
    dirty: set[str] = set()
    for ln in dirty_out.splitlines():
        parts_d = ln.strip().split(None, 1)
        if len(parts_d) == 2:
            dirty.add(parts_d[1].strip().strip('"'))
    oids: dict[str, str] = {}
    for ln in ls_out.splitlines():
        if "\t" not in ln:
            continue
        meta, rel = ln.split("\t", 1)
        parts = meta.split()
        if len(parts) >= 2 and rel not in dirty:
            oids[rel] = parts[1]
    return oids


def _filter_cached_files(
    repo: Path,
    files: list[Path],
    blob_oids: dict[str, str],
    cache: dict[str, str],
) -> tuple[list[Path], int]:
    """Split files into uncached files needing content scans and cached O(1) hits."""
    to_scan: list[Path] = []
    hits = 0
    for p in files:
        rel = p.relative_to(repo).as_posix()
        oid = blob_oids.get(rel)
        if oid and cache.get(rel) == oid:
            hits += 1
        else:
            to_scan.append(p)
    return to_scan, hits


def _load_blob_cache(repo: Path) -> dict[str, str]:
    git_dir = repo / ".git"
    if not git_dir.is_dir():
        return {}
    cpath = git_dir / "gdlc-blob-cache.json"
    if not cpath.is_file():
        return {}
    try:
        data = json.loads(cpath.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _save_blob_cache(repo: Path, cache: dict[str, str]) -> None:
    git_dir = repo / ".git"
    if not git_dir.is_dir():
        return
    cpath = git_dir / "gdlc-blob-cache.json"
    cpath.write_text(json.dumps(cache, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def run_local_ci(
    repo: Path,
    staged_only: bool = False,
    write_receipt: bool = True,
    attach_note: bool = False,
    diff_base: str | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    repo = repo.resolve()
    if diff_base:
        files = _list_diff_base_files(repo, diff_base)
    else:
        files = _list_repo_files(repo, staged_only=staged_only)
    blob_oids = _git_clean_blob_oids(repo) if (use_cache and not staged_only and not diff_base) else {}
    cache = _load_blob_cache(repo) if blob_oids else {}
    scan_files, cache_hits = _filter_cached_files(repo, files, blob_oids, cache) if blob_oids else (files, 0)
    contract_check, contract_version = check_gdlc_contract(repo)
    pre_commit_check = check_pre_commit_config(repo)
    json_yaml_check = check_json_yaml(repo, scan_files)
    py_check = check_python_syntax(repo, scan_files)
    conflict_check, secret_check = check_conflicts_and_secrets(repo, scan_files)
    lf_check = check_lf_line_endings(repo, scan_files)
    sunset_check = check_sunset_anti_resurrection(repo)
    renovate_check = check_renovate_config(repo)
    surfaces_check = check_tenant_surfaces_synced(repo)
    lifecycle_check = check_asset_lifecycle_coverage(repo)
    license_check = check_license_ip_present(repo)
    container_check = check_container_hardening(repo)
    data_dlc_check = check_data_dlc_contract(repo)
    git_cfg_check = check_durable_git_config(repo, contract_version=contract_version)
    git_ver_check = check_git_runtime_version(repo, contract_version=contract_version)
    ws_check = check_whitespace_hygiene(repo, staged_only=staged_only)
    sec_scan_check = check_security_scanners(repo, staged_only=staged_only)
    review_gate_check = check_codeowners_and_review_gate(repo, contract_version=contract_version)
    bd_gov_check = check_bd_work_governance(repo, contract_version=contract_version)
    test_pyr_check = check_test_pyramid(repo, contract_version=contract_version)
    main_prot_check = check_main_branch_protection(repo, contract_version=contract_version)
    bash_ver_check = check_bash_runtime_version(repo, contract_version=contract_version)
    bash_syntax_check = check_bash_syntax_and_strict_mode(repo, files, contract_version=contract_version)
    release_check = check_release_and_changelog(repo, contract_version=contract_version)
    perf_load_check = check_perf_and_load_contract(repo, contract_version=contract_version)
    sbom_check = check_sbom_contract(repo, contract_version=contract_version)
    metrics_check = check_project_metrics_contract(repo, contract_version=contract_version)
    k8s_kind_check = check_k8s_kind_contract(repo, contract_version=contract_version)
    sdd_contract_check = check_sdd_dlc_contract(repo)
    sdd_trace_check = check_sdd_traceability_and_review(repo, staged_only=staged_only)

    checks = [
        contract_check,
        pre_commit_check,
        json_yaml_check,
        py_check,
        conflict_check,
        secret_check,
        lf_check,
        sunset_check,
        renovate_check,
        surfaces_check,
        lifecycle_check,
        license_check,
        container_check,
        data_dlc_check,
        git_cfg_check,
        git_ver_check,
        ws_check,
        sec_scan_check,
        review_gate_check,
        bd_gov_check,
        test_pyr_check,
        main_prot_check,
        bash_ver_check,
        bash_syntax_check,
        release_check,
        perf_load_check,
        sbom_check,
        metrics_check,
        k8s_kind_check,
        sdd_contract_check,
        sdd_trace_check,
    ]
    for chk in checks:
        if chk["name"] in OPTIONAL_SURFACE_CHECKS and chk["status"] == "PASS" and int(chk.get("files_checked") or 0) == 0:
            chk["status"] = "NOT_APPLICABLE"

    content_clean = all(
        c["status"] == "PASS" for c in (json_yaml_check, py_check, conflict_check, secret_check, lf_check)
    )
    if blob_oids and content_clean and scan_files:
        for p in scan_files:
            rel = p.relative_to(repo).as_posix()
            if rel in blob_oids:
                cache[rel] = blob_oids[rel]
        _save_blob_cache(repo, cache)

    if any(c["status"] == "FAIL" for c in checks):
        overall = "FAIL"
    elif any(c["status"] == "WAIVED" for c in checks):
        overall = "WAIVED_LEGACY_HOST"
    else:
        overall = "PASS"
    head_sha = _git_stdout(repo, ["rev-parse", "HEAD"]) or "UNCOMMITTED"
    branch = _git_stdout(repo, ["rev-parse", "--abbrev-ref", "HEAD"]) or "UNKNOWN"
    content_scanned = sum(
        int(c.get("files_checked") or 0)
        for c in (json_yaml_check, py_check, conflict_check, secret_check, lf_check)
    )
    na_count = sum(1 for c in checks if c["status"] == "NOT_APPLICABLE")

    receipt = {
        "schema": RECEIPT_SCHEMA,
        "executed_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo_name": repo.name,
        "git_branch": branch,
        "git_head_sha": head_sha,
        "contract_version": contract_version or "UNKNOWN",
        "cost_layer": "local_pre_commit",
        "staged_only": staged_only,
        "diff_base": diff_base,
        "receipt_freshness": "FRESH",
        "checks_executed": len(checks) - na_count,
        "checks_not_applicable": na_count,
        "content_files_scanned": content_scanned,
        "cache_hits": cache_hits,
        "status": overall,
        "checks": checks,
    }

    if attach_note:
        receipt["note_attached"] = attach_ci_note(repo, receipt)

    if write_receipt:
        receipt_path = repo / ".gdlc" / "ci-receipt.json"
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")

    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="GDLC Local Pre-Commit CI Agent")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Target git repository root")
    parser.add_argument("--staged-only", action="store_true", help="Scan only git staged files (pre-commit mode)")
    parser.add_argument("--no-write-receipt", action="store_true", help="Do not write .gdlc/ci-receipt.json")
    parser.add_argument("--attach-note", action="store_true", help="Attach compact CI attestation to HEAD under refs/notes/gdlc")
    parser.add_argument("--protect-main", action="store_true", help="Fail closed if HEAD is on main/master (GDLC defense-in-depth)")
    parser.add_argument("--diff-base", default=None, help="Scan only files changed vs <ref>...HEAD plus unstaged edits")
    parser.add_argument("--no-cache", action="store_true", help="Disable Git blob-OID content cache")
    args = parser.parse_args()

    if args.protect_main:
        return enforce_protect_main(args.repo.resolve())

    receipt = run_local_ci(
        repo=args.repo,
        staged_only=args.staged_only,
        write_receipt=not args.no_write_receipt,
        attach_note=args.attach_note,
        diff_base=args.diff_base,
        use_cache=not args.no_cache,
    )
    print(json.dumps(receipt, indent=2))
    return 0 if receipt["status"] in {"PASS", "WAIVED_LEGACY_HOST"} else 1


if __name__ == "__main__":
    sys.exit(main())
