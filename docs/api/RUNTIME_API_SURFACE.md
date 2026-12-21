---
doc_id: spec.runtime_api.exploreit-dev.n8n
version: "2026.11.21.1"
status: Active
kind: spec
derives_from:
  - program.git_lifecycle
---

# Runtime API Surface Contract — `exploreit-dev/n8n`

Declares the project's runtime control & observability surfaces (HTTP/OpenAPI/MCP/CLI), mirroring
`pdm-liz` (`surfaces.py`) where applicable:

| Surface | Endpoint / Entrypoint | Purpose |
|---|---|---|
| **CLI Controls** | `just --list` (`justfile`) | Optional local lifecycle operations |
| **Work Management** | `bd ready` (`.beads/`) | Canonical git-backed task & defect database |
| **Local CI Gate** | `just ci` / `pdm-liz hydrate-project --action gate` | Deterministic pre-commit & regression verification |
| **Health / Telemetry** | `/health`, `/telemetry` (when HTTP runtime present) | Runtime liveness & structured telemetry |
| **OpenAPI / MCP** | `/openapi.json`, `/mcp` (when service/agent runtime present) | Machine-readable schema & tool discovery |
