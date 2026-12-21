"""GDLC v1.1.0 Performance & Load Regression Ratchet (supersedes sdlc_v1:#7 & #8)."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


def record_and_check(history_path: Path, *, suite: str, elapsed_ms: float, pass_rate_pct: float = 100.0, max_regression_pct: float = 20.0) -> dict:
    prior = []
    if history_path.is_file():
        for line in history_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip():
                try:
                    row = json.loads(line)
                    if row.get("suite") == suite:
                        prior.append(row)
                except json.JSONDecodeError:
                    continue
    baseline_ms = float(prior[-1]["elapsed_ms"]) if prior else None
    regression_pct = round(((elapsed_ms - baseline_ms) / baseline_ms) * 100.0, 2) if baseline_ms and baseline_ms > 0 else 0.0
    regressed = bool(baseline_ms and regression_pct > max_regression_pct) or pass_rate_pct < 100.0
    entry = {
        "schema": "gh.gdlc_benchmark_ratchet.v1",
        "recorded_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "suite": suite,
        "elapsed_ms": round(elapsed_ms, 2),
        "pass_rate_pct": round(pass_rate_pct, 2),
        "baseline_ms": baseline_ms,
        "regression_pct": regression_pct,
        "status": "REGRESSION" if regressed else "PASS",
    }
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("ab") as fh:
        fh.write((json.dumps(entry, sort_keys=True) + "\n").encode("utf-8"))
    return entry


def main() -> int:
    ap = argparse.ArgumentParser(description="GDLC benchmark regression ratchet")
    ap.add_argument("--history", default="benchmarks/history.jsonl")
    ap.add_argument("--suite", required=True)
    ap.add_argument("--elapsed-ms", type=float, required=True)
    ap.add_argument("--pass-rate-pct", type=float, default=100.0)
    ap.add_argument("--max-regression-pct", type=float, default=20.0)
    args = ap.parse_args()
    res = record_and_check(
        Path(args.history),
        suite=args.suite,
        elapsed_ms=args.elapsed_ms,
        pass_rate_pct=args.pass_rate_pct,
        max_regression_pct=args.max_regression_pct,
    )
    print(json.dumps(res, indent=2))
    return 0 if res["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
