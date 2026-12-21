#!/usr/bin/env python3
"""
SDD-DLC Deterministic Verifier & Lane Runner (`program.sdd_lifecycle`).

Stdlib-only Python verifier covering SDD-DLC Lanes L1-L4:
  - L1 (`--check-contract`): Validates `.sdd/contract.json`, spec frontmatter,
    `derives_from` DAG acyclicity & no downward derivation, and `AC-*`/`SURF-*`.
  - L2 (`--check-trace`): Classifies diff tier (`Trivial|Tactical|Structural|Constitutional`)
    and enforces `Spec-ID -> AC-* -> Test-ID -> Changed-Files` on `Structural+`.
  - L3 (`--attest-review` / `--check-review`): Enforces `generator_may_not_self_pass`
    (`reviewer != author`), `spec_sha256`, `head_sha`, and `verdict == "APPROVE"`.
  - L4 (`--reconcile`): Multi-stack as-built snapshot appended to `.sdd/iteration-lineage.jsonl`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TENANT_CONTRACT_SCHEMA = "gh.sdd_tenant_contract.v1"
TRACE_SCHEMA = "gh.sdd_traceability_matrix.v1"
REVIEW_SCHEMA = "gh.sdd_review_receipt.v1"
RECEIPT_SCHEMA = "gh.sdd_dlc_receipt.v1"
LINEAGE_SCHEMA = "gh.sdd_iteration_lineage.v1"

DEFAULT_KIND_PRECEDENCE = (
    "doctrine",
    "program",
    "spec",
    "contract",
    "protocol",
    "sop",
    "std",
    "rule",
    "skill",
    "plan",
)
DEFAULT_CONSTITUTIONAL_MARKERS = (
    ".sdd/",
    ".gdlc/",
    "security/",
    "auth/",
    "migrations/",
    "MANIFEST.json",
    "FEATURE.json",
    "SDD_DLC_CONTRACT",
    "GDLC_HEALTH_CONTRACT",
)
DEFAULT_STRUCTURAL_MARKERS = (
    "docs/sdd/",
    "contracts/",
    "schemas/",
    "openapi",
    "api/",
    "SPEC.md",
    "PROGRAM.md",
    ".github/",
    "Dockerfile",
    "justfile",
)
CODE_EXTS = frozenset({".py", ".go", ".ts", ".tsx", ".js", ".jsx", ".rs", ".sh", ".cs", ".ex"})
SKIP_DIRS = frozenset({".git", ".venv", "venv", "__pycache__", "node_modules", ".gdlc", ".sdd"})
FM_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", re.DOTALL)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _canon_sha256(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if norm and not norm.endswith("\n"):
        norm += "\n"
    path.write_bytes(norm.encode("utf-8"))


def _run_git(repo: Path, args: list[str]) -> tuple[int, str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.returncode, (proc.stdout or "").strip()


def parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, str]:
    """Parse minimal YAML frontmatter (scalars and string lists) using stdlib only."""
    m = FM_RE.match(text)
    if not m:
        return None, text
    raw_fm, body = m.group(1), m.group(2)
    data: dict[str, Any] = {}
    cur_list_key: str | None = None
    for line in raw_fm.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- ") and cur_list_key is not None:
            item = stripped[2:].strip().strip('"').strip("'")
            data[cur_list_key].append(item)
            continue
        cur_list_key = None
        if ":" in line:
            key, _, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            if not val:
                data[key] = []
                cur_list_key = key
            elif val.startswith("[") and val.endswith("]"):
                inner = val[1:-1].strip()
                data[key] = [v.strip().strip('"').strip("'") for v in inner.split(",") if v.strip()]
            else:
                data[key] = val.strip('"').strip("'")
    return data, body


def _load_json(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.is_file():
        return None, f"missing {path.name}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"invalid JSON in {path.name}: {exc}"
    if not isinstance(data, dict):
        return None, f"{path.name} root must be a JSON object"
    return data, None


def _check_derivation_dag(
    nodes: dict[str, dict[str, Any]],
    precedence: list[str],
) -> list[str]:
    findings: list[str] = []
    rank = {k: i for i, k in enumerate(precedence)}

    # Check downward derivation between known nodes
    for doc_id, meta in sorted(nodes.items()):
        child_kind = str(meta.get("kind") or "").lower()
        child_rank = rank.get(child_kind)
        for parent in meta.get("derives_from") or []:
            if parent in nodes:
                parent_kind = str(nodes[parent].get("kind") or "").lower()
                parent_rank = rank.get(parent_kind)
                if child_rank is not None and parent_rank is not None and parent_rank > child_rank:
                    findings.append(
                        f"downward derivation forbidden: {doc_id} ({child_kind}) derives_from {parent} ({parent_kind})"
                    )

    # Cycle detection (3-color DFS)
    state: dict[str, int] = {}

    def _dfs(node: str) -> bool:
        state[node] = 1
        for nxt in nodes.get(node, {}).get("derives_from") or []:
            if nxt not in nodes:
                continue
            st = state.get(nxt, 0)
            if st == 1:
                findings.append(f"derives_from cycle detected involving {node} -> {nxt}")
                return True
            if st == 0 and _dfs(nxt):
                return True
        state[node] = 2
        return False

    for doc_id in sorted(nodes):
        if state.get(doc_id, 0) == 0:
            _dfs(doc_id)

    return findings


def check_contract(repo: Path) -> dict[str, Any]:
    """L1 (G-SDD-01): Validate `.sdd/contract.json`, spec frontmatter, DAG, AC-*/SURF-*."""
    repo = repo.resolve()
    findings: list[str] = []
    contract, err = _load_json(repo / ".sdd" / "contract.json")
    if err or contract is None:
        return {"gate": "G-SDD-01", "status": "FAIL", "findings": [err or "missing contract"], "specs_checked": 0}

    if contract.get("schema") != TENANT_CONTRACT_SCHEMA:
        findings.append(f"contract schema mismatch: expected {TENANT_CONTRACT_SCHEMA}")
    if not contract.get("contract_version"):
        findings.append("contract_version missing")
    if contract.get("generator_may_not_self_pass") is not True:
        findings.append("generator_may_not_self_pass must be true")

    deriv_cfg = contract.get("derivation_policy") or {}
    precedence = list(deriv_cfg.get("kind_precedence") or DEFAULT_KIND_PRECEDENCE)
    req_sections = list(deriv_cfg.get("required_spec_sections") or ["Problem", "Acceptance Criteria", "Contract Surface", "Verification"])
    ac_prefix = str(deriv_cfg.get("acceptance_criteria_prefix") or "AC-")
    surf_prefix = str(deriv_cfg.get("contract_surface_prefix") or "SURF-")

    sdd_dir = repo / "docs" / "sdd"
    nodes: dict[str, dict[str, Any]] = {}
    specs_checked = 0
    if sdd_dir.is_dir():
        for md in sorted(sdd_dir.rglob("*.md")):
            rel = md.relative_to(repo).as_posix()
            if "/templates/" in f"/{rel}" or md.name == "SDD_DLC_CONTRACT.md":
                continue
            specs_checked += 1
            text = md.read_text(encoding="utf-8", errors="replace")
            fm, body = parse_frontmatter(text)
            if fm is None:
                findings.append(f"{rel}: missing YAML frontmatter")
                continue
            doc_id = str(fm.get("doc_id") or "").strip()
            kind = str(fm.get("kind") or "").strip()
            derives = fm.get("derives_from")
            if not doc_id or not kind:
                findings.append(f"{rel}: frontmatter missing doc_id or kind")
                continue
            if not isinstance(derives, list) or not derives:
                findings.append(f"{rel}: missing non-empty derives_from binding")
                derives = []
            nodes[doc_id] = {"path": rel, "kind": kind, "derives_from": derives}
            if kind.lower() == "spec":
                for sec in req_sections:
                    if not re.search(rf"^##\s+{re.escape(sec)}\b", body, re.MULTILINE):
                        findings.append(f"{rel}: missing required section '## {sec}'")
                if ac_prefix not in body:
                    findings.append(f"{rel}: missing falsifiable {ac_prefix}* acceptance criteria")
                if surf_prefix not in body:
                    findings.append(f"{rel}: missing {surf_prefix}* contract surface")

    findings.extend(_check_derivation_dag(nodes, precedence))
    return {
        "gate": "G-SDD-01",
        "status": "PASS" if not findings else "FAIL",
        "specs_checked": specs_checked,
        "findings": findings,
    }


def classify_change_tier(changed_files: list[str], contract: dict[str, Any] | None = None) -> str:
    """Classify changed paths into Trivial | Tactical | Structural | Constitutional."""
    tier_cfg = (contract or {}).get("change_tier_policy") or {}
    const_markers = tuple(tier_cfg.get("constitutional_markers") or DEFAULT_CONSTITUTIONAL_MARKERS)
    struct_markers = tuple(tier_cfg.get("structural_markers") or DEFAULT_STRUCTURAL_MARKERS)

    if any(any(m in p for m in const_markers) for p in changed_files):
        return "Constitutional"
    if any(any(m in p for m in struct_markers) for p in changed_files):
        return "Structural"
    if any(Path(p).suffix.lower() in CODE_EXTS for p in changed_files):
        return "Tactical"
    return "Trivial"


def _changed_files(repo: Path, staged_only: bool) -> list[str]:
    args = ["diff", "--cached", "--name-only"] if staged_only else ["diff", "--name-only"]
    rc, out = _run_git(repo, args)
    if rc != 0 or not out:
        return []
    return [line.strip().replace("\\", "/") for line in out.splitlines() if line.strip()]


def check_traceability(
    repo: Path,
    *,
    staged_only: bool = False,
    changed_files: list[str] | None = None,
) -> dict[str, Any]:
    """L2 (G-SDD-02): Enforce Spec-ID -> AC-* -> Test-ID -> Changed-Files on Structural+."""
    repo = repo.resolve()
    findings: list[str] = []
    contract, _ = _load_json(repo / ".sdd" / "contract.json")
    matrix, err = _load_json(repo / ".sdd" / "traceability-matrix.json")
    if err or matrix is None:
        return {"gate": "G-SDD-02", "status": "FAIL", "tier": "UNKNOWN", "findings": [err or "missing traceability matrix"]}

    if matrix.get("schema") != TRACE_SCHEMA:
        findings.append(f"traceability schema mismatch: expected {TRACE_SCHEMA}")

    entries = matrix.get("entries")
    if not isinstance(entries, list):
        findings.append("traceability-matrix.json missing entries list")
        entries = []

    mapped_paths: set[str] = set()
    for idx, row in enumerate(entries):
        if not isinstance(row, dict):
            findings.append(f"entry[{idx}] must be an object")
            continue
        spec_id = str(row.get("spec_id") or "").strip()
        spec_path = str(row.get("spec_path") or "").strip()
        ac_ids = row.get("ac_ids") or []
        test_paths = row.get("test_paths") or []
        code_paths = row.get("code_paths") or []
        if not spec_id or not spec_path or not isinstance(ac_ids, list) or not ac_ids:
            findings.append(f"entry[{idx}] missing spec_id, spec_path, or ac_ids")
            continue
        if not (repo / spec_path).is_file():
            findings.append(f"{spec_id}: spec_path not found: {spec_path}")
        if not isinstance(test_paths, list) or not test_paths:
            findings.append(f"{spec_id}: missing test_paths")
        else:
            for tp in test_paths:
                if not (repo / tp).is_file():
                    findings.append(f"{spec_id}: mapped test_path missing on disk: {tp}")
        for cp in code_paths:
            mapped_paths.add(str(cp).replace("\\", "/"))

    files = list(changed_files) if changed_files is not None else _changed_files(repo, staged_only)
    tier = classify_change_tier(files, contract)
    if tier in {"Structural", "Constitutional"}:
        for f in files:
            if f.startswith(".sdd/"):
                continue
            if not any(f == mp or f.startswith(mp.rstrip("/") + "/") for mp in mapped_paths):
                findings.append(f"{tier} change unmapped in traceability-matrix.json: {f}")

    return {
        "gate": "G-SDD-02",
        "status": "PASS" if not findings else "FAIL",
        "tier": tier,
        "changed_count": len(files),
        "findings": findings,
    }


def _git_author(repo: Path) -> str:
    rc, out = _run_git(repo, ["config", "--get", "user.name"])
    return out if rc == 0 else ""


def _git_head(repo: Path) -> str:
    rc, out = _run_git(repo, ["rev-parse", "HEAD"])
    return out if rc == 0 and out else "UNCOMMITTED"


def attest_review(
    repo: Path,
    *,
    reviewer: str,
    spec_path: str,
    verdict: str = "APPROVE",
    author: str = "",
    attach_note: bool = False,
) -> dict[str, Any]:
    """L3 (G-SDD-03): Write SHA-bound second-opinion review receipt; refuse self-pass."""
    repo = repo.resolve()
    eff_author = author.strip() or _git_author(repo)
    eff_reviewer = reviewer.strip()
    sp = repo / spec_path
    if not eff_reviewer:
        raise ValueError("reviewer must be non-empty")
    if eff_author and eff_reviewer.lower() == eff_author.lower():
        raise ValueError("generator_may_not_self_pass: reviewer cannot equal author")
    if not sp.is_file():
        raise ValueError(f"spec_path not found: {spec_path}")

    receipt: dict[str, Any] = {
        "schema": REVIEW_SCHEMA,
        "attested_at_utc": _utc_now(),
        "spec_path": spec_path.replace("\\", "/"),
        "spec_sha256": _file_sha256(sp),
        "head_sha": _git_head(repo),
        "author": eff_author,
        "reviewer": eff_reviewer,
        "verdict": verdict,
        "generator_may_not_self_pass": True,
    }
    receipt["receipt_sha256"] = _canon_sha256(receipt)
    _write_lf(repo / ".sdd" / "review-receipt.json", json.dumps(receipt, indent=2))
    if attach_note and receipt["head_sha"] != "UNCOMMITTED":
        _run_git(repo, ["notes", "--ref=sdd-review", "add", "-f", "-m", json.dumps(receipt, sort_keys=True), "HEAD"])
    return receipt


def check_review(
    repo: Path,
    *,
    staged_only: bool = False,
    changed_files: list[str] | None = None,
    require_always: bool = False,
    author: str = "",
) -> dict[str, Any]:
    """L3 (G-SDD-03): Verify independent second-opinion review receipt against live SHAs."""
    repo = repo.resolve()
    contract, _ = _load_json(repo / ".sdd" / "contract.json")
    files = list(changed_files) if changed_files is not None else _changed_files(repo, staged_only)
    tier = classify_change_tier(files, contract)

    if not require_always and tier not in {"Structural", "Constitutional"}:
        return {"gate": "G-SDD-03", "status": "PASS", "tier": tier, "findings": []}

    receipt, err = _load_json(repo / ".sdd" / "review-receipt.json")
    if err or receipt is None:
        return {"gate": "G-SDD-03", "status": "FAIL", "tier": tier, "findings": [err or "missing review-receipt.json"]}

    findings: list[str] = []
    if receipt.get("schema") != REVIEW_SCHEMA:
        findings.append(f"review receipt schema mismatch: expected {REVIEW_SCHEMA}")
    if receipt.get("verdict") != "APPROVE":
        findings.append(f"review verdict is not APPROVE: {receipt.get('verdict')}")
    eff_author = author.strip() or str(receipt.get("author") or "").strip() or _git_author(repo)
    reviewer = str(receipt.get("reviewer") or "").strip()
    if not reviewer:
        findings.append("review receipt missing reviewer")
    elif eff_author and reviewer.lower() == eff_author.lower():
        findings.append("generator_may_not_self_pass violation: reviewer equals author")

    spec_path = str(receipt.get("spec_path") or "").strip()
    sp = repo / spec_path if spec_path else None
    if not sp or not sp.is_file():
        findings.append(f"reviewed spec_path missing: {spec_path}")
    elif _file_sha256(sp) != receipt.get("spec_sha256"):
        findings.append("stale review receipt: spec_sha256 does not match current spec file")

    head_sha = _git_head(repo)
    if head_sha != "UNCOMMITTED" and receipt.get("head_sha") != head_sha:
        findings.append("stale review receipt: head_sha does not match current HEAD")

    return {"gate": "G-SDD-03", "status": "PASS" if not findings else "FAIL", "tier": tier, "findings": findings}


def reconcile_as_built(repo: Path) -> dict[str, Any]:
    """L4 (G-SDD-04): Capture multi-stack as-built surface snapshot and append lineage."""
    repo = repo.resolve()
    buckets: dict[str, list[str]] = {
        "python": [],
        "go": [],
        "node_ts": [],
        "shell": [],
        "schemas": [],
        "sdd_specs": [],
    }
    for p in sorted(repo.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(repo).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        rel = p.relative_to(repo).as_posix()
        ext = p.suffix.lower()
        if ext == ".py":
            buckets["python"].append(rel)
        elif ext == ".go":
            buckets["go"].append(rel)
        elif ext in {".ts", ".tsx", ".js", ".jsx"}:
            buckets["node_ts"].append(rel)
        elif ext in {".sh", ".bash"}:
            buckets["shell"].append(rel)
        elif "schema" in rel.lower() or "openapi" in rel.lower():
            buckets["schemas"].append(rel)
        elif rel.startswith("docs/sdd/") and ext == ".md":
            buckets["sdd_specs"].append(rel)

    snapshot = {
        "schema": LINEAGE_SCHEMA,
        "captured_at_utc": _utc_now(),
        "head_sha": _git_head(repo),
        "counts": {k: len(v) for k, v in buckets.items()},
        "snapshot_sha256": _canon_sha256(buckets),
    }
    lineage_path = repo / ".sdd" / "iteration-lineage.jsonl"
    lineage_path.parent.mkdir(parents=True, exist_ok=True)
    with lineage_path.open("ab") as fh:
        fh.write((json.dumps(snapshot, sort_keys=True) + "\n").encode("utf-8"))
    return {"gate": "G-SDD-04", "status": "PASS", "snapshot": snapshot}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SDD-DLC Deterministic Verifier & Lane Runner")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Target repository root")
    parser.add_argument("--staged-only", action="store_true", help="Inspect staged diff only")
    parser.add_argument("--check-contract", action="store_true", help="Run L1 G-SDD-01 contract & DAG check")
    parser.add_argument("--check-trace", action="store_true", help="Run L2 G-SDD-02 traceability check")
    parser.add_argument("--check-review", action="store_true", help="Run L3 G-SDD-03 second-opinion check (always required)")
    parser.add_argument(
        "--check-review-structural",
        action="store_true",
        help="Run L3 G-SDD-03 second-opinion check only on Structural+ diffs",
    )
    parser.add_argument("--reconcile", action="store_true", help="Run L4 G-SDD-04 as-built reconciliation")
    parser.add_argument("--attest-review", action="store_true", help="Write L3 second-opinion review receipt")
    parser.add_argument("--reviewer", default="", help="Independent reviewer handle (!= author)")
    parser.add_argument("--author", default="", help="Author handle override")
    parser.add_argument("--spec", default="", help="Spec path relative to repo for --attest-review")
    parser.add_argument("--verdict", default="APPROVE", help="Review verdict (APPROVE|REFUSE)")
    parser.add_argument("--attach-note", action="store_true", help="Also attach git notes --ref=sdd-review")
    args = parser.parse_args(argv)

    if args.attest_review:
        try:
            rec = attest_review(
                args.repo,
                reviewer=args.reviewer,
                spec_path=args.spec,
                verdict=args.verdict,
                author=args.author,
                attach_note=args.attach_note,
            )
        except ValueError as exc:
            print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2))
            return 1
        print(json.dumps({"status": "PASS", "receipt": rec}, indent=2))
        return 0

    run_all = not (args.check_contract or args.check_trace or args.check_review or args.check_review_structural or args.reconcile)
    results: list[dict[str, Any]] = []
    if run_all or args.check_contract:
        results.append(check_contract(args.repo))
    if run_all or args.check_trace:
        results.append(check_traceability(args.repo, staged_only=args.staged_only))
    if run_all or args.check_review or args.check_review_structural:
        results.append(check_review(args.repo, staged_only=args.staged_only, require_always=args.check_review, author=args.author))
    if args.reconcile:
        results.append(reconcile_as_built(args.repo))

    overall = "PASS" if all(r.get("status") == "PASS" for r in results) else "FAIL"
    payload = {
        "schema": RECEIPT_SCHEMA,
        "executed_at_utc": _utc_now(),
        "repo_name": args.repo.resolve().name,
        "status": overall,
        "results": results,
    }
    payload["receipt_sha256"] = _canon_sha256(payload)
    print(json.dumps(payload, indent=2))
    return 0 if overall == "PASS" else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
