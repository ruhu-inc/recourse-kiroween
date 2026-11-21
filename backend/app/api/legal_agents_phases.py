"""API routes for Legal Agents Phase 2 (M9), Phase 3 (M10), and Work Plans.

Mounts under `/v1`:
- `/v1/legal-work-plans` (coordinated work plans + internal cost estimates)
- `/v1/legal-bulk-reviews` (M9 versioned bulk review sets + coverage ledger + staged budget)
- `/v1/legal-web-research` (M9 governed open-web research + professional verification)
- `/v1/negotiations` (M10 negotiation authorities, draft positions, approvals, dispatch)
- `/v1/filings` (M10 filing packages, client/professional approvals,
  idempotent submission, and reconciliation)

Strict visibility & safety:
- Cross-firm and unauthorized access returns 404 (`not_found()`) to prevent enumeration.
- All request schemas use `extra="forbid"` and integer minor units (`StrictInt`).
- RFC-9457 `Problem` errors for all domain refusals.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.legal_agents_phases import (
    BulkReviewDocumentCoverage,
    BulkReviewSet,
    FilingPackage,
    FilingSubmission,
    LegalWorkPlan,
    LegalWorkPlanStep,
    NegotiationAuthority,
    NegotiationPosition,
    WebResearchFinding,
)
from app.services import legal_agents as m8_svc
from app.services import legal_agents_phases as svc

router = APIRouter(prefix="/v1", tags=["legal-agents-phases"])


class _StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _to_problem(exc: m8_svc.LegalAgentError) -> Problem:
    if isinstance(exc, m8_svc.LegalAgentAccessError):
        return not_found()
    if isinstance(
        exc,
        m8_svc.LegalAgentCapabilityError | m8_svc.LegalAgentUnsupportedTaskTypeError,
    ):
        return Problem(422, exc.code, str(exc))
    if isinstance(
        exc,
        m8_svc.LegalAgentEligibilityError
        | m8_svc.LegalAgentCoverageGapError
        | m8_svc.LegalAgentSuspendedError
        | m8_svc.LegalWorkOrderConflictError,
    ):
        return Problem(409, exc.code, str(exc))
    if isinstance(
        exc,
        m8_svc.LegalAgentAuthorityError
        | m8_svc.LegalAgentScopeError
        | m8_svc.LegalAgentChannelError,
    ):
        return Problem(403, exc.code, str(exc))
    return Problem(400, exc.code, str(exc))


# --------------------------------------------------------------------------- schemas


class WorkPlanStepInput(_StrictBody):
    task_type: str = Field(min_length=1, max_length=64)
    instruction: str = Field(min_length=1, max_length=8000)
    desired_output: str = Field(min_length=1, max_length=128)
    source_scope: str = Field(default="official", min_length=1, max_length=128)
    relevant_dates: dict[str, Any] = Field(default_factory=dict)
    input_scope_refs: dict[str, Any] = Field(default_factory=dict)
    depends_on_step_orders: list[int] = Field(default_factory=list)
    requires_payment_before_start: bool | None = None
    quote_id: str | None = Field(default=None, max_length=64)
    invoice_id: str | None = Field(default=None, max_length=64)


class CreateWorkPlanRequest(_StrictBody):
    profile_id: str = Field(min_length=1, max_length=64)
    matter_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)
    jurisdiction: str = Field(min_length=1, max_length=64)
    represented_party: str = Field(min_length=1, max_length=255)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    requires_payment_before_start: bool = False
    quote_id: str | None = Field(default=None, max_length=64)
    invoice_id: str | None = Field(default=None, max_length=64)
    quoted_step_count: StrictInt | None = Field(default=None, ge=1)
    steps: list[WorkPlanStepInput] = Field(min_length=1)


class StartWorkPlanStepRequest(_StrictBody):
    idempotency_key: str = Field(min_length=1, max_length=128)
    parent_task_id: str | None = Field(default=None, max_length=64)
    mandate_id: str | None = Field(default=None, max_length=64)
    caller_is_legal_agent: bool = False


class WorkPlanStateActionRequest(_StrictBody):
    reason: str = Field(default="requested_by_firm", min_length=1, max_length=256)


class CreateBulkReviewRequest(_StrictBody):
    profile_id: str = Field(min_length=1, max_length=64)
    matter_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)
    document_ids: list[str] = Field(min_length=1)
    total_stages: StrictInt = Field(default=1, ge=1)
    stage_budget_minor: StrictInt = Field(default=0, ge=0)
    is_sampled: bool = False
    sampling_label: str | None = Field(default=None, max_length=128)
    work_order_id: str | None = Field(default=None, max_length=64)


class ApproveBulkStageRequest(_StrictBody):
    stages_to_approve: StrictInt = Field(default=1, ge=1)


class RecordBulkCoverageRequest(_StrictBody):
    coverage_status: Literal["unread", "read", "partial", "failed"]
    findings_summary: dict[str, Any] | None = None
    failure_reason: str | None = Field(default=None, max_length=1000)


class RecordBulkConclusionRequest(_StrictBody):
    conclusion: str = Field(min_length=1, max_length=8000)


class SuppliedWebUrlInput(_StrictBody):
    url: str = Field(min_length=1, max_length=2048)
    url_source: str = Field(min_length=1, max_length=64)
    title: str | None = Field(default=None, max_length=300)
    snippet: str | None = Field(default=None, max_length=2000)
    rights_note: str | None = Field(default=None, max_length=512)


class ExecuteWebResearchRequest(_StrictBody):
    work_order_id: str = Field(min_length=1, max_length=64)
    query: str = Field(min_length=1, max_length=4000)
    jurisdictions: list[str] | None = None
    topic: str | None = Field(default=None, max_length=128)
    private_terms: list[str] = Field(default_factory=list)
    supplied_urls: list[SuppliedWebUrlInput] = Field(default_factory=list)
    include_web_grounding: bool = False
    limit: StrictInt = Field(default=4, ge=1, le=20)


class VerifyWebFindingRequest(_StrictBody):
    verification_notes: str = Field(min_length=1, max_length=2000)


class CreateNegotiationAuthorityRequest(_StrictBody):
    profile_id: str = Field(min_length=1, max_length=64)
    matter_id: str = Field(min_length=1, max_length=64)
    engagement_reference: str = Field(min_length=1, max_length=128)
    counterparty_name: str = Field(min_length=1, max_length=255)
    approved_channel: str | None = Field(default=None, max_length=128)
    objectives: list[str] = Field(min_length=1)
    limits: dict[str, Any] = Field(default_factory=dict)
    allowed_concessions: list[str] = Field(default_factory=list)
    excluded_terms: list[str] = Field(default_factory=list)
    expires_at: datetime


class ClientApproveNegotiationAuthorityRequest(_StrictBody):
    expected_authority_hash: str = Field(min_length=16, max_length=64)


class DraftNegotiationPositionRequest(_StrictBody):
    position_kind: str = Field(min_length=1, max_length=48)
    summary: str = Field(min_length=1, max_length=500)
    terms_body: dict[str, Any] = Field(default_factory=dict)
    is_binding_or_settlement: bool = False
    action_mode: Literal["human_required", "automatic"] = "human_required"
    channel: str | None = Field(default=None, max_length=128)
    work_order_id: str | None = Field(default=None, max_length=64)
    drafted_by_agent_type: str = Field(default="legal", max_length=24)


class ClientApprovePositionRequest(_StrictBody):
    expected_terms_hash: str = Field(min_length=16, max_length=64)


class ProfessionalApprovePositionRequest(_StrictBody):
    expected_terms_hash: str = Field(min_length=16, max_length=64)
    approved_channel: str | None = Field(default=None, max_length=128)


class DispatchNegotiationPositionRequest(_StrictBody):
    actor_type: Literal["professional_human", "professional_agent", "legal_agent"] = (
        "professional_human"
    )
    channel: str | None = Field(default=None, max_length=128)
    outbox_receipt_reference: str | None = Field(default=None, max_length=128)


class CreateFilingPackageRequest(_StrictBody):
    profile_id: str = Field(min_length=1, max_length=64)
    matter_id: str = Field(min_length=1, max_length=64)
    engagement_reference: str = Field(min_length=1, max_length=128)
    forum: str = Field(min_length=1, max_length=255)
    jurisdiction: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)
    forms_and_bundles: list[dict[str, Any]] = Field(default_factory=list)
    checklist: list[dict[str, Any]] = Field(default_factory=list)
    computed_deadline_at: datetime | None = None
    filing_fee_minor: StrictInt = Field(default=0, ge=0)
    filing_fee_currency: str = Field(default="USD", min_length=3, max_length=3)
    fee_authority_reference: str | None = Field(default=None, max_length=128)
    work_order_id: str | None = Field(default=None, max_length=64)


class ClientAuthorizeFilingRequest(_StrictBody):
    expected_package_hash: str = Field(min_length=16, max_length=64)
    fee_authority_reference: str | None = Field(default=None, max_length=128)


class ProfessionalApproveFilingRequest(_StrictBody):
    expected_package_hash: str = Field(min_length=16, max_length=64)
    confirm_forum_deadline_fees: bool = False
    fee_authority_reference: str | None = Field(default=None, max_length=128)


class SubmitFilingRequest(_StrictBody):
    action_identity: str = Field(min_length=1, max_length=128)
    submission_channel: Literal["verified_forum_adapter", "manual_with_receipt"]
    action_mode: str = Field(default="human_required", min_length=1, max_length=24)
    receipt_reference: str | None = Field(default=None, max_length=255)
    initial_status: Literal["submitted", "uncertain", "confirmed"] | None = None
    caller_is_legal_agent: bool = False


class ReconcileFilingRequest(_StrictBody):
    reconciled_status: Literal["confirmed", "failed"]
    receipt_reference: str | None = Field(default=None, max_length=255)
    reconciliation_notes: str | None = Field(default=None, max_length=2000)


# --------------------------------------------------------------------------- serializers


def _serialize_step(step: LegalWorkPlanStep) -> dict[str, Any]:
    return {
        "id": step.id,
        "work_plan_id": step.work_plan_id,
        "step_order": step.step_order,
        "task_type": step.task_type,
        "instruction": step.instruction,
        "desired_output": step.desired_output,
        "source_scope": step.source_scope,
        "relevant_dates": step.relevant_dates,
        "input_scope_refs": step.input_scope_refs,
        "depends_on_step_ids": step.depends_on_step_ids,
        "cost_label": step.cost_label,
        "estimated_cost_minor": step.estimated_cost_minor,
        "estimated_duration_seconds": step.estimated_duration_seconds,
        "requires_payment_before_start": step.requires_payment_before_start,
        "quote_id": step.quote_id,
        "invoice_id": step.invoice_id,
        "work_order_id": step.work_order_id,
        "work_product_id": step.work_product_id,
        "status": step.status,
        "blocked_reason": step.blocked_reason,
    }


def _serialize_work_plan(
    plan: LegalWorkPlan, steps: list[LegalWorkPlanStep]
) -> dict[str, Any]:
    return {
        "id": plan.id,
        "revision": plan.revision,
        "owner_principal_id": plan.owner_principal_id,
        "profile_id": plan.profile_id,
        "professional_agent_id": plan.professional_agent_id,
        "matter_id": plan.matter_id,
        "title": plan.title,
        "jurisdiction": plan.jurisdiction,
        "represented_party": plan.represented_party,
        "status": plan.status,
        "cost_label": plan.cost_label,
        "currency": plan.currency,
        "estimated_cost_minor": plan.estimated_cost_minor,
        "estimated_duration_seconds": plan.estimated_duration_seconds,
        "is_client_price": plan.is_client_price,
        "grants_authority": plan.grants_authority,
        "readable_by_legal_agents": plan.readable_by_legal_agents,
        "requires_payment_before_start": plan.requires_payment_before_start,
        "quote_id": plan.quote_id,
        "invoice_id": plan.invoice_id,
        "quoted_step_count": plan.quoted_step_count,
        "paused_at": plan.paused_at.isoformat() if plan.paused_at else None,
        "cancelled_at": plan.cancelled_at.isoformat() if plan.cancelled_at else None,
        "state_reason": plan.state_reason,
        "steps": [_serialize_step(s) for s in steps],
    }


def _serialize_bulk_coverage(cov: BulkReviewDocumentCoverage) -> dict[str, Any]:
    return {
        "id": cov.id,
        "bulk_review_set_id": cov.bulk_review_set_id,
        "document_id": cov.document_id,
        "document_version_id": cov.document_version_id,
        "document_sha256": cov.document_sha256,
        "stage_number": cov.stage_number,
        "coverage_status": cov.coverage_status,
        "is_sampled": cov.is_sampled,
        "findings_summary": cov.findings_summary,
        "failure_reason": cov.failure_reason,
    }


def _serialize_bulk_review(
    review_set: BulkReviewSet, coverages: list[BulkReviewDocumentCoverage] | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": review_set.id,
        "revision": review_set.revision,
        "owner_principal_id": review_set.owner_principal_id,
        "profile_id": review_set.profile_id,
        "matter_id": review_set.matter_id,
        "work_order_id": review_set.work_order_id,
        "title": review_set.title,
        "set_version": review_set.set_version,
        "set_hash": review_set.set_hash,
        "screening_id": review_set.screening_id,
        "substantive_consent_id": review_set.substantive_consent_id,
        "total_documents": review_set.total_documents,
        "total_stages": review_set.total_stages,
        "approved_stages": review_set.approved_stages,
        "current_stage": review_set.current_stage,
        "stage_budget_minor": review_set.stage_budget_minor,
        "estimated_cost_minor": review_set.estimated_cost_minor,
        "estimated_duration_seconds": review_set.estimated_duration_seconds,
        "cost_label": review_set.cost_label,
        "is_sampled": review_set.is_sampled,
        "sampling_label": review_set.sampling_label,
        "conclusion_allowed": review_set.conclusion_allowed,
        "set_conclusion": review_set.set_conclusion,
        "status": review_set.status,
        "max_delegation_depth": review_set.max_delegation_depth,
    }
    if coverages is not None:
        out["documents"] = [_serialize_bulk_coverage(c) for c in coverages]
        counts = {"unread": 0, "read": 0, "partial": 0, "failed": 0}
        for c in coverages:
            counts[c.coverage_status] = counts.get(c.coverage_status, 0) + 1
        out["coverage_counts"] = counts
    return out


def _serialize_web_finding(f: WebResearchFinding) -> dict[str, Any]:
    return {
        "id": f.id,
        "revision": f.revision,
        "owner_principal_id": f.owner_principal_id,
        "matter_id": f.matter_id,
        "work_order_id": f.work_order_id,
        "minimized_query": f.minimized_query,
        "redactions": f.redactions,
        "jurisdiction": f.jurisdiction,
        "title": f.title,
        "snippet": f.snippet,
        "url": f.url,
        "url_source": f.url_source,
        "source_api": f.source_api,
        "retrieved_at": f.retrieved_at.isoformat(),
        "content_sha256": f.content_sha256,
        "rights_note": f.rights_note,
        "provenance_class": f.provenance_class,
        "is_official_authority": f.is_official_authority,
        "corpus_identifier": f.corpus_identifier,
        "requires_exact_human_review": f.requires_exact_human_review,
        "verified_by_professional_id": f.verified_by_professional_id,
        "verified_at": f.verified_at.isoformat() if f.verified_at else None,
        "verification_notes": f.verification_notes,
    }


def _serialize_negotiation_authority(auth: NegotiationAuthority) -> dict[str, Any]:
    return {
        "id": auth.id,
        "revision": auth.revision,
        "owner_principal_id": auth.owner_principal_id,
        "profile_id": auth.profile_id,
        "professional_agent_id": auth.professional_agent_id,
        "matter_id": auth.matter_id,
        "client_user_id": auth.client_user_id,
        "engagement_reference": auth.engagement_reference,
        "counterparty_name": auth.counterparty_name,
        "approved_channel": auth.approved_channel,
        "objectives": auth.objectives,
        "limits": auth.limits,
        "allowed_concessions": auth.allowed_concessions,
        "excluded_terms": auth.excluded_terms,
        "expires_at": auth.expires_at.isoformat(),
        "authority_hash": auth.authority_hash,
        "client_approved_hash": auth.client_approved_hash,
        "client_approved_at": auth.client_approved_at.isoformat()
        if auth.client_approved_at
        else None,
        "status": auth.status,
        "revoked_at": auth.revoked_at.isoformat() if auth.revoked_at else None,
    }


def _serialize_negotiation_position(pos: NegotiationPosition) -> dict[str, Any]:
    return {
        "id": pos.id,
        "revision": pos.revision,
        "negotiation_authority_id": pos.negotiation_authority_id,
        "owner_principal_id": pos.owner_principal_id,
        "matter_id": pos.matter_id,
        "work_order_id": pos.work_order_id,
        "position_kind": pos.position_kind,
        "summary": pos.summary,
        "terms_body": pos.terms_body,
        "terms_hash": pos.terms_hash,
        "action_mode": pos.action_mode,
        "is_binding_or_settlement": pos.is_binding_or_settlement,
        "client_exact_approval_hash": pos.client_exact_approval_hash,
        "client_approved_by_user_id": pos.client_approved_by_user_id,
        "client_approved_at": pos.client_approved_at.isoformat()
        if pos.client_approved_at
        else None,
        "professional_exact_approval_id": pos.professional_exact_approval_id,
        "professional_approved_hash": pos.professional_approved_hash,
        "professional_approved_at": pos.professional_approved_at.isoformat()
        if pos.professional_approved_at
        else None,
        "channel": pos.channel,
        "channel_approved": pos.channel_approved,
        "external_contact_blocked": pos.external_contact_blocked,
        "drafted_by_agent_type": pos.drafted_by_agent_type,
        "dispatched_by_actor_type": pos.dispatched_by_actor_type,
        "dispatched_by_user_id": pos.dispatched_by_user_id,
        "dispatched_at": pos.dispatched_at.isoformat() if pos.dispatched_at else None,
        "outbox_receipt_reference": pos.outbox_receipt_reference,
        "client_visible_receipt": pos.client_visible_receipt,
        "status": pos.status,
    }


def _serialize_filing_submission(
    sub: FilingSubmission, *, replayed: bool | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": sub.id,
        "revision": sub.revision,
        "filing_package_id": sub.filing_package_id,
        "owner_principal_id": sub.owner_principal_id,
        "matter_id": sub.matter_id,
        "action_mode": sub.action_mode,
        "action_identity": sub.action_identity,
        "package_hash": sub.package_hash,
        "submission_channel": sub.submission_channel,
        "submitted_by_user_id": sub.submitted_by_user_id,
        "receipt_reference": sub.receipt_reference,
        "status": sub.status,
        "submitted_at": sub.submitted_at.isoformat() if sub.submitted_at else None,
        "reconciled_at": sub.reconciled_at.isoformat() if sub.reconciled_at else None,
        "reconciliation_notes": sub.reconciliation_notes,
    }
    if replayed is not None:
        out["replayed"] = replayed
    return out


def _serialize_filing_package(
    pkg: FilingPackage, submissions: list[FilingSubmission] | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": pkg.id,
        "revision": pkg.revision,
        "owner_principal_id": pkg.owner_principal_id,
        "profile_id": pkg.profile_id,
        "professional_agent_id": pkg.professional_agent_id,
        "matter_id": pkg.matter_id,
        "client_user_id": pkg.client_user_id,
        "work_order_id": pkg.work_order_id,
        "engagement_reference": pkg.engagement_reference,
        "forum": pkg.forum,
        "jurisdiction": pkg.jurisdiction,
        "title": pkg.title,
        "forms_and_bundles": pkg.forms_and_bundles,
        "checklist": pkg.checklist,
        "package_hash": pkg.package_hash,
        "computed_deadline_at": pkg.computed_deadline_at.isoformat()
        if pkg.computed_deadline_at
        else None,
        "deadline_status": pkg.deadline_status,
        "filing_fee_minor": pkg.filing_fee_minor,
        "filing_fee_currency": pkg.filing_fee_currency,
        "fee_authority_reference": pkg.fee_authority_reference,
        "client_authorized_hash": pkg.client_authorized_hash,
        "client_authorized_at": pkg.client_authorized_at.isoformat()
        if pkg.client_authorized_at
        else None,
        "professional_approved_hash": pkg.professional_approved_hash,
        "professional_approved_by_user_id": pkg.professional_approved_by_user_id,
        "professional_approved_at": pkg.professional_approved_at.isoformat()
        if pkg.professional_approved_at
        else None,
        "professional_confirmed_forum_deadline_fees": (
            pkg.professional_confirmed_forum_deadline_fees
        ),
        "status": pkg.status,
    }
    if submissions is not None:
        out["submissions"] = [_serialize_filing_submission(s) for s in submissions]
    return out


# ===========================================================================
# 1. WORK PLANS (/v1/legal-work-plans)
# ===========================================================================


@router.post("/legal-work-plans", status_code=201)
async def create_work_plan(
    body: CreateWorkPlanRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        plan, steps = await svc.create_work_plan(
            session,
            profile_id=body.profile_id,
            actor_user_id=principal.user_id,
            matter_id=body.matter_id,
            title=body.title,
            jurisdiction=body.jurisdiction,
            represented_party=body.represented_party,
            steps=[s.model_dump(exclude_none=True) for s in body.steps],
            currency=body.currency,
            requires_payment_before_start=body.requires_payment_before_start,
            quote_id=body.quote_id,
            invoice_id=body.invoice_id,
            quoted_step_count=body.quoted_step_count,
        )
        await session.commit()
        return _serialize_work_plan(plan, steps)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/legal-work-plans")
async def list_work_plans(
    matter_id: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    try:
        items = await svc.list_work_plans(
            session, actor_user_id=principal.user_id, matter_id=matter_id
        )
        await session.commit()
        return [_serialize_work_plan(p, steps) for p, steps in items]
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/legal-work-plans/{plan_id}")
async def get_work_plan(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        plan, steps = await svc.get_work_plan(
            session, plan_id=plan_id, actor_user_id=principal.user_id
        )
        await session.commit()
        return _serialize_work_plan(plan, steps)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/legal-work-plans/{plan_id}/billing-estimate")
async def get_work_plan_billing_estimate(
    plan_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        return await svc.get_work_plan_billing_estimate(
            session, plan_id=plan_id, actor_user_id=principal.user_id
        )
    except m8_svc.LegalAgentError as exc:
        raise _to_problem(exc) from exc


@router.post("/legal-work-plans/{plan_id}/steps/{step_id}/start")
async def start_work_plan_step(
    plan_id: str,
    step_id: str,
    body: StartWorkPlanStepRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        plan, step, wo = await svc.start_work_plan_step(
            session,
            plan_id=plan_id,
            step_id=step_id,
            actor_user_id=principal.user_id,
            idempotency_key=body.idempotency_key,
            parent_task_id=body.parent_task_id,
            mandate_id=body.mandate_id,
            caller_is_legal_agent=body.caller_is_legal_agent,
        )
        await session.commit()
        return {
            "work_plan_id": plan.id,
            "work_plan_status": plan.status,
            "step": _serialize_step(step),
            "work_order_id": wo.id,
            "durable_task_id": wo.durable_task_id,
        }
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/legal-work-plans/{plan_id}/pause")
async def pause_work_plan(
    plan_id: str,
    body: WorkPlanStateActionRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        plan, steps = await svc.pause_work_plan(
            session, plan_id=plan_id, actor_user_id=principal.user_id, reason=body.reason
        )
        await session.commit()
        return _serialize_work_plan(plan, steps)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/legal-work-plans/{plan_id}/cancel")
async def cancel_work_plan(
    plan_id: str,
    body: WorkPlanStateActionRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        plan, steps = await svc.cancel_work_plan(
            session, plan_id=plan_id, actor_user_id=principal.user_id, reason=body.reason
        )
        await session.commit()
        return _serialize_work_plan(plan, steps)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


# ===========================================================================
# 2. M9 BULK REVIEW (/v1/legal-bulk-reviews)
# ===========================================================================


@router.post("/legal-bulk-reviews", status_code=201)
async def create_bulk_review_set(
    body: CreateBulkReviewRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        review_set, coverages = await svc.create_bulk_review_set(
            session,
            profile_id=body.profile_id,
            actor_user_id=principal.user_id,
            matter_id=body.matter_id,
            title=body.title,
            document_ids=body.document_ids,
            total_stages=body.total_stages,
            stage_budget_minor=body.stage_budget_minor,
            is_sampled=body.is_sampled,
            sampling_label=body.sampling_label,
            work_order_id=body.work_order_id,
        )
        await session.commit()
        return _serialize_bulk_review(review_set, coverages)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/legal-bulk-reviews/{set_id}")
async def get_bulk_review_set(
    set_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        review_set, coverages = await svc.get_bulk_review_set(
            session, set_id=set_id, actor_user_id=principal.user_id
        )
        return _serialize_bulk_review(review_set, coverages)
    except m8_svc.LegalAgentError as exc:
        raise _to_problem(exc) from exc


@router.post("/legal-bulk-reviews/{set_id}/approve-stage")
async def approve_bulk_review_stage(
    set_id: str,
    body: ApproveBulkStageRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        review_set, coverages = await svc.approve_bulk_review_stage(
            session,
            set_id=set_id,
            actor_user_id=principal.user_id,
            stages_to_approve=body.stages_to_approve,
        )
        await session.commit()
        return _serialize_bulk_review(review_set, coverages)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/legal-bulk-reviews/{set_id}/documents/{document_id}/coverage")
async def record_bulk_document_coverage(
    set_id: str,
    document_id: str,
    body: RecordBulkCoverageRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        review_set, cov = await svc.record_bulk_document_coverage(
            session,
            set_id=set_id,
            document_id=document_id,
            actor_user_id=principal.user_id,
            coverage_status=body.coverage_status,
            findings_summary=body.findings_summary,
            failure_reason=body.failure_reason,
        )
        await session.commit()
        return {
            "bulk_review_set": _serialize_bulk_review(review_set),
            "document_coverage": _serialize_bulk_coverage(cov),
        }
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/legal-bulk-reviews/{set_id}/conclude")
async def record_bulk_review_conclusion(
    set_id: str,
    body: RecordBulkConclusionRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        review_set = await svc.record_bulk_review_conclusion(
            session,
            set_id=set_id,
            actor_user_id=principal.user_id,
            conclusion=body.conclusion,
        )
        await session.commit()
        return _serialize_bulk_review(review_set)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


# ===========================================================================
# 3. M9 OPEN-WEB RESEARCH (/v1/legal-web-research)
# ===========================================================================


@router.post("/legal-web-research/execute", status_code=201)
async def execute_web_research(
    body: ExecuteWebResearchRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        res = await svc.execute_web_research(
            session,
            work_order_id=body.work_order_id,
            actor_user_id=principal.user_id,
            query=body.query,
            jurisdictions=body.jurisdictions,
            topic=body.topic,
            private_terms=body.private_terms,
            supplied_urls=[u.model_dump(exclude_none=True) for u in body.supplied_urls],
            include_web_grounding=body.include_web_grounding,
            limit=body.limit,
        )
        await session.commit()
        return {
            "work_order_id": res["work_order_id"],
            "minimized_query": res["minimized_query"],
            "redactions": res["redactions"],
            "adapter_statuses": res["adapter_statuses"],
            "findings": [_serialize_web_finding(f) for f in res["findings"]],
        }
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/legal-web-research/findings")
async def list_web_research_findings(
    work_order_id: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    try:
        findings = await svc.list_web_research_findings(
            session, actor_user_id=principal.user_id, work_order_id=work_order_id
        )
        return [_serialize_web_finding(f) for f in findings]
    except m8_svc.LegalAgentError as exc:
        raise _to_problem(exc) from exc


@router.get("/legal-web-research/findings/{finding_id}")
async def get_web_research_finding(
    finding_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        finding = await svc.get_web_research_finding(
            session, finding_id=finding_id, actor_user_id=principal.user_id
        )
        return _serialize_web_finding(finding)
    except m8_svc.LegalAgentError as exc:
        raise _to_problem(exc) from exc


@router.post("/legal-web-research/findings/{finding_id}/verify")
async def verify_web_research_finding(
    finding_id: str,
    body: VerifyWebFindingRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        finding = await svc.verify_web_research_finding(
            session,
            finding_id=finding_id,
            actor_user_id=principal.user_id,
            verification_notes=body.verification_notes,
        )
        await session.commit()
        return _serialize_web_finding(finding)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


# ===========================================================================
# 4. M10 NEGOTIATIONS (/v1/negotiations)
# ===========================================================================


@router.post("/negotiations/authorities", status_code=201)
async def create_negotiation_authority(
    body: CreateNegotiationAuthorityRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        auth = await svc.create_negotiation_authority(
            session,
            profile_id=body.profile_id,
            actor_user_id=principal.user_id,
            matter_id=body.matter_id,
            engagement_reference=body.engagement_reference,
            counterparty_name=body.counterparty_name,
            objectives=body.objectives,
            limits=body.limits,
            allowed_concessions=body.allowed_concessions,
            excluded_terms=body.excluded_terms,
            expires_at=body.expires_at,
            approved_channel=body.approved_channel,
        )
        await session.commit()
        return _serialize_negotiation_authority(auth)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/negotiations/authorities/{authority_id}")
async def get_negotiation_authority(
    authority_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        auth = await svc.get_negotiation_authority(
            session, authority_id=authority_id, actor_user_id=principal.user_id
        )
        return _serialize_negotiation_authority(auth)
    except m8_svc.LegalAgentError as exc:
        raise _to_problem(exc) from exc


@router.post("/negotiations/authorities/{authority_id}/client-approve")
async def client_approve_negotiation_authority(
    authority_id: str,
    body: ClientApproveNegotiationAuthorityRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        auth = await svc.client_approve_negotiation_authority(
            session,
            authority_id=authority_id,
            client_user_id=principal.user_id,
            expected_authority_hash=body.expected_authority_hash,
        )
        await session.commit()
        return _serialize_negotiation_authority(auth)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/negotiations/authorities/{authority_id}/revoke")
async def revoke_negotiation_authority(
    authority_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        auth = await svc.revoke_negotiation_authority(
            session, authority_id=authority_id, actor_user_id=principal.user_id
        )
        await session.commit()
        return _serialize_negotiation_authority(auth)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/negotiations/authorities/{authority_id}/positions", status_code=201)
async def draft_negotiation_position(
    authority_id: str,
    body: DraftNegotiationPositionRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        pos = await svc.draft_negotiation_position(
            session,
            authority_id=authority_id,
            actor_user_id=principal.user_id,
            position_kind=body.position_kind,
            summary=body.summary,
            terms_body=body.terms_body,
            is_binding_or_settlement=body.is_binding_or_settlement,
            action_mode=body.action_mode,
            channel=body.channel,
            work_order_id=body.work_order_id,
            drafted_by_agent_type=body.drafted_by_agent_type,
        )
        await session.commit()
        return _serialize_negotiation_position(pos)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/negotiations/positions/{position_id}")
async def get_negotiation_position(
    position_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        pos = await svc.get_negotiation_position(
            session, position_id=position_id, actor_user_id=principal.user_id
        )
        return _serialize_negotiation_position(pos)
    except m8_svc.LegalAgentError as exc:
        raise _to_problem(exc) from exc


@router.post("/negotiations/positions/{position_id}/client-approve")
async def client_approve_negotiation_position(
    position_id: str,
    body: ClientApprovePositionRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        pos = await svc.client_approve_negotiation_position(
            session,
            position_id=position_id,
            client_user_id=principal.user_id,
            expected_terms_hash=body.expected_terms_hash,
        )
        await session.commit()
        return _serialize_negotiation_position(pos)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/negotiations/positions/{position_id}/professional-approve")
async def professional_approve_negotiation_position(
    position_id: str,
    body: ProfessionalApprovePositionRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        pos = await svc.professional_approve_negotiation_position(
            session,
            position_id=position_id,
            actor_user_id=principal.user_id,
            expected_terms_hash=body.expected_terms_hash,
            approved_channel=body.approved_channel,
        )
        await session.commit()
        return _serialize_negotiation_position(pos)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/negotiations/positions/{position_id}/dispatch")
async def dispatch_negotiation_position(
    position_id: str,
    body: DispatchNegotiationPositionRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        pos = await svc.dispatch_negotiation_position(
            session,
            position_id=position_id,
            actor_user_id=principal.user_id,
            actor_type=body.actor_type,
            channel=body.channel,
            outbox_receipt_reference=body.outbox_receipt_reference,
        )
        await session.commit()
        return _serialize_negotiation_position(pos)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


# ===========================================================================
# 5. M10 FILINGS (/v1/filings)
# ===========================================================================


@router.post("/filings/packages", status_code=201)
async def create_filing_package(
    body: CreateFilingPackageRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        pkg = await svc.create_filing_package(
            session,
            profile_id=body.profile_id,
            actor_user_id=principal.user_id,
            matter_id=body.matter_id,
            engagement_reference=body.engagement_reference,
            forum=body.forum,
            jurisdiction=body.jurisdiction,
            title=body.title,
            forms_and_bundles=body.forms_and_bundles,
            checklist=body.checklist,
            computed_deadline_at=body.computed_deadline_at,
            filing_fee_minor=body.filing_fee_minor,
            filing_fee_currency=body.filing_fee_currency,
            fee_authority_reference=body.fee_authority_reference,
            work_order_id=body.work_order_id,
        )
        await session.commit()
        return _serialize_filing_package(pkg)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/filings/packages/{package_id}")
async def get_filing_package(
    package_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        pkg, subs = await svc.get_filing_package(
            session, package_id=package_id, actor_user_id=principal.user_id
        )
        return _serialize_filing_package(pkg, subs)
    except m8_svc.LegalAgentError as exc:
        raise _to_problem(exc) from exc


@router.post("/filings/packages/{package_id}/client-authorize")
async def client_authorize_filing_package(
    package_id: str,
    body: ClientAuthorizeFilingRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        pkg = await svc.client_authorize_filing_package(
            session,
            package_id=package_id,
            client_user_id=principal.user_id,
            expected_package_hash=body.expected_package_hash,
            fee_authority_reference=body.fee_authority_reference,
        )
        await session.commit()
        return _serialize_filing_package(pkg)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/filings/packages/{package_id}/professional-approve")
async def professional_approve_filing_package(
    package_id: str,
    body: ProfessionalApproveFilingRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        pkg = await svc.professional_approve_filing_package(
            session,
            package_id=package_id,
            actor_user_id=principal.user_id,
            expected_package_hash=body.expected_package_hash,
            confirm_forum_deadline_fees=body.confirm_forum_deadline_fees,
            fee_authority_reference=body.fee_authority_reference,
        )
        await session.commit()
        return _serialize_filing_package(pkg)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/filings/packages/{package_id}/submissions", status_code=201)
async def submit_filing(
    package_id: str,
    body: SubmitFilingRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        sub, replayed = await svc.submit_filing(
            session,
            package_id=package_id,
            actor_user_id=principal.user_id,
            action_identity=body.action_identity,
            submission_channel=body.submission_channel,
            action_mode=body.action_mode,
            receipt_reference=body.receipt_reference,
            initial_status=body.initial_status,
            caller_is_legal_agent=body.caller_is_legal_agent,
        )
        await session.commit()
        return _serialize_filing_submission(sub, replayed=replayed)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/filings/submissions/{submission_id}/reconcile")
async def reconcile_filing_submission(
    submission_id: str,
    body: ReconcileFilingRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    try:
        sub = await svc.reconcile_filing_submission(
            session,
            submission_id=submission_id,
            actor_user_id=principal.user_id,
            reconciled_status=body.reconciled_status,
            receipt_reference=body.receipt_reference,
            reconciliation_notes=body.reconciliation_notes,
        )
        await session.commit()
        return _serialize_filing_submission(sub)
    except m8_svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc
