#!/usr/bin/env python3
"""
GDLC Automated Diff-Risk Classifier & Review Rubric Gate (WS5).

Mechanically classifies staged or branch diffs (LOW | MEDIUM | HIGH | CRITICAL),
checks sensitive path touches, missing test companions, CODEOWNERS presence, and
independent reviewer sign-off (reviewer != author) on HIGH/CRITICAL diffs, and
optionally attaches a tamper-evident review rubric receipt to `refs/notes/gdlc-review`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RECEIPT_SCHEMA = "gh.gdlc_diff_risk_receipt.v1"
CRITICAL_MARKERS = (".gdlc/", "security/", "auth/", "migrations/", "MANIFEST.json", "FEATURE.json", "GDLC_HEALTH_CONTRACT")
HIGH_MARKERS = (".github/", "Dockerfile", "docker-compose", "renovate.json", "justfile", "schema", "openapi", "contract.json")
CODE_EXTS = {".py", ".rs", ".go", ".ts", ".tsx", ".js", ".jsx", ".sh", ".cs", ".ex", ".exs"}


def _git_lines(repo: Path, args: list[str]) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return []
    return [line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()]


def _is_test_path(rel: str) -> bool:
    low = rel.lower()
    return "/tests/" in f"/{low}" or "/test/" in f"/{low}" or Path(low).name.startswith("test_") or low.endswith(("_test.py", "_test.go", ".bats"))


def _read_review_note_reviewer(repo: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "notes", "--ref=gdlc-review", "show", "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return ""
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return ""
    if not isinstance(payload, dict) or payload.get("schema") != "gh.gdlc_review_attestation.v1" or payload.get("status") != "PASS":
        return ""
    return str(payload.get("independent_reviewer") or "").strip()


def classify_diff(
    repo: Path,
    *,
    staged_only: bool = True,
    base_ref: str = "",
    reviewer: str = "",
    author: str = "",
) -> dict[str, Any]:
    repo = repo.resolve()
    if staged_only:
        changed = _git_lines(repo, ["diff", "--cached", "--name-only"])
    elif base_ref:
        changed = _git_lines(repo, ["diff", "--name-only", f"{base_ref}...HEAD"])
    else:
        changed = _git_lines(repo, ["diff", "--name-only"])

    critical_hits = [p for p in changed if any(m in p for m in CRITICAL_MARKERS)]
    high_hits = [p for p in changed if p not in critical_hits and any(m in p for m in HIGH_MARKERS)]
    code_hits = [p for p in changed if Path(p).suffix.lower() in CODE_EXTS and not _is_test_path(p)]
    test_hits = [p for p in changed if _is_test_path(p)]

    findings: list[str] = []
    if critical_hits:
        risk_level = "CRITICAL"
        findings.append(f"critical_sensitive_paths ({len(critical_hits)}): {', '.join(critical_hits[:5])}")
    elif high_hits:
        risk_level = "HIGH"
        findings.append(f"high_risk_paths ({len(high_hits)}): {', '.join(high_hits[:5])}")
    elif code_hits:
        risk_level = "MEDIUM"
    else:
        risk_level = "LOW"

    missing_test_companion = bool(code_hits) and not bool(test_hits)
    if missing_test_companion:
        findings.append(f"missing_test_companion for {len(code_hits)} code file(s)")

    codeowners_present = (repo / ".github" / "CODEOWNERS").is_file() or (repo / "CODEOWNERS").is_file()
    eff_author = author.strip() or (_git_lines(repo, ["config", "--get", "user.name"]) or [""])[0]
    eff_reviewer = reviewer.strip() or _read_review_note_reviewer(repo)
    independent_reviewer_ok = bool(eff_reviewer) and eff_reviewer.lower() != eff_author.lower()

    blockers: list[str] = []
    if risk_level in {"HIGH", "CRITICAL"}:
        if not codeowners_present:
            blockers.append("missing .github/CODEOWNERS for HIGH/CRITICAL change")
        if not independent_reviewer_ok:
            blockers.append("independent reviewer (!= author) required for HIGH/CRITICAL change (pass --reviewer <handle>)")
        if missing_test_companion:
            blockers.append("missing test companion for HIGH/CRITICAL code change")
    findings.extend(blockers)

    head_sha = (_git_lines(repo, ["rev-parse", "HEAD"]) or ["UNCOMMITTED"])[0]
    receipt: dict[str, Any] = {
        "schema": RECEIPT_SCHEMA,
        "evaluated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo_name": repo.name,
        "git_head_sha": head_sha,
        "changed_file_count": len(changed),
        "risk_level": risk_level,
        "second_opinion_review_required": risk_level in {"HIGH", "CRITICAL"},
        "author": eff_author or None,
        "independent_reviewer": eff_reviewer or None,
        "independent_reviewer_verified": independent_reviewer_ok,
        "codeowners_present": codeowners_present,
        "missing_test_companion": missing_test_companion,
        "critical_paths": critical_hits,
        "high_risk_paths": high_hits,
        "findings": findings,
        "status": "FAIL" if blockers else "PASS",
    }
    return receipt


def attach_review_note(repo: Path, receipt: dict[str, Any]) -> bool:
    head_sha = str(receipt.get("git_head_sha") or "")
    if not head_sha or head_sha == "UNCOMMITTED" or receipt.get("status") != "PASS":
        return False
    canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload = {
        "schema": "gh.gdlc_review_attestation.v1",
        "evaluated_at_utc": receipt.get("evaluated_at_utc"),
        "risk_level": receipt.get("risk_level"),
        "second_opinion_review_required": receipt.get("second_opinion_review_required"),
        "independent_reviewer": receipt.get("independent_reviewer"),
        "status": receipt.get("status"),
        "receipt_sha256": hashlib.sha256(canonical).hexdigest(),
    }
    proc = subprocess.run(
        ["git", "-C", str(repo), "notes", "--ref=gdlc-review", "add", "-f", "-m", json.dumps(payload, sort_keys=True), "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description="GDLC Diff-Risk Classifier & Review Rubric Gate")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Target git repository root")
    parser.add_argument("--staged-only", action="store_true", help="Classify staged diff (default when --base omitted)")
    parser.add_argument("--base", default="", help="Base ref for branch diff (e.g. origin/main)")
    parser.add_argument("--reviewer", default="", help="Independent reviewer handle (required for HIGH/CRITICAL diffs)")
    parser.add_argument("--author", default="", help="Author handle override (defaults to git user.name)")
    parser.add_argument("--attach-note", action="store_true", help="Attach review rubric receipt to refs/notes/gdlc-review")
    args = parser.parse_args()

    staged = args.staged_only or (not args.base)
    receipt = classify_diff(args.repo, staged_only=staged, base_ref=args.base, reviewer=args.reviewer, author=args.author)
    if args.attach_note:
        receipt["note_attached"] = attach_review_note(args.repo, receipt)
    print(json.dumps(receipt, indent=2))
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
