# DATA-DLC Contract & Closed-Loop ADLC Substrate — exploreit-dev/n8n

This repository binds __DATA-DLC__ (`SPEC-GDLC-DATA-DLC-ADLC-CLOSED-LOOP-v1`) as the governed
data substrate enabling __ADLC__ (`docs/adlc/AI_LIFECYCLE_TEVV.md`) closed-loop ML, LLM, and
multimodal modeling and fine-tuning experiments scoped to `n8n`.

## Medallion & ML Zones (`.gdlc/data-dlc-contract.json`)

- __`data/raw/` (`L0_RAW`):__ Immutable bronze ingest (commit SHA-256 manifests; gitignore blobs).
- __`data/staged/` (`L1_STAGED`):__ Schema-validated, deduplicated, PII-scrubbed silver tables.
- __`data/curated/` (`L2_CURATED`):__ Domain-modeled gold warehouse marts & CRUD stores.
- __`data/datasets/` (`L3_FEATURES_DATASETS`):__ Versioned, leak-free train/val/test/eval splits.
- __`data/experiments/` (`L4_EXPERIMENTS_TEVV`):__ Closed-loop training/fine-tuning & TEVV evals.

## Disciplines & Gates

- __CRUD & ETL:__ Schema-validated writes, deterministic replay, quality gates, quarantine.
- __Warehousing:__ Local-first DuckDB/Parquet/SQLite on Day 0; lakehouse promotion at `W2`/`W3`.
- __Closed-Loop Provenance:__ Every run binds `dataset_sha256`, `model_base_id`, `tevv_eval_receipt`.
- __Privacy & Sunset:__ PII tier declared per dataset; retire via `just sunset <path> <reason>`.
- __Verification:__ Local CI Check #14 (`data_dlc_contract_valid`) + `just data-validate`.
