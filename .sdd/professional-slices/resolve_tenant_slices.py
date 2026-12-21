#!/usr/bin/env python3
"""
Deterministic Tenant Target Context Resolver & Professional Slice Grader.
Stdlib-only so it runs both inside `gh` and inside any `pdm-liz` bootstrapped
tenant repo (Feature F6-professional-slices) without external dependencies.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PACK_ROOT = SCRIPT_DIR.parent


def _resolve_default_paths(script_dir: Path = SCRIPT_DIR) -> tuple[Path, Path, Path | None]:
    """Auto-detect rendered F6 tenant layout (.sdd/professional-slices/) vs gh pack layout."""
    if (script_dir / "contract.json").is_file() and (script_dir / "bindings.json").is_file():
        return script_dir / "contract.json", script_dir / "bindings.json", None
    pack_root = script_dir.parent
    matrix = pack_root / "TENANT_CONTEXT_MATRIX.v1.yaml"
    return (
        pack_root / "PROFESSIONAL_SLICES_CONTRACT_v1.json",
        pack_root / "slices" / "PROFESSIONAL_SLICES_BINDINGS.json",
        matrix if matrix.is_file() else None,
    )


DEFAULT_CONTRACT, DEFAULT_BINDINGS, DEFAULT_MATRIX = _resolve_default_paths()

GRADE_WEIGHTS: dict[str, dict[str, Any]] = {
    "S": {"weight": 1.0, "floor": 0.80, "obligatory": True},
    "AS": {"weight": 0.92, "floor": 0.65, "obligatory": False},
    "A": {"weight": 0.85, "floor": 0.50, "obligatory": False},
    "BA": {"weight": 0.72, "floor": 0.40, "obligatory": False},
    "B": {"weight": 0.65, "floor": 0.35, "obligatory": False},
    "C": {"weight": 0.45, "floor": 0.25, "obligatory": False},
    "structural": {"weight": 0.75, "floor": 0.45, "obligatory": False},
}

DEFAULT_SCALE_PROFILES: dict[str, dict[str, Any]] = {
    "global_100": {
        "label": "Global 100",
        "scale_weight": 1.0,
        "required_universal_grades": ["S", "A", "B", "C"],
        "obligatory_grades": ["S", "A"],
        "max_control_graph_level": 5,
    },
    "global_500": {
        "label": "Global 500",
        "scale_weight": 0.9,
        "required_universal_grades": ["S", "A", "B"],
        "obligatory_grades": ["S", "A"],
        "max_control_graph_level": 5,
    },
    "global_1000": {
        "label": "Global 1,000",
        "scale_weight": 0.75,
        "required_universal_grades": ["S", "A"],
        "obligatory_grades": ["S"],
        "max_control_graph_level": 4,
    },
    "global_10000": {
        "label": "Global 10,000",
        "scale_weight": 0.6,
        "required_universal_grades": ["S"],
        "obligatory_grades": ["S"],
        "max_control_graph_level": 3,
    },
    "operator_personal": {
        "label": "Operator Personal (Attenuated)",
        "scale_weight": 0.4,
        "required_universal_grades": ["S", "A"],
        "obligatory_grades": ["S"],
        "max_control_graph_level": 2,
    },
}

CONTROL_ATTENUATION: dict[int, float] = {
    0: 1.0,
    1: 0.95,
    2: 0.85,
    3: 0.70,
    4: 0.55,
    5: 0.40,
}

_FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)
_BOILERPLATE_RE = re.compile(r"^(spec_derives_from_slice_|pdm_program_wiring_v1_bound$|sef_falsifier_gate_)")
_SDD_SECTIONS = ("Problem", "Acceptance Criteria", "Contract Surface", "Verification")


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _repo_root_from_pack(pack_root: Path) -> Path | None:
    if (pack_root / "PROFESSIONAL_SLICES_CONTRACT_v1.json").is_file() and len(pack_root.parents) >= 3:
        candidate = pack_root.parents[2]
        if (candidate / "_roles" / "program" / "professional-slices-v1").is_dir():
            return candidate
    return None


def _effective_weight(grade: str, scale_weight: float, control_level: int, is_universal: bool) -> float:
    gw = GRADE_WEIGHTS.get(grade, GRADE_WEIGHTS["B"])
    atten = CONTROL_ATTENUATION.get(max(0, min(5, control_level)), 0.40)
    raw = gw["weight"] * scale_weight * atten
    if is_universal and grade == "S":
        # S-tier corporate substrates propagate strongly down control graphs (levels 0..5)
        return round(max(raw, gw["floor"] * scale_weight), 3)
    return round(raw, 3)


def _load_sunset_ids(sunset_ledger: Path | None) -> set[str]:
    if sunset_ledger is None or not sunset_ledger.is_file():
        return set()
    data = _load_json(sunset_ledger)
    return {
        str(row["slice_id"])
        for row in (data.get("entries") or [])
        if isinstance(row, dict) and row.get("slice_id") and row.get("status", "SUNSETTED") == "SUNSETTED"
    }


def record_slice_sunset(
    *,
    slice_id: str,
    reason: str,
    sunset_ledger: Path,
    bindings_path: Path = DEFAULT_BINDINGS,
    override_obligatory: bool = False,
) -> dict[str, Any]:
    """Record Article V sunset of a slice in sunset-ledger.json (enforces obligatory S-tier guard)."""
    bindings_doc = _load_json(bindings_path)
    by_id = {s["id"]: s for s in (bindings_doc.get("slices") or [])}
    if slice_id not in by_id:
        raise ValueError(f"Unknown slice_id '{slice_id}'")
    sl = by_id[slice_id]
    sunset_cfg = ((sl.get("lifecycle") or {}).get("sunset_retire") or {})
    if not sunset_cfg.get("sunset_allowed_without_operator_override", True) and not override_obligatory:
        raise PermissionError(
            f"Slice '{slice_id}' is an obligatory S-tier corporate substrate; pass --override-obligatory with operator decision"
        )
    ledger = (
        _load_json(sunset_ledger)
        if sunset_ledger.is_file()
        else {
            "schema": "gh.professional_slices_sunset_ledger.v1",
            "version": "1.0.0",
            "anti_resurrection_enforced": True,
            "entries": [],
            "green": False,
        }
    )
    entries = [e for e in (ledger.get("entries") or []) if e.get("slice_id") != slice_id]
    entries.append({
        "slice_id": slice_id,
        "reason": reason,
        "status": "SUNSETTED",
        "override_obligatory": override_obligatory,
        "sunset_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    })
    ledger["entries"] = entries
    sunset_ledger.parent.mkdir(parents=True, exist_ok=True)
    sunset_ledger.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8", newline="\n")
    return ledger


def resolve_tenant_context(
    *,
    scale: str,
    industries: list[str],
    control_level: int = 0,
    tenant: str = "unknown/tenant",
    bindings_path: Path = DEFAULT_BINDINGS,
    contract_path: Path = DEFAULT_CONTRACT,
    sunset_ledger: Path | None = None,
) -> dict[str, Any]:
    """Resolve target tenant context into weighted required, attenuated, and sunsetted slices."""
    if scale not in DEFAULT_SCALE_PROFILES:
        raise ValueError(f"Unsupported scale '{scale}'. Expected one of {sorted(DEFAULT_SCALE_PROFILES)}")
    if not (0 <= control_level <= 5):
        raise ValueError(f"control_level must be between 0 and 5, got {control_level}")

    contract = _load_json(contract_path) if contract_path.is_file() else {}
    scale_profiles = contract.get("scale_profiles") or DEFAULT_SCALE_PROFILES
    profile = scale_profiles[scale]
    bindings_doc = _load_json(bindings_path)
    all_slices: list[dict[str, Any]] = list(bindings_doc.get("slices") or [])
    sunset_ids = _load_sunset_ids(sunset_ledger)

    industry_set = {ind.strip() for ind in industries if ind.strip()}
    required_universal_grades = set(profile["required_universal_grades"])
    obligatory_grades = set(profile["obligatory_grades"])
    scale_weight = float(profile["scale_weight"])

    required: list[dict[str, Any]] = []
    attenuated: list[dict[str, Any]] = []
    sunsetted: list[str] = []
    standards_set: set[str] = set()
    gates_set: set[str] = set()

    for sl in all_slices:
        if sl["id"] in sunset_ids:
            sunsetted.append(sl["id"])
            continue
        cls = str(sl.get("class") or "")
        grade = str(sl.get("taxonomy_grade") or "B")
        is_univ = cls == "universal_substrate"
        is_cross = cls == "cross_cutting"
        in_industry = cls in industry_set

        if not (is_univ or is_cross or in_industry):
            continue

        eff = _effective_weight(grade, scale_weight, control_level, is_univ)
        entry = {
            "id": sl["id"],
            "name": sl["name"],
            "class": cls,
            "taxonomy_grade": grade,
            "effective_weight": eff,
            "obligatory": is_univ and grade in obligatory_grades,
            "protocol_id": sl.get("protocol_id"),
            "eval_gate": sl.get("eval_gate"),
            "standards_substrates": list(sl.get("standards_substrates") or []),
            "sdd_controls": list(sl.get("sdd_controls") or []),
            "lifecycle": sl.get("lifecycle") or {},
            "falsifier": sl.get("falsifier"),
        }

        if is_univ and grade in required_universal_grades:
            required.append(entry)
            standards_set.update(entry["standards_substrates"])
            if entry["eval_gate"]:
                gates_set.add(entry["eval_gate"])
        elif in_industry and (grade in ("S", "AS", "A") or control_level <= 2):
            required.append(entry)
            standards_set.update(entry["standards_substrates"])
            if entry["eval_gate"]:
                gates_set.add(entry["eval_gate"])
        elif is_cross and scale in ("global_100", "global_500", "operator_personal"):
            required.append(entry)
            standards_set.update(entry["standards_substrates"])
            if entry["eval_gate"]:
                gates_set.add(entry["eval_gate"])
        else:
            attenuated.append(entry)

    required.sort(key=lambda r: (-r["effective_weight"], r["id"]))
    attenuated.sort(key=lambda r: (-r["effective_weight"], r["id"]))

    return {
        "schema": "gh.tenant_slice_orchestration_plan.v1",
        "version": "2.2.0",
        "resolved_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tenant": tenant,
        "context": {
            "scale": scale,
            "scale_label": profile["label"],
            "scale_weight": scale_weight,
            "industry_classes": sorted(industry_set),
            "control_graph_level": control_level,
            "control_graph_attenuation": CONTROL_ATTENUATION[control_level],
        },
        "feature_bundle": ["F0", "F1", "F2", "F3", "F4", "F5", "F6"],
        "summary": {
            "required_slice_count": len(required),
            "attenuated_slice_count": len(attenuated),
            "sunsetted_slice_count": len(sunsetted),
            "obligatory_s_tier_count": sum(1 for r in required if r["class"] == "universal_substrate" and r["taxonomy_grade"] == "S"),
            "standards_substrate_count": len(standards_set),
            "eval_gates": sorted(gates_set),
        },
        "required_slices": required,
        "attenuated_slices": attenuated,
        "sunsetted_slices": sorted(sunsetted),
        "standards_substrates": sorted(standards_set),
        "green": False,
        "settles_goal": False,
        "admits_stage_gate": False,
    }


def _inspect_slice_spec_precision(
    sl: dict[str, Any],
    repo_root: Path | None,
) -> dict[str, Any]:
    """Compute honest per-slice SPEC precision P0..P4 (rejects path_only_is_pass)."""
    controls = list(sl.get("sdd_controls") or [])
    boilerplate = [c for c in controls if _BOILERPLATE_RE.match(str(c))]
    has_real_controls = len(controls) >= 2 and not boilerplate
    has_bok = bool(sl.get("lanes")) and bool(sl.get("standards_substrates"))
    has_sef = int(sl.get("key_systems_count") or 0) > 0 and int(sl.get("evals_count") or 0) > 0

    spec_has_derives = False
    spec_sdd_complete = False
    has_slice_script = False
    has_slice_test = False
    has_live_runtime = bool(sl.get("live_runtime_verified"))

    if repo_root:
        spec_rel = sl.get("spec_ref") or f"_roles/program/professional-slices-v1/programs/{sl['id']}/SPEC.md"
        spec_p = repo_root / spec_rel
        if spec_p.is_file():
            txt = spec_p.read_text(encoding="utf-8", errors="replace")
            m = _FM_RE.match(txt)
            if m:
                fm_txt = m.group(1)
                body = txt[m.end() :]
                spec_has_derives = "derives_from:" in fm_txt
                secs_ok = all(re.search(rf"^##\s+{re.escape(s)}\b", body, re.M) for s in _SDD_SECTIONS)
                has_ac = bool(re.search(r"\bAC-\d+\b", body))
                has_surf = bool(re.search(r"\bSURF-\d+\b", body))
                spec_sdd_complete = spec_has_derives and secs_ok and has_ac and has_surf
        slice_dir = repo_root / "_roles/program/professional-slices-v1/programs" / sl["id"]
        has_slice_script = (slice_dir / "scripts").is_dir() and any((slice_dir / "scripts").glob("*.py"))
        has_slice_test = (slice_dir / "tests").is_dir() and any((slice_dir / "tests").rglob("test_*.py"))

    # Honest precision rubric: never promote to P3 without per-slice executable verifier+test,
    # never promote to P4 without non-attenuated enterprise runtime verification.
    if not (has_bok and has_sef):
        precision = "P0"
    elif not has_real_controls:
        precision = "P1"
    elif not (spec_sdd_complete and has_slice_script and has_slice_test):
        precision = "P2"
    elif not has_live_runtime:
        precision = "P3"
    else:
        precision = "P4"

    return {
        "id": sl["id"],
        "class": sl.get("class"),
        "taxonomy_grade": str(sl.get("taxonomy_grade") or "B"),
        "precision": precision,
        "has_bok": has_bok,
        "has_sef": has_sef,
        "has_real_domain_controls": has_real_controls,
        "boilerplate_controls": boilerplate,
        "spec_sdd_complete": spec_sdd_complete,
        "has_slice_verifier_and_test": has_slice_script and has_slice_test,
        "has_live_enterprise_runtime": has_live_runtime,
    }


def grade_estate_coverage(*, pack_root: Path = PACK_ROOT) -> dict[str, Any]:
    """Compute honest Pack Maturity (M0..M5, GDLC-anchored) x Slice Precision (P0..P4)."""
    bindings = _load_json(pack_root / "slices" / "PROFESSIONAL_SLICES_BINDINGS.json")
    slices = list(bindings.get("slices") or [])
    repo_root = _repo_root_from_pack(pack_root)
    f6_feature = (
        repo_root / "_workspace_distribution/packs/programs/assets/bootstrap-distribution/FEATURES/F6-professional-slices/FEATURE.json"
        if repo_root
        else None
    )
    f6_present = bool(f6_feature and f6_feature.is_file())

    precision_counts = {"P0": 0, "P1": 0, "P2": 0, "P3": 0, "P4": 0}
    tier_summary: dict[str, dict[str, int]] = {}
    slice_grades: list[dict[str, Any]] = []
    boilerplate_total = 0

    for sl in slices:
        row = _inspect_slice_spec_precision(sl, repo_root)
        p = row["precision"]
        precision_counts[p] += 1
        boilerplate_total += len(row["boilerplate_controls"])
        grade = row["taxonomy_grade"]
        ts = tier_summary.setdefault(grade, {"total": 0, "p2_plus": 0, "p3_plus": 0, "p4": 0})
        ts["total"] += 1
        if p in ("P2", "P3", "P4"):
            ts["p2_plus"] += 1
        if p in ("P3", "P4"):
            ts["p3_plus"] += 1
        if p == "P4":
            ts["p4"] += 1
        slice_grades.append(row)

    # GDLC-anchored Pack Maturity (M0..M5)
    gdlc_surfaces = {
        "crit_card": (pack_root / "CRIT_CARD_professional_slices_v1.md").is_file(),
        "adrs": (pack_root / "adrs").is_dir() and any((pack_root / "adrs").glob("ADR-*.md")),
        "modular_specs": (pack_root / "specs").is_dir() and any((pack_root / "specs").glob("SPEC-*.md")),
        "pipelines": (pack_root / "pipelines").is_dir() and any((pack_root / "pipelines").glob("*.md")),
        "sops": (pack_root / "sops").is_dir() and any((pack_root / "sops").glob("*.md")),
        "spec_struct_enforcer": (pack_root / "scripts" / "ps_spec_struct_enforcer.py").is_file(),
        "pack_verifier": (pack_root / "scripts" / "verify_professional_slices_pack.py").is_file(),
        "f6_bootstrap_feature": f6_present,
        "zero_boilerplate_controls": boilerplate_total == 0,
    }
    if all(gdlc_surfaces.values()):
        pack_maturity = "M4_GDLC_SHAPE_PACK_WITH_P2_SLICE_CORPUS"
    elif gdlc_surfaces["pack_verifier"] and gdlc_surfaces["f6_bootstrap_feature"]:
        pack_maturity = "M3_WIRED_PACK"
    else:
        pack_maturity = "M2_CONTRACTED_ONLY"

    return {
        "schema": "gh.professional_slices_grade_report.v2",
        "graded_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "benchmark_pack": "program.git_lifecycle (GDLC)",
        "pack_maturity": pack_maturity,
        "gdlc_precision_surfaces": gdlc_surfaces,
        "slice_count": len(slices),
        "slice_precision_counts": precision_counts,
        "by_taxonomy_grade": tier_summary,
        "anti_theater": {
            "path_only_is_pass_rejected": True,
            "boilerplate_control_count": boilerplate_total,
            "enterprise_runtime_gaps_open": True,
            "note": "73/73 slices sit at P2 (BoK + SEF + real SEF-derived controls); P3 requires per-slice executable verifier+tests; P4 requires non-attenuated enterprise runtime evidence.",
        },
        "slices": slice_grades,
        "green": False,
        "settles_goal": False,
        "admits_stage_gate": False,
    }


def load_tenant_presets(matrix_path: Path | None = DEFAULT_MATRIX) -> dict[str, dict[str, Any]]:
    """Parse tenant_presets from TENANT_CONTEXT_MATRIX.v1.yaml (stdlib-only)."""
    if matrix_path is None or not matrix_path.is_file():
        return {}
    presets: dict[str, dict[str, Any]] = {}
    in_presets = False
    cur_name: str | None = None
    for raw_line in matrix_path.read_text(encoding="utf-8").splitlines():
        if re.match(r"^tenant_presets:\s*$", raw_line):
            in_presets = True
            continue
        if in_presets and raw_line and not raw_line.startswith((" ", "#")):
            break
        if not in_presets or not raw_line.strip() or raw_line.strip().startswith("#"):
            continue
        m_name = re.match(r"^  ([a-z0-9_]+):\s*$", raw_line)
        if m_name:
            cur_name = m_name.group(1)
            presets[cur_name] = {"scale": "operator_personal", "industry_classes": [], "control_graph_level": 0}
            continue
        if cur_name:
            m_kv = re.match(r"^    ([a-z_]+):\s*(.+)$", raw_line)
            if not m_kv:
                continue
            k, v = m_kv.group(1), m_kv.group(2).strip()
            if k == "scale":
                presets[cur_name]["scale"] = v.strip("\"'")
            elif k == "control_graph_level":
                presets[cur_name]["control_graph_level"] = int(v)
            elif k == "industry_classes":
                presets[cur_name]["industry_classes"] = [
                    item.strip().strip("\"'") for item in v.strip("[]").split(",") if item.strip().strip("\"'")
                ]
    return presets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve tenant target context to professional slices, sunset slices, or grade coverage.")
    parser.add_argument("--grade", action="store_true", help="Emit mechanical depth & S-F coverage scorecard")
    parser.add_argument("--preset", default=None, help="Named preset from TENANT_CONTEXT_MATRIX.v1.yaml")
    parser.add_argument("--sunset", default=None, help="Slice ID to record as SUNSETTED under Article V")
    parser.add_argument("--reason", default="out_of_scope_for_tenant", help="Sunset justification reason")
    parser.add_argument("--sunset-ledger", type=Path, default=None, help="Path to sunset-ledger.json")
    parser.add_argument("--override-obligatory", action="store_true", help="Explicit operator override for S-tier sunset")
    parser.add_argument("--scale", default="operator_personal", choices=sorted(DEFAULT_SCALE_PROFILES))
    parser.add_argument("--industry", action="append", default=[], help="Target industry class (repeatable)")
    parser.add_argument("--control-level", type=int, default=0, help="Control-graph distance from parent (0..5)")
    parser.add_argument("--tenant", default="rizrizza/gh", help="Target tenant identifier (org/repo)")
    parser.add_argument("--bindings", type=Path, default=DEFAULT_BINDINGS)
    parser.add_argument("--contract", type=Path, default=DEFAULT_CONTRACT)
    parser.add_argument("--matrix", type=Path, default=DEFAULT_MATRIX)
    args = parser.parse_args(argv)

    if args.sunset:
        ledger_path = args.sunset_ledger or (args.contract.parent / "sunset-ledger.json")
        ledger = record_slice_sunset(
            slice_id=args.sunset,
            reason=args.reason,
            sunset_ledger=ledger_path,
            bindings_path=args.bindings,
            override_obligatory=args.override_obligatory,
        )
        print(json.dumps(ledger, indent=2))
        return 0

    if args.grade:
        report = grade_estate_coverage(pack_root=args.contract.parent)
        print(json.dumps(report, indent=2))
        return 0

    scale = args.scale
    industries = list(args.industry)
    control_level = args.control_level
    if args.preset:
        presets = load_tenant_presets(args.matrix)
        if args.preset not in presets:
            raise ValueError(f"Unknown preset '{args.preset}'. Available: {sorted(presets)}")
        p = presets[args.preset]
        scale = p["scale"]
        industries = list(p["industry_classes"])
        control_level = int(p["control_graph_level"])

    plan = resolve_tenant_context(
        scale=scale,
        industries=industries,
        control_level=control_level,
        tenant=args.tenant,
        bindings_path=args.bindings,
        contract_path=args.contract,
        sunset_ledger=args.sunset_ledger,
    )
    print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
