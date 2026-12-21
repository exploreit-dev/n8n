"""
GDLC DATA-DLC Executable Runner & Closed-Loop ADLC Substrate (SPEC-GDLC-DATA-DLC-ADLC-CLOSED-LOOP-v1).

Zero-external-dependency Day-0 runtime (Python stdlib + sqlite3 local-first warehouse seam)
implementing the 5-zone Medallion & ML/ADLC substrate:
  L0_RAW                -> data/raw/
  L1_STAGED             -> data/staged/
  L2_CURATED            -> data/curated/
  L3_FEATURES_DATASETS  -> data/datasets/
  L4_EXPERIMENTS_TEVV   -> data/experiments/

Subcommands:
  init-scaffold   Create data/{raw,staged,curated,datasets,experiments} + data/.gitignore
  ingest          Register raw JSONL into L0_RAW with deterministic SHA-256 manifest
  etl             Validate, scrub PII, quarantine malformed rows, upsert/tombstone SQLite L2_CURATED
  manifest        Build deterministic leak-free train/val/test splits + L3 dataset card
  tevv            Record L4 closed-loop experiment & TEVV provenance receipt (green=false until operator gate)
  verify          Verify manifests, dataset cards, TEVV provenance, PII hygiene, and blob-size policy
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

INGEST_SCHEMA = "gh.gdlc_data_ingest_manifest.v1"
ETL_SCHEMA = "gh.gdlc_data_etl_receipt.v1"
DATASET_CARD_SCHEMA = "gh.gdlc_dataset_card.v1"
TEVV_RECEIPT_SCHEMA = "gh.gdlc_adlc_tevv_receipt.v1"

MEDALLION_ZONES = ("raw", "staged", "curated", "datasets", "experiments")
PII_TIERS = ("public", "internal", "confidential", "restricted_pii")
REQUIRED_TEVV_PROVENANCE = (
    "dataset_sha256",
    "schema_version",
    "model_base_id",
    "hyperparams_sha256",
    "tevv_eval_receipt",
)

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
PHONE_RE = re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")

DATA_GITIGNORE = """\
# DATA-DLC git binary policy: commit SHA-256 manifests/cards/receipts, gitignore large blobs
*.parquet
*.duckdb
*.duckdb.wal
*.sqlite
*.sqlite3
*.db
*.arrow
*.feather
*.bin
*.pt
*.pth
*.safetensors
*.onnx
*.gguf
*.ckpt
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    _write_lf(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _scrub_pii_text(value: str) -> tuple[str, int]:
    count = 0
    for pattern, token in (
        (EMAIL_RE, "[REDACTED_EMAIL]"),
        (SSN_RE, "[REDACTED_SSN]"),
        (PHONE_RE, "[REDACTED_PHONE]"),
    ):
        value, n = pattern.subn(token, value)
        count += n
    return value, count


def _scrub_record(obj: Any) -> tuple[Any, int]:
    if isinstance(obj, str):
        return _scrub_pii_text(obj)
    if isinstance(obj, list):
        total = 0
        out = []
        for item in obj:
            cleaned, n = _scrub_record(item)
            out.append(cleaned)
            total += n
        return out, total
    if isinstance(obj, dict):
        total = 0
        out_dict: dict[str, Any] = {}
        for k, v in obj.items():
            cleaned, n = _scrub_record(v)
            out_dict[k] = cleaned
            total += n
        return out_dict, total
    return obj, 0


def init_scaffold(repo: Path) -> dict[str, Any]:
    """Create the 5 medallion/ML zones and data/.gitignore."""
    repo = repo.resolve()
    created: list[str] = []
    for zone in MEDALLION_ZONES:
        keep = repo / "data" / zone / ".gitkeep"
        if not keep.exists():
            _write_lf(keep, "")
            created.append(f"data/{zone}/.gitkeep")
    gi = repo / "data" / ".gitignore"
    if not gi.exists():
        _write_lf(gi, DATA_GITIGNORE)
        created.append("data/.gitignore")
    return {
        "action": "init-scaffold",
        "repo": str(repo),
        "zones": [f"data/{z}" for z in MEDALLION_ZONES],
        "created": created,
        "status": "PASS",
    }


def ingest_raw(
    repo: Path,
    source: Path,
    dataset: str,
    pii_tier: str = "internal",
) -> dict[str, Any]:
    """Register raw JSONL into L0_RAW with deterministic SHA-256 manifest."""
    if pii_tier not in PII_TIERS:
        raise ValueError(f"pii_tier must be one of {PII_TIERS}")
    if not source.is_file():
        raise FileNotFoundError(f"source file not found: {source}")
    raw_text = source.read_text(encoding="utf-8").replace("\r\n", "\n")
    raw_lines = [ln for ln in raw_text.splitlines() if ln.strip()]
    dest = repo.resolve() / "data" / "raw" / f"{dataset}.jsonl"
    _write_lf(dest, "\n".join(raw_lines) + ("\n" if raw_lines else ""))
    digest = _sha256_file(dest)
    manifest = {
        "schema": INGEST_SCHEMA,
        "dataset": dataset,
        "zone": "L0_RAW",
        "path": f"data/raw/{dataset}.jsonl",
        "source_name": source.name,
        "row_count": len(raw_lines),
        "bytes": dest.stat().st_size,
        "source_sha256": digest,
        "pii_tier": pii_tier,
        "ingested_utc": _utc_now(),
    }
    _write_json(repo.resolve() / "data" / "raw" / f"{dataset}.manifest.json", manifest)
    return manifest


def run_etl(
    repo: Path,
    dataset: str,
    required_fields: tuple[str, ...] = ("id", "text"),
) -> dict[str, Any]:
    """Run deterministic extract -> validate -> scrub_pii -> transform -> load -> quality_gate."""
    repo = repo.resolve()
    raw_path = repo / "data" / "raw" / f"{dataset}.jsonl"
    if not raw_path.is_file():
        raise FileNotFoundError(f"raw dataset not found: {raw_path}")

    raw_lines = [ln for ln in raw_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    staged_records: list[dict[str, Any]] = []
    quarantine_lines: list[str] = []
    pii_scrubbed_count = 0
    seen_ids: dict[str, dict[str, Any]] = {}

    for idx, line in enumerate(raw_lines, start=1):
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            quarantine_lines.append(json.dumps({"line": idx, "error": str(exc), "raw": line}, sort_keys=True))
            continue
        if not isinstance(rec, dict) or any(not rec.get(f) for f in required_fields):
            quarantine_lines.append(
                json.dumps(
                    {"line": idx, "error": f"missing required fields {list(required_fields)}", "raw": rec},
                    sort_keys=True,
                )
            )
            continue
        cleaned, scrubbed = _scrub_record(rec)
        pii_scrubbed_count += scrubbed
        rec_id = str(cleaned["id"])
        seen_ids[rec_id] = cleaned

    for rec_id in sorted(seen_ids.keys()):
        staged_records.append(seen_ids[rec_id])

    staged_path = repo / "data" / "staged" / f"{dataset}.jsonl"
    _write_lf(
        staged_path,
        "\n".join(json.dumps(r, sort_keys=True) for r in staged_records) + ("\n" if staged_records else ""),
    )

    quarantine_path = repo / "data" / "staged" / f"{dataset}.quarantine.jsonl"
    if quarantine_lines:
        _write_lf(quarantine_path, "\n".join(quarantine_lines) + "\n")

    # Local-first SQLite warehouse seam (L2_CURATED): idempotent UPSERT + soft-delete tombstones
    db_path = repo / "data" / "curated" / f"{dataset}.sqlite"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    upserted = 0
    tombstoned = 0
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS curated_records ("
            "id TEXT PRIMARY KEY, "
            "payload_json TEXT NOT NULL, "
            "deleted_at TEXT)"
        )
        now = _utc_now()
        for rec in staged_records:
            rec_id = str(rec["id"])
            is_delete = bool(rec.get("_delete"))
            deleted_at = now if is_delete else None
            conn.execute(
                "INSERT INTO curated_records (id, payload_json, deleted_at) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET payload_json=excluded.payload_json, deleted_at=excluded.deleted_at",
                (rec_id, json.dumps(rec, sort_keys=True), deleted_at),
            )
            if is_delete:
                tombstoned += 1
            else:
                upserted += 1
        conn.commit()
    finally:
        conn.close()

    input_sha = _sha256_file(raw_path)
    staged_sha = _sha256_file(staged_path)
    replay_sha = _sha256_bytes(f"{input_sha}:{staged_sha}:{','.join(required_fields)}".encode("utf-8"))
    receipt = {
        "schema": ETL_SCHEMA,
        "dataset": dataset,
        "stages": ["extract", "validate", "scrub_pii", "transform", "load", "quality_gate"],
        "required_fields": list(required_fields),
        "input_sha256": input_sha,
        "staged_sha256": staged_sha,
        "deterministic_replay_sha256": replay_sha,
        "rows_in": len(raw_lines),
        "rows_staged": len(staged_records),
        "rows_quarantined": len(quarantine_lines),
        "pii_scrubbed_count": pii_scrubbed_count,
        "warehouse": {
            "engine": "sqlite3",
            "path": f"data/curated/{dataset}.sqlite",
            "upserted_active": upserted,
            "soft_deleted_tombstones": tombstoned,
        },
        "quality_gate": "PASS" if staged_records else "FAIL_EMPTY",
        "executed_utc": _utc_now(),
    }
    _write_json(repo / "data" / "staged" / f"{dataset}.etl.receipt.json", receipt)
    return receipt


def build_dataset_manifest(repo: Path, dataset: str, seed: int = 42) -> dict[str, Any]:
    """Build deterministic leak-free train/val/test splits and L3 dataset card."""
    repo = repo.resolve()
    staged_path = repo / "data" / "staged" / f"{dataset}.jsonl"
    if not staged_path.is_file():
        raise FileNotFoundError(f"staged dataset not found: {staged_path}")

    active_records = [
        json.loads(ln)
        for ln in staged_path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    active_records = [r for r in active_records if not r.get("_delete")]

    splits: dict[str, list[dict[str, Any]]] = {"train": [], "val": [], "test": []}
    for rec in active_records:
        bucket_digest = hashlib.sha256(f"{seed}:{rec['id']}".encode("utf-8")).digest()[0] % 100
        if bucket_digest < 70:
            splits["train"].append(rec)
        elif bucket_digest < 85:
            splits["val"].append(rec)
        else:
            splits["test"].append(rec)

    ds_dir = repo / "data" / "datasets" / dataset
    split_digests: dict[str, str] = {}
    split_counts: dict[str, int] = {}
    for split_name, rows in splits.items():
        split_path = ds_dir / f"{split_name}.jsonl"
        _write_lf(
            split_path,
            "\n".join(json.dumps(r, sort_keys=True) for r in rows) + ("\n" if rows else ""),
        )
        split_digests[split_name] = _sha256_file(split_path)
        split_counts[split_name] = len(rows)

    train_ids = {str(r["id"]) for r in splits["train"]}
    val_ids = {str(r["id"]) for r in splits["val"]}
    test_ids = {str(r["id"]) for r in splits["test"]}
    leakage_free = not ((train_ids & val_ids) or (train_ids & test_ids) or (val_ids & test_ids))

    dataset_sha = _sha256_bytes(json.dumps(split_digests, sort_keys=True).encode("utf-8"))
    card = {
        "schema": DATASET_CARD_SCHEMA,
        "dataset": dataset,
        "zone": "L3_FEATURES_DATASETS",
        "seed": seed,
        "total_active_rows": len(active_records),
        "split_counts": split_counts,
        "split_sha256": split_digests,
        "dataset_sha256": dataset_sha,
        "leakage_free": leakage_free,
        "generated_utc": _utc_now(),
    }
    _write_json(repo / "data" / "datasets" / f"{dataset}.card.json", card)
    return card


def record_tevv_experiment(
    repo: Path,
    dataset: str,
    model_base_id: str,
    metrics: dict[str, float],
    hyperparams: dict[str, Any] | None = None,
    min_score: float = 0.7,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Record closed-loop L4 experiment & TEVV provenance receipt (green=false until operator gate)."""
    repo = repo.resolve()
    card_path = repo / "data" / "datasets" / f"{dataset}.card.json"
    if not card_path.is_file():
        raise FileNotFoundError(f"dataset card not found: {card_path}")
    card = json.loads(card_path.read_text(encoding="utf-8"))
    dataset_sha = str(card["dataset_sha256"])

    hp = hyperparams or {}
    hp_sha = _sha256_bytes(json.dumps(hp, sort_keys=True).encode("utf-8"))
    score = float(metrics.get("score", 0.0))
    tevv_passed = score >= min_score
    rid = run_id or f"{dataset}-{dataset_sha[:8]}-{hp_sha[:8]}"

    receipt = {
        "schema": TEVV_RECEIPT_SCHEMA,
        "run_id": rid,
        "zone": "L4_EXPERIMENTS_TEVV",
        "dataset": dataset,
        "dataset_sha256": dataset_sha,
        "schema_version": DATASET_CARD_SCHEMA,
        "model_base_id": model_base_id,
        "hyperparams": hp,
        "hyperparams_sha256": hp_sha,
        "tevv_eval_receipt": {
            "metrics": metrics,
            "min_score_threshold": min_score,
            "tevv_passed": tevv_passed,
        },
        "promotion_decision": "PENDING_OPERATOR_GATE" if tevv_passed else "REJECTED_TEVV_THRESHOLD",
        "green": False,
        "recorded_utc": _utc_now(),
    }
    _write_json(repo / "data" / "experiments" / f"{rid}.tevv.receipt.json", receipt)
    return receipt


def verify_data_dlc(repo: Path, max_blob_bytes: int = 5 * 1024 * 1024) -> dict[str, Any]:
    """Verify DATA-DLC manifests, dataset cards, TEVV provenance, PII hygiene, and blob-size policy."""
    repo = repo.resolve()
    findings: list[str] = []
    checked = 0

    data_root = repo / "data"
    if not data_root.is_dir():
        return {"status": "PASS", "files_checked": 0, "findings": [], "detail": "no data/ directory yet"}

    # 1. Verify raw ingest manifests
    for mpath in sorted((data_root / "raw").glob("*.manifest.json")):
        checked += 1
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        target = repo / str(mdata.get("path", ""))
        if not target.is_file():
            findings.append(f"{mpath.relative_to(repo).as_posix()}: missing target {mdata.get('path')}")
        elif _sha256_file(target) != mdata.get("source_sha256"):
            findings.append(f"{mpath.relative_to(repo).as_posix()}: source_sha256 mismatch")

    # 2. Verify dataset cards & split digests
    for cpath in sorted((data_root / "datasets").glob("*.card.json")):
        checked += 1
        cdata = json.loads(cpath.read_text(encoding="utf-8"))
        if cdata.get("schema") != DATASET_CARD_SCHEMA or cdata.get("leakage_free") is not True:
            findings.append(f"{cpath.relative_to(repo).as_posix()}: invalid schema or leakage_free!=true")
            continue
        ds_name = str(cdata.get("dataset", ""))
        split_digests = cdata.get("split_sha256") or {}
        for split_name, expected_sha in split_digests.items():
            sp = data_root / "datasets" / ds_name / f"{split_name}.jsonl"
            if not sp.is_file() or _sha256_file(sp) != expected_sha:
                findings.append(f"{cpath.relative_to(repo).as_posix()}: split {split_name} digest mismatch")

    # 3. Verify TEVV experiment receipts
    for rpath in sorted((data_root / "experiments").glob("*.tevv.receipt.json")):
        checked += 1
        rdata = json.loads(rpath.read_text(encoding="utf-8"))
        missing_keys = [k for k in REQUIRED_TEVV_PROVENANCE if not rdata.get(k)]
        if rdata.get("schema") != TEVV_RECEIPT_SCHEMA or missing_keys:
            findings.append(f"{rpath.relative_to(repo).as_posix()}: missing TEVV provenance {missing_keys}")

    # 4. Scan L1_STAGED and L3_FEATURES_DATASETS JSONL for unscrubbed PII
    for zone in ("staged", "datasets"):
        zdir = data_root / zone
        if not zdir.is_dir():
            continue
        for jpath in sorted(zdir.rglob("*.jsonl")):
            if jpath.name.endswith(".quarantine.jsonl"):
                continue
            checked += 1
            text = jpath.read_text(encoding="utf-8")
            if EMAIL_RE.search(text) or SSN_RE.search(text) or PHONE_RE.search(text):
                findings.append(f"{jpath.relative_to(repo).as_posix()}: unscrubbed PII detected")

    # 5. Enforce blob-size policy on JSON/JSONL files under data/
    for p in sorted(data_root.rglob("*")):
        if p.is_file() and p.suffix in {".json", ".jsonl"} and p.stat().st_size > max_blob_bytes:
            findings.append(f"{p.relative_to(repo).as_posix()}: exceeds max_blob_bytes ({max_blob_bytes})")

    return {
        "status": "PASS" if not findings else "FAIL",
        "files_checked": checked,
        "findings": findings,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="GDLC DATA-DLC Executable Runner")
    ap.add_argument("--repo", default=".", help="Repository root path")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-scaffold", help="Create 5 medallion zones + data/.gitignore")

    p_ing = sub.add_parser("ingest", help="Register raw JSONL into L0_RAW with SHA-256 manifest")
    p_ing.add_argument("--source", required=True, help="Path to source JSONL file")
    p_ing.add_argument("--dataset", required=True, help="Dataset name")
    p_ing.add_argument("--pii-tier", default="internal", choices=PII_TIERS)

    p_etl = sub.add_parser("etl", help="Run deterministic ETL, PII scrub, quarantine, and SQLite load")
    p_etl.add_argument("--dataset", required=True, help="Dataset name")
    p_etl.add_argument("--required-fields", default="id,text", help="Comma-separated required field names")

    p_man = sub.add_parser("manifest", help="Build deterministic leak-free splits and dataset card")
    p_man.add_argument("--dataset", required=True, help="Dataset name")
    p_man.add_argument("--seed", type=int, default=42)

    p_tevv = sub.add_parser("tevv", help="Record closed-loop L4 TEVV experiment provenance receipt")
    p_tevv.add_argument("--dataset", required=True)
    p_tevv.add_argument("--model-base", required=True)
    p_tevv.add_argument("--metrics", required=True, help="JSON object string of eval metrics")
    p_tevv.add_argument("--hyperparams", default="{}", help="JSON object string of hyperparams")
    p_tevv.add_argument("--min-score", type=float, default=0.7)
    p_tevv.add_argument("--run-id", default=None)

    p_ver = sub.add_parser("verify", help="Verify DATA-DLC manifests, cards, TEVV provenance & PII")
    p_ver.add_argument("--max-blob-bytes", type=int, default=5 * 1024 * 1024)

    args = ap.parse_args(argv)
    repo = Path(args.repo).resolve()

    if args.cmd == "init-scaffold":
        res = init_scaffold(repo)
    elif args.cmd == "ingest":
        res = ingest_raw(repo, Path(args.source), args.dataset, pii_tier=args.pii_tier)
    elif args.cmd == "etl":
        req = tuple(f.strip() for f in args.required_fields.split(",") if f.strip())
        res = run_etl(repo, args.dataset, required_fields=req)
    elif args.cmd == "manifest":
        res = build_dataset_manifest(repo, args.dataset, seed=args.seed)
    elif args.cmd == "tevv":
        res = record_tevv_experiment(
            repo,
            args.dataset,
            args.model_base,
            metrics=json.loads(args.metrics),
            hyperparams=json.loads(args.hyperparams),
            min_score=args.min_score,
            run_id=args.run_id,
        )
    else:
        res = verify_data_dlc(repo, max_blob_bytes=args.max_blob_bytes)

    print(json.dumps(res, indent=2))
    return 0 if res.get("status", "PASS") == "PASS" else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
