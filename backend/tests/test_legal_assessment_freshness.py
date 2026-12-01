"""Staleness propagation from dependency events."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.legal.assessment import (
    DependencyEvent,
    ReviewRecord,
    assessment_content_hash,
    propagate_staleness,
)
from app.legal.assessment.models import Option, Summary
from tests.legal_assessment_helpers import (
    NOW,
    assessment,
    doc_cite,
    finding,
    issue,
    legal_cite,
)


def multi():
    return assessment(
        findings=[
            finding("F1", legal_refs=[legal_cite("a1")]),
            finding("F2", issue="i2", legal_refs=[legal_cite("a2")], depends_on_findings=["F1"]),
            finding(
                "F3",
                issue="i3",
                claim_kind="application",
                legal_refs=[legal_cite("a3")],
                document_refs=[doc_cite()],
                fact_ids=["f1"],
            ),
            finding("F4", issue="i4", legal_refs=[legal_cite("a4")]),
        ],
        issues=[issue("i1"), issue("i2"), issue("i3"), issue("i4")],
        summary=Summary(text="s", finding_ids=["F1", "F4"]),
        options=[
            Option(id="o1", text="x", finding_ids=["F2"]),
            Option(id="o2", text="y", finding_ids=["F4"]),
        ],
    )


@pytest.mark.parametrize(
    ("event", "direct", "action"),
    [
        (
            DependencyEvent("source_withdrawn", "s1"),
            {"F1", "F2", "F3", "F4"},
            "purge_and_recompute_evidence_gap",
        ),
        (
            DependencyEvent("span_mismatch", "a1"),
            {"F1", "F2"},
            "reject_citation_refetch_revalidate",
        ),
        (
            DependencyEvent("newer_version", "v1", same_words=True),
            {"F1", "F2", "F3", "F4"},
            "fetch_replacement_and_reassess",
        ),
        (
            DependencyEvent("document_version_superseded", "dv1"),
            {"F3"},
            "reextract_and_reassess_reading",
        ),
        (DependencyEvent("fact_corrected", "f1"), {"F3"}, "reconfirm_fact_and_reassess"),
    ],
)
def test_event_hits_and_transitive_dependants(event, direct, action):
    report = propagate_staleness(multi(), [event])
    assert set(report.stale_findings) == direct
    assert report.overall_action == action
    assert report.any_stale


def test_transitive_dependant_names_its_cause():
    report = propagate_staleness(multi(), [DependencyEvent("span_mismatch", "a1")])
    assert report.stale_findings["F2"][0].via_finding == "F1"
    assert report.stale_findings["F1"][0].via_finding is None
    assert set(report.stale_issue_ids) == {"i1", "i2"}
    assert report.stale_option_ids == ("o1",)
    assert report.summary_stale  # summary cites F1
    assert report.stop_pending_actions


def test_unrelated_event_changes_nothing():
    report = propagate_staleness(multi(), [DependencyEvent("span_mismatch", "unrelated")])
    assert not report.any_stale
    assert report.overall_action is None
    assert not report.stop_pending_actions


def test_fact_correction_does_not_stop_pending_actions_but_reassesses():
    report = propagate_staleness(multi(), [DependencyEvent("fact_corrected", "f1")])
    assert set(report.stale_findings) == {"F3"}
    assert report.overall_action == "reconfirm_fact_and_reassess"
    assert report.stop_pending_actions is False  # prior action intents re-gate on revision


def test_policy_revoked_makes_everything_stale_and_stops_actions():
    a = multi()
    report = propagate_staleness(a, [DependencyEvent("policy_revoked", "pol1")])
    assert report.overall_action == "stop_and_reassess_under_policy"
    assert report.stop_pending_actions and report.summary_stale
    receipt_event = propagate_staleness(a, [DependencyEvent("policy_revoked", "adm1")])
    assert receipt_event.stop_pending_actions
    other = propagate_staleness(a, [DependencyEvent("policy_revoked", "other-policy")])
    assert not other.stop_pending_actions


def test_overall_action_picks_most_restrictive():
    report = propagate_staleness(
        multi(),
        [DependencyEvent("fact_corrected", "f1"), DependencyEvent("source_withdrawn", "s1")],
    )
    assert report.overall_action == "purge_and_recompute_evidence_gap"
    assert set(report.required_actions) == {
        "purge_and_recompute_evidence_gap",
        "reconfirm_fact_and_reassess",
    }


@pytest.mark.scenario("RDA07")
def test_lawyer_review_never_keeps_stale_conclusion_alive():
    a = multi()
    review = ReviewRecord(
        required_permission="review",
        assigned_professional="p1",
        content_hash=assessment_content_hash(a),
        recipient="client",
        approved_at=NOW,
        expires_at=NOW + timedelta(days=1),
    )
    reviewed = a.model_copy(update={"review": review, "attribution": "human_reviewed_exact"})
    report = propagate_staleness(reviewed, [DependencyEvent("newer_version", "v1")])
    assert report.review_invalidated
    assert set(report.stale_findings) == {"F1", "F2", "F3", "F4"}
    untouched = propagate_staleness(reviewed, [DependencyEvent("span_mismatch", "unrelated")])
    assert not untouched.review_invalidated


@pytest.mark.scenario("RDA06")
def test_newer_version_with_same_words_is_still_stale():
    report = propagate_staleness(
        assessment(), [DependencyEvent("newer_version", "v1", same_words=True)]
    )
    assert set(report.stale_findings) == {"F1"}
