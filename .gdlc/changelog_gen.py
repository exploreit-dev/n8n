"""GDLC v1.1.0 Offline Conventional-Commits Changelog Generator (supersedes sdlc_v1:#4)."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

_CC_RE = re.compile(r"^(feat|fix|chore|docs|refactor|perf|test|ci|build)(?:\(([^)]+)\))?(!)?:\s*(.+)$")
_LABELS = {
    "feat": "Features",
    "fix": "Bug Fixes",
    "perf": "Performance",
    "refactor": "Refactoring",
    "docs": "Documentation",
    "test": "Tests",
    "ci": "CI / Governance",
    "build": "Build",
    "chore": "Chores",
}


def generate_changelog(repo: Path, limit: int = 50) -> dict:
    proc = subprocess.run(
        ["git", "-C", str(repo), "log", f"-n{limit}", "--pretty=format:%h|%cs|%s"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    groups: dict[str, list[str]] = defaultdict(list)
    total = 0
    for line in (proc.stdout or "").splitlines():
        parts = line.split("|", 2)
        if len(parts) != 3:
            continue
        sha, date_s, subj = parts
        total += 1
        m = _CC_RE.match(subj.strip())
        if m:
            ctype, scope, bang, desc = m.groups()
            cat = _LABELS.get(ctype, "Other")
            sc = f"**{scope}:** " if scope else ""
            brk = " **[BREAKING]**" if bang else ""
            groups[cat].append(f"- {sc}{desc}{brk} (`{sha}`, {date_s})")
        else:
            groups["Other"].append(f"- {subj.strip()} (`{sha}`, {date_s})")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    md_lines = [f"# Changelog (Generated {today})", ""]
    for cat in (*_LABELS.values(), "Other"):
        if groups.get(cat):
            md_lines.append(f"## {cat}")
            md_lines.extend(groups[cat])
            md_lines.append("")
    return {"commits_scanned": total, "categories": {k: len(v) for k, v in groups.items()}, "markdown": "\n".join(md_lines)}


def main() -> int:
    ap = argparse.ArgumentParser(description="GDLC offline changelog generator")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    repo = Path(args.repo).resolve()
    res = generate_changelog(repo, limit=args.limit)
    if args.write:
        (repo / "CHANGELOG.md").write_bytes(res["markdown"].encode("utf-8"))
    print(json.dumps({"status": "OK", "commits_scanned": res["commits_scanned"], "categories": res["categories"], "written": args.write}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
