"""Explicit legacy migration: never auto-verify, never guess a reading."""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest

from app.legal.assessment import (
    MigrationError,
    migrate_to_v2,
    validate_and_recompute,
)
from tests.legal_assessment_helpers import NOW, evidence

LEGACY = {
    "schema_version": "legal-assessment-1",
    "id": "old-1",
    "matter_id": "m1",
    "task_id": "t1",
    "goal": "end it",
    "revision": 3,
    "status": "supported",
    "summary": "You can terminate.",
    "findings": [
        {
            "id": "lf1",
            "issue_id": "iss",
            "claim_kind": "legal_rule",
            "statement": "30 days notice.",
            "citations": [{"source_id": "s1", "quote": "30 days", "verified": True}],
        },
        {"id": "lf2", "statement": "Odd", "claim_kind": "mystery"},
    ],
    "citations": [{"url": "https://example.test/law", "verified": True}],
    "review": {"approved_by": "lawyer", "hash": "abc"},
    "selected_reading": "rv-guess",
}


def test_migration_never_verifies_legacy_evidence():
    a = migrate_to_v2(copy.deepcopy(LEGACY), now=NOW)
    assert a.schema_version == "legal-assessment-2"
    assert a.migration is not None
    assert a.migration.requires_reverification is True
    assert a.migration.unverified_legacy_evidence == 2
    assert {e.state for e in a.legacy_evidence} == {"unverified_legacy"}
    assert all(f.legal_refs == [] and f.document_refs == [] for f in a.findings)
    assert all(f.legacy_unverified for f in a.findings)
    assert a.outcome == "evidence_gap"
    assert a.summary.status == "withheld"
    # The legacy claim "verified": True is preserved only as raw data.
    assert "verified" in a.legacy_evidence[0].raw_json


def test_migration_does_not_guess_reading_or_carry_review():
    a = migrate_to_v2(copy.deepcopy(LEGACY), now=NOW)
    assert a.selected_readings == [] and a.selected_document_versions == []
    assert a.contract_set_ref is None
    assert a.migration is not None and a.migration.reading_selection == "not_selected"
    assert a.review is None and a.attribution == "automated_under_policy"
    assert a.migration.dropped_review is True
    assert a.revision == 4


def test_unknown_claim_kind_not_upgraded_to_a_permissive_kind():
    a = migrate_to_v2(copy.deepcopy(LEGACY), now=NOW)
    odd = next(f for f in a.findings if f.id == "lf2")
    assert odd.claim_kind == "service_information"
    assert odd.legacy_unverified  # validators still withhold it


def test_migrated_assessment_cannot_validate_to_answer():
    a = migrate_to_v2(copy.deepcopy(LEGACY), now=NOW)
    r = validate_and_recompute(a, evidence(), now=NOW)
    assert r.assessment.outcome == "evidence_gap"
    assert r.assessment.findings == []
    assert {v.code for v in r.violations} >= {"unverified_legacy_evidence"}
    assert r.assessment.summary.status == "withheld"


def test_version_zero_and_missing_fields_tolerated():
    a = migrate_to_v2({"findings": "oops", "citations": "oops"}, now=NOW)
    assert a.migration is not None and a.migration.from_version == "legal-assessment-0"
    assert a.assessment_id == "legacy-unknown"
    assert a.outcome == "evidence_gap"
    assert [c.outcome for c in a.coverage] == ["evidence_gap"]


def test_migration_rejects_v2_unknown_and_naive_now():
    with pytest.raises(MigrationError, match="already"):
        migrate_to_v2({"schema_version": "legal-assessment-2"}, now=NOW)
    with pytest.raises(MigrationError, match="unsupported"):
        migrate_to_v2({"schema_version": "legal-assessment-9"}, now=NOW)
    with pytest.raises(MigrationError, match="timezone"):
        migrate_to_v2({}, now=NOW.replace(tzinfo=None))


def test_migration_is_deterministic_and_non_mutating():
    original = copy.deepcopy(LEGACY)
    a = migrate_to_v2(LEGACY, now=NOW)
    assert LEGACY == original
    b = migrate_to_v2(copy.deepcopy(LEGACY), now=NOW)
    assert a.content_hash() == b.content_hash()
    c = migrate_to_v2({**LEGACY, "goal": "other"}, now=NOW + timedelta(seconds=1))
    assert c.migration is not None and a.migration is not None
    assert c.migration.legacy_payload_hash != a.migration.legacy_payload_hash
