"""API routes for M8 firm-owned specialist legal agents, work orders, and private work products.

Strict visibility:
- Legal agents, work orders, and work products are strictly firm-private; non-members,
  other firms, and clients receive 404 (no enumeration, zero client-facing channel).
- Operator suspension routes require `principal.is_operator` and return 404 otherwise.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.legal_agents import LegalWorkOrder, LegalWorkOrderRevision, LegalWorkProduct
from app.services import legal_agents as svc

router = APIRouter(prefix="/v1", tags=["legal-agents"])


class _StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProvisionRequest(_StrictBody):
    profile_id: str = Field(min_length=1, max_length=64)
    capability_version_id: str | None = Field(default=None, max_length=64)


class SuspendCapabilityRequest(_StrictBody):
    reason: str = Field(min_length=1, max_length=500)
    task_type: str | None = Field(default=None, max_length=64)


class SubmitWorkOrderRequest(_StrictBody):
    profile_id: str = Field(min_length=1, max_length=64)
    matter_id: str = Field(min_length=1, max_length=64)
    task_type: str = Field(min_length=1, max_length=64)
    instruction: str = Field(min_length=1, max_length=8000)
    represented_party: str = Field(min_length=1, max_length=255)
    jurisdiction: str = Field(min_length=1, max_length=64)
    source_scope: str = Field(default="official", min_length=1, max_length=128)
    relevant_dates: dict[str, Any] = Field(default_factory=dict)
    desired_output: str = Field(min_length=1, max_length=128)
    input_scope_refs: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=1, max_length=128)
    parent_task_id: str | None = Field(default=None, max_length=64)
    mandate_id: str | None = Field(default=None, max_length=64)
    target_instance_id: str | None = Field(default=None, max_length=64)
    budget_max_tokens: int | None = Field(default=None, ge=1)
    budget_max_cost_usd_nanos: int | None = Field(default=None, ge=1)
    max_clarification_rounds: int | None = Field(default=None, ge=0, le=20)
    deadline_at: datetime | None = None
    expires_at: datetime | None = None


class CancelWorkOrderRequest(_StrictBody):
    reason: str = Field(default="cancelled_by_firm", min_length=1, max_length=256)


class ClarificationRequest(_StrictBody):
    direction: Literal["question", "answer"]
    text: str = Field(min_length=1, max_length=4000)


class CompleteWorkOrderRequest(_StrictBody):
    status: Literal["complete", "partial", "no_supported_result"] = "complete"
    body: dict[str, Any]
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    validation_results: dict[str, Any] = Field(default_factory=dict)
    limits: list[str] = Field(default_factory=list)
    unresolved_issues: list[str] = Field(default_factory=list)
    used_tokens: int = Field(default=0, ge=0)
    used_cost_usd_nanos: int = Field(default=0, ge=0)
    docx_diff_payload: dict[str, Any] | None = None


def _to_problem(exc: svc.LegalAgentError) -> Problem:
    if isinstance(exc, svc.LegalAgentAccessError):
        return not_found()
    if isinstance(exc, svc.LegalAgentCapabilityError | svc.LegalAgentUnsupportedTaskTypeError):
        return Problem(422, exc.code, str(exc))
    if isinstance(
        exc,
        svc.LegalAgentEligibilityError
        | svc.LegalAgentCoverageGapError
        | svc.LegalAgentSuspendedError
        | svc.LegalWorkOrderConflictError,
    ):
        return Problem(409, exc.code, str(exc))
    if isinstance(
        exc,
        svc.LegalAgentAuthorityError | svc.LegalAgentScopeError | svc.LegalAgentChannelError,
    ):
        return Problem(403, exc.code, str(exc))
    return Problem(400, exc.code, str(exc))


def _serialize_work_order(
    wo: LegalWorkOrder,
    *,
    replayed: bool | None = None,
    revisions: list[LegalWorkOrderRevision] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": wo.id,
        "revision": wo.revision,
        "owner_principal_id": wo.owner_principal_id,
        "instructing_agent_id": wo.instructing_agent_id,
        "instructing_user_id": wo.instructing_user_id,
        "legal_agent_instance_id": wo.legal_agent_instance_id,
        "legal_agent_id": wo.legal_agent_id,
        "task_type": wo.task_type,
        "task_type_version_id": wo.task_type_version_id,
        "capability_version_id": wo.capability_version_id,
        "idempotency_key": wo.idempotency_key,
        "matter_id": wo.matter_id,
        "instruction": wo.instruction,
        "represented_party": wo.represented_party,
        "jurisdiction": wo.jurisdiction,
        "source_scope": wo.source_scope,
        "relevant_dates": wo.relevant_dates,
        "desired_output": wo.desired_output,
        "input_scope_refs": wo.input_scope_refs,
        "resolved_manifest": wo.resolved_manifest,
        "policy_config_id": wo.policy_config_id,
        "policy_version": wo.policy_version,
        "policy_hash": wo.policy_hash,
        "screening_id": wo.screening_id,
        "screening_revision": wo.screening_revision,
        "substantive_consent_id": wo.substantive_consent_id,
        "substantive_consent_revision": wo.substantive_consent_revision,
        "authority_snapshot": wo.authority_snapshot,
        "authority_hash": wo.authority_hash,
        "durable_task_id": wo.durable_task_id,
        "parent_task_id": wo.parent_task_id,
        "max_delegation_depth": wo.max_delegation_depth,
        "max_clarification_rounds": wo.max_clarification_rounds,
        "clarification_rounds_used": wo.clarification_rounds_used,
        "clarifications": wo.clarifications,
        "budget_max_tokens": wo.budget_max_tokens,
        "budget_max_cost_usd_nanos": wo.budget_max_cost_usd_nanos,
        "budget_reserved_tokens": wo.budget_reserved_tokens,
        "budget_reserved_cost_usd_nanos": wo.budget_reserved_cost_usd_nanos,
        "budget_used_tokens": wo.budget_used_tokens,
        "budget_used_cost_usd_nanos": wo.budget_used_cost_usd_nanos,
        "deadline_at": wo.deadline_at.isoformat() if wo.deadline_at else None,
        "expires_at": wo.expires_at.isoformat() if wo.expires_at else None,
        "state": wo.state,
        "state_reason": wo.state_reason,
        "paused_at": wo.paused_at.isoformat() if wo.paused_at else None,
        "cancelled_at": wo.cancelled_at.isoformat() if wo.cancelled_at else None,
        "completed_at": wo.completed_at.isoformat() if wo.completed_at else None,
        "late_results": wo.late_results,
    }
    if replayed is not None:
        out["replayed"] = replayed
    if revisions is not None:
        out["revisions"] = [
            {
                "id": rev.id,
                "revision": rev.revision,
                "change_kind": rev.change_kind,
                "authority_hash": rev.authority_hash,
                "reason": rev.reason,
                "created_at": rev.created_at.isoformat(),
            }
            for rev in revisions
        ]
    return out


def _serialize_work_product(product: LegalWorkProduct) -> dict[str, Any]:
    return {
        "id": product.id,
        "revision": product.revision,
        "work_order_id": product.work_order_id,
        "work_order_revision": product.work_order_revision,
        "product_version": product.product_version,
        "owner_principal_id": product.owner_principal_id,
        "matter_id": product.matter_id,
        "legal_agent_instance_id": product.legal_agent_instance_id,
        "task_type": product.task_type,
        "capability_version_id": product.capability_version_id,
        "status": product.status,
        "is_private": product.is_private,
        "ai_prepared": product.ai_prepared,
        "human_reviewed": product.human_reviewed,
        "archived_inert": product.archived_inert,
        "body": product.body,
        "evidence": product.evidence,
        "validation_results": product.validation_results,
        "limits": product.limits,
        "unresolved_issues": product.unresolved_issues,
        "usage": product.usage,
        "resolved_input_manifest": product.resolved_input_manifest,
        "manifest_hash": product.manifest_hash,
        "content_hash": product.content_hash,
        "invalidated_at": product.invalidated_at.isoformat() if product.invalidated_at else None,
        "invalidation_reason": product.invalidation_reason,
        "has_docx_export": product.docx_diff_payload is not None,
    }


@router.get("/legal-agents")
async def list_legal_agents(
    profile_id: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """Firm-only listing of legal agent cards; 404 to non-members and clients."""
    try:
        return await svc.list_firm_legal_agents(
            session, actor_user_id=principal.user_id, profile_id=profile_id
        )
    except svc.LegalAgentError as exc:
        raise _to_problem(exc) from exc


@router.post("/legal-agents/provision", status_code=201)
async def provision_legal_agents(
    body: ProvisionRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """Provision the 6 task-type legal agent instances for a verified, published profile."""
    try:
        instances = await svc.provision_legal_agents(
            session,
            profile_id=body.profile_id,
            actor_user_id=principal.user_id,
            capability_version_id=body.capability_version_id,
        )
        cards = [await svc.build_instance_card(session, inst) for inst in instances]
        await session.commit()
        return cards
    except svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/legal-agents/{instance_id}/pause")
async def pause_legal_agent(
    instance_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Pause one firm legal agent instance without pausing the firm's other legal agents."""
    try:
        inst = await svc.pause_legal_agent(
            session, instance_id=instance_id, actor_user_id=principal.user_id
        )
        card = await svc.build_instance_card(session, inst)
        await session.commit()
        return card
    except svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/legal-agents/{instance_id}/resume")
async def resume_legal_agent(
    instance_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Resume a firm-paused legal agent instance. Refused if operator-suspended."""
    try:
        inst = await svc.resume_legal_agent(
            session, instance_id=instance_id, actor_user_id=principal.user_id
        )
        card = await svc.build_instance_card(session, inst)
        await session.commit()
        return card
    except svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/operator/legal-agents/capabilities/{capability_id}/suspend")
async def suspend_capability(
    capability_id: str,
    body: SuspendCapabilityRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Operator-only suspension of a capability version or task type across all firms."""
    if not principal.is_operator:
        raise not_found()
    try:
        result = await svc.suspend_capability(
            session,
            capability_id=capability_id,
            operator_subject=principal.auth_subject,
            reason=body.reason,
            task_type=body.task_type,
        )
        await session.commit()
        return result
    except svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/legal-work-orders", status_code=201)
async def submit_work_order(
    body: SubmitWorkOrderRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Submit a typed, idempotent legal work order creating one child DurableTask."""
    try:
        wo, replayed = await svc.submit_work_order(
            session,
            profile_id=body.profile_id,
            actor_user_id=principal.user_id,
            matter_id=body.matter_id,
            task_type=body.task_type,
            instruction=body.instruction,
            represented_party=body.represented_party,
            jurisdiction=body.jurisdiction,
            source_scope=body.source_scope,
            relevant_dates=body.relevant_dates,
            desired_output=body.desired_output,
            input_scope_refs=body.input_scope_refs,
            idempotency_key=body.idempotency_key,
            parent_task_id=body.parent_task_id,
            mandate_id=body.mandate_id,
            target_instance_id=body.target_instance_id,
            budget_max_tokens=body.budget_max_tokens,
            budget_max_cost_usd_nanos=body.budget_max_cost_usd_nanos,
            max_clarification_rounds=body.max_clarification_rounds,
            deadline_at=body.deadline_at,
            expires_at=body.expires_at,
        )
        await session.commit()
        return _serialize_work_order(wo, replayed=replayed)
    except svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/legal-work-orders")
async def list_work_orders(
    matter_id: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """List firm-owned legal work orders; 404 to non-members and clients."""
    try:
        orders = await svc.list_work_orders(
            session, actor_user_id=principal.user_id, matter_id=matter_id
        )
        return [_serialize_work_order(wo) for wo in orders]
    except svc.LegalAgentError as exc:
        raise _to_problem(exc) from exc


@router.get("/legal-work-orders/{order_id}")
async def get_work_order(
    order_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Firm-only work order detail including revisions and resolved manifest."""
    try:
        wo, revs = await svc.get_work_order(
            session, order_id=order_id, actor_user_id=principal.user_id
        )
        return _serialize_work_order(wo, revisions=revs)
    except svc.LegalAgentError as exc:
        raise _to_problem(exc) from exc


@router.post("/legal-work-orders/{order_id}/cancel")
async def cancel_work_order(
    order_id: str,
    body: CancelWorkOrderRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Cancel a work order and propagate cancellation to its child DurableTask."""
    try:
        wo = await svc.cancel_work_order(
            session, order_id=order_id, actor_user_id=principal.user_id, reason=body.reason
        )
        await session.commit()
        return _serialize_work_order(wo)
    except svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/legal-work-orders/{order_id}/clarifications")
async def add_clarification(
    order_id: str,
    body: ClarificationRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Record a bounded clarification round between legal agent and firm professional agent."""
    try:
        wo = await svc.add_clarification(
            session,
            order_id=order_id,
            actor_user_id=principal.user_id,
            direction=body.direction,
            text=body.text,
        )
        await session.commit()
        return _serialize_work_order(wo)
    except svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.post("/legal-work-orders/{order_id}/complete")
async def complete_work_order(
    order_id: str,
    body: CompleteWorkOrderRequest,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Deliver a firm-private LegalWorkProduct (or archive inertly if cancelled/expired).

    Work posted here is labelled human-authored, never AI-prepared; the runner
    that will execute work orders calls the service directly.
    """
    try:
        wo, product, archived_inert = await svc.complete_work_order(
            session,
            order_id=order_id,
            actor_user_id=principal.user_id,
            status=body.status,
            body=body.body,
            evidence=body.evidence,
            validation_results=body.validation_results,
            limits=body.limits,
            unresolved_issues=body.unresolved_issues,
            used_tokens=body.used_tokens,
            used_cost_usd_nanos=body.used_cost_usd_nanos,
            docx_diff_payload=body.docx_diff_payload,
            # A person posting through the API is never the metered agent runner.
            prepared_by=svc.PREPARED_BY_PERSON,
        )
        await session.commit()
        return {
            "work_order": _serialize_work_order(wo),
            "work_product": _serialize_work_product(product),
            "archived_inert": archived_inert,
        }
    except svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/legal-work-products/{product_id}")
async def get_work_product(
    product_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Firm-only read of a private LegalWorkProduct with live invalidation status."""
    try:
        product = await svc.get_work_product(
            session, product_id=product_id, actor_user_id=principal.user_id
        )
        await session.commit()
        return _serialize_work_product(product)
    except svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc


@router.get("/legal-work-products/{product_id}/export-docx")
async def export_work_product_docx(
    product_id: str,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Export tracked-change OOXML .docx for a valid firm-private LegalWorkProduct."""
    try:
        product = await svc.get_work_product(
            session, product_id=product_id, actor_user_id=principal.user_id
        )
        await session.commit()
        docx_bytes, metadata = svc.export_tracked_changes_docx(product)
        headers = {
            "Content-Disposition": f'attachment; filename="work-product-{product.id}-redline.docx"',
            "X-Reading-Hash": str(metadata["reading_hash"]),
            "X-Work-Product-Proposed-Only": "true",
            "X-Docx-Sha256": str(metadata["sha256"]),
            "X-Unsupported-Features": ",".join(metadata["unsupported_features"]),
        }
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers=headers,
        )
    except svc.LegalAgentError as exc:
        await session.rollback()
        raise _to_problem(exc) from exc
