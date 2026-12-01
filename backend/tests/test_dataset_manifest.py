"""Unit tests for the DatasetManifest and ExposureLog validator (roadmap task 3.1)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

_SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts" / "validate_dataset_manifest.py"
_SPEC = importlib.util.spec_from_file_location("validate_dataset_manifest", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)


def _valid_frozen_manifest() -> dict[str, Any]:
    legal_cases: list[dict[str, str]] = []
    for bucket, count in _MOD.LEGAL_BUCKETS.items():
        for i in range(count):
            legal_cases.append(
                {
                    "case_id": f"legal-{bucket}-{i}",
                    "family": f"fam-legal-{bucket}-{i}",
                    "bucket": bucket,
                }
            )
    scenario_cases: list[dict[str, str]] = []
    for grp, count in _MOD.SCENARIO_GROUPS.items():
        for i in range(count):
            scenario_cases.append(
                {"case_id": f"scen-{grp}-{i}", "family": f"fam-scen-{grp}-{i}", "group": grp}
            )
    cat_cases = [
        {"case_id": f"cat-lease-{i}", "family": f"fam-cat-lease-{i}"} for i in range(30)
    ]
    return {
        "schema": "recourse-dataset-manifest-v1",
        "status": "frozen",
        "topic": "residential_tenancy",
        "jurisdiction": "NG-LA",
        "source_set": ["open_alvary:ng-la-tenancy-2011"],
        "thresholds": {"fixed_before_tuning": True, "min_pass_rate": 0.95},
        "reviewers": [{"name": "Reviewer A", "qualification": "BL, Lagos"}],
        "datasets": [
            {
                "id": "ds-legal-60",
                "kind": "legal_60",
                "purpose": "frozen_release",
                "sha256": "a" * 64,
                "cases": legal_cases,
            },
            {
                "id": "ds-scenarios-24",
                "kind": "scenarios_24",
                "purpose": "frozen_release",
                "sha256": "b" * 64,
                "cases": scenario_cases,
            },
            {
                "id": "ds-cat-lease",
                "kind": "category_fixtures",
                "category": "residential_tenancy",
                "purpose": "frozen_release",
                "sha256": "c" * 64,
                "cases": cat_cases,
            },
        ],
        "exposure": [],
    }


def test_valid_frozen_manifest_passes() -> None:
    errors, warnings = _MOD.validate_manifest(_valid_frozen_manifest())
    assert errors == []
    assert warnings == []


def test_rejects_fixture_family_reused_across_purposes() -> None:
    m = _valid_frozen_manifest()
    m["datasets"].append(
        {
            "id": "ds-dev",
            "kind": "dev",
            "purpose": "development",
            "cases": [{"case_id": "dev-1", "family": "fam-legal-supported-0"}],
        }
    )
    errors, _ = _MOD.validate_manifest(m)
    assert any("fam-legal-supported-0" in e for e in errors)


def test_exposure_flags_seen_frozen_case_for_exclusion() -> None:
    m = _valid_frozen_manifest()
    m["exposure"].append(
        {
            "case_id": "legal-supported-0",
            "seen_at": "2026-12-02T00:00:00Z",
            "by": "engineer",
            "reason": "debugging",
        }
    )
    errors, warnings = _MOD.validate_manifest(m)
    assert errors == []
    assert any("legal-supported-0" in w and "excluded" in w for w in warnings)


def test_rejects_short_legal_buckets_and_category_fixtures() -> None:
    m = _valid_frozen_manifest()
    m["datasets"][0]["cases"].pop()
    m["datasets"][2]["cases"].pop()
    errors, _ = _MOD.validate_manifest(m)
    assert any("handoff_failure" in e for e in errors)
    assert any("minimum is 30" in e for e in errors)
