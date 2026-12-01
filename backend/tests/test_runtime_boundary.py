"""Versioned content-boundary validator and missing-category alignment tests
(professional-agent-runtime tasks 14.3 and 16.1; Requirements 5.6-5.12, 7.7,
14.4, 16.4, 16.13, 16.14).
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.models.professional import AgentConfiguration
from app.services import content_boundary as cb
from app.services import delegation_runtime as dr
from app.services import release_gate as gate
from app.services.delegation_contract import (
    ActionRule,
    DelegationDraft,
    OperationalLimits,
    ResourceLimits,
    ReviewRouting,
)


def _service_config(
    *,
    approved_services: str = "Employment law consultations, Contract review intake",
    approved_faqs: list[dict[str, str]] | None = None,
    action_modes: dict[str, str] | None = None,
    allowed_jurisdictions: str = "GB-EAW",
    practice_areas: str = "employment",
    policy_revision: int = 0,
    escalation_triggers: list[dict[str, object]] | None = None,
) -> AgentConfiguration:
    return AgentConfiguration(
        action_modes=json.dumps(action_modes or {"service_query": "automatic"}),
        allowed_jurisdictions=allowed_jurisdictions,
        practice_areas=practice_areas,
        approved_services=approved_services,
        approved_faqs=json.dumps(
            approved_faqs
            if approved_faqs is not None
            else [
                {
                    "id": "faq_1",
                    "question": "What does an employment consultation involve?",
                    "answer": "An initial consultation explains scope and next steps.",
                }
            ]
        ),
        escalation_triggers=json.dumps(escalation_triggers or []),
        policy_revision=policy_revision,
    )


def _policy(
    *,
    jurisdictions: list[str] | None = None,
    topics: list[str] | None = None,
    mode: str = "automatic",
    request_types: list[str] | None = None,
    action: str = "send_service_information",
) -> DelegationDraft:
    now = datetime.now(UTC)
    return DelegationDraft(
        default_mode="prohibited",
        effective_at=now - timedelta(hours=1),
        expires_at=now + timedelta(days=30),
        review_at=now + timedelta(days=14),
        jurisdictions=jurisdictions if jurisdictions is not None else ["GB-EAW"],
        topics=topics if topics is not None else ["employment"],
        languages=["en"],
        response_categories=[],
        playbooks=[],
        source_collections=[],
        reuse_scope="current_matter_only",
        retention_policy_reference="platform_current_matter_v1",
        review=ReviewRouting(
            primary_user_id="reviewer-1",
            backup_user_id=None,
            permission="review",
            deadline_seconds=3600,
            timeout_action="stop_and_report_unresolved",
        ),
        limits=OperationalLimits(
            max_active_tasks=5,
            per_task=ResourceLimits(
                tokens=10000,
                cost_usd_nanos=1_000_000,
                model_calls=2,
                tool_calls=4,
                messages=2,
            ),
            aggregate=ResourceLimits(
                tokens=100000,
                cost_usd_nanos=10_000_000,
                model_calls=20,
                tool_calls=40,
                messages=20,
            ),
            aggregate_window="utc_day",
            lifetime_seconds=86400,
            max_hop_depth=1,
            max_retries=1,
            followup_delays_seconds=[],
            quiet_hours=None,
            stop_conditions=[
                "owner_cancelled",
                "mandate_revoked",
                "permission_expired",
                "budget_exhausted",
            ],
        ),
        rules=[
            ActionRule(
                id="r1",
                request_types=request_types if request_types is not None else ["service_query"],
                action=action,
                mode=mode,
                allowed_tools=["read_catalogue", "send_reply"],
                recipient_scope="current_authorised_participant",
                recipient_agent_ids=[],
                channels=["agent_thread"],
                required_fact_keys=[],
                required_checks=[],
                data_classes=["approved_catalogue"],
                client_authority_required=False,
                permitted_fact_keys=[],
                excluded_fact_keys=[],
            )
        ],
        source_conversation_references=[],
        confirmed_requirement_references=[],
    )


# ------------------------------------------------------------------ Task 14.3


@pytest.mark.scenario("A07")
def test_approved_service_info_pair_passes_and_binds_hashes() -> None:
    config = _service_config()
    ctx = gate.ReleaseContext(
        request_type="service_query",
        jurisdiction="GB-EAW",
        practice_area="employment",
        request_text="Do you handle employment consultations and what does a consultation involve?",
        draft_text=(
            "We offer employment consultations explaining scope and next steps. [[src:faq_1]]"
        ),
        cited_ids=("faq_1",),
        available_ids=frozenset({"faq_1"}),
    )
    decision = gate.evaluate(config, ctx, autonomous_release_enabled=True)
    assert decision.decision == gate.RELEASE_AUTOMATIC
    assert decision.failed_checks == ()
    assert decision.boundary is not None
    assert decision.boundary.validator_version == cb.VALIDATOR_VERSION
    assert decision.boundary.classification == cb.NON_SUBSTANTIVE_SERVICE_INFO
    assert decision.boundary.conclusive_service_info is True
    assert decision.boundary.request_hash == cb.hash_request(ctx.request_type, ctx.request_text)
    assert decision.boundary.output_hash == cb.hash_output(ctx.draft_text)
    manifest = cb.validator_manifest_entry()
    assert manifest["validator_version"] == cb.VALIDATOR_VERSION
    assert manifest["validator_hash"] == decision.boundary.validator_hash


def test_request_outside_approved_services_routes_to_review() -> None:
    config = _service_config(
        approved_services="Employment law consultations",
        approved_faqs=[],
    )
    ctx = gate.ReleaseContext(
        request_type="service_query",
        jurisdiction="GB-EAW",
        practice_area="employment",
        request_text="Do you handle maritime admiralty salvage disputes?",
        draft_text="We offer general information on our listed services.",
    )
    decision = gate.evaluate(config, ctx, autonomous_release_enabled=True)
    assert decision.decision == gate.ROUTE_TO_REVIEW
    assert cb.CHECK_REQUEST_BOUNDARY in decision.failed_checks
    assert decision.boundary is not None
    assert decision.boundary.conclusive_service_info is False
    assert decision.boundary.classification == cb.UNKNOWN


@pytest.mark.scenario("A08")
@pytest.mark.parametrize(
    "draft_text",
    [
        "In our legal view, you have a valid claim against your employer.",
        "We recommend that you terminate the contract immediately.",
        "Having reviewed your contract, clause 4 is unenforceable under English law.",
        "The best strategy for your case is to file a claim before Friday.",
        "We have accepted your consultation and your appointment is confirmed.",
    ],
)
def test_substantive_or_mixed_output_routes_to_review(draft_text: str) -> None:
    config = _service_config()
    ctx = gate.ReleaseContext(
        request_type="service_query",
        jurisdiction="GB-EAW",
        practice_area="employment",
        request_text="Do you handle employment consultations?",
        draft_text=draft_text,
    )
    decision = gate.evaluate(config, ctx, autonomous_release_enabled=True)
    assert decision.decision == gate.ROUTE_TO_REVIEW
    assert cb.CHECK_OUTPUT_BOUNDARY in decision.failed_checks
    assert decision.boundary is not None
    assert decision.boundary.conclusive_service_info is False
    assert decision.boundary.classification in (cb.SUBSTANTIVE, cb.MIXED)


def test_unknown_boundary_result_routes_to_review() -> None:
    config = _service_config()
    boundary = cb.validate_boundary(
        config,
        request_type="service_query",
        request_text="Do you handle employment consultations?",
        draft_text="We offer employment consultations.",
        force_unknown=True,
    )
    assert boundary.classification == cb.UNKNOWN
    assert boundary.conclusive_service_info is False

    ctx = gate.ReleaseContext(
        request_type="service_query",
        jurisdiction="GB-EAW",
        practice_area="employment",
        request_text="Do you handle employment consultations?",
        draft_text="We offer employment consultations.",
    )
    decision = gate.evaluate(config, ctx, autonomous_release_enabled=True, boundary=boundary)
    assert decision.decision == gate.ROUTE_TO_REVIEW
    assert cb.CHECK_REQUEST_BOUNDARY in decision.failed_checks
    assert cb.CHECK_OUTPUT_BOUNDARY in decision.failed_checks


def test_request_or_output_change_between_preparation_and_commit_is_rejected() -> None:
    config = _service_config()
    prepared_boundary = cb.validate_boundary(
        config,
        request_type="service_query",
        request_text="Do you handle employment consultations?",
        draft_text="We offer employment consultations.",
    )
    assert prepared_boundary.conclusive_service_info is True

    # Output changed before commit -> mismatched output_hash fails closed.
    changed_output_ctx = gate.ReleaseContext(
        request_type="service_query",
        jurisdiction="GB-EAW",
        practice_area="employment",
        request_text="Do you handle employment consultations?",
        draft_text="We offer employment consultations and recommend you resign.",
    )
    out_decision = gate.evaluate(
        config,
        changed_output_ctx,
        autonomous_release_enabled=True,
        boundary=prepared_boundary,
    )
    assert out_decision.decision == gate.ROUTE_TO_REVIEW
    assert gate.CHECK_VALIDATOR_HASH in out_decision.failed_checks
    assert cb.CHECK_OUTPUT_BOUNDARY in out_decision.failed_checks

    # Request changed before commit -> mismatched request_hash fails closed.
    changed_req_ctx = gate.ReleaseContext(
        request_type="service_query",
        jurisdiction="GB-EAW",
        practice_area="employment",
        request_text="Should I sue my employer?",
        draft_text="We offer employment consultations.",
    )
    req_decision = gate.evaluate(
        config,
        changed_req_ctx,
        autonomous_release_enabled=True,
        boundary=prepared_boundary,
    )
    assert req_decision.decision == gate.ROUTE_TO_REVIEW
    assert gate.CHECK_VALIDATOR_HASH in req_decision.failed_checks
    assert cb.CHECK_REQUEST_BOUNDARY in req_decision.failed_checks


def test_boundary_validator_never_creates_authority() -> None:
    config = _service_config(allowed_jurisdictions="GB-EAW")
    ctx = gate.ReleaseContext(
        request_type="service_query",
        jurisdiction="FR",  # out of jurisdiction
        practice_area="employment",
        request_text="Do you handle employment consultations?",
        draft_text="We offer employment consultations.",
    )
    # Activation flag off -> still routes to review.
    flag_off = gate.evaluate(config, ctx, autonomous_release_enabled=False)
    assert flag_off.decision == gate.ROUTE_TO_REVIEW
    assert "activation_flag" in flag_off.failed_checks

    # Out-of-scope jurisdiction -> still routes to review despite conclusive service info.
    bad_j = gate.evaluate(config, ctx, autonomous_release_enabled=True)
    assert bad_j.decision == gate.ROUTE_TO_REVIEW
    assert "scope_jurisdiction" in bad_j.failed_checks


# ------------------------------------------------------------------ Task 16.1


@pytest.mark.parametrize("missing_category", [None, "", "   "])
def test_missing_category_conclusive_service_info_aligned_across_both_paths(
    missing_category: str | None,
) -> None:
    """Requirement 16.14 / 5.10: missing category adds no block when conclusively service info."""
    config = _service_config(policy_revision=1)
    policy = _policy()
    req_text = "Do you handle employment consultations?"
    draft_text = "We offer employment consultations explaining scope and next steps."
    boundary = cb.validate_boundary(
        config,
        request_type="service_query",
        request_text=req_text,
        draft_text=draft_text,
    )
    assert boundary.classification == cb.NON_SUBSTANTIVE_SERVICE_INFO
    assert boundary.conclusive_service_info is True

    # Policy path
    pol_mode, pol_reasons = dr.decision(
        policy,
        kind="service_query",
        jurisdiction="GB-EAW",
        topic=missing_category,
        recipient="sender-1",
        facts=set(),
        now=datetime.now(UTC),
        boundary=boundary,
    )
    assert pol_mode == gate.AUTOMATIC
    assert pol_reasons == ("rule_matched",)

    # Legacy / release_gate path
    ctx = gate.ReleaseContext(
        request_type="service_query",
        jurisdiction="GB-EAW",
        practice_area=missing_category,
        request_text=req_text,
        draft_text=draft_text,
    )
    gate_dec = gate.evaluate(config, ctx, autonomous_release_enabled=True, boundary=boundary)
    assert gate_dec.decision == gate.RELEASE_AUTOMATIC
    assert gate_dec.failed_checks == ()
    assert gate_dec.boundary == boundary


@pytest.mark.parametrize(
    ("label", "req_text", "draft_text", "force_unknown", "expected_class"),
    [
        (
            "substantive",
            "Should I sue my employer under English law for unfair dismissal?",
            "You have a strong claim for unfair dismissal under English law.",
            False,
            cb.SUBSTANTIVE,
        ),
        (
            "mixed",
            "Do you handle employment consultations and should I sign this termination?",
            "We offer employment consultations and recommend that you terminate immediately.",
            False,
            cb.MIXED,
        ),
        (
            "unknown",
            "Do you handle employment consultations?",
            "We offer employment consultations.",
            True,
            cb.UNKNOWN,
        ),
    ],
)
def test_missing_category_substantive_mixed_and_unknown_route_to_review_in_both_paths(
    label: str,
    req_text: str,
    draft_text: str,
    force_unknown: bool,
    expected_class: str,
) -> None:
    """Req 16.13 / 5.9: missing category + substantive/mixed/unknown -> review, not prohibited."""
    config = _service_config(policy_revision=1)
    policy = _policy()
    boundary = cb.validate_boundary(
        config,
        request_type="service_query",
        request_text=req_text,
        draft_text=draft_text,
        force_unknown=force_unknown,
    )
    assert boundary.classification == expected_class
    assert boundary.conclusive_service_info is False

    # Policy path routes to review (human_required), NEVER prohibited/delegation_scope.
    pol_mode, pol_reasons = dr.decision(
        policy,
        kind="service_query",
        jurisdiction="GB-EAW",
        topic=None,
        recipient="sender-1",
        facts=set(),
        now=datetime.now(UTC),
        boundary=boundary,
    )
    assert pol_mode == gate.HUMAN_REQUIRED, f"{label} should route to review"
    assert "delegation_scope" not in pol_reasons
    assert pol_reasons == ("missing_category_requires_review",)

    # Release gate path also routes to review with the same boundary binding.
    ctx = gate.ReleaseContext(
        request_type="service_query",
        jurisdiction="GB-EAW",
        practice_area=None,
        request_text=req_text,
        draft_text=draft_text,
    )
    gate_dec = gate.evaluate(config, ctx, autonomous_release_enabled=True, boundary=boundary)
    assert gate_dec.decision == gate.ROUTE_TO_REVIEW
    assert gate_dec.boundary == boundary
    assert "scope_practice_area_unknown" in gate_dec.failed_checks


def test_non_empty_out_of_policy_category_is_prohibited_under_requirement_16_4() -> None:
    """Req 16.4: non-empty category outside policy topics is prohibited (delegation_scope)."""
    config = _service_config(policy_revision=1, practice_areas="employment")
    policy = _policy(topics=["employment"])
    boundary = cb.validate_boundary(
        config,
        request_type="service_query",
        request_text="Do you handle employment consultations?",
        draft_text="We offer employment consultations.",
    )
    pol_mode, pol_reasons = dr.decision(
        policy,
        kind="service_query",
        jurisdiction="GB-EAW",
        topic="tax_litigation",
        recipient="sender-1",
        facts=set(),
        now=datetime.now(UTC),
        boundary=boundary,
    )
    assert pol_mode == gate.PROHIBITED
    assert pol_reasons == ("delegation_scope",)

    ctx = gate.ReleaseContext(
        request_type="service_query",
        jurisdiction="GB-EAW",
        practice_area="tax_litigation",
        request_text="Do you handle employment consultations?",
        draft_text="We offer employment consultations.",
    )
    gate_dec = gate.evaluate(config, ctx, autonomous_release_enabled=True, boundary=boundary)
    assert gate_dec.decision == gate.ROUTE_TO_REVIEW
    assert "scope_practice_area" in gate_dec.failed_checks


def test_missing_owner_policy_on_substantive_config_and_overbroad_policy_blocked() -> None:
    """Requirements 5.11, 5.12: policy-free substantive config & overbroad policy both blocked."""
    # Policy-free configuration that enables automatic on a substantive request type.
    substantive_config = _service_config(
        action_modes={"service_query": "automatic", "research_request": "automatic"},
        policy_revision=0,
    )
    ctx = gate.ReleaseContext(
        request_type="research_request",
        jurisdiction="GB-EAW",
        practice_area=None,
        request_text="What is my legal position under English law?",
        draft_text="You have a valid claim under English law.",
    )
    dec = gate.evaluate(substantive_config, ctx, autonomous_release_enabled=True)
    assert dec.decision == gate.ROUTE_TO_REVIEW
    assert gate.CHECK_OWNER_POLICY_MISSING in dec.failed_checks
    assert "scope_practice_area_unknown" in dec.failed_checks

    # Overbroad owner policy (policy.topics broader than platform_allowed_topics).
    overbroad_policy = _policy(topics=["employment", "immigration"])
    pol_mode, pol_reasons = dr.decision(
        overbroad_policy,
        kind="service_query",
        jurisdiction="GB-EAW",
        topic="employment",
        recipient="sender-1",
        facts=set(),
        now=datetime.now(UTC),
        platform_allowed_topics={"employment"},
    )
    assert pol_mode == gate.HUMAN_REQUIRED
    assert pol_reasons == ("owner_policy_broader_than_category",)


@settings(max_examples=30)
@given(
    topic=st.one_of(st.none(), st.just(""), st.just("   "), st.sampled_from(["employment", "tax"])),
    substantive=st.booleans(),
)
def test_property_missing_vs_out_of_policy_category_invariants(
    topic: str | None, substantive: bool
) -> None:
    config = _service_config(policy_revision=1, practice_areas="employment")
    policy = _policy(topics=["employment"])
    req_text = (
        "Should I sue my employer under English law?"
        if substantive
        else "Do you handle employment consultations?"
    )
    draft_text = (
        "We recommend that you sue your employer under English law."
        if substantive
        else "We offer employment consultations."
    )
    boundary = cb.validate_boundary(
        config, request_type="service_query", request_text=req_text, draft_text=draft_text
    )
    pol_mode, pol_reasons = dr.decision(
        policy,
        kind="service_query",
        jurisdiction="GB-EAW",
        topic=topic,
        recipient="sender-1",
        facts=set(),
        now=datetime.now(UTC),
        boundary=boundary,
    )
    clean_topic = (topic or "").strip() or None
    if clean_topic is None:
        assert "delegation_scope" not in pol_reasons
        if substantive:
            assert pol_mode == gate.HUMAN_REQUIRED
        else:
            assert pol_mode == gate.AUTOMATIC
    elif clean_topic != "employment":
        assert pol_mode == gate.PROHIBITED
        assert pol_reasons == ("delegation_scope",)
    else:
        assert pol_mode == gate.AUTOMATIC
