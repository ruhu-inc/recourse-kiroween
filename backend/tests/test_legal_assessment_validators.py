"""Pure validator tests: reference resolution, claim-kind rules, recompute,
partial-not-clearance, outcome precedence (docs/10 s5-6, docs/11 s6)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.legal.assessment import (
    ConfirmedFact,
    ReviewRecord,
    RightsFacts,
    assessment_content_hash,
    validate_and_recompute,
)
from app.legal.assessment.models import Option, Summary
from app.legal.assessment.validators import compute_top_outcome, has_clearance_language
from tests.legal_assessment_helpers import (
    NOW,
    assessment,
    doc_cite,
    doc_fact,
    evidence,
    finding,
    issue,
    lawyer_cite,
    lawyer_fact,
    legal_cite,
    legal_fact,
)


def run(a, ev=None, **kw):
    return validate_and_recompute(a, ev or evidence(), now=NOW, **kw)


def codes(result):
    return {v.code for v in result.violations}


def test_happy_path_is_idempotent_and_ok():
    first = run(assessment())
    assert first.assessment.outcome == "answer"
    assert first.removed_finding_ids == ()
    again = run(first.assessment)
    assert again.ok
    assert again.assessment == first.assessment


def test_declared_outcome_never_trusted():
    a = assessment(findings=[finding(legal_refs=[legal_cite("nope")])], outcome="answer")
    r = run(a)
    assert r.assessment.outcome == "evidence_gap"
    assert r.declared_outcome_mismatch
    assert "unresolved_legal_reference" in codes(r)


@pytest.mark.parametrize(
    ("cite_kw", "code"),
    [
        ({"anchor": "ghost"}, "unresolved_legal_reference"),
        ({"source_id": "other"}, "revision_mismatch"),
        ({"version_id": "v9"}, "revision_mismatch"),
        ({"span_hash": "tampered"}, "span_hash_mismatch"),
    ],
)
def test_legal_reference_resolution_and_hash(cite_kw, code):
    anchor = cite_kw.pop("anchor", "a1")
    r = run(assessment(findings=[finding(legal_refs=[legal_cite(anchor, **cite_kw)])]))
    assert code in codes(r)
    assert r.removed_finding_ids == ("F1",)


def test_quote_must_exist_at_byte_range():
    bad = legal_cite()
    wrong_text = bad.model_copy(update={"quote": "oral notice"})
    assert "quote_not_in_evidence" in codes(
        run(assessment(findings=[finding(legal_refs=[wrong_text])]))
    )
    shifted = bad.model_copy(
        update={"byte_start": bad.byte_start + 1, "byte_end": bad.byte_end + 1}
    )
    assert "quote_not_in_evidence" in codes(
        run(assessment(findings=[finding(legal_refs=[shifted])]))
    )
    beyond = bad.model_copy(update={"byte_start": 9999, "byte_end": 10010})
    assert "quote_not_in_evidence" in codes(
        run(assessment(findings=[finding(legal_refs=[beyond])]))
    )


def test_an_empty_range_means_the_quote_was_not_found():
    lost = legal_cite().model_copy(update={"byte_start": 0, "byte_end": 0, "quote": "invented"})
    r = run(assessment(findings=[finding(legal_refs=[lost])]))
    assert "quote_not_found" in codes(r)
    assert r.removed_finding_ids == ("F1",)
    doc_lost = doc_cite().model_copy(update={"byte_start": 0, "byte_end": 0})
    r = run(assessment(findings=[finding(claim_kind="document_observation", legal_refs=[],
                                         document_refs=[doc_lost])]))
    assert "quote_not_found" in codes(r)


def test_quote_range_is_utf8_bytes_not_characters():
    quote = "Zoë’s 30 days"
    ok = legal_cite(quote=quote)
    assert run(assessment(findings=[finding(legal_refs=[ok])])).removed_finding_ids == ()
    char_offsets = ok.model_copy(
        update={"byte_start": 0, "byte_end": len(quote)}  # character span, wrong bytes
    )
    r = run(assessment(findings=[finding(legal_refs=[char_offsets])]))
    assert "quote_not_in_evidence" in codes(r)
    # A byte range that cuts a multibyte character never matches.
    multi = legal_cite(quote="Zoë")
    cut = multi.model_copy(update={"byte_end": multi.byte_end - 1, "quote": "Zo"})
    assert "quote_not_in_evidence" in codes(run(assessment(findings=[finding(legal_refs=[cut])])))


@pytest.mark.scenario("RDA05")
@pytest.mark.parametrize(
    ("fact_kw", "code"),
    [
        ({"currentness": "not_in_force"}, "not_in_force"),
        ({"currentness": "unknown"}, "currentness_not_established"),
        ({"currentness": "contested"}, "currentness_not_established"),
        ({"binds": "unknown"}, "applicability_not_established"),
        ({"binds": "not_bound"}, "applicability_not_established"),
        ({"withdrawn": True}, "source_withdrawn"),
        ({"complete": False}, "incomplete_evidence"),
        ({"checked_at": None}, "currentness_unchecked"),
        ({"rights": RightsFacts(quotation_allowed=False)}, "rights_prohibit_quote"),
    ],
)
def test_unsupportive_legal_evidence_rejected(fact_kw, code):
    ev = evidence(legal=[legal_fact(**fact_kw)])
    r = run(assessment(), ev)
    assert code in codes(r)
    assert r.assessment.outcome == "evidence_gap"
    assert r.assessment.findings == []


def test_lawyer_added_requires_verification_receipt_and_unexpired_check():
    f = finding(legal_refs=[lawyer_cite()])
    assert "verification_receipt_mismatch" in codes(
        run(assessment(findings=[f]), evidence(legal=[lawyer_fact(verification_receipt_id="x")]))
    )
    assert "source_not_verified" in codes(
        run(assessment(findings=[f]), evidence(legal=[lawyer_fact(verified=False)]))
    )
    expired = lawyer_fact(check_expires_at=NOW - timedelta(seconds=1))
    assert "verification_expired" in codes(run(assessment(findings=[f]), evidence(legal=[expired])))
    # Same anchor id under the other provider never resolves (no relabelling).
    open_only = evidence(legal=[legal_fact("L1")])
    assert "unresolved_legal_reference" in codes(run(assessment(findings=[f]), open_only))


def test_document_citation_checks():
    f = finding(
        claim_kind="document_observation",
        statement="Clause 8.1 sets 30 days.",
        legal_refs=[],
        document_refs=[doc_cite()],
    )
    assert run(assessment(findings=[f])).removed_finding_ids == ()
    cases = {
        "unresolved_document_reference": (doc_cite("ghost"), evidence()),
        "revision_mismatch": (
            doc_cite(reading_hash="other"),
            evidence(),
        ),
        "reading_not_selected": (doc_cite(), None),
    }
    for code, (cite, ev) in cases.items():
        fnd = finding(claim_kind="document_observation", legal_refs=[], document_refs=[cite])
        a = assessment(findings=[fnd])
        if code == "reading_not_selected":
            a = a.model_copy(update={"selected_readings": []})
        assert code in codes(run(a, ev)), code
    bad_quote = doc_cite().model_copy(update={"quote": "invented"})
    r = run(
        assessment(
            findings=[
                finding(claim_kind="document_observation", legal_refs=[], document_refs=[bad_quote])
            ]
        )
    )
    assert "quote_not_in_evidence" in codes(r)


def test_document_quote_role_and_confirmation():
    deleted = doc_fact(quote_role="deleted_text")
    f = finding(claim_kind="document_observation", legal_refs=[], document_refs=[doc_cite()])
    assert "quote_role_mismatch" in codes(
        run(assessment(findings=[f]), evidence(documents=[deleted]))
    )
    f2 = finding(
        claim_kind="document_observation",
        legal_refs=[],
        document_refs=[doc_cite(quote_role="deleted_text")],
    )
    r = run(assessment(findings=[f2]), evidence(documents=[deleted]))
    assert "non_operative_text_as_operative" in codes(r)
    unconfirmed = evidence(documents=[doc_fact(confirmed=False)])
    assert "unconfirmed_extraction" in codes(run(assessment(findings=[f]), unconfirmed))
    ocr = finding(
        claim_kind="document_observation",
        legal_refs=[],
        document_refs=[doc_cite(ocr_status="ocr_unconfirmed")],
    )
    assert "unconfirmed_extraction" in codes(run(assessment(findings=[ocr])))


@pytest.mark.scenario("RDA15")
def test_claim_kind_document_observation_needs_document_evidence():
    f = finding(claim_kind="document_observation", legal_refs=[legal_cite()])
    assert "document_evidence_required" in codes(run(assessment(findings=[f])))


@pytest.mark.scenario("RDA15")
def test_legal_rule_needs_legal_evidence_and_private_contract_never_proves_law():
    f = finding(legal_refs=[], document_refs=[doc_cite()])
    r = run(assessment(findings=[f]))
    assert "private_document_cannot_prove_law" in codes(r)
    assert r.assessment.outcome == "evidence_gap"
    assert "legal_evidence_required" in codes(run(assessment(findings=[finding(legal_refs=[])])))


def test_application_needs_legal_and_confirmed_dependencies():
    ok = finding(claim_kind="application", document_refs=[doc_cite()], fact_ids=["f1"])
    assert run(assessment(findings=[ok])).removed_finding_ids == ()
    no_legal = finding(claim_kind="application", legal_refs=[], document_refs=[doc_cite()])
    assert "legal_evidence_required" in codes(run(assessment(findings=[no_legal])))
    no_deps = finding(claim_kind="application")
    assert "dependencies_required" in codes(run(assessment(findings=[no_deps])))
    unknown_fact = finding(claim_kind="application", fact_ids=["f-ghost"])
    assert "unresolved_fact_reference" in codes(run(assessment(findings=[unknown_fact])))
    unconfirmed = evidence(facts=[ConfirmedFact("f1", 1, False)])
    assert "unconfirmed_fact" in codes(run(assessment(findings=[ok]), unconfirmed))
    drifted = evidence(facts=[ConfirmedFact("f1", 2, True)])
    assert "fact_revision_mismatch" in codes(run(assessment(findings=[ok]), drifted))


def test_commercial_suggestion_needs_label_but_not_legal_citation():
    labelled = finding(
        claim_kind="commercial_suggestion",
        statement="Ask for 60 days.",
        legal_refs=[],
        labelled_commercial=True,
    )
    r = run(assessment(findings=[labelled], issues=[issue(requires_legal_evidence=False)]))
    assert r.removed_finding_ids == ()
    assert r.assessment.outcome == "evidence_gap"  # a preference alone supports no issue
    unlabelled = labelled.model_copy(update={"labelled_commercial": False})
    assert "commercial_suggestion_unlabelled" in codes(
        run(assessment(findings=[unlabelled], issues=[issue(requires_legal_evidence=False)]))
    )


def test_service_information_needs_no_evidence():
    f = finding(claim_kind="service_information", statement="Office hours.", legal_refs=[])
    r = run(assessment(findings=[f], issues=[issue(requires_legal_evidence=False)]))
    assert r.removed_finding_ids == ()
    assert r.assessment.outcome == "answer"


def test_empty_substantive_legal_answer_unsupported():
    f = finding(statement="   ")
    r = run(assessment(findings=[f]))
    assert "empty_substantive_answer" in codes(r)
    assert r.assessment.outcome == "evidence_gap"
    # Retrieval success (evidence_found) with no finding is still a gap.
    r2 = run(assessment(findings=[], issues=[issue(evidence_found=["a1"])]))
    assert r2.assessment.outcome == "evidence_gap"
    assert "no_issues" in codes(run(assessment(findings=[], issues=[])))


@pytest.mark.scenario("RDA22")
def test_removal_recomputes_summary_options_and_outcome():
    a = assessment(
        findings=[finding("F1"), finding("F2", legal_refs=[legal_cite("ghost")])],
        summary=Summary(text="You can end it with written notice.", finding_ids=["F1", "F2"]),
        options=[
            Option(id="o1", text="Send notice.", finding_ids=["F1"]),
            Option(id="o2", text="Terminate immediately.", finding_ids=["F2"], recommended=True),
        ],
    )
    r = run(a).assessment
    assert [f.id for f in r.findings] == ["F1"]
    assert [o.id for o in r.options] == ["o1"]
    assert r.summary.status == "withheld"
    assert r.summary.finding_ids == []


@pytest.mark.scenario("RDA22")
def test_removal_of_only_support_leaves_no_confident_conclusion():
    a = assessment(
        findings=[finding(legal_refs=[legal_cite("ghost")])],
        summary=Summary(text="Terminate.", finding_ids=["F1"]),
    )
    r = run(a).assessment
    assert r.findings == [] and r.options == []
    assert r.outcome == "evidence_gap"
    assert r.summary.status == "withheld"
    assert [u.issue_id for u in r.unanswered_issues] == ["i1"]


@pytest.mark.scenario("RDA22")
def test_removal_cascades_to_dependent_findings():
    a = assessment(
        findings=[
            finding("F1", legal_refs=[legal_cite("ghost")]),
            finding("F2", issue="i2", depends_on_findings=["F1"]),
        ],
        issues=[issue("i1"), issue("i2")],
    )
    r = run(a)
    assert r.removed_finding_ids == ("F1", "F2")
    assert "dependency_removed" in codes(r)


@pytest.mark.scenario("RDA20")
def test_partial_lists_unanswered_and_hides_held_findings():
    a = assessment(
        findings=[finding("F1"), finding("F2", issue="i2")],
        issues=[issue("i1"), issue("i2", pending_question_ids=["q1"])],
        summary=Summary(text="Notice rule found.", finding_ids=["F1"]),
        options=[Option(id="o2", text="Do the i2 thing", finding_ids=["F2"])],
    )
    r = run(a).assessment
    assert r.outcome == "answer_partial"
    assert [(u.issue_id, u.outcome) for u in r.unanswered_issues] == [("i2", "ask_user")]
    assert [f.id for f in r.findings] == ["F1"]
    assert r.options == []
    assert r.unanswered_issues[0].issue_id == "i2"
    assert run(r).ok


@pytest.mark.scenario("RDA13")
def test_partial_never_implies_whole_contract_clearance():
    a = assessment(
        findings=[
            finding("F1", recommendation="The contract is safe to sign."),
            finding("F2", issue="i2"),
        ],
        issues=[issue("i1"), issue("i2", dependency_wait=True)],
        summary=Summary(text="Overall it is safe to sign.", finding_ids=["F1"]),
        options=[Option(id="o1", text="You can proceed and sign.", finding_ids=["F2"])],
    )
    r = run(a)
    assert "whole_contract_clearance_language" in codes(r)
    assert r.assessment.summary.status == "withheld"
    assert r.assessment.outcome == "wait_dependency"
    assert all(not has_clearance_language(f.recommendation or "") for f in r.assessment.findings)


def test_clearance_language_allowed_only_when_everything_answered():
    a = assessment(
        findings=[finding(recommendation="No issues found in this clause.")],
        summary=Summary(text="Termination needs written notice.", finding_ids=["F1"]),
    )
    # All issues answered: validator does not fabricate a clearance block.
    assert "whole_contract_clearance_language" not in codes(run(a))
    assert has_clearance_language("It's SAFE\u200b  TO   SIGN")  # normalisation


def test_unresolved_dependency_on_held_issue_holds_finding():
    a = assessment(
        findings=[finding("F1"), finding("F2", issue="i2", unresolved_dependencies=["i3"])],
        issues=[issue("i1"), issue("i2"), issue("i3", blocked_reason="no permission")],
    )
    r = run(a)
    assert "depends_on_held_issue" in codes(r)
    assert r.assessment.outcome == "answer_partial"
    assert {u.issue_id: u.outcome for u in r.assessment.unanswered_issues} == {
        "i2": "evidence_gap",
        "i3": "blocked",
    }


@pytest.mark.scenario("RDA20")
def test_issue_precedence_and_top_level_aggregation():
    order = ["blocked", "ask_user", "wait_dependency", "evidence_gap", "lawyer_review"]
    for i, hi in enumerate(order):
        for lo in order[i + 1 :]:
            assert compute_top_outcome({"a": hi, "b": lo}, False) == hi
    assert compute_top_outcome({}, False) == "evidence_gap"
    assert compute_top_outcome({"a": "answer", "b": "answer"}, False) == "answer"
    assert compute_top_outcome({"a": "answer", "b": "blocked"}, False) == "answer_partial"
    assert compute_top_outcome({"a": "answer"}, True) == "blocked"


def test_issue_level_gates_from_orchestrator_inputs():
    for kw, expected in [
        ({"blocked_reason": "revoked"}, "blocked"),
        ({"pending_question_ids": ["q"]}, "ask_user"),
        ({"dependency_wait": True}, "wait_dependency"),
        ({"review_required": True}, "lawyer_review"),
        (
            {"blocked_reason": "x", "pending_question_ids": ["q"], "dependency_wait": True},
            "blocked",
        ),
        ({"pending_question_ids": ["q"], "dependency_wait": True}, "ask_user"),
    ]:
        r = run(assessment(issues=[issue(**kw)]))
        assert r.assessment.outcome == expected, kw
    gate = run(assessment(access_blocked_reason="malware")).assessment
    assert gate.outcome == "blocked"


def test_lawyer_added_reliance_requires_exact_review_and_review_adds_no_evidence():
    ev = evidence(legal=[lawyer_fact()])
    la = assessment(findings=[finding(legal_refs=[lawyer_cite()])])
    assert run(la, ev).assessment.outcome == "lawyer_review"

    h = assessment_content_hash(la)
    review = ReviewRecord(
        required_permission="review",
        assigned_professional="p1",
        content_hash=h,
        recipient="client",
        approved_at=NOW - timedelta(minutes=5),
        expires_at=NOW + timedelta(days=1),
    )
    reviewed = la.model_copy(update={"review": review, "attribution": "human_reviewed_exact"})
    ok = run(reviewed, ev)
    assert ok.assessment.outcome == "answer"
    assert ok.review_valid and ok.assessment.attribution == "human_reviewed_exact"
    assert run(ok.assessment, ev).ok

    # The same approval cannot launder a fabricated citation.
    bad_cite = lawyer_cite("L-ghost")
    bad = la.model_copy(update={"findings": [finding(legal_refs=[bad_cite])]})
    bad_review = review.model_copy(update={"content_hash": assessment_content_hash(bad)})
    r = run(
        bad.model_copy(update={"review": bad_review, "attribution": "human_reviewed_exact"}), ev
    )
    assert "unresolved_legal_reference" in codes(r)
    assert r.assessment.outcome == "evidence_gap"
    assert r.assessment.review is None
    assert r.assessment.attribution == "automated_under_policy"


def test_review_hash_mismatch_or_expiry_invalidates_review():
    la = assessment(findings=[finding(legal_refs=[lawyer_cite()])])
    ev = evidence(legal=[lawyer_fact()])
    review = ReviewRecord(
        required_permission="review",
        assigned_professional="p1",
        content_hash="0" * 64,
        recipient="client",
        approved_at=NOW - timedelta(minutes=5),
        expires_at=NOW + timedelta(days=1),
    )
    r = run(la.model_copy(update={"review": review, "attribution": "human_reviewed_exact"}), ev)
    assert "review_not_valid" in codes(r)
    assert r.assessment.outcome == "lawyer_review"
    assert r.assessment.attribution == "automated_under_policy"
    good = review.model_copy(
        update={
            "content_hash": assessment_content_hash(la),
            "expires_at": NOW - timedelta(seconds=1),
        }
    )
    r2 = run(la.model_copy(update={"review": good, "attribution": "human_reviewed_exact"}), ev)
    assert "review_not_valid" in codes(r2)


def test_attribution_claim_without_review_rejected():
    r = run(assessment(attribution="human_reviewed_exact"))
    assert "attribution_unsupported" in codes(r)
    assert r.assessment.attribution == "automated_under_policy"


def test_unknown_issue_and_duplicates():
    r = run(assessment(findings=[finding(issue="ghost")]))
    assert "unknown_issue" in codes(r)
    r2 = run(assessment(findings=[finding("F1"), finding("F1")]))
    assert "duplicate_finding_id" in codes(r2)


def test_withheld_findings_are_removed_with_recompute():
    r = run(assessment(), withheld_finding_ids=["F1"])
    assert r.assessment.findings == []
    assert r.assessment.outcome == "evidence_gap"
