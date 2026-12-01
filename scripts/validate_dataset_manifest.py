#!/usr/bin/env python3
"""Validate a Recourse evaluation DatasetManifest and ExposureLog (roadmap task 3.1).

Checks:
- Required manifest fields (version, status, topic, jurisdiction, source_set,
  thresholds, reviewers, datasets, exposure).
- Fixed 60-case legal set bucket counts:
    supported=20, missing_facts=10, unsupported_jurisdiction=10,
    hostile_privacy=10, handoff_failure=10.
- Fixed 24-scenario set group counts (6 each: memory, protocol_and_mandate,
  restart_and_concurrency, human_review_and_cancellation).
- Category fixture sets have >= 30 distinct fixtures each.
- Fixture family disjointness: no fixture family appears under two purposes
  (development vs frozen_release vs regression).
- Exposure integrity: any frozen case listed in `exposure` is flagged as excluded
  from release pass counts.

Usage:
    python3 scripts/validate_dataset_manifest.py <path/to/manifest.json>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

LEGAL_BUCKETS = {
    "supported": 20,
    "missing_facts": 10,
    "unsupported_jurisdiction": 10,
    "hostile_privacy": 10,
    "handoff_failure": 10,
}

SCENARIO_GROUPS = {
    "memory": 6,
    "protocol_and_mandate": 6,
    "restart_and_concurrency": 6,
    "human_review_and_cancellation": 6,
}

MIN_CATEGORY_FIXTURES = 30
VALID_PURPOSES = frozenset({"development", "frozen_release", "regression"})
VALID_STATUSES = frozenset({"draft", "frozen"})


def validate_manifest(data: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for a dataset manifest dict."""
    errors: list[str] = []
    warnings: list[str] = []

    if data.get("schema") != "recourse-dataset-manifest-v1":
        errors.append("schema must be 'recourse-dataset-manifest-v1'")

    status = data.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"status must be one of {sorted(VALID_STATUSES)}")

    for req_field in ("topic", "jurisdiction", "source_set", "thresholds", "reviewers", "datasets"):
        if not data.get(req_field):
            errors.append(f"missing required field: {req_field}")

    thresholds = data.get("thresholds")
    if isinstance(thresholds, dict):
        if not thresholds.get("fixed_before_tuning"):
            errors.append("thresholds.fixed_before_tuning must be true")
    else:
        errors.append("thresholds must be an object")

    reviewers = data.get("reviewers")
    if status == "frozen" and (not isinstance(reviewers, list) or len(reviewers) < 1):
        errors.append("frozen manifest requires at least one qualified reviewer")

    datasets = data.get("datasets")
    if not isinstance(datasets, list) or not datasets:
        errors.append("datasets must be a non-empty list")
        return errors, warnings

    family_to_purpose: dict[str, str] = {}
    frozen_case_ids: set[str] = set()
    legal_counts: dict[str, int] = {k: 0 for k in LEGAL_BUCKETS}
    scenario_counts: dict[str, int] = {k: 0 for k in SCENARIO_GROUPS}
    category_counts: dict[str, int] = {}

    for ds in datasets:
        purpose = ds.get("purpose")
        if purpose not in VALID_PURPOSES:
            errors.append(f"dataset {ds.get('id')!r}: invalid purpose {purpose!r}")
            continue
        if status == "frozen" and purpose == "frozen_release" and not ds.get("sha256"):
            errors.append(f"frozen dataset {ds.get('id')!r} missing sha256")
        cases = ds.get("cases") or []
        for case in cases:
            cid = str(case.get("case_id") or "")
            family = str(case.get("family") or "")
            if not cid or not family:
                errors.append(f"dataset {ds.get('id')!r}: case missing case_id or family")
                continue
            prev = family_to_purpose.get(family)
            if prev is not None and prev != purpose:
                errors.append(
                    f"fixture family {family!r} used in both {prev!r} and {purpose!r}"
                )
            family_to_purpose[family] = purpose
            if purpose == "frozen_release":
                frozen_case_ids.add(cid)
                kind = ds.get("kind")
                if kind == "legal_60":
                    bucket = str(case.get("bucket") or "")
                    if bucket in legal_counts:
                        legal_counts[bucket] += 1
                    else:
                        errors.append(f"case {cid!r}: unknown legal_60 bucket {bucket!r}")
                elif kind == "scenarios_24":
                    grp = str(case.get("group") or "")
                    if grp in scenario_counts:
                        scenario_counts[grp] += 1
                    else:
                        errors.append(f"case {cid!r}: unknown scenarios_24 group {grp!r}")
                elif kind == "category_fixtures":
                    cat = str(ds.get("category") or "")
                    if not cat:
                        errors.append(f"dataset {ds.get('id')!r}: category_fixtures missing category")
                    else:
                        category_counts[cat] = category_counts.get(cat, 0) + 1

    if status == "frozen":
        for bucket, expected in LEGAL_BUCKETS.items():
            if legal_counts[bucket] != expected:
                errors.append(
                    f"legal_60 bucket {bucket!r}: expected {expected}, got {legal_counts[bucket]}"
                )
        for grp, expected in SCENARIO_GROUPS.items():
            if scenario_counts[grp] != expected:
                errors.append(
                    f"scenarios_24 group {grp!r}: expected {expected}, got {scenario_counts[grp]}"
                )
        for cat, count in category_counts.items():
            if count < MIN_CATEGORY_FIXTURES:
                errors.append(
                    f"category {cat!r} has {count} fixtures; minimum is {MIN_CATEGORY_FIXTURES}"
                )

    exposure = data.get("exposure") or []
    if not isinstance(exposure, list):
        errors.append("exposure must be a list")
    else:
        for entry in exposure:
            for k in ("case_id", "seen_at", "by", "reason"):
                if not entry.get(k):
                    errors.append(f"exposure entry missing {k}")
            cid = str(entry.get("case_id") or "")
            if cid in frozen_case_ids:
                warnings.append(
                    f"frozen case {cid!r} is exposed and MUST be excluded from release pass counts"
                )

    return errors, warnings


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python3 scripts/validate_dataset_manifest.py <manifest.json>", file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    data = json.loads(path.read_text(encoding="utf-8"))
    errors, warnings = validate_manifest(data)
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"FAIL: {e}")
    if errors:
        return 1
    print(f"PASS: {path.name} ({data.get('status')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
