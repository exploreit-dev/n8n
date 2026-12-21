---
name: professional-slices
description: Canonical Professional Slices tenant-context orchestration skill for exploreit-dev/n8n binding Scale x Industry x Domain S-F corporate function substrates into SDD-DLC.
---

# Professional Slices Orchestration Skill — exploreit-dev/n8n

## Mandatory Workflow (`P-PROFESSIONAL-SLICES`)

1. Inspect `.sdd/professional-slices/tenant-context.json` (`scale`, `industry_classes`, `control_graph_level`).
2. Run:

   ```bash
   python .sdd/professional-slices/resolve_tenant_slices.py \
     --bindings .sdd/professional-slices/bindings.json \
     --contract .sdd/professional-slices/contract.json \
     --scale <scale> --industry <cls> --control-level <0..5> \
     --tenant exploreit-dev/n8n
   ```

3. Bind resolved obligatory S-tier substrates (Governance, Financial Reporting &
   Control, Treasury, Legal & Compliance, Taxation) and active
   industry-excellence slices into every `Structural+` SDD spec (`derives_from`,
   `AC-*`, `SURF-*`).
4. Keep `green: false` until mechanically verified and operator-confirmed.
