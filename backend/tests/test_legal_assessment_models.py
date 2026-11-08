"""Strict model + canonical hash tests."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.legal.assessment import (
    Assessment,
    ReviewRecord,
    assessment_content_hash,
    canonical_hash,
    canonical_json,
)
from app.legal.assessment.models import Freshness
from tests.legal_assessment_helpers import (
    NOW,
    assessment,
    doc_cite,
    finding,
    lawyer_cite,
    legal_cite,
)


def test_schema_version_fixed_and_extra_forbidden():
    a = assessment()
    assert a.schema_version == "legal-assessment-2"
    data = a.model_dump(mode="json")
    with pytest.raises(ValidationError):
        Assessment.model_validate({**data, "surprise": 1})
    with pytest.raises(ValidationError):
        Assessment.model_validate({**data, "schema_version": "legal-assessment-1"})
    bad = json.loads(a.model_dump_json())
    bad["findings"][0]["mystery"] = True
    with pytest.raises(ValidationError):
        Assessment.model_validate_json(json.dumps(bad))


def test_enums_are_closed():
    data = assessment().model_dump(mode="json")
    for key, value in [("outcome", "safe_to_sign"), ("attribution", "ai_checked")]:
        with pytest.raises(ValidationError):
            Assessment.model_validate({**data, key: value})
    f = finding().model_dump(mode="json")
    with pytest.raises(ValidationError):
        type(finding()).model_validate({**f, "claim_kind": "opinion"})


def test_citation_union_discriminates_on_provider():
    a = assessment(findings=[finding(legal_refs=[legal_cite(), lawyer_cite()])])
    refs = a.findings[0].legal_refs
    assert [r.provider for r in refs] == ["open_alvary", "lawyer_added"]
    round_trip = Assessment.model_validate_json(a.model_dump_json())
    assert round_trip == a
    data = json.loads(a.model_dump_json())
    data["findings"][0]["legal_refs"][0]["provider"] = "private_document"
    with pytest.raises(ValidationError):
        Assessment.model_validate_json(json.dumps(data))
    # An Open Alvary citation cannot omit corpus ids, and lawyer_added needs a receipt.
    data = json.loads(a.model_dump_json())
    del data["findings"][0]["legal_refs"][0]["span_hash"]
    with pytest.raises(ValidationError):
        Assessment.model_validate_json(json.dumps(data))
    data = json.loads(a.model_dump_json())
    del data["findings"][0]["legal_refs"][1]["verification_receipt_id"]
    with pytest.raises(ValidationError):
        Assessment.model_validate_json(json.dumps(data))
    # Document citations are not legal citations.
    with pytest.raises(ValidationError):
        finding(legal_refs=[doc_cite()])


def test_naive_datetimes_rejected():
    with pytest.raises(ValidationError):
        Freshness(assessed_at=NOW.replace(tzinfo=None))


def test_canonical_json_is_stable():
    assert canonical_json({"b": 1, "a": [1, {"d": 1, "c": 2}]}) == '{"a":[1,{"c":2,"d":1}],"b":1}'
    assert canonical_hash({"a": 1, "b": 2}) == canonical_hash({"b": 2, "a": 1})
    assert canonical_hash({"a": 1}) != canonical_hash({"a": 2})
    assert canonical_json({"k": "é"}) == '{"k":"é"}'
    with pytest.raises(ValueError, match="Out of range"):
        canonical_json({"x": float("nan")})


def test_content_hash_stable_across_roundtrip_and_construction_order():
    a = assessment()
    h = assessment_content_hash(a)
    assert len(h) == 64
    assert Assessment.model_validate_json(a.model_dump_json()).content_hash() == h
    assert assessment().content_hash() == h
    shuffled = json.loads(a.model_dump_json())
    shuffled = dict(reversed(list(shuffled.items())))
    assert Assessment.model_validate_json(json.dumps(shuffled)).content_hash() == h


def test_content_hash_sensitive_to_substance_not_to_review_or_freshness():
    a = assessment()
    h = assessment_content_hash(a)
    changed = assessment(findings=[finding(statement="Termination needs oral notice.")])
    assert assessment_content_hash(changed) != h
    assert assessment_content_hash(a.model_copy(update={"revision": 2})) != h
    cite = legal_cite()
    assert (
        assessment_content_hash(
            assessment(findings=[finding(legal_refs=[cite.model_copy(update={"span_hash": "z"})])])
        )
        != h
    )
    review = ReviewRecord(
        required_permission="review",
        assigned_professional="p1",
        content_hash=h,
        recipient="client",
        approved_at=NOW,
        expires_at=NOW + timedelta(days=1),
    )
    decorated = a.model_copy(
        update={
            "review": review,
            "attribution": "human_reviewed_exact",
            "freshness": Freshness(assessed_at=NOW + timedelta(hours=3)),
        }
    )
    assert assessment_content_hash(decorated) == h


def test_content_hash_ignores_derived_release_state():
    a = assessment()
    h = assessment_content_hash(a)
    assert assessment_content_hash(a.model_copy(update={"outcome": "lawyer_review"})) == h
