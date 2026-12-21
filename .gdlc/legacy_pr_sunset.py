"""GDLC v1.1.0 Legacy SDLC v1 PR & Issue Sunsetter (supersedes sdlc_v1:#12)."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_LEGACY_BRANCH_RE = re.compile(r"^feature/issue-(\d+)-")


def _gh(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


def sunset_legacy_prs(
    repo_nwo: str,
    *,
    superseding_pr: str,
    gdlc_version: str = "1.1.0",
    apply: bool = False,
    close_issues: bool = False,
    ledger_path: Path | None = None,
) -> dict[str, Any]:
    lp = _gh(["pr", "list", "--repo", repo_nwo, "--state", "open", "--limit", "100", "--json", "number,title,headRefName,body,url"])
    if lp.returncode != 0:
        return {"ok": False, "error": lp.stderr[:300]}
    prs = json.loads(lp.stdout or "[]")
    targets = []
    for p in prs:
        if str(p.get("url") or "").rstrip("/") == superseding_pr.rstrip("/"):
            continue
        branch = str(p.get("headRefName") or "")
        body = str(p.get("body") or "")
        m = _LEGACY_BRANCH_RE.match(branch)
        if m or "<!-- exploreit-sdlc:sdlc_v1:" in body:
            issue_num = int(m.group(1)) if m else None
            targets.append({"pr": int(p["number"]), "title": p.get("title"), "branch": branch, "issue": issue_num})

    closed = []
    for t in targets:
        comment = (
            f"Superseded and sunset by **GDLC v{gdlc_version}** (`F5-closed-loop-sdlc-lanes`) via `pdm-liz hydrate-project`.\n\n"
            f"- **Superseding PR:** {superseding_pr}\n"
            f"- **Provenance:** All 14 legacy `exploreit-sdlc:sdlc_v1` lanes are now mechanically enforced by GDLC v{gdlc_version} 27-check Local CI."
        )
        rec = {**t, "action": "dry_run"}
        if apply:
            cp = _gh(["pr", "close", str(t["pr"]), "--repo", repo_nwo, "--comment", comment, "--delete-branch"])
            rec["action"] = "closed_pr" if cp.returncode == 0 else f"pr_close_err:{cp.stderr[:120]}"
            if close_issues and t["issue"] is not None:
                ci = _gh(["issue", "close", str(t["issue"]), "--repo", repo_nwo, "--comment", comment, "--reason", "completed"])
                rec["issue_action"] = "closed_issue" if ci.returncode == 0 else f"issue_close_err:{ci.stderr[:120]}"
        closed.append(rec)

    if apply and ledger_path is not None and closed:
        ledger_data: dict[str, Any] = {"schema": "gh.gdlc_sunset_ledger.v1", "entries": []}
        if ledger_path.is_file():
            try:
                ledger_data = json.loads(ledger_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        entries = ledger_data.setdefault("entries", [])
        entries.append(
            {
                "recorded_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "repo": repo_nwo,
                "superseding_pr": superseding_pr,
                "gdlc_version": gdlc_version,
                "sunset_prs": [c["pr"] for c in closed],
                "sunset_issues": [c["issue"] for c in closed if c.get("issue_action") == "closed_issue"],
            }
        )
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_bytes((json.dumps(ledger_data, indent=2, sort_keys=True) + "\n").encode("utf-8"))

    return {"ok": True, "repo": repo_nwo, "apply": apply, "matched": len(targets), "results": closed}


def main() -> int:
    ap = argparse.ArgumentParser(description="GDLC legacy exploreit-sdlc:sdlc_v1 PR & issue sunsetter")
    ap.add_argument("--repo", required=True, help="owner/repo")
    ap.add_argument("--superseding-pr", required=True)
    ap.add_argument("--gdlc-version", default="1.1.0")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--close-issues", action="store_true")
    ap.add_argument("--ledger", default=None)
    args = ap.parse_args()
    res = sunset_legacy_prs(
        args.repo,
        superseding_pr=args.superseding_pr,
        gdlc_version=args.gdlc_version,
        apply=args.apply,
        close_issues=args.close_issues,
        ledger_path=Path(args.ledger) if args.ledger else None,
    )
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
