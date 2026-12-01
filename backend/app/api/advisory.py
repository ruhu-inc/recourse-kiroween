"""Operator and qualified-approver API for advisory categories, transition
receipts and admission receipts (legal-research group 6).

Visibility (Req 19.10): categories, transition receipts and admission receipts
are shown only to an operator or an authorised qualified approver; anyone else
receives 404.

Draft creation, draft edits, draft template loading and state transitions are
operator-only. Recording a category approval requires a current verified
professional qualification whose scope covers the category's jurisdiction,
topic and review function (operator status alone never satisfies it). Nothing
here seeds, ships or auto-advances a category.
"""
from __future__ import annotations

from typing import Any, Literal, TypeVar

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_principal
from app.core.problem import Problem, not_found
from app.db.session import get_session
from app.models.advisory import (
    AdviceAdmissionDecision,
    AdvisoryCategoryApproval,
    AdvisoryCategoryVersion,
)
from app.research.pipeline_identity import deployed_identity
from app.services import advisory_category as svc

router = APIRouter(prefix="/v1/operator", tags=["operator"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CategoryFields(_Body):
    title: str | None = Field(default=None, max_length=200)
    scope: dict[str, list[str]] | None = None
    required_facts: list[str] | None = None
    required_source_classes: list[str] | None = None
    source_checks: dict[str, bool] | None = None
    permitted_claim_kinds: list[str] | None = None
    permitted_recommendation_types: list[str] | None = None
    prohibited_outputs: list[str] | None = None
    review_triggers: list[str] | None = None
    evaluation_evidence: dict[str, Any] | None = None
    contract_family: str | None = Field(default=None, max_length=128)
    supported_languages: list[str] | None = None
    qualified_approvers: list[dict[str, Any]] | None = None
    generator_version: str | None = Field(default=None, max_length=64)
    validator_version: str | None = Field(default=None, max_length=64)
    prompt_version: str | None = Field(default=None, max_length=64)
    producing_pipeline_hash: str | None = Field(default=None, max_length=64)
    effective_at: str | None = None
    expires_at: str | None = None

    def fields(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


class CreateBody(CategoryFields):
    category_key: str = Field(min_length=1, max_length=64)


class UpdateBody(CategoryFields):
    expected_revision: int = Field(ge=1, strict=True)


class ApprovalBody(_Body):
    kind: Literal["pilot_entry", "activation"]
    statement: str = Field(default="", max_length=500)
    evidence_refs: list[str] = Field(default_factory=list, max_length=svc.MAX_ITEMS)


class TransitionBody(_Body):
    target: Literal["approved_for_pilot", "active", "suspended", "retired"]
    reason: str = Field(default="", max_length=200)
    roadmap_approval_record_ids: list[str] = Field(
        default_factory=list, max_length=svc.MAX_ITEMS
    )


T = TypeVar("T", bound=BaseModel)


async def _parse(request: Request, model: type[T]) -> T:
    try:
        return model.model_validate_json(await request.body())
    except ValidationError as exc:
        raise Problem(422, "invalid_request", "The request is not valid.") from exc


def _operator(principal: Principal) -> None:
    if not principal.is_operator:
        raise not_found()


async def _operator_or_approver(session: AsyncSession, principal: Principal) -> None:
    if principal.is_operator:
        return
    if await svc.is_qualified_approver(session, principal.user_id):
        return
    raise not_found()


async def _may_read_admission(
    session: AsyncSession, principal: Principal, decision: AdviceAdmissionDecision,
) -> bool:
    """Staff, or a currently qualified approver named on the decision's category.

    An admission decision carries predicates, routing and authority for one
    person's matter, so being a verified lawyer somewhere is not enough.
    """
    if principal.is_operator:
        return True
    if not decision.category_key or decision.category_version is None:
        return False
    category = (await session.execute(
        select(AdvisoryCategoryVersion).where(
            AdvisoryCategoryVersion.category_key == decision.category_key,
            AdvisoryCategoryVersion.version == decision.category_version,
        )
    )).scalar_one_or_none()
    if category is None:
        return False
    roster = {e.get("user_id") for e in category.qualified_approvers or []}
    if principal.user_id not in roster:
        return False
    return await svc.is_qualified_approver(session, principal.user_id)


def _problem(exc: svc.CategoryError) -> Problem:
    if isinstance(exc, svc.CategoryNotFound):
        return not_found()
    if isinstance(exc, svc.CategoryInvalid):
        return Problem(422, "category_invalid", str(exc))
    if isinstance(exc, svc.ApprovalError):
        return Problem(409, "category_approval", str(exc))
    return Problem(409, "category_state", str(exc))


async def _detail(session: AsyncSession, row: Any) -> dict[str, Any]:
    approvals = (await session.execute(select(AdvisoryCategoryApproval).where(
        AdvisoryCategoryApproval.category_version_id == row.id,
    ).order_by(AdvisoryCategoryApproval.created_at))).scalars()
    receipts = await svc.list_transition_receipts(session, row.id)
    return {
        **svc.public_view(row),
        "approvals": [
            {
                "id": a.id,
                "kind": a.kind,
                "approver_user_id": a.approver_user_id,
                "current": (
                    a.content_hash == row.content_hash
                    and a.evaluation_evidence_hash == row.evaluation_evidence_hash
                ),
                "content_hash": a.content_hash,
                "evaluation_evidence_hash": a.evaluation_evidence_hash,
                "verified_scope": a.verified_scope,
                "statement": a.statement,
                "evidence_refs": a.evidence_refs,
                "recorded_at": a.created_at.isoformat(),
            }
            for a in approvals
        ],
        "transition_receipts": [svc.receipt_view(r) for r in receipts],
    }


@router.post("/advisory-categories", status_code=201)
async def create_category(
    request: Request, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _operator(principal)
    body = await _parse(request, CreateBody)
    try:
        row = await svc.create_draft(session, operator_user_id=principal.user_id,
                                     category_key=body.category_key, fields=body.fields())
        await session.commit()
    except svc.CategoryError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return await _detail(session, row)


@router.post(
    "/advisory-categories/templates/services_contract_notice_options_v1",
    status_code=201,
)
async def create_notice_options_template(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _operator(principal)
    try:
        row = await svc.create_notice_options_template_draft(
            session, operator_user_id=principal.user_id
        )
        await session.commit()
    except svc.CategoryError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return await _detail(session, row)


@router.get("/advisory-categories")
async def list_categories(
    state: str | None = Query(default=None, max_length=24),
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _operator_or_approver(session, principal)
    rows = await svc.list_categories(session, state=state)
    return {"categories": [svc.public_view(r) for r in rows]}


@router.get("/advisory-categories/{category_id}")
async def get_category(
    category_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _operator_or_approver(session, principal)
    try:
        return await _detail(session, await svc.get(session, category_id))
    except svc.CategoryError as exc:
        raise _problem(exc) from exc


@router.patch("/advisory-categories/{category_id}")
async def update_category(
    category_id: str, request: Request, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _operator(principal)
    body = await _parse(request, UpdateBody)
    try:
        row = await svc.update_draft(session, category_id=category_id,
                                     expected_revision=body.expected_revision,
                                     fields=body.fields())
        await session.commit()
    except svc.CategoryError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return await _detail(session, row)


@router.post("/advisory-categories/{category_id}/approvals", status_code=201)
async def record_approval(
    category_id: str, request: Request, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _operator_or_approver(session, principal)
    body = await _parse(request, ApprovalBody)
    try:
        approval = await svc.record_approval(
            session, approver_user_id=principal.user_id, category_id=category_id,
            kind=body.kind, statement=body.statement, evidence_refs=body.evidence_refs)
        await session.commit()
    except svc.CategoryError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return {
        "id": approval.id,
        "kind": approval.kind,
        "content_hash": approval.content_hash,
        "evaluation_evidence_hash": approval.evaluation_evidence_hash,
        "verified_scope": approval.verified_scope,
        "state_changed": False,
    }


@router.post("/advisory-categories/{category_id}/transitions")
async def transition_category(
    category_id: str, request: Request, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _operator(principal)
    body = await _parse(request, TransitionBody)
    try:
        row = await svc.advance(
            session,
            category_id=category_id,
            target=body.target,
            operator_user_id=principal.user_id,
            reason=body.reason,
            roadmap_approval_record_ids=body.roadmap_approval_record_ids,
        )
        await session.commit()
    except svc.CategoryError as exc:
        await session.rollback()
        raise _problem(exc) from exc
    return await _detail(session, row)


@router.get("/advisory-categories/{category_id}/receipts")
async def list_category_receipts(
    category_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _operator_or_approver(session, principal)
    try:
        await svc.get(session, category_id)
    except svc.CategoryError as exc:
        raise _problem(exc) from exc
    receipts = await svc.list_transition_receipts(session, category_id)
    return {"receipts": [svc.receipt_view(r) for r in receipts]}


@router.get("/advisory-category-receipts/{receipt_id}")
async def get_category_receipt(
    receipt_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _operator_or_approver(session, principal)
    try:
        row = await svc.get_transition_receipt(session, receipt_id)
    except svc.CategoryError as exc:
        raise _problem(exc) from exc
    return svc.receipt_view(row)


@router.get("/pipeline-identity")
async def get_pipeline_identity(principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    """The deployed research pipeline's hash and the content digests it is made of.

    A category's producing_pipeline_hash and an evaluation run must name this
    hash; a code, prompt or model change produces a new one.
    """
    _operator(principal)
    identity = deployed_identity()
    return {"pipeline_hash": identity.pipeline_hash, "components": identity.components()}


@router.get("/advice-admissions/{decision_id}")
async def get_admission(
    decision_id: str, principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    d = await session.get(AdviceAdmissionDecision, decision_id)
    if d is None or not await _may_read_admission(session, principal, d):
        raise not_found()
    return {
        "id": d.id,
        "plan_id": d.plan_id,
        "run_number": d.run_number,
        "kind": d.kind,
        "decision": d.decision,
        "category_key": d.category_key,
        "category_version": d.category_version,
        "category_hash": d.category_hash,
        "predicates": d.predicates,
        "boundary": d.boundary,
        "per_issue": d.per_issue,
        "bound_authority": d.bound_authority,
        "effective_authority": d.effective_authority,
        "autonomous_release_enabled": d.autonomous_release_enabled,
        "generator_version": d.generator_version,
        "validator_version": d.validator_version,
        "prompt_version": d.prompt_version,
        "input_hash": d.input_hash,
        "output_hash": d.output_hash,
        "note": d.note,
    }
