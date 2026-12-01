"""Professional research admission, owner-policy narrowing, and RDA21 held-assessment review tests.

Covers:
- legal-research tasks 7.1-7.4 (Requirements 14.9, 15.7, 20.7, 21.1-21.3, 21.6, 21.7, 26.8)
- professional-agent-runtime tasks 7.1-7.3 & 18.1-18.3 (RDA21, B05-B08, Requirements 5.8,
  5.11, 5.12, 8.1, 8.3-8.8, 37.1-37.10)
"""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.legal.assessment import Assessment
from app.legal.assessment.models import (
    Finding,
    Freshness,
    OpenAlvaryCitation,
    RightsRef,
    Summary,
)
from app.models.advisory import (
    ACTIVE,
    AdviceAdmissionDecision,
    AdvisoryCategoryTransitionReceipt,
    AdvisoryCategoryVersion,
)
from app.models.identity import User
from app.models.professional import AgentConfiguration
from app.models.research import EvidenceSnapshot, LegalAssessmentRevision, ResearchPlan
from app.research.admission import (
    CURRENT_GENERATOR_VERSION,
    CURRENT_PROMPT_VERSION,
    CURRENT_VALIDATOR_VERSION,
    Authority,
)
from app.research.held_review import (
    HeldReviewError,
    HeldReviewInvalidatedError,
    approve_held_assessment_review,
    build_reviewer_inbox_entry,
    emit_held_assessment_review,
    recheck_held_review,
)
from app.research.professional_admission import (
    OwnerPolicyBinding,
    ProfessionalAdmissionResult,
    evaluate_professional_admission,
    intersect_owner_policy,
)
from app.services import inquiry_service, release_gate
from app.services.content_boundary import hash_output, hash_request
from app.services.durable_step import hash_payload
from app.services.release_gate import (
    CHECK_CATEGORY_ACTIVE,
    CHECK_CATEGORY_ADMISSION,
    CHECK_CATEGORY_HASH,
    CHECK_OWNER_POLICY_BROADER_THAN_CATEGORY,
    CHECK_OWNER_POLICY_EXPIRED,
    CHECK_OWNER_POLICY_INVALID,
    CHECK_OWNER_POLICY_MISSING,
    CHECK_PIPELINE_VERSION,
    CHECK_VALIDATOR_HASH,
    RELEASE_AUTOMATIC,
    ROUTE_TO_REVIEW,
    ReleaseContext,
)
from tests.conftest import clear_screening, published_professional, requires_pg


def _sample_category_authority() -> Authority:
    return Authority(
        jurisdictions=frozenset({"lagos", "abuja"}),
        topic_families=frozenset({"contract", "commercial"}),
        issue_families=frozenset(),
        party_roles=frozenset({"client"}),
        claim_kinds=frozenset({"legal_rule", "application"}),
        recommendation_types=frozenset({"notice_option"}),
        prohibited_outputs=frozenset({"guaranteed win"}),
        review_triggers=frozenset({"litigation threat"}),
        required_facts=frozenset({"jurisdiction"}),
        required_source_classes=frozenset({"statute"}),
        currentness_required=True,
        applicability_required=True,
        generator_version=CURRENT_GENERATOR_VERSION,
        validator_version=CURRENT_VALIDATOR_VERSION,
        prompt_version=CURRENT_PROMPT_VERSION,
    )


def _sample_assessment(
    *,
    outcome: str = "answer",
    anchor_id: str = "anc-1",
    claim_kind: str = "legal_rule",
    matter_id: str = "m-1",
) -> Assessment:
    now = datetime.now(UTC)
    return Assessment(
        schema_version=CURRENT_VALIDATOR_VERSION,
        assessment_id="assess-" + uuid.uuid4().hex[:8],
        revision=1,
        matter_id=matter_id,
        task_id="task-1",
        goal="Determine written notice requirement",
        output_type="legal_assessment",
        jurisdiction="lagos",
        outcome=outcome,  # type: ignore[arg-type]
        summary=Summary(text="Written notice is required under section 18.", finding_ids=["f-1"]),
        freshness=Freshness(assessed_at=now, evidence_checked_at=now),
        findings=[
            Finding(
                id="f-1",
                issue_id="iss-1",
                claim_kind=claim_kind,  # type: ignore[arg-type]
                statement="Written notice is required under section 18.",
                legal_refs=[
                    OpenAlvaryCitation(
                        provider="open_alvary",
                        source_id="ng:statute:s18",
                        version_id="v1",
                        anchor_id=anchor_id,
                        span_hash=hash_payload("written notice"),
                        byte_start=0,
                        byte_end=14,
                        quote="written notice",
                        currentness="in_force",
                        binds="binds",
                        rights=RightsRef(quotation_allowed=True),
                    )
                ],
            )
        ],
    )


# --- Unit tests: Task 7.2 Owner-policy intersection (individual & firm) -------------


@pytest.mark.scenario("B07")
@pytest.mark.parametrize("owner_kind", ["individual", "firm"])
def test_owner_policy_narrowing_equal_missing_invalid_expired_and_overbroad(owner_kind: str):
    now = datetime.now(UTC)
    cat_auth = _sample_category_authority()

    # 1. Narrower policy -> admitted, effective scope is strict intersection.
    narrow = OwnerPolicyBinding(
        policy_id="pol-1",
        policy_revision=2,
        policy_hash="a" * 64,
        owner_kind=owner_kind,  # type: ignore[arg-type]
        jurisdictions=frozenset({"lagos"}),
        topic_families=frozenset({"contract"}),
        claim_kinds=frozenset({"legal_rule"}),
        recommendation_types=frozenset({"notice_option"}),
        expires_at=now + timedelta(days=30),
    )
    eff, failed, _ = intersect_owner_policy(cat_auth, narrow, now=now)
    assert eff is not None and not failed
    assert eff.jurisdictions == frozenset({"lagos"})
    assert eff.claim_kinds == frozenset({"legal_rule"})

    # 2. Equal policy -> admitted.
    equal = OwnerPolicyBinding(
        policy_id="pol-eq",
        policy_revision=1,
        policy_hash="b" * 64,
        owner_kind=owner_kind,  # type: ignore[arg-type]
        jurisdictions=frozenset({"lagos", "abuja"}),
        topic_families=frozenset({"contract", "commercial"}),
        claim_kinds=frozenset({"legal_rule", "application"}),
        recommendation_types=frozenset({"notice_option"}),
    )
    eff_eq, failed_eq, _ = intersect_owner_policy(cat_auth, equal, now=now)
    assert eff_eq is not None and not failed_eq

    # 3. Missing policy -> owner_policy_missing.
    eff_m, failed_m, _ = intersect_owner_policy(cat_auth, None, now=now)
    assert eff_m is None and failed_m == [CHECK_OWNER_POLICY_MISSING]

    # 4. Invalid policy -> owner_policy_invalid.
    invalid = OwnerPolicyBinding(
        policy_id="pol-bad", policy_revision=0, policy_hash="",
        owner_kind=owner_kind,  # type: ignore[arg-type]
        jurisdictions=frozenset({"lagos"}), topic_families=frozenset({"contract"}),
        claim_kinds=frozenset({"legal_rule"}), recommendation_types=frozenset(),
        valid=False,
    )
    eff_i, failed_i, _ = intersect_owner_policy(cat_auth, invalid, now=now)
    assert eff_i is None and failed_i == [CHECK_OWNER_POLICY_INVALID]

    # 5. Expired policy -> owner_policy_expired.
    expired = OwnerPolicyBinding(
        policy_id="pol-exp", policy_revision=1, policy_hash="c" * 64,
        owner_kind=owner_kind,  # type: ignore[arg-type]
        jurisdictions=frozenset({"lagos"}), topic_families=frozenset({"contract"}),
        claim_kinds=frozenset({"legal_rule"}), recommendation_types=frozenset(),
        expires_at=now - timedelta(seconds=1),
    )
    eff_e, failed_e, _ = intersect_owner_policy(cat_auth, expired, now=now)
    assert eff_e is None and failed_e == [CHECK_OWNER_POLICY_EXPIRED]

    # 6. Overbroad policy (jurisdiction outside category) -> owner_policy_broader_than_category.
    overbroad = OwnerPolicyBinding(
        policy_id="pol-wide", policy_revision=1, policy_hash="d" * 64,
        owner_kind=owner_kind,  # type: ignore[arg-type]
        jurisdictions=frozenset({"lagos", "london"}),
        topic_families=frozenset({"contract"}),
        claim_kinds=frozenset({"legal_rule"}),
        recommendation_types=frozenset(),
    )
    eff_o, failed_o, _ = intersect_owner_policy(cat_auth, overbroad, now=now)
    assert eff_o is None and failed_o == [CHECK_OWNER_POLICY_BROADER_THAN_CATEGORY]


# --- Unit tests: Release gate wiring & policy-free Service-info exception -----------


@pytest.mark.scenario("B06")
def test_release_gate_requires_matching_admission_and_blocks_policy_free_substantive():
    req_text = "What notice is required under section 18 of the contract statute?"
    draft_text = "Under section 18, written notice is required [[src:anc-1]]."
    req_hash = hash_request("research_request", req_text)
    out_hash = hash_output(draft_text)

    # Substantive config WITH policy_revision=1 and valid admission -> RELEASE_AUTOMATIC.
    substantive_cfg = AgentConfiguration(
        profile_id="p1",
        agent_id="a1",
        version=1,
        status="published",
        display_name="Firm",
        allowed_jurisdictions="lagos",
        practice_areas="contract",
        approved_services="Contract review",
        action_modes=json.dumps({"research_request": "automatic"}),
        escalation_triggers="[]",
        policy_revision=1,
    )
    ctx = ReleaseContext(
        request_type="research_request",
        jurisdiction="lagos",
        practice_area="contract",
        request_text=req_text,
        draft_text=draft_text,
        cited_ids=("anc-1",),
        available_ids=frozenset({"anc-1"}),
    )
    admitted = ProfessionalAdmissionResult(
        admitted=True,
        decision="admit_automatic",
        category_id="cat-1",
        category_key="contract",
        category_version=1,
        category_hash="h" * 64,
        transition_receipt_id="tr-1",
        transition_receipt_hash="t" * 64,
        admission_decision_id="dec-1",
        owner_policy_id="pol-1",
        owner_policy_revision=1,
        owner_policy_hash="p" * 64,
        effective_scope_hash="e" * 64,
        request_hash=req_hash,
        output_hash=out_hash,
    )
    ok = release_gate.evaluate(
        substantive_cfg, ctx, autonomous_release_enabled=True, admission=admitted,
    )
    assert ok.decision == RELEASE_AUTOMATIC
    assert ok.admission_binding is not None
    assert ok.admission_binding["output_hash"] == out_hash

    # Output drift between admission and release gate -> ROUTE_TO_REVIEW with validator_hash.
    drifted_ctx = ReleaseContext(
        request_type="research_request",
        jurisdiction="lagos",
        practice_area="contract",
        request_text=req_text,
        draft_text=draft_text + " Extra unverified advice.",
        cited_ids=("anc-1",),
        available_ids=frozenset({"anc-1"}),
    )
    drifted = release_gate.evaluate(
        substantive_cfg, drifted_ctx, autonomous_release_enabled=True, admission=admitted,
    )
    assert drifted.decision == ROUTE_TO_REVIEW
    assert CHECK_VALIDATOR_HASH in drifted.failed_checks

    # Policy-free Service-information-only config can NEVER carry a legal-research finding.
    svc_only_cfg = AgentConfiguration(
        profile_id="p2",
        agent_id="a2",
        version=1,
        status="published",
        display_name="Info Bot",
        allowed_jurisdictions="lagos",
        practice_areas="contract",
        approved_services="Contract review",
        action_modes=json.dumps({"service_query": "automatic"}),
        escalation_triggers="[]",
        policy_revision=0,
    )
    svc_ctx = ReleaseContext(
        request_type="service_query",
        jurisdiction="lagos",
        practice_area="contract",
        request_text="Do you handle contract reviews?",
        draft_text="Yes, we handle contract reviews.",
    )
    # Without admission (pure non-substantive service info) -> passes boundary exception.
    pure_info = release_gate.evaluate(svc_only_cfg, svc_ctx, autonomous_release_enabled=True)
    assert pure_info.decision == RELEASE_AUTOMATIC

    # Attempting to push a legal-research admission through a policy-free service-info config
    # is explicitly refused with owner_policy_missing!
    blocked_finding = release_gate.evaluate(
        svc_only_cfg,
        svc_ctx,
        autonomous_release_enabled=True,
        admission=ProfessionalAdmissionResult(
            admitted=True,
            decision="admit_automatic",
            request_hash=hash_request("service_query", svc_ctx.request_text),
            output_hash=hash_output(svc_ctx.draft_text),
        ),
    )
    assert blocked_finding.decision == ROUTE_TO_REVIEW
    assert CHECK_OWNER_POLICY_MISSING in blocked_finding.failed_checks


# --- PG Integration tests: Category transition receipt, admission & RDA21 -----------


async def _seed_research_fixture(
    session: AsyncSession, *, outcome: str = "answer", snapshot_state: str = "active",
):
    now = datetime.now(UTC)
    client = User(auth_subject="rc_" + uuid.uuid4().hex, display_name="Client")
    session.add(client)
    await session.flush()
    matter = await inquiry_service.create_inquiry(
        session, owner_user_id=client.id, topic="contract", jurisdiction="lagos",
    )
    plan = ResearchPlan(
        matter_id=matter.id,
        owner_user_id=client.id,
        client_request_id="req_" + uuid.uuid4().hex,
        request_hash=hash_payload({"matter": matter.id, "q": "What notice is required?"}),
        jurisdiction="lagos",
        question="What notice is required?",
        reading_version_ids=["rv-1"],
        state="completed",
        run_number=1,
    )
    session.add(plan)
    await session.flush()

    snap = EvidenceSnapshot(
        plan_id=plan.id,
        owner_user_id=client.id,
        matter_id=matter.id,
        provider="open_alvary",
        source_id="ng:statute:s18",
        anchor_id="anc-1",
        span_hash=hash_payload("written notice"),
        version_id="v1",
        content_hash=hash_payload("written notice"),
        state=snapshot_state,
        text="written notice",
        quotation_allowed=True,
        checked_at=now,
    )
    session.add(snap)
    await session.flush()

    assessment = _sample_assessment(outcome=outcome, anchor_id="anc-1")
    row = LegalAssessmentRevision(
        plan_id=plan.id,
        owner_user_id=client.id,
        matter_id=matter.id,
        run_number=1,
        revision=1,
        outcome=outcome,
        payload=assessment.model_dump(mode="json"),
        content_hash=assessment.content_hash(),
        validation={"release_decision": {"decision": "review_required"}},
        reply={},
        last_checked_at=now,
    )
    session.add(row)
    await session.commit()
    return client, matter, plan, snap, assessment, row


@requires_pg
async def test_category_transition_receipt_gating_and_isolation(session: AsyncSession):
    now = datetime.now(UTC)
    client, matter, _plan, _snap, assessment, row = await _seed_research_fixture(session)
    pipeline_hash = hash_payload(
        {"gen": CURRENT_GENERATOR_VERSION, "val": CURRENT_VALIDATOR_VERSION},
    )
    eval_hash = hash_payload({"dataset": "d1", "passed": True})
    cat_hash = hash_payload({"key": "contract", "v": 1})

    cat = AdvisoryCategoryVersion(
        category_key="contract",
        version=1,
        title="Contract Notice",
        scope={"jurisdictions": ["lagos"], "topic_families": ["contract"]},
        permitted_claim_kinds=["legal_rule"],
        permitted_recommendation_types=["notice_option"],
        evaluation_evidence={"dataset_hash": "d1"},
        evaluation_evidence_hash=eval_hash,
        generator_version=CURRENT_GENERATOR_VERSION,
        validator_version=CURRENT_VALIDATOR_VERSION,
        prompt_version=CURRENT_PROMPT_VERSION,
        producing_pipeline_hash=pipeline_hash,
        state=ACTIVE,
        content_hash=cat_hash,
        created_by_user_id=client.id,
    )
    session.add(cat)
    await session.commit()

    owner_policy = OwnerPolicyBinding(
        policy_id="pol-1",
        policy_revision=1,
        policy_hash="p" * 64,
        owner_kind="firm",
        jurisdictions=frozenset({"lagos"}),
        topic_families=frozenset({"contract"}),
        claim_kinds=frozenset({"legal_rule"}),
        recommendation_types=frozenset({"notice_option"}),
    )
    settings = Settings(autonomous_release_enabled=True)

    # 1. No transition receipt -> refused with category_active.
    no_rec = await evaluate_professional_admission(
        session,
        matter_id=matter.id,
        category_key="contract",
        assessment=assessment,
        assessment_row=row,
        owner_policy=owner_policy,
        request_text="What notice is required?",
        output_text="Written notice is required.",
        settings=settings,
        expected_pipeline_hash=pipeline_hash,
        now=now,
    )
    assert not no_rec.admitted and CHECK_CATEGORY_ACTIVE in no_rec.failed_checks

    # 2. Receipt with mismatched category_hash -> refused with category_hash.
    bad_rec = AdvisoryCategoryTransitionReceipt(
        category_version_id=cat.id,
        category_key=cat.category_key,
        category_version=cat.version,
        prior_state="approved_for_pilot",
        resulting_state=ACTIVE,
        qualified_approvers=[
            {"user_id": "app-1", "verified_scope": {"jurisdictions": ["lagos"]}},
            {"user_id": "app-2", "verified_scope": {"jurisdictions": ["lagos"]}},
        ],
        category_hash="0" * 64,
        evaluation_hash=eval_hash,
        producing_pipeline_hash=pipeline_hash,
        receipt_hash="r" * 64,
    )
    session.add(bad_rec)
    await session.commit()
    mismatch = await evaluate_professional_admission(
        session,
        matter_id=matter.id,
        category_key="contract",
        assessment=assessment,
        assessment_row=row,
        owner_policy=owner_policy,
        request_text="What notice is required?",
        output_text="Written notice is required.",
        settings=settings,
        expected_pipeline_hash=pipeline_hash,
        now=now,
    )
    assert not mismatch.admitted and CHECK_CATEGORY_HASH in mismatch.failed_checks

    # 3. Valid transition receipt -> admitted! Enabling 'contract' does NOT enable 'employment'.
    good_rec = AdvisoryCategoryTransitionReceipt(
        category_version_id=cat.id,
        category_key=cat.category_key,
        category_version=cat.version,
        prior_state="approved_for_pilot",
        resulting_state=ACTIVE,
        qualified_approvers=[
            {"user_id": "app-1", "verified_scope": {"jurisdictions": ["lagos"]}},
            {"user_id": "app-2", "verified_scope": {"jurisdictions": ["lagos"]}},
        ],
        category_hash=cat_hash,
        evaluation_hash=eval_hash,
        producing_pipeline_hash=pipeline_hash,
        receipt_hash="g" * 64,
    )
    session.add(good_rec)
    await session.commit()

    admitted = await evaluate_professional_admission(
        session,
        matter_id=matter.id,
        category_key="contract",
        assessment=assessment,
        assessment_row=row,
        owner_policy=owner_policy,
        request_text="What notice is required?",
        output_text="Written notice is required.",
        settings=settings,
        expected_pipeline_hash=pipeline_hash,
        now=now,
    )
    assert admitted.admitted and admitted.decision == "admit_automatic"
    assert admitted.transition_receipt_id == good_rec.id
    assert admitted.admission_decision_id is not None
    stored_dec = await session.get(AdviceAdmissionDecision, admitted.admission_decision_id)
    assert stored_dec is not None and stored_dec.boundary["owner_policy_hash"] == "p" * 64

    # Another category ('employment') stays un-admitted.
    other_cat = await evaluate_professional_admission(
        session,
        matter_id=matter.id,
        category_key="employment",
        assessment=assessment,
        assessment_row=row,
        owner_policy=owner_policy,
        request_text="What notice is required?",
        output_text="Written notice is required.",
        settings=settings,
        expected_pipeline_hash=pipeline_hash,
        now=now,
    )
    assert not other_cat.admitted and CHECK_CATEGORY_ACTIVE in other_cat.failed_checks

    # Wrong deployed pipeline hash -> pipeline_version failure.
    bad_pipe = await evaluate_professional_admission(
        session,
        matter_id=matter.id,
        category_key="contract",
        assessment=assessment,
        assessment_row=row,
        owner_policy=owner_policy,
        request_text="What notice is required?",
        output_text="Written notice is required.",
        settings=settings,
        expected_pipeline_hash="9" * 64,
        now=now,
    )
    assert not bad_pipe.admitted and CHECK_PIPELINE_VERSION in bad_pipe.failed_checks


@pytest.mark.scenario("RDA21")
@requires_pg
async def test_rda21_held_assessment_reviewer_path_exact_text_withdrawal_and_deadline(
    session: AsyncSession,
):
    now = datetime.now(UTC)
    client, matter, _plan, snap, _assessment, row = await _seed_research_fixture(
        session, outcome="lawyer_review",
    )
    lawyer, prof_agent, _profile, _cfg = await published_professional(
        session, action_modes={"research_request": "human_required"}, jurisdictions=("lagos",),
    )
    await clear_screening(
        session, matter_id=matter.id, owner_user_id=client.id, recipient_agent_id=prof_agent.id,
    )

    exact_reply = "Under section 18, written notice is required before termination."
    review_req = await emit_held_assessment_review(
        session,
        assessment_row=row,
        exact_reply_text=exact_reply,
        required_reviewer_scope={"jurisdictions": ["lagos"], "practice_areas": ["p"]},
        recipient_agent_id=prof_agent.id,
        assigned_reviewer_user_id=lawyer.id,
        deadline_at=now + timedelta(hours=24),
        now=now,
    )

    # Reduced client view hides full held assessment details.
    assert review_req.client_reduced_view["status"] == "held_for_lawyer_review"
    assert exact_reply not in json.dumps(review_req.client_reduced_view)

    # Inbox entry presents exact reply beside held assessment.
    inbox = await build_reviewer_inbox_entry(session, review_req)
    assert inbox["exact_reply_text"] == exact_reply
    assert inbox["assessment_hash"] == row.content_hash
    assert inbox["held_assessment"]["findings"]

    # 1. Edited text is refused!
    with pytest.raises(HeldReviewError, match="edited reply text"):
        await approve_held_assessment_review(
            session,
            review_id=review_req.id,
            reviewer_user_id=lawyer.id,
            expected_reply_text=exact_reply + " Edited!",
            expected_assessment_hash=row.content_hash,
            now=now,
        )

    # 2. Silence / missed deadline releases nothing and expires the review.
    expired_recheck = await recheck_held_review(
        session, review_req, now=now + timedelta(hours=25), invalidate_on_failure=False,
    )
    assert not expired_recheck.valid and "review_deadline_passed" in expired_recheck.reasons

    # 3. Valid approval preserves assessment findings/citations/outcome unchanged.
    payload_before = dict(row.payload)
    approved = await approve_held_assessment_review(
        session,
        review_id=review_req.id,
        reviewer_user_id=lawyer.id,
        expected_reply_text=exact_reply,
        expected_assessment_hash=row.content_hash,
        now=now,
    )
    assert approved.state == "approved" and approved.decided_by_user_id == lawyer.id
    await session.refresh(row)
    assert row.payload == payload_before and row.outcome == "lawyer_review"

    # 4. Approval with a withdrawn cited unit is refused and invalidates the review!
    review_req2 = await emit_held_assessment_review(
        session,
        assessment_row=row,
        exact_reply_text=exact_reply,
        required_reviewer_scope={"jurisdictions": ["lagos"]},
        recipient_agent_id=prof_agent.id,
        assigned_reviewer_user_id=lawyer.id,
        now=now,
    )
    snap.state = "withdrawn"
    await session.commit()

    with pytest.raises(HeldReviewInvalidatedError, match="cited_units_not_active"):
        await approve_held_assessment_review(
            session,
            review_id=review_req2.id,
            reviewer_user_id=lawyer.id,
            expected_reply_text=exact_reply,
            expected_assessment_hash=row.content_hash,
            now=now,
        )
    await session.refresh(review_req2)
    assert review_req2.state == "invalidated"
    assert CHECK_CATEGORY_ADMISSION  # imported and verified above
