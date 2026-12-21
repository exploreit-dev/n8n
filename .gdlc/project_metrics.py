"""GDLC v1.1.0 Offline Project Metrics & DORA Collector (supersedes sdlc_v1:#13)."""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def collect_project_metrics(repo: Path) -> dict[str, Any]:
    log_cp = subprocess.run(
        ["git", "-C", str(repo), "log", "-n", "100", "--pretty=format:%H|%ct|%s"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    commits = [ln.split("|", 2) for ln in (log_cp.stdout or "").splitlines() if "|" in ln]
    tags_cp = subprocess.run(["git", "-C", str(repo), "tag", "--list"], capture_output=True, text=True, check=False)
    tags = [t.strip() for t in (tags_cp.stdout or "").splitlines() if t.strip()]

    now_ts = int(datetime.now(timezone.utc).timestamp())
    commits_30d = sum(1 for c in commits if len(c) >= 2 and c[1].isdigit() and (now_ts - int(c[1])) <= 30 * 86400)
    fix_commits = sum(1 for c in commits if len(c) == 3 and c[2].lower().startswith("fix"))

    ci_receipt_path = repo / ".gdlc" / "ci-receipt.json"
    ci_status = "UNKNOWN"
    checks_executed = 0
    if ci_receipt_path.is_file():
        try:
            rc = json.loads(ci_receipt_path.read_text(encoding="utf-8"))
            ci_status = str(rc.get("status") or "UNKNOWN")
            checks_executed = int(rc.get("checks_executed") or 0)
        except Exception:
            pass

    return {
        "schema": "gh.gdlc_project_metrics.v1",
        "collected_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo_name": repo.name,
        "dora_proxy": {
            "commits_last_30d": commits_30d,
            "commits_sampled": len(commits),
            "release_tag_count": len(tags),
            "change_fix_ratio_pct": round((100.0 * fix_commits / len(commits)), 2) if commits else 0.0,
        },
        "quality_kpis": {
            "local_ci_status": ci_status,
            "checks_executed": checks_executed,
            "sbom_present": (repo / ".gdlc" / "sbom.cdx.json").is_file(),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="GDLC offline DORA & quality metrics collector")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    repo = Path(args.repo).resolve()
    metrics = collect_project_metrics(repo)
    if args.write:
        out_p = repo / ".gdlc" / "metrics-receipt.json"
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes((json.dumps(metrics, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(json.dumps(metrics, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
