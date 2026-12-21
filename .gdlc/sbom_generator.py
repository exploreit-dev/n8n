"""GDLC v1.1.0 Offline Zero-Dependency CycloneDX 1.5 SBOM Generator (supersedes sdlc_v1:#10)."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _parse_requirements(path: Path) -> list[dict[str, str]]:
    comps = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("-"):
            continue
        m = re.match(r"^([A-Za-z0-9_.-]+)(?:\[.*?\])?\s*(?:==|>=|<=|~=|!=|>|<)?\s*([^\s;#]+)?", s)
        if m:
            comps.append({"type": "library", "name": m.group(1), "version": m.group(2) or "unpinned", "purl": f"pkg:pypi/{m.group(1).lower()}@{m.group(2) or 'unpinned'}"})
    return comps


def _parse_package_json(path: Path) -> list[dict[str, str]]:
    comps = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return comps
    for section in ("dependencies", "devDependencies"):
        for name, ver in sorted((data.get(section) or {}).items()):
            v = str(ver).lstrip("^~")
            comps.append({"type": "library", "name": name, "version": v, "purl": f"pkg:npm/{name}@{v}"})
    return comps


def _parse_go_mod(path: Path) -> list[dict[str, str]]:
    comps = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\s*([a-zA-Z0-9._/-]+)\s+(v[0-9][^\s]*)", line)
        if m and not line.strip().startswith("module "):
            comps.append({"type": "library", "name": m.group(1), "version": m.group(2), "purl": f"pkg:golang/{m.group(1)}@{m.group(2)}"})
    return comps


def generate_sbom(repo: Path) -> dict[str, Any]:
    comps: list[dict[str, str]] = []
    manifests: list[str] = []
    for req in ("requirements.txt", "requirements-dev.txt"):
        p = repo / req
        if p.is_file():
            manifests.append(req)
            comps.extend(_parse_requirements(p))
    pkg = repo / "package.json"
    if pkg.is_file():
        manifests.append("package.json")
        comps.extend(_parse_package_json(pkg))
    gom = repo / "go.mod"
    if gom.is_file():
        manifests.append("go.mod")
        comps.extend(_parse_go_mod(gom))

    # Deduplicate by purl
    seen: set[str] = set()
    uniq = []
    for c in comps:
        if c["purl"] not in seen:
            seen.add(c["purl"])
            uniq.append(c)

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "component": {"type": "application", "name": repo.name},
            "tools": [{"vendor": "GDLC", "name": "gdlc-sbom-generator", "version": "1.1.0"}],
            "properties": [{"name": "gdlc:manifests_scanned", "value": ",".join(manifests) or "none"}],
        },
        "components": uniq,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="GDLC offline CycloneDX 1.5 SBOM generator")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--out", default=".gdlc/sbom.cdx.json")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    repo = Path(args.repo).resolve()
    sbom = generate_sbom(repo)
    if args.write:
        out_p = repo / args.out
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes((json.dumps(sbom, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(json.dumps({"status": "OK", "bomFormat": "CycloneDX", "specVersion": "1.5", "components": len(sbom["components"]), "written": args.write}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
